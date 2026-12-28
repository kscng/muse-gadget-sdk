# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import asyncio
import base64
import dataclasses
import json
import errno
import os
import re
import stat
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from musegadget import commands, config, device_guide, muse_api, service as service_module
from musegadget import executor as executor_module
from musegadget.executor import Account, Executor
from musegadget.identity import Identity
from musegadget.link_client import (
    MAX_CONTROL_MESSAGE_BYTES, MAX_IMAGE_BYTES, REGISTER_ID_BYTES, DeviceDescription, Outcome, encode_message,
)
from musegadget.noise import ApplicationResponse, ServiceFrame
from musegadget.service import MAX_LOCAL_REQUEST, Backoff, Service

from test_link_client import FakeVm, Pipe, bounded_scenario


class FakeSession:
    registered_at = 1.0
    muse_name: str | None = None

    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send_chat(self, message: str, session_id: str | None = None) -> dict:
        self.sent.append((message, session_id))
        return {"ok": True, "status": 200, "response": None}

    async def send_image(self, image_bytes: bytes, mime_type: str, session_id: str | None = None,
                         *, message: str = "", filename: str | None = None) -> dict:
        self.sent.append((message, session_id, image_bytes, mime_type, filename))
        return {"ok": True, "status": 200, "response": None}


async def ask(path: Path, payload: bytes) -> dict:
    reader, writer = await asyncio.open_unix_connection(str(path))
    writer.write(payload)
    await writer.drain()
    reply = json.loads(await reader.readline())
    writer.close()
    return reply


def run_with_socket(check) -> None:
    async def scenario():
        # AF_UNIX paths are short on macOS, so avoid pytest's long tmp_path.
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            path = Path(tmp) / "mg.sock"
            service = Service(identity=Identity("02:00:00:00:00:01"),
                              executor=Executor(Account.current()))
            server = await service.serve_local(path)
            try:
                await check(service, path)
            finally:
                server.close()

    asyncio.run(scenario())


def test_local_message_is_forwarded_to_the_live_session():
    async def check(service, path):
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o660
        session = FakeSession()
        service._current = session
        reply = await ask(path, json.dumps({"message": "hello from the ring"}).encode() + b"\n")
        assert reply["ok"] and session.sent == [("hello from the ring", None)]

    run_with_socket(check)


def test_local_message_can_target_a_side_chat():
    async def check(service, path):
        session = FakeSession()
        service._current = session
        sid = "4f6c7ff7-3406-4a35-8ec9-907f61fc43f3"
        assert (await ask(path, json.dumps({"message": "ring", "session_id": sid}).encode() + b"\n"))["ok"]
        assert session.sent == [("ring", sid)]
        bad = await ask(path, b'{"message": "ring", "session_id": "../x"}\n')
        assert not bad["ok"] and len(session.sent) == 1

    run_with_socket(check)


def test_local_message_can_carry_a_picture():
    async def check(service, path):
        session = FakeSession()
        service._current = session
        largest = bytes(MAX_IMAGE_BYTES)
        image = {"filename": "porch.jpg", "mime_type": "image/jpeg",
                 "data_base64": base64.b64encode(largest).decode()}
        request = {"message": "who is it?", "image": image}
        assert (await ask(path, json.dumps(request).encode() + b"\n"))["ok"]
        assert session.sent == [("who is it?", None, largest, "image/jpeg", "porch.jpg")]
        too_big = {**image, "data_base64": base64.b64encode(bytes(MAX_IMAGE_BYTES + 1)).decode()}
        for bad, error in (
            ([image], "image must be"),
            ({"filename": "porch.jpg"}, "image must be"),
            ({**image, "data_base64": 1}, "image must be"),
            ({**image, "data_base64": "not base64!"}, "not valid base64"),
            ({**image, "mime_type": "application/pdf"}, "JPEG, PNG, GIF or WebP"),
            ({**image, "data_base64": ""}, "empty"),
            (too_big, "images must be 2 MiB or less"),
        ):
            reply = await ask(path, json.dumps({"message": "hi", "image": bad}).encode() + b"\n")
            assert not reply["ok"] and error in reply["error"], reply
        assert len(session.sent) == 1

    run_with_socket(check)


def test_local_request_over_the_line_limit_gets_a_json_error():
    async def check(service, path):
        service._current = session = FakeSession()
        reader, writer = await asyncio.open_unix_connection(str(path))
        # Send the whole oversized line before reading, as the CLI does.
        writer.write(b'{"message": "' + b"x" * MAX_LOCAL_REQUEST + b'"}\n')
        await writer.drain()
        reply = json.loads(await reader.readline())
        writer.close()
        assert reply == {"ok": False, "error": "the request is over 4 MiB"}
        assert session.sent == []
        # The socket keeps serving.
        assert (await ask(path, b'{"message": "hi"}\n'))["ok"]

    run_with_socket(check)


def test_local_clients_can_ask_for_the_muses_name():
    async def check(service, path):
        assert await ask(path, b'{"op": "muse_name"}\n') == {
            "ok": False, "error": "not connected to the Muse"}
        service._current = FakeSession()
        assert await ask(path, b'{"op": "muse_name"}\n') == {"ok": True, "muse_name": None}
        service._current.muse_name = "Juniper"
        assert await ask(path, b'{"op": "muse_name"}\n') == {"ok": True, "muse_name": "Juniper"}

    run_with_socket(check)


def test_local_message_fails_cleanly_when_not_connected():
    async def check(service, path):
        reply = await ask(path, b'{"message": "hi"}\n')
        assert reply == {"ok": False, "error": "not connected to the Muse"}

    run_with_socket(check)


def test_local_message_must_be_non_empty_text():
    async def check(service, path):
        service._current = FakeSession()
        for payload in (b'{"message": ""}\n', b'{"text": "hi"}\n', b'[1]\n'):
            assert not (await ask(path, payload))["ok"]
        reply = await ask(path, b"not json\n")
        assert not reply["ok"]

    run_with_socket(check)


@pytest.fixture
def paired_device(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path))
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    vm = {"is_default": True, "vm_id": "vm-1", "vm_name": "muse", "vm_auth_token": "vm-token"}
    monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([vm], 200))


@pytest.mark.parametrize("failure", [None, "connection", "hook"])
def test_a_subclass_runs_its_own_device_and_work_on_the_service_session(paired_device, monkeypatch, caplog, failure):
    monkeypatch.setattr("musegadget.service.BACKOFF_BASE_S", 0)
    served = []
    commands = {"lamp.on": {"description": "Turn on the lamp", "required": {}, "optional": {}}}

    class Lamp(Service):
        def describe(self):
            return DeviceDescription(self.identity.node_id, "Lamp", "2.0", commands)

        def run_command(self, name, params, timeout_ms=None):
            return {"ok": True, "payload": {"command": name, "params": params, "timeout_ms": timeout_ms}}

        async def serve(self, session, vm, stop):
            served.append(vm["vm_id"])
            if failure == "hook" and len(served) == 1:
                raise ConnectionError("temporary gadget failure")
            return await super().serve(session, vm, stop)

    async def scenario():
        to_device, to_vm = asyncio.Queue(), asyncio.Queue()
        device_ws = Pipe(to_device, to_vm)
        vm = FakeVm(Pipe(to_vm, to_device))
        connects = []

        async def connect(url, **kwargs):
            connects.append((url, kwargs["additional_headers"]))
            if failure == "connection" and len(connects) == 1:
                raise ConnectionError("temporary network failure")
            return device_ws

        monkeypatch.setattr("musegadget.link_client._connect_within_origin", lambda: connect)
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            lamp = Lamp(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
            path = Path(tmp) / "mg.sock"
            server = await lamp.serve_local(path)

            async def use_gadget():
                await vm.handshake()
                await vm.accept_control_stream()
                register = await vm.next_message()
                assert register["method"] == "link.register"
                assert register["params"] == {
                    "node_id": "gadget-000001", "display_name": "Lamp", "version": "2.0",
                    "platform": "linux", "device_family": "gadget", "model_id": "muse-gadget-linux",
                    "metadata": {"model_name": "Linux gadget"}, "is_wakeup_supported": False,
                    "commands_v2": {"lamp.on": {"description": "Turn on the lamp", "required": {}, "optional": {}}},
                }
                await vm.send_message({"type": "res", "id": register["id"], "ok": True})
                await vm.send_message({
                    "method": "link.invoke", "id": "inv-1", "command": "lamp.on",
                    "params": {"brightness": 50}, "timeout_ms": 1000,
                })
                assert await vm.next_message() == {
                    "method": "link.result", "id": "inv-1", "ok": True,
                    "payload": {"command": "lamp.on", "params": {"brightness": 50}, "timeout_ms": 1000},
                }
                message = asyncio.ensure_future(ask(path, b'{"message": "hi"}\n'))
                request = await vm.next_frame()
                assert (request.value.verb, request.value.path) == ("POST", "/chat/stream")
                assert json.loads(request.value.body) == {
                    "message": "hi", "output_modality": "text", "device_id": "gadget-000001",
                }
                await vm.send_frame(ServiceFrame.response(request.stream_id, ApplicationResponse(
                    status=200, body=b'{"message_id":"user-1"}', end_body=True,
                )))
                assert await message == {"ok": True, "status": 200, "response": {"message_id": "user-1"}}
                assert await ask(path, b'{"op": "muse_name"}\n') == {"ok": True, "muse_name": "Muse"}
                lamp.stop()

            tasks = [asyncio.ensure_future(lamp.run()), asyncio.ensure_future(use_gadget())]
            try:
                await asyncio.gather(*tasks)
                assert await ask(path, b'{"message": "late"}\n') == {
                    "ok": False, "error": "not connected to the Muse",
                }
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                server.close()
                await server.wait_closed()
        assert connects == [
            ("wss://hatch.metaaivm.com/v1/noise?vm_id=vm-1", {"Authorization": "Bearer vm-token"}),
        ] * (2 if failure == "connection" else 1)

    asyncio.run(bounded_scenario(scenario()))
    assert served == (["vm-1", "vm-1"] if failure else ["vm-1"])
    assert "without asking each time" not in caplog.text



def test_the_service_describes_the_linux_client_with_its_guide():
    async def describe():
        return Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current())).describe()

    params = asyncio.run(describe()).register_params()
    assert params["commands_v2"]["device.guide"] == device_guide.SPEC
    guide = device_guide.default_guide()
    assert "Hatch" not in guide and len(guide.encode()) <= 2048
    # The rules for this repository's guides (protocols/DEVICE.md, Guides in this repository).
    assert not re.search(r"https?://|www\.|<[A-Za-z!/]|^\s*(```|~~~)|[\x00-\x09\x0b-\x1f\x7f-\x9f]", guide, re.M)
    assert len(re.findall(r"^# ", guide, re.M)) == 1


def test_the_service_sizes_drop_ins_with_its_own_model_and_guide():
    # Drop-ins that overfill the registration budget: big ones, then smaller
    # and smaller ones that pack what is left down to less than the model can add.
    sizes = [4000] * 70 + [2 ** n for n in range(11, -1, -1) for _ in range(2)]
    drop_ins = [commands.DropInCommand(f"pump.p{i:03d}", "x" * size, ("/bin/true",), {}, {}, 1000)
                for i, size in enumerate(sizes)]
    model = {"model_id": "z" * 64, "model_name": "~" * 128,
             "guide": "# Acme Robot\n\n" + "x" * (device_guide.MAX_BYTES - 14)}

    def register_bytes(device):
        return len(encode_message(device.register_message("0" * REGISTER_ID_BYTES)))

    async def describe(**model):
        return Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current(), drop_ins),
                       display_name="Robot", **model).describe()

    default, robot = asyncio.run(describe()), asyncio.run(describe(**model))
    assert MAX_CONTROL_MESSAGE_BYTES - register_bytes(default) < 150
    # Changing what describe() returned would overflow; the service's own settings are sized.
    assert register_bytes(dataclasses.replace(default, **model)) > MAX_CONTROL_MESSAGE_BYTES
    assert register_bytes(robot) <= MAX_CONTROL_MESSAGE_BYTES
    assert (robot.model_id, robot.model_name, robot.guide) == tuple(model.values())
    assert robot.register_params()["commands_v2"]["device.guide"] == device_guide.SPEC
    assert len(robot.commands) < len(default.commands)


@pytest.mark.parametrize("field, value", [
    ("model_id", "Acme Robot"), ("model_name", 'Acme "Robot"'), ("guide", ""),
])
def test_the_service_refuses_a_model_muse_would_not_take(field, value):
    async def make():
        Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()), **{field: value})

    with pytest.raises(ValueError):
        asyncio.run(make())


def test_an_invalid_description_fails_before_any_request(paired_device, monkeypatch):
    def fetch(*args):
        raise AssertionError("fetched VMs")

    monkeypatch.setattr(muse_api, "fetch_vms_with_status", fetch)

    class Robot(Service):
        def describe(self):
            return dataclasses.replace(super().describe(), model_id="Acme Robot")

    async def scenario():
        await Robot(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current())).run()

    with pytest.raises(ValueError, match="model_id"):
        asyncio.run(scenario())


def test_cancelling_a_service_does_not_reconnect(paired_device):
    async def scenario():
        started = asyncio.Event()

        class Lamp(Service):
            async def serve(self, session, vm, stop):
                started.set()
                await stop.wait()
                return Outcome.STOPPED

        lamp = Lamp(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        task = asyncio.ensure_future(lamp.run())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(bounded_scenario(scenario()))


def test_backoff_stays_at_the_ceiling_through_a_long_outage():
    backoff = Backoff()
    for _ in range(1100):  # 2 ** 1024 no longer fits a float
        delay = backoff.next_delay()
    assert delay == 60


@pytest.mark.parametrize("sessions, delays", [
    ([(Outcome.CLOSED, 30, True), (Outcome.CLOSED, 0, False), (Outcome.CLOSED, 0, False)],
     [1, 2, 4]),
    ([(Outcome.CLOSED, 29, True)] * 3, [2, 4, 8]),
    ([(Outcome.CLOSED, 60, False)] * 3, [2, 4, 8]),
    ([(Outcome.AUTH_REJECTED, 30, True), (Outcome.CLOSED, 0, False)], [15, 15]),
    ([(Outcome.FORBIDDEN, 30, True), (Outcome.CLOSED, 0, False)], [15, 15]),
    ([(Outcome.CLOSED, 0, False)] * 6 + [(Outcome.CLOSED, 30, True), (Outcome.CLOSED, 0, False)],
     [2, 4, 8, 16, 32, 60, 1, 2]),
])
def test_reconnect_delay_depends_on_registered_uptime(paired_device, monkeypatch, sessions, delays):
    clock = [100.0]
    monkeypatch.setattr(service_module, "time", SimpleNamespace(
        time=time.time, monotonic=lambda: clock[0],
    ))
    pending = iter(sessions)
    waited = []

    class Lamp(Service):
        async def serve(self, session, vm, stop):
            try:
                outcome, duration, registered = next(pending)
            except StopIteration:
                return Outcome.STOPPED
            if registered:
                session.registered_at = clock[0]
            clock[0] += duration
            return outcome

        async def _sleep(self, seconds):
            waited.append(seconds)
            await asyncio.sleep(0)

    async def scenario():
        lamp = Lamp(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        await asyncio.wait_for(lamp.run(), 3)

    asyncio.run(scenario())
    assert waited == delays


def test_stop_interrupts_the_healthy_reconnect_delay(paired_device):
    async def scenario():
        entered = asyncio.Event()
        served = []

        class Lamp(Service):
            async def serve(self, session, vm, stop):
                served.append(vm["vm_id"])
                session.registered_at = time.monotonic() - 30
                return Outcome.CLOSED

            async def _sleep(self, seconds):
                assert seconds == 1
                entered.set()
                await super()._sleep(seconds)

        lamp = Lamp(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        task = asyncio.ensure_future(lamp.run())
        try:
            await asyncio.wait_for(entered.wait(), 1)
            lamp.stop()
            await asyncio.wait_for(task, 0.5)
            assert served == ["vm-1"]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def refresh_with(service_kwargs, pairing, calls=1):
    """Run _maybe_refresh `calls` times on a Service built inside the loop (Python 3.9)."""
    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"),
                          executor=Executor(Account.current()), **service_kwargs)
        result = pairing
        for _ in range(calls):
            result = await service._maybe_refresh(result)
        return result
    return asyncio.run(scenario())


def fresh_pairing() -> dict:
    return {"access_token": "a", "refresh_token": "r", "access_token_saved_at": int(time.time()),
            "node_id": "gadget-000001"}


@pytest.mark.parametrize("invalid_fields", [
    {"refresh_token": None},
    {"access_token_saved_at": None},
    {"node_id": None},   # made before ids were stored: tokens for another id
])
def test_service_waits_for_repaired_pairing(tmp_path, monkeypatch, caplog, invalid_fields):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path))
    valid = fresh_pairing()
    invalid = {**valid, **invalid_fields}
    for key in ("refresh_token", "node_id"):
        if invalid[key] is None:
            del invalid[key]
    config.save_json(config.PAIRING_FILE, invalid)
    path = tmp_path / config.PAIRING_FILE
    original = path.read_bytes()
    fetched = []

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"),
                          executor=Executor(Account.current()))

        def fetch(token, api):
            fetched.append(token)
            return [], 200

        async def sleep(delay):
            if not fetched:
                assert delay == service_module.UNPAIRED_POLL_S
                assert path.read_bytes() == original
                config.save_json(config.PAIRING_FILE, valid)
            else:
                service.stop()

        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", fetch)
        monkeypatch.setattr(muse_api, "refresh_device_token",
                            lambda *args: pytest.fail("unexpected refresh"))
        await asyncio.wait_for(service.run(), 2)

    asyncio.run(scenario())
    assert fetched == [valid["access_token"]]
    assert "musegadget pair --force" in caplog.text


def test_a_start_with_an_sdk_token_keeps_a_fresh_token(monkeypatch):
    monkeypatch.setattr("musegadget.service.muse_api.refresh_device_token",
                        lambda *args: pytest.fail("unexpected refresh"))
    fresh = fresh_pairing()
    assert refresh_with({"sdk_token": "mgst_token"}, fresh) is fresh


def test_a_start_without_an_sdk_token_keeps_a_fresh_token(monkeypatch):
    monkeypatch.setattr("musegadget.service.muse_api.refresh_device_token",
                        lambda *args: pytest.fail("unexpected refresh"))
    fresh = fresh_pairing()
    assert refresh_with({}, fresh) is fresh


def warnings_for(sdk_token, pairing, caplog) -> list[str]:
    """Warn twice on a Service built inside the loop (Python 3.9)."""
    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"),
                          executor=Executor(Account.current()), sdk_token=sdk_token)
        service._warn_if_sdk_token_changed(pairing)
        service._warn_if_sdk_token_changed(pairing)

    caplog.clear()
    with caplog.at_level("WARNING", logger="musegadget.service"):
        asyncio.run(scenario())
    return [r.getMessage() for r in caplog.records]


def test_a_token_changed_since_pairing_says_to_pair_again_once(caplog):
    pairing = {**fresh_pairing(), "sdk_token_hint": "mgst_AAAAAAA"}
    assert warnings_for("mgst_BBBBBBBtoken", pairing, caplog) == [
        "paired with another SDK token, not this one; run `musegadget pair --force` to use it"]


def test_the_token_pairing_used_or_an_older_pairing_says_nothing(caplog):
    assert warnings_for("mgst_AAAAAAAtoken", {"sdk_token_hint": "mgst_AAAAAAA"}, caplog) == []
    assert warnings_for(None, {"sdk_token_hint": "none"}, caplog) == []
    assert warnings_for("mgst_AAAAAAAtoken", fresh_pairing(), caplog) == []


def test_api_root_uses_api_url_v2_or_the_muse_api(monkeypatch):
    monkeypatch.delenv(config.CUSTOM_SERVER_HOSTS_ENV, raising=False)
    assert muse_api.api_root("https://hatch-api.meta.ai") == "https://hatch-api.meta.ai"
    assert muse_api.api_root("https://api.example/") == "https://api.muse.ai"
    assert muse_api.api_root() == "https://api.muse.ai"
    monkeypatch.setenv(config.CUSTOM_SERVER_HOSTS_ENV, "1")
    assert muse_api.api_root("https://api.example/") == "https://api.example"


def test_output_shows_no_sdk_token_characters(tmp_path, monkeypatch, capsys):
    # `musegadget info` shows the token's length and a SHA-256 prefix, as the
    # ESP32 firmware logs it; never any run of the token's own characters.
    import hashlib

    from musegadget import cli
    secret = "FAKEfakeFAKEfake0123456789abcdefghijklmnopA"
    token = "mgst_" + secret
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path))
    monkeypatch.setenv(config.SDK_TOKEN_ENV, token)
    (tmp_path / config.IDENTITY_FILE).write_text(json.dumps({"mac": "02:00:00:ab:cd:ef"}))
    assert cli.main(["info"]) == 0
    captured = capsys.readouterr()
    shown = captured.out + captured.err
    digest = hashlib.sha256(token.encode()).hexdigest()[:8]
    assert f"SDK token: {len(token)} chars, sha256 {digest}\n" in shown
    assert not [secret[i:i + 8] for i in range(len(secret) - 7) if secret[i:i + 8] in shown]
    assert config.sdk_token_fingerprint(None) == "none"


def test_computer_access_warning_on_first_successful_registration_per_pairing(paired_device, caplog):
    class LocalService(Service):
        async def serve(self, session, vm, stop):
            return session._handle({"id": session._register_id, "ok": vm["accepted"]}) or Outcome.CLOSED

    async def scenario():
        service = LocalService(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        vm = {"vm_id": "test", "vm_name": "test", "vm_auth_token": "unused"}
        first = fresh_pairing()
        rotated = {**first, "pairing_id": config.pairing_owner(first), "refresh_token": "rotated"}
        outcome, _ = await service._session(dict(vm, accepted=False), first)
        assert outcome is Outcome.FORBIDDEN and not service._chat_reminder_pending
        assert "without asking each time" not in caplog.text
        vm["accepted"] = True
        await service._session(vm, first)
        assert service._chat_reminder_pending
        service._chat_reminder_pending = False   # the first chat received it
        for record in (first, rotated):
            await service._session(vm, record)
            assert not service._chat_reminder_pending
            assert caplog.text.count("without asking each time") == 1
        await service._session(vm, {**rotated, "pairing_id": "replacement"})
        assert service._chat_reminder_pending
        assert caplog.text.count("without asking each time") == 2

    asyncio.run(scenario())
    assert Account.current().name in caplog.text and "run commands" in caplog.text
    assert "read, write or delete files" in caplog.text
    assert "rotated" not in caplog.text and "replacement" not in caplog.text


def test_reconnected_sessions_share_command_slots(monkeypatch):
    from musegadget.link_client import MAX_CONCURRENT_INVOKES, Outcome

    sessions = []

    class Session:
        registered_at = None

        def __init__(self, **options):
            sessions.append(options)

        async def run(self, stop):
            return Outcome.CLOSED

    monkeypatch.setattr("musegadget.service.LinkSession", Session)

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        vm = {"vm_id": "test", "vm_name": "test", "vm_auth_token": "unused"}
        await service._session(vm, {})
        await service._session(vm, {})
        slots = sessions[0]["invoke_slots"]
        assert slots is sessions[1]["invoke_slots"]
        other = Service(identity=service.identity, executor=service.executor)
        assert other._invoke_slots is not slots
        for _ in range(MAX_CONCURRENT_INVOKES):
            await asyncio.wait_for(slots.acquire(), 1)
        assert slots.locked()
        for _ in range(MAX_CONCURRENT_INVOKES):
            slots.release()

    asyncio.run(scenario())


# Drive the production run loop with synthetic API responses and a recorded
# stop-aware delay. asyncio's watchdog keeps using its real monotonic clock.
def run_auth_cycles(tmp_path, monkeypatch, statuses, outcomes=(), refresh_status=200, stop_at_sleep=False):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path))
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    trace = []

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"),
                          executor=Executor(Account.current()))
        loop = asyncio.get_running_loop()
        pending_statuses = iter(statuses)
        pending_outcomes = iter(outcomes)

        def fetch(token, api):
            status = next(pending_statuses)
            trace.append(("fetch", token, status))
            if len([x for x in trace if x[0] == "fetch"]) == len(statuses) and status == 401 and not stop_at_sleep:
                loop.call_soon_threadsafe(service.stop)
            return ([{"is_default": True}] if status == 200 else []), status

        def refresh(*args):
            trace.append(("refresh", refresh_status))
            return ({"access_token": "new-a", "refresh_token": "new-r"}
                    if refresh_status == 200 else None), refresh_status

        async def sleep(seconds):
            trace.append(("sleep", seconds))
            if stop_at_sleep:
                service.stop()
            await asyncio.sleep(0)

        async def session(vm, pairing):
            result = next(pending_outcomes)
            trace.append(("session", result[0]))
            return result

        monkeypatch.setattr(muse_api, "fetch_vms_with_status", fetch)
        monkeypatch.setattr(muse_api, "refresh_device_token", refresh)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(service, "_session", session)
        await asyncio.wait_for(service.run(), 3)

    asyncio.run(scenario())
    return trace


def test_repeated_rejections_after_successful_refresh_are_paced(tmp_path, monkeypatch, caplog):
    trace = run_auth_cycles(tmp_path, monkeypatch, [401] * 4)
    assert [x[2] for x in trace if x[0] == "fetch"] == [401] * 4
    # The first refresh gets one immediate retry. Later rejected refreshed
    # tokens must encounter a positive delay before another fetch/refresh cycle.
    fetch_indices = [i for i, event in enumerate(trace) if event[0] == "fetch"]
    for left, right in zip(fetch_indices[1:], fetch_indices[2:]):
        assert any(event[0] == "sleep" and event[1] >= service_module.AUTH_BACKOFF_MIN_S
                   for event in trace[left + 1:right]), trace
    assert "new-a" not in caplog.text and "new-r" not in caplog.text


def test_temporary_token_rejection_retries_immediately_with_the_saved_token(tmp_path, monkeypatch):
    trace = run_auth_cycles(tmp_path, monkeypatch, [401, 200], [(Outcome.STOPPED, 0)])
    assert [x[1] for x in trace if x[0] == "fetch"] == ["a", "new-a"]
    assert [x for x in trace if x[0] == "refresh"] == [("refresh", 200)]
    assert not [x for x in trace if x[0] == "sleep"]


def test_healthy_session_resets_rejection_backoff(tmp_path, monkeypatch):
    trace = run_auth_cycles(tmp_path, monkeypatch, [401] * 6 + [200, 401, 401, 200],
                            [(Outcome.CLOSED, service_module.HEALTHY_SESSION_S), (Outcome.STOPPED, 0)])
    assert [x[1] for x in trace if x[0] == "sleep"] == [15, 15, 15, 16, 32, 1, 15]


@pytest.mark.parametrize("refresh_status, retained", [(401, False), (503, True)])
def test_forced_refresh_failure_keeps_revocation_distinct_from_transient_failure(
    tmp_path, monkeypatch, refresh_status, retained,
):
    # Stopped at its first wait: a stop during the refresh would end the loop before it waits at all.
    trace = run_auth_cycles(tmp_path, monkeypatch, [401], refresh_status=refresh_status, stop_at_sleep=True)
    sleeps = [x[1] for x in trace if x[0] == "sleep"]
    # A transient failure waits to retry the same pairing; a revoked one is gone, and nothing waits for it
    # (the last owner's writes go at once).
    if retained:
        assert sleeps == [service_module.TOKEN_RETRY_S]
    else:
        assert service_module.TOKEN_RETRY_S not in sleeps
    assert (tmp_path / config.PAIRING_FILE).exists() is retained
    if retained:
        assert config.load_json(config.PAIRING_FILE)["access_token"] == "a"


def test_stop_wakes_the_real_rejection_delay_without_more_api_calls(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path))
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    fetches = []

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"),
                          executor=Executor(Account.current()))
        entered = asyncio.Event()
        original_sleep = service._sleep

        async def sleep(seconds):
            assert seconds >= service_module.AUTH_BACKOFF_MIN_S
            entered.set()
            await original_sleep(seconds)

        def fetch(*args):
            fetches.append(1)
            assert len(fetches) < 10, "unpaced rejection loop"
            return [], 401

        monkeypatch.setattr(muse_api, "fetch_vms_with_status", fetch)
        monkeypatch.setattr(muse_api, "refresh_device_token",
                            lambda *args: ({"access_token": "new-a", "refresh_token": "new-r"}, 200))
        monkeypatch.setattr(service, "_sleep", sleep)
        task = asyncio.ensure_future(service.run())
        try:
            await asyncio.wait_for(entered.wait(), 1)
            assert len(fetches) == 2
            service.stop()
            await asyncio.wait_for(task, 1)
            assert len(fetches) == 2
        finally:
            service.stop()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_age_based_refresh_keeps_pairing_and_observes_retry_cooldown(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path))
    calls = []
    fresh = fresh_pairing()
    fresh["access_token_saved_at"] -= service_module.TOKEN_REFRESH_AGE_S + 1

    def refresh(*args):
        calls.append(1)
        return None, 503

    monkeypatch.setattr(muse_api, "refresh_device_token", refresh)
    config.save_json(config.PAIRING_FILE, fresh)   # only the saved pairing rotates
    assert refresh_with({}, fresh, calls=2) is fresh
    assert calls == [1]


def test_repeated_rejection_backoff_is_bounded_in_the_run_loop(tmp_path, monkeypatch):
    trace = run_auth_cycles(tmp_path, monkeypatch, [401] * 10)
    delays = [x[1] for x in trace if x[0] == "sleep"]
    assert len(delays) == 9
    assert all(service_module.AUTH_BACKOFF_MIN_S <= delay <= service_module.BACKOFF_MAX_S
               for delay in delays)
    assert delays[-1] == service_module.BACKOFF_MAX_S


@pytest.fixture(autouse=True)
def _never_the_host_s_state(tmp_path_factory, monkeypatch):
    """No service test reads the state of the machine that runs it (an
    installed gadget's root-only directory reads as can't tell)."""
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path_factory.mktemp("state")))


def _stop_cleaner(service) -> None:
    """A cleanup worker a test started outside run(): it finishes and stops, as at run()'s stop."""
    if service._cleaner is not None:
        service._cleanups.put(time.monotonic() + service_module.REMOVAL_WAIT_S)
        service._cleaner.join(10)
        assert not service._cleaner.is_alive()


def test_the_service_tests_never_read_the_host_s_state(tmp_path_factory):
    assert config.state_dir().is_relative_to(tmp_path_factory.getbasetemp())


@pytest.mark.parametrize("stored, used", [
    ({"node_id": "gadget-000001"}, "gadget-000001"),
    ({"node_id": "homelink-000001"}, "homelink-000001"),   # a stored id is never renamed
])
def test_a_token_refresh_names_and_keeps_the_paired_node_id(monkeypatch, tmp_path, stored, used):
    # The stored id is never renamed: a refresh asks for it and the
    # rotated pairing still holds it.
    calls = []

    def refresh(refresh_token, node_id, api, sdk_token):
        calls.append(node_id)
        return {"access_token": "a2", "refresh_token": "r2"}, 200

    monkeypatch.setattr("musegadget.service.muse_api.refresh_device_token", refresh)
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path))
    stale = {"access_token": "a", "refresh_token": "r", "access_token_saved_at": 0, **stored}
    config.save_json(config.PAIRING_FILE, stale)

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01").for_pairing(stale),
                          executor=Executor(Account.current()))
        return await service._maybe_refresh(stale)

    rotated = asyncio.run(scenario())
    assert calls == [used]
    assert rotated["access_token"] == "a2" and config.load_json(config.PAIRING_FILE) == rotated
    assert Identity("02:00:00:00:00:01").for_pairing(rotated).node_id == used


@pytest.mark.parametrize("stored", [{}, {"pairing_id": "synthetic-pairing"}])
def test_a_token_rotation_keeps_the_pairings_owner(monkeypatch, tmp_path, stored):
    # Whatever acts for the pairing meanwhile (a voice call, config.pairing_is()) carries on through a rotation, for a
    # pairing saved before pairings had ids too.
    monkeypatch.setattr("musegadget.service.muse_api.refresh_device_token",
                        lambda *a: ({"access_token": "a2", "refresh_token": "r2"}, 200))
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path))
    stale = {"access_token": "a", "refresh_token": "r", "access_token_saved_at": 0, "node_id": "gadget-000001",
             **stored}
    config.save_json(config.PAIRING_FILE, stale)
    owner = config.pairing_owner(stale)

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01").for_pairing(stale),
                          executor=Executor(Account.current()))
        return await service._maybe_refresh(stale)

    rotated = asyncio.run(scenario())
    assert rotated["refresh_token"] == "r2" and config.load_json(config.PAIRING_FILE) == rotated
    assert config.pairing_is(owner)


def test_a_rotation_never_brings_back_a_pairing_changed_meanwhile(monkeypatch, tmp_path):
    # Unpaired (or paired again) while the refresh was out: the rotated tokens aren't saved over what's there now.
    monkeypatch.setattr("musegadget.service.muse_api.refresh_device_token",
                        lambda *a: (config.delete_json(config.PAIRING_FILE),
                                    ({"access_token": "a2", "refresh_token": "r2"}, 200))[1])
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path))
    stale = {"access_token": "a", "refresh_token": "r", "access_token_saved_at": 0}
    config.save_json(config.PAIRING_FILE, stale)

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01").for_pairing(stale),
                          executor=Executor(Account.current()))
        return await service._maybe_refresh(stale)

    assert asyncio.run(scenario()) is None and config.load_json(config.PAIRING_FILE) is None


@pytest.mark.parametrize("stored, used", [
    ({"node_id": "gadget-000001"}, "gadget-000001"),
    ({"node_id": "homelink-000001"}, "homelink-000001"),
])
def test_the_service_registers_with_the_pairings_node_id(monkeypatch, stored, used):
    # The service follows the pairing it connects with, even one made after
    # it started (a `pair --force` meanwhile).
    pairing = {"access_token": "a", "refresh_token": "r", "access_token_saved_at": int(time.time()), **stored}
    monkeypatch.setattr(service_module.tls, "client_context", lambda: None)
    monkeypatch.setattr(service_module.config, "load_json", lambda name, *args: dict(pairing))
    monkeypatch.setattr(service_module.muse_api, "fetch_vms_with_status",
                        lambda *args: ([{"vm_id": "vm", "vm_name": "vm", "vm_auth_token": "t",
                                         "is_default": True}], 200))
    seen = []

    class Probe(Service):
        async def _session(self, vm, pairing):
            seen.append((self.identity.node_id, self.describe().node_id))
            return Outcome.STOPPED, 0.0

    async def scenario():
        probe = Probe(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        await probe.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert seen == [(used, used)]


DEFAULT_VM = {"vm_id": "vm-default", "vm_name": "default", "vm_auth_token": "t1", "is_default": True}
SETUP_VM = {"vm_id": "vm-setup", "vm_name": "setup", "vm_auth_token": "t2", "is_default": False}


@pytest.mark.parametrize("preferred, chosen", [
    ("vm-setup", "vm-setup"),       # the VM the Muse app was on during setup
    ("vm-gone", "vm-default"),      # no longer listed (a reset replaced it): the default
    ("", "vm-default"),
    (None, "vm-default"),           # a pairing made before setup named a VM
    (42, "vm-default"),
])
def test_the_service_connects_to_the_vm_setup_named(monkeypatch, preferred, chosen):
    pairing = {"access_token": "a", "refresh_token": "r", "access_token_saved_at": int(time.time()),
               "node_id": "gadget-000001"}
    if preferred is not None:
        pairing["preferred_vm_id"] = preferred
    monkeypatch.setattr(service_module.tls, "client_context", lambda: None)
    monkeypatch.setattr(service_module.config, "load_json", lambda name, *args: dict(pairing))
    monkeypatch.setattr(service_module.muse_api, "fetch_vms_with_status",
                        lambda *args: ([dict(DEFAULT_VM), dict(SETUP_VM)], 200))
    seen = []

    class Probe(Service):
        async def _session(self, vm, pairing):
            seen.append(vm["vm_id"])
            return Outcome.STOPPED, 0.0

    async def scenario():
        await Probe(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current())).run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert seen == [chosen]


def test_select_vm_without_a_default_takes_the_first():
    plain = [dict(SETUP_VM, vm_id="a"), dict(SETUP_VM, vm_id="b")]
    assert service_module.select_vm(plain)["vm_id"] == "a"
    assert service_module.select_vm(plain, "b")["vm_id"] == "b"
    assert service_module.select_vm([], "b") is None
    # Matched as the session connects: vm_id, else its URL's first label; never its name.
    named = [dict(SETUP_VM, vm_id="", vm_name="Kitchen", vm_url="wss://vm-named.example/"), dict(DEFAULT_VM)]
    assert service_module.select_vm(named, "vm-named") is named[0]
    assert service_module.select_vm(named, "Kitchen") is named[1]


def test_a_queued_write_is_refused_as_soon_as_a_revocation_is_confirmed(tmp_path, monkeypatch):
    # VM discovery and the forced refresh both return 401: the pairing is
    # removed, and a command the revoked session queued writes nothing, even
    # before the service waits.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    results = []

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)
        callback = service._bound_run_command(executor.generation)   # the revoked session's

        async def sleep(seconds):   # whatever the service waits for next, the write runs then
            results.append(await asyncio.to_thread(
                callback, "file.write", {"path": str(files / "f"), "data_b64": "aGk=", "final": True}))
            service.stop()

        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([], 401))
        monkeypatch.setattr(muse_api, "refresh_device_token", lambda *args: (None, 401))
        monkeypatch.setattr(service, "_sleep", sleep)
        await asyncio.wait_for(service.run(), 10)

    asyncio.run(scenario())
    assert results and not results[0]["ok"] and not (files / "f").exists()


@pytest.mark.parametrize("then", ["unpaired", "paired_again", "reconnect"])
def test_a_new_owner_gets_none_of_the_last_one_s_uploads(tmp_path, monkeypatch, then):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    assert executor.run("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    seen, held_while_running = [], []

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)

        async def session(vm, current):
            if then == "unpaired":
                return Outcome.UNPAIRED, 0.0
            if then == "paired_again" and config.pairing_owner(current) == config.pairing_owner(pairing):
                config.save_pairing(fresh_pairing())   # another owner, during the first owner's session
            return Outcome.CLOSED, 0.0

        async def sleep(delay):
            # Paired again during the session: the loop reads the new pairing
            # at once, and this delay comes after the new owner's session.
            seen.append(sorted(p.name for p in files.iterdir()))
            held_while_running.append(dict(executor._uploads))   # before the service stops
            service.stop()

        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([{"vm_id": "v"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        await service.run()

    asyncio.run(scenario())
    held = [name for name in seen[-1] if name.startswith(".musegadget-")]
    if then == "reconnect":
        assert held and held_while_running[-1]   # the same owner: the write goes on
    else:
        assert not held_while_running[-1]   # at once, while the service still runs
        deadline = time.monotonic() + 10   # its directory goes in the background
        while [p for p in files.iterdir() if p.name.startswith(".musegadget-")] and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not [p for p in files.iterdir() if p.name.startswith(".musegadget-")]


def test_a_write_started_while_unpaired_isn_t_handed_to_the_next_owner(tmp_path, monkeypatch):
    # A command from the old session, still running after the unpair,
    # starts a write; then the device is paired again.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    sleeps, held_in_session = [], []

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)

        async def session(vm, current):
            held_in_session.append(dict(executor._uploads))   # the new owner's session, still running
            service.stop()
            return Outcome.STOPPED, 0.0

        async def sleep(delay):
            sleeps.append(delay)
            assert executor.run("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
            config.save_json(config.PAIRING_FILE, fresh_pairing())   # paired again

        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([{"vm_id": "v"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert sleeps and held_in_session == [{}]   # nothing of it goes to the new owner
    deadline = time.monotonic() + 10
    while [p for p in files.iterdir() if p.name.startswith(".musegadget-")] and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not [p for p in files.iterdir() if p.name.startswith(".musegadget-")]


def _plain_service(executor):
    """A service for a test that never awaits it. One that does makes it in the loop it awaits it in
    (_service_for()): Python 3.9 binds its stop to the loop it is made in."""
    async def make():   # Python 3.9's asyncio primitives want a running loop
        return Service(identity=Identity("02:00:00:00:00:01"), executor=executor)
    return asyncio.run(make())


def _service_for(executor, pairing):
    """A service, made in the running loop, that has read ``pairing`` as the loop does."""
    service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)
    service._pairing_seen = pairing
    return service


def _queued(service, executor, monkeypatch, command, params):
    """Run a command the way a session's worker does (the session's bound
    callback, made as the session began), held after admission until told to
    go on (queued behind another write): (go, thread, result)."""
    import threading

    callback = service._bound_run_command(executor.generation)   # the session begins
    go, admitted, result = threading.Event(), threading.Event(), []
    real_run = executor.run

    def held_run(*args, **kwargs):
        if threading.current_thread() is worker:
            admitted.set()
            go.wait(10)
        return real_run(*args, **kwargs)
    monkeypatch.setattr(executor, "run", held_run)
    worker = threading.Thread(target=lambda: result.append(callback(command, params)))
    worker.start()
    assert admitted.wait(10)
    return go, worker, result


def test_a_first_chunk_queued_across_an_owner_change_goes_to_nobody(tmp_path, monkeypatch):
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    service = _plain_service(executor)
    go, worker, result = _queued(service, executor, monkeypatch, "file.write",
                                 {"path": str(files / "f"), "data_b64": "aGk="})
    executor.release()   # the owner changes while it waits
    go.set()
    worker.join(10)
    assert not result[0]["ok"] and not executor._uploads
    deadline = time.monotonic() + 10
    while [p for p in files.iterdir() if p.name.startswith(".musegadget-")] and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not [p for p in files.iterdir() if p.name.startswith(".musegadget-")]


def test_a_continuation_queued_across_an_owner_change_leaves_the_next_owner_s_write_alone(tmp_path,
                                                                                       monkeypatch):
    files = tmp_path / "files"
    files.mkdir()
    target = str(files / "f")
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    service = _plain_service(executor)
    assert service.run_command("file.write", {"path": target, "data_b64": "b2xk"})["ok"]   # "old"
    go, worker, result = _queued(service, executor, monkeypatch, "file.write",
                                 {"path": target, "data_b64": "b2xk", "offset": 3})
    executor.release()   # the owner changes; the next one starts its own write there
    monkeypatch.undo()
    assert service.run_command("file.write", {"path": target, "data_b64": "bmV3"})["ok"]   # "new"
    go.set()
    worker.join(10)
    assert not result[0]["ok"]   # the old owner's chunk touched nothing
    done = service.run_command("file.write", {"path": target, "data_b64": "bmV3", "offset": 3, "final": True})
    assert done["ok"], done
    assert (files / "f").read_bytes() == b"newnew"


def test_a_command_an_override_holds_across_an_owner_change_writes_nothing(tmp_path):
    # A Service whose run_command checks the command before handing it on
    # (a command guard): the owner changes meanwhile.
    import threading

    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    checking, go = threading.Event(), threading.Event()

    class Guarded(Service):
        def run_command(self, name, params, timeout_ms=None):
            checking.set()
            go.wait(10)
            return super().run_command(name, params, timeout_ms)

    async def make():
        return Guarded(identity=Identity("02:00:00:00:00:01"), executor=executor)
    service = asyncio.run(make())
    callback = service._bound_run_command(executor.generation)   # the old owner's session
    result = []
    worker = threading.Thread(target=lambda: result.append(
        callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "final": True})))
    worker.start()
    assert checking.wait(10)
    executor.release()   # the owner changes while the guard holds it
    go.set()
    worker.join(10)
    assert not result[0]["ok"] and not (files / "f").exists()


def test_a_paired_start_lets_go_of_nothing(tmp_path, monkeypatch):
    # The pairing read at startup is nobody's change: an executor of the
    # gadget's own isn't closed.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    calls, while_running = [], []

    class Gadget:
        def close(self):
            calls.append("close")

        def specs(self, *args, **kwargs):
            return {}

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Gadget())

        async def session(vm, current):
            while_running.extend(calls)
            service.stop()
            return Outcome.STOPPED, 0.0
        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([{"vm_id": "v"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert while_running == [] and calls == ["close"]   # closed only as the service stops


def test_the_service_lets_go_of_writes_in_progress_when_it_stops(tmp_path, monkeypatch):
    # Service.run itself, as the SDK API and the command-guard example use it.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    assert executor.run("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)

        async def session(vm, current):
            service.stop()
            return Outcome.STOPPED, 0.0
        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([{"vm_id": "v"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert not [p for p in files.iterdir() if p.name.startswith(".musegadget-")]


def _paired_state(tmp_path, monkeypatch):
    """A paired device's state directory: (the pairing, an executor, the directory its files go in)."""
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    return pairing, executor, files


def _paired_service(tmp_path, monkeypatch):
    """For a test that never awaits the service (_plain_service())."""
    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    service = _plain_service(executor)
    service._pairing_seen = pairing   # as the loop read it
    return service, executor, files


def test_a_local_unpair_ends_the_session_s_writes_at_once(tmp_path, monkeypatch):
    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)   # the live session's
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    config.forget_owner()   # `musegadget unpair`, while the session stays open
    done = callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})
    assert not done["ok"] and not (files / "f").exists() and not executor._uploads


def test_a_token_rotation_its_thread_saved_keeps_its_owner_s_writes(tmp_path, monkeypatch):
    # The rotation's own thread saves the rotated pair (service.rotate_tokens()) before the loop records it: a
    # write's owner check in between sees the same owner, not another one.
    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    pairing = config.load_json(config.PAIRING_FILE)
    config.save_json(config.PAIRING_FILE, {**pairing, "access_token": "a2", "refresh_token": "r2",
                                           "pairing_id": config.pairing_owner(pairing)})
    done = callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})
    assert done["ok"] and (files / "f").read_bytes() == b"hihi"


def test_a_refusal_after_a_cut_rotation_ends_the_session_s_writes_even_if_it_can_t_be_set_aside(
        tmp_path, monkeypatch):
    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    assert not config.begin_rotation(pairing)   # an earlier rotation of this token was cut short
    monkeypatch.setattr(muse_api, "refresh_device_token", lambda *args: (None, 401))

    def unwritable(*args, **kwargs):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(config, "reject", unwritable)

    async def scenario():   # the service made in the loop its rotation is awaited in
        service = _service_for(executor, pairing)
        callback = service._bound_run_command(executor.generation)
        assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
        assert await service._maybe_refresh(pairing, force=True) is None   # the service keeps running
        assert service._rejected == pairing   # never connected with again while it is the one saved
        return callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})
    done = asyncio.run(scenario())
    assert not done["ok"] and not (files / "f").exists()


def test_a_local_unpair_while_a_write_waits_its_turn_stops_it(tmp_path, monkeypatch):
    # The write passed admission, then waits behind another; the owner
    # unpairs meanwhile: checked again right before its child starts.
    import threading

    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_lock, waiting, result = executor_module._FILE_WRITES, threading.Event(), []

    class Watched:
        def acquire(self, *args, **kwargs):
            if threading.current_thread() is worker:
                waiting.set()
            return real_lock.acquire(*args, **kwargs)

        def release(self):
            real_lock.release()
    monkeypatch.setattr(executor_module, "_FILE_WRITES", Watched())
    real_lock.acquire()   # another write is running
    try:
        worker = threading.Thread(target=lambda: result.append(callback(
            "file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})))
        worker.start()
        assert waiting.wait(10)
        config.forget_owner()   # `musegadget unpair`
    finally:
        real_lock.release()
    worker.join(10)
    assert not result[0]["ok"] and not (files / "f").exists() and not executor._uploads


def test_a_write_while_the_pairing_is_being_saved_is_refused_and_kept(tmp_path, monkeypatch):
    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    chunk = {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True}
    with config.owner_lock():   # a token rotation (or a pairing) in progress
        assert not callback("file.write", chunk)["ok"]   # refused for now
    assert executor._uploads   # nothing lost
    assert callback("file.write", chunk)["ok"]   # sent again
    assert (files / "f").read_bytes() == b"hihi"


def test_a_pairing_made_while_the_owner_check_looks_doesn_t_pass_the_last_owner_s_write(tmp_path, monkeypatch):
    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_load = config.load_json

    def gone_then_new(name, *args, **kwargs):   # read as gone, and by the next look a new pairing is there
        if name == config.PAIRING_FILE:
            config.save_json(config.PAIRING_FILE, {**fresh_pairing(), "access_token": "new owner"})
            return None
        return real_load(name, *args, **kwargs)
    monkeypatch.setattr(config, "load_json", gone_then_new)
    done = callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})
    assert not done["ok"] and not (files / "f").exists()


def test_a_pairing_that_can_t_be_read_refuses_the_write_and_keeps_it(tmp_path, monkeypatch):
    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_load = config.load_json

    def denied(name, *args, **kwargs):
        if name == config.PAIRING_FILE:
            raise PermissionError(13, "Permission denied")
        return real_load(name, *args, **kwargs)
    chunk = {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True}
    monkeypatch.setattr(config, "load_json", denied)
    assert not callback("file.write", chunk)["ok"] and not (files / "f").exists()
    assert executor._uploads   # kept
    monkeypatch.setattr(config, "load_json", real_load)
    assert callback("file.write", chunk)["ok"] and (files / "f").read_bytes() == b"hihi"


def test_a_pairing_that_can_t_be_read_at_reconnect_keeps_the_writes(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    assert executor.run("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_load, denied, held = config.load_json, [], []

    def once_unreadable(name, *args, **kwargs):
        if name == config.PAIRING_FILE and not denied:
            denied.append(True)
            raise PermissionError(13, "Permission denied")
        return real_load(name, *args, **kwargs)

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)

        async def session(vm, current):
            held.append(dict(executor._uploads))   # read again, still running
            service.stop()
            return Outcome.STOPPED, 0.0

        async def sleep(delay):
            pass
        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([{"vm_id": "v"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        monkeypatch.setattr(config, "load_json", once_unreadable)
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert denied and held and held[0]


def test_a_pairing_that_can_t_be_read_after_a_rejected_token_keeps_the_writes(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    assert executor.run("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_load, rejected, denied, held = config.load_json, [], [], []

    def unreadable_after_rejection(name, *args, **kwargs):
        if name == config.PAIRING_FILE and rejected and not denied:
            denied.append(True)
            raise PermissionError(13, "Permission denied")
        return real_load(name, *args, **kwargs)

    def fetch(token, api):
        if not rejected:
            rejected.append(True)
            return [], 401   # the token rejected; its forced refresh fails too
        return [{"vm_id": "v"}], 200

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)

        async def refresh(pairing, force=False):
            return None if force else pairing

        async def session(vm, current):
            held.append(dict(executor._uploads))   # read again, still running
            service.stop()
            return Outcome.STOPPED, 0.0

        async def sleep(delay):
            pass
        monkeypatch.setattr(service, "_maybe_refresh", refresh)
        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", fetch)
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        monkeypatch.setattr(config, "load_json", unreadable_after_rejection)
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert denied and held and held[0]


def test_a_revocation_ends_the_session_s_writes_even_if_its_cleanup_couldn_t_read(tmp_path, monkeypatch):
    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    real_load = config.load_json

    def unreadable(name, *args, **kwargs):   # a transient I/O error: read as nothing
        return None if name == config.PAIRING_FILE else real_load(name, *args, **kwargs)

    def revoked(*args):   # reads fail from here on: the cleanup after the refusal can't read the pairing
        monkeypatch.setattr(config, "load_json", unreadable)
        return None, 401
    monkeypatch.setattr(muse_api, "refresh_device_token", revoked)

    async def scenario():   # the service made in the loop its rotation is awaited in
        service = _service_for(executor, pairing)
        callback = service._bound_run_command(executor.generation)
        assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
        await service._maybe_refresh(pairing, force=True)
        _stop_cleaner(service)   # its cleanup tried with the read failing
        monkeypatch.setattr(config, "load_json", real_load)   # reads recover; the pairing is still on disk
        assert config.load_json(config.PAIRING_FILE) == pairing
        return callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})
    done = asyncio.run(scenario())
    assert not done["ok"] and not (files / "f").exists()


def test_a_revocation_whose_cleanup_fails_partway_still_ends_the_session_s_writes(tmp_path, monkeypatch):
    import contextlib

    pairing, executor, files = _paired_state(tmp_path, monkeypatch)

    def fails_partway(*args, **kwargs):   # an entry of the owner's state that can't be removed
        raise OSError(errno.EIO, os.strerror(errno.EIO))
    monkeypatch.setattr(muse_api, "refresh_device_token", lambda *args: (None, 401))   # revoked
    monkeypatch.setattr(config, "reject", fails_partway)

    async def scenario():   # the service made in the loop its rotation is awaited in
        service = _service_for(executor, pairing)
        callback = service._bound_run_command(executor.generation)
        assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
        with contextlib.suppress(OSError):
            await service._maybe_refresh(pairing, force=True)
        _stop_cleaner(service)
        assert config.load_json(config.PAIRING_FILE) == pairing   # still on disk
        return callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})
    done = asyncio.run(scenario())
    assert not done["ok"] and not (files / "f").exists()


def test_a_stalled_state_directory_doesn_t_hold_up_other_commands(tmp_path, monkeypatch):
    # The owner check of a write waits on a pairing read that doesn't come
    # back (a stalled mount); file.read and system.run still start children.
    import threading

    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    (files / "g").write_bytes(b"there")
    real_load, stalled, unstall = config.load_json, threading.Event(), threading.Event()

    def stalls(name, *args, **kwargs):
        if name == config.PAIRING_FILE and threading.current_thread().name == "musegadget-owner-check":
            stalled.set()
            unstall.wait(20)
        return real_load(name, *args, **kwargs)
    monkeypatch.setattr(config, "load_json", stalls)
    writer = threading.Thread(target=callback, args=("file.write", {
        "path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True}))
    writer.start()
    try:
        assert stalled.wait(10)
        results = []
        others = [threading.Thread(target=lambda: results.append(executor.run(
                      "file.read", {"path": str(files / "g")}))),
                  threading.Thread(target=lambda: results.append(executor.run(
                      "system.run", {"command": "true"})))]
        for thread in others:
            thread.start()
        for thread in others:
            thread.join(10)
        assert len(results) == 2 and all(r["ok"] for r in results), results
    finally:
        unstall.set()
        writer.join(20)
        if service._owner_reader is not None:   # the stalled reader too, before its stub goes
            service._owner_reader.join(20)


def test_a_remote_unpair_stops_queued_writes_before_the_session_winds_down(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    queued = []

    class Session:   # the session as the service builds it, the transport aside
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            run_command = self.kwargs["run_command"]
            first = {"path": str(files / "f"), "data_b64": "aGk="}
            assert (await asyncio.to_thread(run_command, "file.write", first))["ok"]
            self.kwargs["on_unpaired"]()   # link.unpaired decoded; the socket not yet closed
            queued.append(await asyncio.to_thread(run_command, "file.write", {**first, "offset": 2, "final": True}))
            return Outcome.UNPAIRED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)

        async def sleep(delay):
            service.stop()
        monkeypatch.setattr(service_module, "LinkSession", Session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                            lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert queued and not queued[0]["ok"] and not (files / "f").exists()


def test_a_read_only_state_directory_still_lets_writes_through(tmp_path, monkeypatch):
    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    chunk = {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True}
    real_open = os.open

    def read_only(path, flags, *args, **kwargs):   # the state directory's mount is read-only
        if str(path).startswith(str(tmp_path / "state")) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            raise OSError(errno.EROFS, os.strerror(errno.EROFS))
        return real_open(path, flags, *args, **kwargs)
    with config.owner_lock():   # a token rotation in progress (its lock taken before the mount went read-only)
        monkeypatch.setattr(os, "open", read_only)
        assert not callback("file.write", chunk)["ok"]   # refused for now
    assert executor._uploads   # kept
    assert callback("file.write", chunk)["ok"]   # read-only, unchanged: goes through
    assert (files / "f").read_bytes() == b"hihi"


def test_a_removed_pairing_whose_cleanup_fails_is_never_connected_with_again(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    sessions, sleeps = [], []

    def read_only(*args, **kwargs):   # the state mount is read-only: the pairing can't go
        raise OSError(errno.EROFS, os.strerror(errno.EROFS))

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def session(vm, current):
            sessions.append(current)
            return Outcome.UNPAIRED, 0.0   # the Muse removed the device

        async def sleep(delay):
            sleeps.append(delay)
            if len(sleeps) == 3:
                service.stop()
        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([{"vm_id": "v"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        monkeypatch.setattr(config, "reject", read_only)
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert len(sessions) == 1 and config.load_json(config.PAIRING_FILE) is not None


def test_a_pairing_there_but_not_read_counts_as_unchanged(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    monkeypatch.setattr(config, "load_json", lambda name, *args, **kwargs: None)   # an I/O error, read as nothing
    assert service_module._still(pairing)


@pytest.mark.parametrize("unclear", ["unreadable", "partial", "not a pairing"])
def test_a_removed_pairing_stays_rejected_through_a_read_that_can_t_tell(tmp_path, monkeypatch, unclear):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    path = config.state_dir() / config.PAIRING_FILE
    real_load = config.load_json
    sessions, sleeps = [], []

    def read_only(*args, **kwargs):   # the state mount is read-only: the pairing can't go
        raise OSError(errno.EROFS, os.strerror(errno.EROFS))

    def as_eio(name, *args, **kwargs):   # load_json reads an I/O error as nothing
        return None if name == config.PAIRING_FILE else real_load(name, *args, **kwargs)

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def session(vm, current):
            sessions.append(current)
            return Outcome.UNPAIRED, 0.0   # the Muse removed the device

        async def sleep(delay):
            sleeps.append(delay)
            if len(sleeps) == 1:   # the next read can't tell
                if unclear == "unreadable":
                    monkeypatch.setattr(config, "load_json", as_eio)
                else:
                    path.write_text('{"access_token": "a"' if unclear == "partial" else '{"x": 1}')
            elif len(sleeps) == 2:   # reads recover: the same removed pairing
                monkeypatch.setattr(config, "load_json", real_load)
                path.write_text(json.dumps(pairing))
            elif len(sleeps) >= 3:
                service.stop()
        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([{"vm_id": "v"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        monkeypatch.setattr(config, "reject", read_only)
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert len(sessions) == 1   # never connected with again


def test_a_shutdown_racing_a_heard_unpair_still_removes_the_pairing(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            self.kwargs["on_unpaired"]()   # link.unpaired decoded ...
            service.stop()                 # ... as the service is stopped
            return Outcome.STOPPED

    async def scenario():
        nonlocal service
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        monkeypatch.setattr(service_module, "LinkSession", Session)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                            lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        await service.run()

    service = None
    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert config.load_json(config.PAIRING_FILE) is None


def test_a_cancellation_after_a_heard_unpair_still_removes_the_pairing(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())

    async def scenario():
        heard = asyncio.Event()

        class Session:
            registered_at = None

            def __init__(self, **kwargs):
                self.kwargs = kwargs

            async def run(self, stop):
                self.kwargs["on_unpaired"]()   # link.unpaired decoded ...
                heard.set()
                await asyncio.sleep(30)        # ... while the socket closes
                return Outcome.UNPAIRED

        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        monkeypatch.setattr(service_module, "LinkSession", Session)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                            lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        task = asyncio.ensure_future(service.run())
        await asyncio.wait_for(heard.wait(), 10)
        task.cancel()   # cancelled, not stopped
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert config.load_json(config.PAIRING_FILE) is None


def test_a_pairing_that_can_t_be_read_after_a_refresh_keeps_the_service_running(tmp_path, monkeypatch):
    # The refresh is answered; then the pairing can't be read to check it before the rotated pair is saved.
    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    real_load, refreshed = config.load_json, []

    def denied(name, *args, **kwargs):
        if name == config.PAIRING_FILE:
            raise PermissionError(13, "Permission denied")
        return real_load(name, *args, **kwargs)

    def refresh(*args):
        refreshed.append(True)
        monkeypatch.setattr(config, "load_json", denied)
        return {"access_token": "new", "refresh_token": "new"}, 200
    monkeypatch.setattr(muse_api, "refresh_device_token", refresh)

    async def scenario():   # the service made in the loop its rotation is awaited in
        return await _service_for(executor, pairing)._maybe_refresh(pairing, force=True)
    assert asyncio.run(scenario()) is None   # not saved; the loop reads again
    assert refreshed   # the refresh went: the check after it kept the pair from being saved
    monkeypatch.setattr(config, "load_json", real_load)
    assert config.load_json(config.PAIRING_FILE) == pairing


def test_a_cancellation_while_the_session_winds_down_still_removes_a_heard_unpair(tmp_path, monkeypatch):
    # The session has ended (the unpair heard); its crash report is still
    # being wound down when the service is cancelled.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())

    async def scenario():
        winding_down = asyncio.Event()

        class Session:
            registered_at = None

            def __init__(self, **kwargs):
                self.kwargs = kwargs

            async def run(self, stop):
                await asyncio.sleep(0.05)   # the crash report's task is under way
                self.kwargs["on_unpaired"]()
                return Outcome.UNPAIRED

        async def report_crash(session, message):
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                winding_down.set()
                await asyncio.sleep(30)   # slow to wind down

        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        monkeypatch.setattr(service_module, "LinkSession", Session)
        monkeypatch.setattr(service_module.error_report, "pending_message", lambda: {"event": "crash"})
        monkeypatch.setattr(service, "_report_crash", report_crash)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                            lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        task = asyncio.ensure_future(service.run())
        await asyncio.wait_for(winding_down.wait(), 10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert config.load_json(config.PAIRING_FILE) is None


def test_a_revoked_pairing_left_on_disk_is_cleaned_up_again_without_the_token_wait(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    sleeps = []

    def read_only(*args, **kwargs):
        raise OSError(errno.EROFS, os.strerror(errno.EROFS))

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def sleep(delay):
            sleeps.append(delay)
            service.stop()
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([], 401))
        monkeypatch.setattr(muse_api, "refresh_device_token", lambda *args: (None, 401))   # revoked
        monkeypatch.setattr(config, "reject", read_only)
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert sleeps == [service_module.UNPAIRED_POLL_S]


def test_a_remote_unpair_is_cleaned_up_once(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            self.kwargs["on_unpaired"]()
            return Outcome.UNPAIRED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def sleep(delay):
            service.stop()
        monkeypatch.setattr(service_module, "LinkSession", Session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                            lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        await service.run()

    with caplog.at_level("WARNING"):
        asyncio.run(asyncio.wait_for(scenario(), 30))
    assert config.load_json(config.PAIRING_FILE) is None
    assert "paired again meanwhile" not in caplog.text


def _unpaired_once(monkeypatch, during=None):
    """Run a fresh service whose one session hears the Muse remove the device;
    ``during`` runs alongside on the event loop. The sessions it opened."""
    sessions = []

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            sessions.append(True)
            self.kwargs["on_unpaired"]()
            return Outcome.UNPAIRED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def sleep(delay):
            service.stop()
        monkeypatch.setattr(service, "_sleep", sleep)
        side = asyncio.ensure_future(during()) if during else None
        await service.run()
        if side is not None:
            side.cancel()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    return sessions


def test_a_stalled_removal_mark_leaves_the_event_loop_serving(tmp_path, monkeypatch):
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    real_save, stalled, ticks = config.save_json, threading.Event(), []

    def stalling(name, *args, **kwargs):   # the state mount stalls on the mark's flush
        if name == config.REJECTED_FILE:
            stalled.set()
            time.sleep(2)
        return real_save(name, *args, **kwargs)
    monkeypatch.setattr(config, "save_json", stalling)

    async def ticker():
        while True:
            if stalled.is_set():
                ticks.append(True)
            await asyncio.sleep(0.05)
    assert _unpaired_once(monkeypatch, ticker) == [True]
    assert len(ticks) > 10   # the loop kept serving while the mark was written
    assert config.load_json(config.PAIRING_FILE) is None   # and the removal went through before it stopped


def test_a_removal_pending_at_shutdown_is_written_before_the_service_stops(tmp_path, monkeypatch):
    # The owner lock is busy for a moment (a write's owner check) when the
    # unpair is heard, and the service stops at once.
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    with config.owner_lock():
        pass
    held = threading.Event()

    def busy():
        with config.owner_lock(shared=True):
            held.set()
            time.sleep(1)
    holder = threading.Thread(target=busy)
    holder.start()
    assert held.wait(10)
    try:
        assert _unpaired_once(monkeypatch) == [True]
    finally:
        holder.join(10)
    assert config.load_json(config.PAIRING_FILE) is None   # written before it stopped
    assert _start_once(monkeypatch) == []   # a fresh service has nothing to connect with


def test_a_removal_still_pending_at_the_stop_is_never_tried_once_the_service_has_stopped(tmp_path, monkeypatch):
    # The state directory refuses the removal (read-only), so it is still pending when the service stops, and the
    # cleanup's pause between tries lasts past the stop's wait for it. Once run() has returned, nothing of the service
    # tries it again: a later try would act on whatever the state directory holds by then (the next pairing, or,
    # with MUSEGADGET_STATE_DIR changed, another one).
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    stopped, tries, before = threading.Event(), [], set(threading.enumerate())

    def read_only(*args, **kwargs):
        tries.append(stopped.is_set())
        raise OSError(errno.EROFS, os.strerror(errno.EROFS))
    monkeypatch.setattr(config, "reject", read_only)

    class Clock:   # service.py's time: the cleanup's pause between tries ends only once run() has returned
        def __getattr__(self, name):
            return getattr(time, name)

        @staticmethod
        def sleep(seconds):
            if threading.current_thread().name == "musegadget-cleanup":
                stopped.wait(10)
            else:
                time.sleep(seconds)
    monkeypatch.setattr(service_module, "time", Clock())
    monkeypatch.setattr(service_module, "REMOVAL_WAIT_S", 0.2)
    try:
        assert _unpaired_once(monkeypatch) == [True]
    finally:
        stopped.set()
        for thread in set(threading.enumerate()) - before:   # this test's cleanup, to its end
            if thread.name == "musegadget-cleanup":
                thread.join(10)
    assert tries and not any(tries)   # tried while the service ran and while its stop waited, never after


def _start_once(monkeypatch):
    """Run a fresh service until it first waits; the sessions it opened."""
    sessions = []

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            sessions.append(True)

        async def run(self, stop):
            return Outcome.STOPPED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def sleep(delay):
            service.stop()
        monkeypatch.setattr(service, "_sleep", sleep)
        await service.run()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    return sessions


@pytest.mark.parametrize("mark", ["unreadable", '{"x": 1}', '{"pairing": "ab', '{"pairing": ""}', b"\xff\xfe"])
def test_a_removal_mark_that_can_t_be_read_keeps_the_pairing_unused_and_removes_nothing(tmp_path, monkeypatch,
                                                                                        mark):
    if mark == "unreadable" and os.geteuid() == 0:
        pytest.skip("root reads any file")
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    config.save_json("owner-notes.json", {"kept": True})
    path = tmp_path / "state" / config.REJECTED_FILE
    if isinstance(mark, bytes):
        path.write_bytes(mark)   # not UTF-8
    else:
        path.write_text("{}" if mark == "unreadable" else mark)
    if mark == "unreadable":
        path.chmod(0)
    assert _start_once(monkeypatch) == []   # never connected with it
    assert config.load_json(config.PAIRING_FILE) is not None and path.exists()   # nor anything removed
    assert config.load_json("owner-notes.json") == {"kept": True}


def _marked_once_in_place(replace):
    """os.replace that marks the pairing removed right after save_pairing() puts it in place (the Muse removed it
    the moment the service connected with it), before the pairing transaction ends."""
    marked = []

    def replace_then_mark(src, dst, *args, **kwargs):
        replace(src, dst, *args, **kwargs)
        if os.path.basename(dst) == config.PAIRING_FILE and not marked:
            marked.append(True)
            config.mark_rejected(config.load_json(config.PAIRING_FILE))
    return replace_then_mark


def test_a_refusal_after_a_cut_rotation_whose_cleanup_is_cut_short_is_never_connected_with_after_a_restart(
        tmp_path, monkeypatch):
    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    assert not config.begin_rotation(pairing)   # an earlier rotation of this token was cut short
    monkeypatch.setattr(muse_api, "refresh_device_token", lambda *args: (None, 401))
    real_forget = config._forget_owner_locked

    def cut_short(*args, **kwargs):   # the cleanup (config.reject(hold=True)) ends before anything goes
        raise OSError(errno.EIO, os.strerror(errno.EIO))
    monkeypatch.setattr(config, "_forget_owner_locked", cut_short)

    async def scenario():   # the service made in the loop its rotation is awaited in
        service = _service_for(executor, pairing)
        assert await service._maybe_refresh(pairing, force=True) is None
        return service
    service = asyncio.run(scenario())
    service._cleanups.join()
    monkeypatch.setattr(config, "_forget_owner_locked", real_forget)
    assert config.pairing_state() == (config.REJECTED, pairing)
    assert _start_once(monkeypatch) == []   # a fresh service never connects with it


def test_a_rotation_never_saves_over_a_pairing_marked_removed_meanwhile(tmp_path, monkeypatch):
    pairing, executor, files = _paired_state(tmp_path, monkeypatch)

    def removed_meanwhile(*args):   # marked while the refresh was out
        config.mark_rejected(pairing)
        return {"access_token": "a2", "refresh_token": "r2"}, 200
    monkeypatch.setattr(muse_api, "refresh_device_token", removed_meanwhile)

    async def scenario():   # the service made in the loop its rotation is awaited in
        return await _service_for(executor, pairing)._maybe_refresh(pairing, force=True)
    assert asyncio.run(scenario()) is None
    assert config.pairing_state() == (config.REJECTED, pairing)   # still never used


def test_a_removal_marked_while_a_new_pairing_is_saved_survives_a_restart(tmp_path, monkeypatch):
    # The service connected with B the moment it was saved, and the Muse
    # removed it before the pairing transaction ended.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    b, real_replace = fresh_pairing(), os.replace
    monkeypatch.setattr(config.os, "replace", _marked_once_in_place(real_replace))
    config.save_pairing(b)
    monkeypatch.setattr(config.os, "replace", real_replace)
    state, saved = config.pairing_state()
    assert state == config.REJECTED and saved["access_token"] == b["access_token"]
    assert _start_once(monkeypatch) == []   # a fresh service never connects with B


def test_a_forced_pairing_over_a_removal_mark_that_can_t_be_read_is_used(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    (tmp_path / "state" / config.REJECTED_FILE).write_text('{"pairing": "ab')   # malformed
    config.save_pairing({**fresh_pairing(), "access_token": "new"})
    assert _start_once(monkeypatch) == [True]   # a fresh service connects with the new pairing
    # A valid mark written while a pairing is saved is another file, and stays.
    (tmp_path / "state" / config.REJECTED_FILE).write_text('{"pairing": "ab')
    real_replace = os.replace
    monkeypatch.setattr(config.os, "replace", _marked_once_in_place(real_replace))
    config.save_pairing({**fresh_pairing(), "access_token": "b"})
    monkeypatch.setattr(config.os, "replace", real_replace)
    state, saved = config.pairing_state()
    assert state == config.REJECTED and saved["access_token"] == "b"


def test_a_removal_is_marked_before_the_session_winds_down(tmp_path, monkeypatch):
    # A crash during the WebSocket close after the unpair is heard: the mark
    # is already on disk.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    seen = []
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            self.kwargs["on_unpaired"]()
            for _ in range(100):   # the socket closing
                if config.pairing_state()[0] == config.REJECTED:
                    seen.append(True)
                    break
                await asyncio.sleep(0.02)
            raise RuntimeError("crashed while closing")

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def sleep(delay):
            service.stop()
        monkeypatch.setattr(service, "_sleep", sleep)
        await service.run()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert seen == [True]


def test_a_removal_whose_pairing_couldn_t_be_read_is_written_at_shutdown(tmp_path, monkeypatch):
    # A transient read failure on the first try, then a stop during the
    # retry wait: the mark is written before the service stops.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    import threading

    real_load, failed, failing = config.load_json, [], threading.Event()
    failing.set()

    def until_the_stop(name, *args, **kwargs):   # the worker's reads fail until the service is stopped
        if name == config.PAIRING_FILE and threading.current_thread().name == "musegadget-cleanup" \
                and failing.is_set():
            failed.append(True)
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_load(name, *args, **kwargs)
    monkeypatch.setattr(config, "load_json", until_the_stop)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            self.kwargs["on_unpaired"]()
            return Outcome.UNPAIRED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def sleep(delay):   # stopped during the wait, after the failed try
            await asyncio.to_thread(service._cleanups.join)
            failing.clear()   # storage recovers
            service.stop()
        monkeypatch.setattr(service, "_sleep", sleep)
        await service.run()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert failed and config.pairing_state() == (config.REJECTED, pairing)


def test_a_state_directory_that_can_t_be_looked_at_keeps_the_removal_pending(tmp_path, monkeypatch):
    # An EIO looking at the state directory itself: not taken for "nothing
    # left"; the removal is written at shutdown, once it can be.
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    real_stat, failing, failed = os.stat, threading.Event(), []
    failing.set()
    state = str(tmp_path / "state")

    def stat_fails(path, *args, **kwargs):
        if str(path) == state and threading.current_thread().name == "musegadget-cleanup" and failing.is_set():
            failed.append(True)
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_stat(path, *args, **kwargs)
    monkeypatch.setattr(config.os, "stat", stat_fails)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            self.kwargs["on_unpaired"]()
            return Outcome.UNPAIRED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def sleep(delay):
            await asyncio.to_thread(service._cleanups.join)
            failing.clear()
            service.stop()
        monkeypatch.setattr(service, "_sleep", sleep)
        await service.run()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert failed and config.pairing_state() == (config.REJECTED, pairing)


def test_a_removal_whose_worker_couldn_t_start_is_written_at_shutdown(tmp_path, monkeypatch):
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at
    real_start = threading.Thread.start

    def start(thread):
        if thread.name == "musegadget-cleanup":
            raise RuntimeError("can't start new thread")
        return real_start(thread)
    monkeypatch.setattr(threading.Thread, "start", start)

    running = []   # the service: a session's stop is its own (Service._watch_owner)

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            self.kwargs["on_unpaired"]()
            running[0].stop()   # the service stops during the session's teardown
            return Outcome.STOPPED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        running.append(service)
        await service.run()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert config.pairing_state() == (config.REJECTED, pairing)


def test_a_removal_left_to_shutdown_never_waits_past_its_bound_on_a_held_owner_lock(tmp_path, monkeypatch):
    import threading
    import time as time_module

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    with config.owner_lock():
        pass
    held, release = threading.Event(), threading.Event()

    def holder():   # another process's long save
        with config.owner_lock():
            held.set()
            release.wait(6)
    keeper = threading.Thread(target=holder, daemon=True)
    keeper.start()
    assert held.wait(10)
    real_start = threading.Thread.start

    def start(thread):
        if thread.name == "musegadget-cleanup":
            raise RuntimeError("can't start new thread")
        return real_start(thread)
    monkeypatch.setattr(threading.Thread, "start", start)
    monkeypatch.setattr(service_module, "REMOVAL_WAIT_S", 0.5)

    running = []   # the service: a session's stop is its own (Service._watch_owner)

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            self.kwargs["on_unpaired"]()
            running[0].stop()   # the service stops
            return Outcome.STOPPED

    def run_service():
        async def scenario():
            service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
            running.append(service)
            await service.run()
        asyncio.run(asyncio.wait_for(scenario(), 30))

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    started = time_module.monotonic()
    try:
        run_service()
        assert time_module.monotonic() - started < 3   # the lock is held for 6 s
    finally:
        release.set()
        keeper.join(10)


def test_a_cancel_while_shutdown_waits_on_the_cleanup_still_removes_unfinished_writes(tmp_path, monkeypatch):
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    files = tmp_path / "files"
    files.mkdir()
    executor = Executor(Account.current())
    assert executor.run("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    assert [p for p in files.iterdir() if p.name.startswith(".musegadget-")]   # a write in progress
    entered, release = threading.Event(), threading.Event()

    def stalled(pairing, directory=None, **kwargs):   # the removal hangs on the disk
        entered.set()
        release.wait(20)
        return True
    monkeypatch.setattr(config, "reject", stalled)
    monkeypatch.setattr(service_module, "REMOVAL_WAIT_S", 20)

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            services[0]._clean_up(config.load_json(config.PAIRING_FILE))   # a removal the worker is still on
            stop.set()
            return Outcome.STOPPED

    services = []

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)
        services.append(service)
        task = asyncio.create_task(service.run())
        await asyncio.to_thread(entered.wait, 10)
        await asyncio.sleep(0.3)   # the shutdown is waiting on the cleanup now
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        leftover = [p for p in files.iterdir() if p.name.startswith(".musegadget-")]
        release.set()   # only now: the cancelled run didn't wait for it
        return service, leftover

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    try:
        service, leftover = asyncio.run(asyncio.wait_for(scenario(), 30))
    finally:
        release.set()
    service._cleaner.join(10)
    assert not leftover


def test_a_removal_left_to_shutdown_rides_out_a_transient_error_on_the_owner_lock(tmp_path, monkeypatch):
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at
    real_start, real_lock, failed = threading.Thread.start, config.owner_lock, []

    def start(thread):
        if thread.name == "musegadget-cleanup":
            raise RuntimeError("can't start new thread")
        return real_start(thread)

    def lock_once_eio(*args, **kwargs):   # opening the lock file fails once (EIO)
        if not failed:
            failed.append(True)
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_lock(*args, **kwargs)
    monkeypatch.setattr(threading.Thread, "start", start)

    running = []   # the service: a session's stop is its own (Service._watch_owner)

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            self.kwargs["on_unpaired"]()
            monkeypatch.setattr(config, "owner_lock", lock_once_eio)
            running[0].stop()   # the service stops
            return Outcome.STOPPED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        running.append(service)
        await service.run()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    monkeypatch.setattr(config, "owner_lock", real_lock)
    assert failed and config.pairing_state() == (config.REJECTED, pairing)


def test_a_running_cleanup_keeps_trying_an_unreadable_removal_until_the_shutdown_deadline(tmp_path, monkeypatch):
    # The pairing can't be read at the removal, nor once more at shutdown;
    # the next read, still within the deadline, can: it is written.
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at
    real_load, failures = config.load_json, []

    def eio_twice(name, *args, **kwargs):
        if (name == config.PAIRING_FILE and threading.current_thread().name == "musegadget-cleanup"
                and len(failures) < 2):
            failures.append(True)
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_load(name, *args, **kwargs)
    monkeypatch.setattr(config, "load_json", eio_twice)

    running = []   # the service: a session's stop is its own (Service._watch_owner)

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            self.kwargs["on_unpaired"]()
            running[0].stop()   # the service stops
            return Outcome.STOPPED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        running.append(service)
        await service.run()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    monkeypatch.setattr(config, "load_json", real_load)
    assert len(failures) == 2 and config.pairing_state() == (config.REJECTED, pairing)   # a fresh start won't use it


def test_a_cancel_during_the_executor_s_hook_after_a_401_still_marks_the_pairing(tmp_path, monkeypatch):
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at
    closing, release = threading.Event(), threading.Event()

    class Gadget:   # an executor of the gadget's own: close() only
        def close(self):
            closing.set()
            release.wait(20)

        def specs(self, *args, **kwargs):
            return {}
    monkeypatch.setattr(muse_api, "refresh_device_token", lambda *args: (None, 401))   # revoked

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Gadget())
        task = asyncio.create_task(service._maybe_refresh(pairing, force=True))
        await asyncio.to_thread(closing.wait, 10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        return service

    service = asyncio.run(asyncio.wait_for(scenario(), 30))
    _stop_cleaner(service)
    assert config.pairing_state() == (config.REJECTED, pairing)   # what a fresh start reads


def test_a_cancel_during_the_executor_s_hook_after_an_outcome_only_removal_still_marks_the_pairing(tmp_path,
                                                                                                     monkeypatch):
    # A serve() of the gadget's own ends with UNPAIRED (no callback heard).
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at
    closing, release = threading.Event(), threading.Event()

    class Gadget:   # close() only
        def close(self):
            closing.set()
            release.wait(20)

        def specs(self, *args, **kwargs):
            return {}

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            pass

    class Own(Service):
        async def serve(self, session, vm, stop):
            return Outcome.UNPAIRED

    async def scenario():
        service = Own(identity=Identity("02:00:00:00:00:01"), executor=Gadget())
        task = asyncio.create_task(service.run())
        await asyncio.to_thread(closing.wait, 10)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        return service

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    service = asyncio.run(asyncio.wait_for(scenario(), 30))
    _stop_cleaner(service)
    assert config.pairing_state() == (config.REJECTED, pairing)


def test_a_cancel_during_the_crash_report_s_teardown_after_an_outcome_only_removal_still_marks_it(tmp_path,
                                                                                                    monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at
    monkeypatch.setattr(service_module.error_report, "pending_message", lambda: {"type": "link.error_report"})

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            pass

    class Own(Service):
        async def serve(self, session, vm, stop):
            await reporting.wait()   # the crash report is on its way
            return Outcome.UNPAIRED

    reporting = None

    async def scenario():
        nonlocal reporting
        in_teardown, release, reporting = asyncio.Event(), asyncio.Event(), asyncio.Event()
        service = Own(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def report(session, message):   # its teardown takes a moment
            try:
                reporting.set()
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                in_teardown.set()
                await release.wait()
                raise
        monkeypatch.setattr(service, "_report_crash", report)
        task = asyncio.create_task(service.run())
        await in_teardown.wait()
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        return service

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    service = asyncio.run(asyncio.wait_for(scenario(), 30))
    _stop_cleaner(service)
    assert config.pairing_state() == (config.REJECTED, pairing)


def test_a_removal_heard_while_the_executor_s_release_raises_is_still_marked(tmp_path, monkeypatch):
    import contextlib

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # only the mark is looked at
    executor = Executor(Account.current())

    def broken(*args, **kwargs):
        raise RuntimeError("release failed")
    monkeypatch.setattr(executor, "release", broken)

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            with contextlib.suppress(RuntimeError):   # the link client logs a callback's error and goes on
                self.kwargs["on_unpaired"]()
            heard.set()
            await asyncio.Event().wait()   # cancelled before the session winds down

    heard = None

    async def scenario():
        nonlocal heard
        heard = asyncio.Event()
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)
        task = asyncio.create_task(service.run())
        await heard.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert config.pairing_state() == (config.REJECTED, pairing)


def test_a_late_removal_of_an_older_pairing_leaves_the_newer_one_s_mark(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    a, b = fresh_pairing(), {**fresh_pairing(), "access_token": "b"}
    config.save_json(config.PAIRING_FILE, b)
    config.mark_rejected(b)   # B removed, its cleanup cut short
    assert not config.reject(a)   # A's removal, heard late
    assert config.pairing_state() == (config.REJECTED, b)


def test_a_removal_with_no_room_for_its_mark_still_removes_the_pairing(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    pairing = fresh_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    real_save = config.save_json

    def full(name, *args, **kwargs):
        if name == config.REJECTED_FILE:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real_save(name, *args, **kwargs)
    monkeypatch.setattr(config, "save_json", full)
    assert config.reject(pairing)
    assert config.load_json(config.PAIRING_FILE) is None


def test_a_cleanup_worker_that_won_t_start_leaves_the_service_running_and_the_pairing_unused(tmp_path,
                                                                                            monkeypatch):
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    real_start, refused = threading.Thread.start, []

    def start(thread):
        if thread.name == "musegadget-cleanup" and not refused:
            refused.append(True)
            raise RuntimeError("can't start new thread")
        return real_start(thread)
    monkeypatch.setattr(threading.Thread, "start", start)
    sessions = []

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            sessions.append(True)
            self.kwargs["on_unpaired"]()
            return Outcome.UNPAIRED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        sleeps = []

        async def sleep(delay):
            sleeps.append(delay)
            if len(sleeps) == 2:   # the retry has had its turn
                service.stop()
        monkeypatch.setattr(service, "_sleep", sleep)
        await service.run()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert refused and sessions == [True]   # kept running; never connected with it again
    assert config.load_json(config.PAIRING_FILE) is None   # the retried worker removed it


def test_a_failed_look_for_an_absent_removal_mark_removes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    config.save_json("owner-notes.json", {"kept": True})
    real_read = Path.read_text

    def eio(self, *args, **kwargs):
        if self.name == config.REJECTED_FILE:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_read(self, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", eio)
    assert _start_once(monkeypatch) == []
    assert config.load_json(config.PAIRING_FILE) is not None
    assert config.load_json("owner-notes.json") == {"kept": True}


def test_a_removal_in_a_state_directory_the_package_didn_t_make_leaves_the_user_s_file(tmp_path, monkeypatch):
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / config.REJECTED_FILE).write_text("the user's own")
    monkeypatch.setenv(config.STATE_DIR_ENV, str(custom))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    sessions = []

    class Session:
        registered_at = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def run(self, stop):
            sessions.append(True)
            self.kwargs["on_unpaired"]()
            return Outcome.UNPAIRED

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))

        async def sleep(delay):
            service.stop()
        monkeypatch.setattr(service, "_sleep", sleep)
        await service.run()

    monkeypatch.setattr(service_module, "LinkSession", Session)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status",
                        lambda token, api: ([{"vm_id": "v", "vm_name": "v", "vm_auth_token": "t"}], 200))
    monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert sessions == [True]
    assert (custom / config.REJECTED_FILE).read_text() == "the user's own"


def test_a_rotation_waiting_for_the_owner_lock_leaves_the_event_loop_serving(tmp_path, monkeypatch):
    import threading

    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    with config.owner_lock():
        pass
    held, done = threading.Event(), threading.Event()

    def stalled_reader():   # a write's owner check, stalled on a read
        with config.owner_lock(shared=True):
            held.set()
            done.wait(3)
    reader = threading.Thread(target=stalled_reader)
    reader.start()
    assert held.wait(10)
    monkeypatch.setattr(muse_api, "refresh_device_token",
                        lambda *args: ({"access_token": "new", "refresh_token": "new"}, 200))
    ticks = []

    async def scenario():
        async def ticker():
            while True:
                ticks.append(True)
                await asyncio.sleep(0.05)
        task = asyncio.ensure_future(ticker())
        service = _service_for(executor, pairing)   # made in the loop its rotation is awaited in
        rotation = asyncio.ensure_future(service._maybe_refresh(pairing, force=True))
        await asyncio.sleep(1)
        served = len(ticks)
        done.set()
        rotated = await rotation
        task.cancel()
        return served, rotated

    try:
        served, rotated = asyncio.run(asyncio.wait_for(scenario(), 30))
    finally:
        done.set()
        reader.join(10)
    assert served > 10   # the loop kept serving while the rotation waited
    assert rotated and rotated["access_token"] == "new"


def test_a_stalled_pairing_read_in_the_owner_check_doesn_t_hold_up_the_write_s_thread(tmp_path, monkeypatch):
    # The write is refused within the bound, so its worker thread returns and
    # the service can stop (asyncio.run joins its executor's threads).
    import threading

    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_load, unstall = config.load_json, threading.Event()

    def stalls(name, *args, **kwargs):
        if name == config.PAIRING_FILE and threading.current_thread().name == "musegadget-owner-check":
            unstall.wait(20)
        return real_load(name, *args, **kwargs)
    monkeypatch.setattr(config, "load_json", stalls)
    monkeypatch.setattr(service_module, "OWNER_CHECK_S", 0.3)
    results = []
    writer = threading.Thread(target=lambda: results.append(callback(
        "file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})))
    writer.start()
    try:
        writer.join(5)
        assert not writer.is_alive() and results and not results[0]["ok"]
    finally:
        unstall.set()
        writer.join(20)
        if service._owner_reader is not None:   # the stalled reader too, before its stub goes
            service._owner_reader.join(20)


def test_a_stalled_owner_check_read_lets_go_of_the_owner_lock_at_its_deadline(tmp_path, monkeypatch):
    # The read never comes back (a stalled mount). Once the write is refused, nothing waits on its lock: not an
    # unpair, nor a pairing, nor the service's own run record as it stops (error_report.watch_run()).
    import threading

    from musegadget import __version__, error_report

    service, executor, files = _paired_service(tmp_path, monkeypatch)
    with config.owner_lock():   # the lock file a reader locks
        pass
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_load, stalled, unstall = config.load_json, threading.Event(), threading.Event()

    def stalls(name, *args, **kwargs):
        if name == config.PAIRING_FILE and threading.current_thread().name == "musegadget-owner-check":
            stalled.set()
            unstall.wait(20)
        return real_load(name, *args, **kwargs)
    monkeypatch.setattr(config, "load_json", stalls)
    monkeypatch.setattr(service_module, "OWNER_CHECK_S", 0.3)

    def run_record():   # as run_service() starts and ends: each takes the owner lock
        with error_report.watch_run(__version__):
            pass
    recorder = threading.Thread(target=run_record, daemon=True)
    try:
        done = callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})
        assert stalled.is_set() and not done["ok"]   # refused at the deadline, the read still out
        with config.owner_lock(blocking=False):   # free at once
            pass
        recorder.start()
        recorder.join(5)
        assert not recorder.is_alive()
    finally:
        unstall.set()
        if recorder.is_alive():
            recorder.join(20)
        if service._owner_reader is not None:
            service._owner_reader.join(20)


def test_writes_during_a_stalled_owner_check_start_only_one_reader(tmp_path, monkeypatch):
    import threading

    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_load, unstall, readers = config.load_json, threading.Event(), []

    def stalls(name, *args, **kwargs):
        if name == config.PAIRING_FILE and threading.current_thread().name == "musegadget-owner-check":
            readers.append(threading.current_thread())
            unstall.wait(20)
        return real_load(name, *args, **kwargs)
    monkeypatch.setattr(config, "load_json", stalls)
    monkeypatch.setattr(service_module, "OWNER_CHECK_S", 0.2)
    try:
        results = [callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2})
                   for _ in range(3)]
        assert not any(r["ok"] for r in results) and len(readers) == 1
        alive = [t for t in threading.enumerate() if t.name == "musegadget-owner-check"]
        assert len(alive) == 1
    finally:
        unstall.set()
        for thread in readers:
            thread.join(20)


@pytest.mark.parametrize("read_back", [True, False])
def test_a_forced_rotation_whose_directory_sync_fails_keeps_the_owner_s_uploads(tmp_path, monkeypatch, read_back):
    # The API refuses the access token; the forced rotation renames the rotated pair into place, then the directory's
    # sync fails (EIO). It is the device's pairing now, the same owner's: the upload that owner started goes on.
    # read_back False: the rotation can't even read it back then, and the loop still takes it for the same owner.
    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    assert executor.run("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_fsync, real_replace, real_load = os.fsync, os.replace, config.load_json
    placed, unreadable = [], []

    def replace(src, dst):
        real_replace(src, dst)
        placed.append(Path(dst).name == config.PAIRING_FILE)

    def fsync(fd):
        if placed and placed[-1] and stat.S_ISDIR(os.fstat(fd).st_mode):
            placed.append(False)   # this save's only
            if not read_back:
                unreadable.append(True)
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        real_fsync(fd)

    def load(name, *args, **kwargs):   # the next read of the pairing fails (a transient EIO reads as nothing)
        if name == config.PAIRING_FILE and unreadable:
            unreadable.pop()
            return None
        return real_load(name, *args, **kwargs)

    fetched, held = [], []

    def fetch(token, api):
        fetched.append(token)
        return [{"vm_id": "v"}], 401 if len(fetched) == 1 else 200

    async def scenario():
        service = _service_for(executor, pairing)

        async def session(vm, current):
            held.append(dict(executor._uploads))
            service.stop()
            return Outcome.STOPPED, 0.0

        async def sleep(delay):
            pass
        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", fetch)
        monkeypatch.setattr(muse_api, "refresh_device_token",
                            lambda *args: ({"access_token": "a2", "refresh_token": "r2"}, 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        monkeypatch.setattr(os, "replace", replace)
        monkeypatch.setattr(os, "fsync", fsync)
        monkeypatch.setattr(config, "load_json", load)
        await service.run()
        return service

    service = asyncio.run(asyncio.wait_for(scenario(), 30))
    assert fetched == ["a", "a2"] and held and held[0]   # the same owner's upload, kept
    saved = config.load_json(config.PAIRING_FILE)
    assert saved["refresh_token"] == "r2" and config.pairing_owner(saved) == config.pairing_owner(pairing)
    assert service._pairing_seen == saved
    # Saved, or not known to be: only the one the rotation couldn't read back is held as unanswered.
    assert service._unanswered[0] == ("" if read_back else config.token_hash("r"))
    assert config.rotation_journaled(pairing)   # should a power cut bring the pair before back, it is known spent


def test_a_stop_that_can_t_be_waited_for_is_raised_not_taken_for_a_stop(tmp_path, monkeypatch, caplog):
    # The service's stop is another loop's Event (made or first waited for in another loop): waiting for it fails
    # at once. That is no stop: the failure is raised, as every other wait on the stop raises it, and the rotation
    # under way isn't given its stop wait; its thread still saves the rotated pair.
    import contextlib
    import logging
    import threading

    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    service = _plain_service(executor)
    with contextlib.suppress(asyncio.TimeoutError, RuntimeError):   # bound to this loop (Python 3.9: the last one)
        asyncio.run(asyncio.wait_for(service._stop.wait(), 0.01))
    answer = threading.Event()

    def refresh(*args):
        answer.wait(20)
        return {"access_token": "a2", "refresh_token": "r2"}, 200
    monkeypatch.setattr(muse_api, "refresh_device_token", refresh)

    async def scenario():
        with pytest.raises(RuntimeError):
            await asyncio.wait_for(service._maybe_refresh(pairing, force=True), 5)

    caplog.set_level(logging.INFO, logger="musegadget.service")
    started = time.monotonic()
    try:
        asyncio.run(scenario())
        assert time.monotonic() - started < 3
    finally:
        answer.set()
        for thread in threading.enumerate():
            if thread.name == "musegadget-token-rotation":
                thread.join(20)
    assert "stopping" not in caplog.text
    assert config.load_json(config.PAIRING_FILE)["refresh_token"] == "r2"


def test_a_token_rotation_leaves_the_session_s_writes_alone(tmp_path, monkeypatch):
    service, executor, files = _paired_service(tmp_path, monkeypatch)
    callback = service._bound_run_command(executor.generation)
    assert callback("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    with config.owner_lock():   # as _maybe_refresh rotates it: the same owner
        rotated = {**config.load_json(config.PAIRING_FILE), "access_token": "rotated"}
        config.save_json(config.PAIRING_FILE, rotated)
        service._pairing_seen = rotated
    done = callback("file.write", {"path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True})
    assert done["ok"] and (files / "f").read_bytes() == b"hihi"


def test_a_cleanup_that_can_t_start_keeps_the_service_running(tmp_path, monkeypatch, caplog):
    from musegadget import reaper

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    assert executor.run("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real = executor.file_op

    def no_child(op, params, *args, **kwargs):
        if op == "drop":   # out of descriptors or processes: its child can't start
            raise reaper.SpawnFailed(errno.EMFILE, os.strerror(errno.EMFILE))
        return real(op, params, *args, **kwargs)
    monkeypatch.setattr(executor, "file_op", no_child)
    sessions = []

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)

        async def session(vm, current):
            sessions.append(vm)
            if len(sessions) > 1:   # bounded: never loops
                service.stop()
                return Outcome.STOPPED, 0.0
            return Outcome.UNPAIRED, 0.0

        async def sleep(delay):
            service.stop()

        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([{"vm_id": "v"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        await service.run()   # the cleanup's failure doesn't end it

    asyncio.run(asyncio.wait_for(scenario(), 30))
    with executor._drops.all_tasks_done:
        assert executor._drops.all_tasks_done.wait_for(lambda: not executor._drops.unfinished_tasks, timeout=30)
    assert len(sessions) == 1 and not executor._uploads
    assert "couldn't remove an unfinished write" in caplog.text


@pytest.mark.parametrize("read", [None, {}, {"access_token": "a"}])
def test_a_failed_pairing_read_keeps_the_owner_s_uploads(tmp_path, monkeypatch, read):
    # An I/O error reading the pairing, or a record that isn't a pairing (a
    # partial write), is not an unpair.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    config.save_json(config.PAIRING_FILE, fresh_pairing())
    files = tmp_path / "files"
    files.mkdir()
    account = Account.current()
    executor = Executor(Account(account.name, account.uid, account.gid, str(tmp_path)))
    assert executor.run("file.write", {"path": str(files / "f"), "data_b64": "aGk="})["ok"]
    real_load = config.load_json
    sleeps = []

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=executor)

        async def session(vm, current):
            return Outcome.CLOSED, 0.0

        async def sleep(delay):
            sleeps.append(delay)
            if len(sleeps) == 1:   # the next read fails
                monkeypatch.setattr(config, "load_json",
                                    lambda name, *a, **k: read if name == config.PAIRING_FILE
                                    else real_load(name, *a, **k))
            else:   # still running: the write goes on
                monkeypatch.setattr(config, "load_json", real_load)
                done.append(await asyncio.to_thread(executor.run, "file.write", {
                    "path": str(files / "f"), "data_b64": "aGk=", "offset": 2, "final": True}))
                service.stop()

        monkeypatch.setattr(service, "_session", session)
        monkeypatch.setattr(service, "_sleep", sleep)
        monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([{"vm_id": "v"}], 200))
        monkeypatch.setattr(service_module, "select_vm", lambda vms, preferred: vms[0])
        await service.run()

    done = []
    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert done and done[0]["ok"], done
    assert (files / "f").read_bytes() == b"hihi"


def test_an_unpair_heard_late_keeps_a_new_pairing(tmp_path, monkeypatch):
    # The Muse's unpair (or a revoked token) for the pairing a session ran with: its owner's state goes. Paired again
    # meanwhile: the new owner's stays.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))   # made by this package: swept on unpair
    config.save_json(config.IDENTITY_FILE, {})
    old, new = {"access_token": "a", "refresh_token": "r"}, {"access_token": "b", "refresh_token": "s"}
    config.save_json(config.PAIRING_FILE, new)
    config.save_json("notes.json", {"x": 1})
    assert not config.reject(old)
    assert config.load_json(config.PAIRING_FILE) == new and config.load_json("notes.json")
    assert config.reject(new)
    assert config.load_json(config.PAIRING_FILE) is None and config.load_json("notes.json") is None





@pytest.mark.parametrize("mark", ["removed", "unclear"])
def test_a_pairing_the_muse_removed_is_nobody_s_while_its_file_is_still_there(tmp_path, monkeypatch, mark):
    # Marked removed, its file still there (its cleanup under way or cut short): local messages stop going to its
    # session and nothing more goes on it, at once, as for an unpair, and it is never connected with again. The
    # same while the mark can't be read.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    monkeypatch.setattr(service_module, "OWNER_POLL_S", 0.01)
    monkeypatch.setattr(service_module, "UNPAIRED_POLL_S", 0.01)
    monkeypatch.setattr(config, "_forget_locked", lambda directory, pairing, **kw: True)   # the file stays
    sessions = []

    class LocalSession:
        def __init__(self, **kwargs):
            self.owner_guard = kwargs.get("owner_guard")
            self.registered_at = time.monotonic()
            self.registered = asyncio.Event()
            self.muse_name = None
            self.ended = False
            sessions.append(self)

        async def run(self, stop):
            self.registered.set()
            await stop.wait()
            self.ended = True
            return Outcome.STOPPED

    monkeypatch.setattr(service_module.muse_api, "fetch_vms_with_status", lambda access, api: (
        [{"vm_id": "v", "is_default": True, "vm_auth_token": "fixture", "vm_name": "fixture"}], 200))
    monkeypatch.setattr(service_module, "LinkSession", LocalSession)

    async def until(check):
        for _ in range(500):
            if check():
                return
            await asyncio.sleep(0.01)
        raise AssertionError("timed out")

    async def scenario():
        config.save_pairing(_owner_record(1))
        pairing = config.load_json(config.PAIRING_FILE)
        daemon = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        task = asyncio.create_task(daemon.run())
        await until(lambda: daemon._routable() is not None)
        first = daemon._current
        assert first.owner_guard()
        if mark == "removed":
            assert config.mark_rejected(pairing)
        else:
            (tmp_path / "state" / config.REJECTED_FILE).write_text("{")
        assert daemon._routable() is None   # at once, before the session has noticed
        assert not first.owner_guard()   # and nothing more is sent on it
        await until(lambda: first.ended)
        await asyncio.sleep(0.1)
        assert sessions == [first] and config.load_json(config.PAIRING_FILE) == pairing
        daemon.stop()
        await asyncio.wait_for(task, 3)

    asyncio.run(scenario())


@pytest.mark.parametrize("cut_before", [False, True])
def test_a_refusal_that_comes_back_as_the_service_is_cancelled_is_still_acted_on(tmp_path, monkeypatch, cut_before):
    # The API refuses the access token, and the forced rotation's refresh is out when the service is cancelled; its
    # 401 comes back within the rotation's stop wait. The refusal is acted on all the same: the pairing is removed (set
    # aside, after a rotation cut short) before run() ends, so a fresh start never takes it for a good one.
    import threading

    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    if cut_before:
        with config.owner_lock():
            assert not config.begin_rotation(pairing)
    sent, answer, before = threading.Event(), threading.Event(), set(threading.enumerate())

    def refresh(*args):
        sent.set()
        answer.wait(20)
        return None, 401
    monkeypatch.setattr(muse_api, "refresh_device_token", refresh)
    monkeypatch.setattr(muse_api, "fetch_vms_with_status", lambda token, api: ([], 401))

    async def scenario():
        service = _service_for(executor, pairing)
        task = asyncio.ensure_future(service.run())
        assert await asyncio.to_thread(sent.wait, 10)
        task.cancel()
        await asyncio.sleep(0.05)   # the cancel is in: the rotation has its stop wait
        answer.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    try:
        asyncio.run(asyncio.wait_for(scenario(), 30))
    finally:
        answer.set()
        for thread in set(threading.enumerate()) - before:   # this test's rotation and cleanup
            if thread.name in ("musegadget-token-rotation", "musegadget-cleanup"):
                thread.join(20)
    assert config.pairing_state() == (config.GONE, None)
    assert (config.held_pairing() is not None) is cut_before


@pytest.mark.parametrize("hold", [False, True])
def test_a_removal_whose_first_read_of_the_pairing_fails_goes_through_before_the_service_stops(
        tmp_path, monkeypatch, hold):
    # The cleanup's first read of the pairing fails (a transient EIO, which reads as nothing): no new pairing. The
    # removal stays to do and goes through before the service stops, set aside after a cut rotation (hold) or not.
    import threading

    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    real_load, failed = config.load_json, []

    def flaky(name, *args, **kwargs):
        if name == config.PAIRING_FILE and threading.current_thread().name == "musegadget-cleanup" and not failed:
            failed.append(True)
            return None
        return real_load(name, *args, **kwargs)
    monkeypatch.setattr(config, "load_json", flaky)

    async def scenario():
        service = _service_for(executor, pairing)
        service._reject(pairing, hold=hold)
        service.stop()
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert failed
    assert config.pairing_state() == (config.GONE, None)
    assert (config.held_pairing() is not None) is hold


@pytest.mark.parametrize("route", ["loop", "stop", "no_worker"])
def test_a_refusal_after_a_cut_rotation_stays_set_aside_through_every_retry(tmp_path, monkeypatch, route):
    # The first try fails before anything is written (EIO opening the owner lock), or no cleanup worker can start.
    # Tried again from the loop, by the worker at the stop, or by the service itself as it stops, the pairing is
    # still set aside (the note `musegadget info` reads), never only removed.
    import threading

    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    real_lock, real_start, failed = config.owner_lock, threading.Thread.start, []

    def lock_eio_once(*args, **kwargs):
        if threading.current_thread().name == "musegadget-cleanup" and not failed:
            failed.append(True)
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_lock(*args, **kwargs)

    def start(thread):
        if thread.name == "musegadget-cleanup":
            failed.append(True)
            raise RuntimeError("can't start new thread")
        return real_start(thread)
    if route == "no_worker":
        monkeypatch.setattr(threading.Thread, "start", start)
    else:
        monkeypatch.setattr(config, "owner_lock", lock_eio_once)

    async def scenario():
        service = _service_for(executor, pairing)

        async def sleep(delay):   # the loop's next wait: the service stops
            service.stop()
        monkeypatch.setattr(service, "_sleep", sleep)
        service._reject(pairing, hold=True)
        if route != "no_worker":
            await asyncio.to_thread(service._cleanups.join)   # its first try failed
        if route != "loop":
            service.stop()
        await service.run()

    asyncio.run(asyncio.wait_for(scenario(), 30))
    assert failed
    assert config.pairing_state() == (config.GONE, None)
    assert config.held_pairing() is not None


def test_a_stalled_cleanup_never_holds_up_the_service_s_last_record(tmp_path, monkeypatch):
    # The cleanup worker stalls inside a removal, holding the owner lock (a hung mount). The service's stop waits for
    # it only REMOVAL_WAIT_S, and the end of its run record (error_report.watch_run(), around the run as in
    # run_service()) waits for the lock only RECORD_LOCK_WAIT_S: the process can end.
    import threading

    from musegadget import __version__, error_report

    pairing, executor, files = _paired_state(tmp_path, monkeypatch)
    stalled, unstall, before = threading.Event(), threading.Event(), set(threading.enumerate())
    real_forget = config._forget_owner_locked

    def stalls(*args, **kwargs):
        stalled.set()
        unstall.wait(20)
        return real_forget(*args, **kwargs)
    monkeypatch.setattr(config, "_forget_owner_locked", stalls)
    monkeypatch.setattr(service_module, "REMOVAL_WAIT_S", 0.3)
    monkeypatch.setattr(error_report, "RECORD_LOCK_WAIT_S", 0.3, raising=False)

    def run_service():
        async def main():
            service = _service_for(executor, pairing)
            service._reject(pairing)   # the Muse removed it; its cleanup stalls
            assert await asyncio.to_thread(stalled.wait, 10)
            service.stop()
            await service.run()
        with error_report.watch_run(__version__):
            asyncio.run(main())

    runner = threading.Thread(target=run_service, daemon=True)
    runner.start()
    try:
        runner.join(8)
        assert not runner.is_alive()
    finally:
        unstall.set()
        runner.join(20)
        for thread in set(threading.enumerate()) - before:   # this test's cleanup
            if thread.name == "musegadget-cleanup":
                thread.join(20)


def _owner_record(n: int) -> dict:
    return {"access_token": f"synthetic-{n}", "refresh_token": f"fixture-{n}",
            "access_token_saved_at": int(time.time()), "node_id": "gadget-000001"}


def test_a_pairing_removed_or_replaced_ends_the_session_and_routing_at_once(tmp_path, monkeypatch):
    # `musegadget unpair` and `musegadget pair --force` run in their own process: the service stops routing local
    # messages to the old owner's session at once, ends it, and moves to the pairing there is now. A token rotation
    # keeps the session.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    monkeypatch.setattr(service_module, "OWNER_POLL_S", 0.01)
    sessions = []

    class LocalSession:
        def __init__(self, **kwargs):
            self.vm_id = kwargs["vm_id"]
            self.owner_guard = kwargs.get("owner_guard")
            self.registered_at = time.monotonic()
            self.registered = asyncio.Event()
            self.muse_name = None
            self.ended = False
            sessions.append(self)

        async def run(self, stop):
            self.registered.set()
            await stop.wait()
            self.ended = True
            return Outcome.STOPPED

    def fetched(access, api):
        return [{"vm_id": access[-1], "is_default": True, "vm_auth_token": "fixture", "vm_name": "fixture"}], 200

    monkeypatch.setattr(service_module.tls, "client_context", lambda: None)
    monkeypatch.setattr(service_module.muse_api, "fetch_vms_with_status", fetched)
    monkeypatch.setattr(service_module, "LinkSession", LocalSession)
    monkeypatch.setattr(service_module, "UNPAIRED_POLL_S", 0.01)

    async def until(check):
        for _ in range(500):
            if check():
                return
            await asyncio.sleep(0.01)
        raise AssertionError("timed out")

    async def scenario():
        config.save_pairing(_owner_record(1))
        daemon = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        task = asyncio.create_task(daemon.run())
        await until(lambda: daemon._routable() is not None)
        first = daemon._current
        assert first.owner_guard()
        # A rotation: new tokens, the same owner. The session stays.
        rotated = {**config.load_json(config.PAIRING_FILE), "access_token": "synthetic-1b", "refresh_token": "r-1b"}
        config.save_json(config.PAIRING_FILE, rotated)
        await asyncio.sleep(0.05)
        assert daemon._routable() is first and not first.ended and first.owner_guard()
        config.forget_owner()
        assert daemon._routable() is None   # at once, before the session has noticed
        assert not first.owner_guard()   # and nothing more is sent on it, a send waiting for its lock included
        await until(lambda: first.ended)
        config.save_pairing(_owner_record(2))
        await until(lambda: daemon._routable() is not None and daemon._current is not first)
        assert daemon._current.vm_id == "2"
        assert daemon._current.owner_guard() and not first.owner_guard()   # the old session's stays shut
        assert not task.done()   # the service runs on
        daemon.stop()
        await asyncio.wait_for(task, 3)

    asyncio.run(scenario())


def test_a_pairing_replaced_while_its_vms_are_fetched_is_never_connected_with(tmp_path, monkeypatch):
    # `musegadget pair --force` (or unpair) lands while the service looks up the old pairing's VMs: no session opens
    # with the old owner's VM bearer; the service reads the pairing there is now.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    sessions = []

    class LocalSession:
        def __init__(self, **kwargs):
            sessions.append(kwargs["vm_auth_token"])
            self.registered_at = None
            self.registered = asyncio.Event()
            self.muse_name = None

        async def run(self, stop):
            await stop.wait()
            return Outcome.STOPPED

    def fetched(access, api):
        if access == "synthetic-1":
            config.save_pairing(_owner_record(2))   # meanwhile, in another process
        return [{"vm_id": "vm", "is_default": True, "vm_auth_token": f"bearer-for-{access}", "vm_name": "vm"}], 200

    monkeypatch.setattr(service_module.tls, "client_context", lambda: None)
    monkeypatch.setattr(service_module.muse_api, "fetch_vms_with_status", fetched)
    monkeypatch.setattr(service_module, "LinkSession", LocalSession)

    async def scenario():
        config.save_pairing(_owner_record(1))
        daemon = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        task = asyncio.create_task(daemon.run())
        for _ in range(500):
            if sessions:
                break
            await asyncio.sleep(0.01)
        daemon.stop()
        await asyncio.wait_for(task, 3)
        assert sessions == ["bearer-for-synthetic-2"]

    asyncio.run(scenario())


def test_a_pairing_replaced_while_the_old_one_s_lookup_fails_connects_without_waiting(tmp_path, monkeypatch):
    # The old pairing's lookup answers 401 after `pair --force` saved a new one: the service doesn't refresh or back
    # off for the old owner; it reads the new pairing at once.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    sessions, refreshed = [], []

    class LocalSession:
        def __init__(self, **kwargs):
            sessions.append(kwargs["vm_auth_token"])
            self.registered_at = None
            self.registered = asyncio.Event()
            self.muse_name = None

        async def run(self, stop):
            await stop.wait()
            return Outcome.STOPPED

    def fetched(access, api):
        if access == "synthetic-1":
            config.save_pairing(_owner_record(2))
            return [], 401
        return [{"vm_id": "vm", "is_default": True, "vm_auth_token": f"bearer-for-{access}", "vm_name": "vm"}], 200

    monkeypatch.setattr(service_module.tls, "client_context", lambda: None)
    monkeypatch.setattr(service_module.muse_api, "fetch_vms_with_status", fetched)
    monkeypatch.setattr(service_module.muse_api, "refresh_device_token",
                        lambda *args, **kwargs: refreshed.append(args) or (None, None))
    monkeypatch.setattr(service_module, "LinkSession", LocalSession)

    async def scenario():
        config.save_pairing(_owner_record(1))
        daemon = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        task = asyncio.create_task(daemon.run())
        for _ in range(300):
            if sessions:
                break
            await asyncio.sleep(0.01)
        daemon.stop()
        await asyncio.wait_for(task, 3)
        assert sessions == ["bearer-for-synthetic-2"] and refreshed == []

    asyncio.run(scenario())


@pytest.mark.parametrize("meanwhile", ["paired again", "its tokens rotated"])
def test_a_pairing_changed_while_its_token_refreshes_is_read_without_waiting(tmp_path, monkeypatch, meanwhile):
    # The pairing's lookup answers 401, and another process saves a pairing during the refresh that follows (`pair
    # --force`, or the same owner's rotation): the service reads it at once instead of waiting to retry.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    sessions = []

    class LocalSession:
        def __init__(self, **kwargs):
            sessions.append(kwargs["vm_auth_token"])
            self.registered_at = None
            self.registered = asyncio.Event()
            self.muse_name = None

        async def run(self, stop):
            await stop.wait()
            return Outcome.STOPPED

    def fetched(access, api):
        if access == "synthetic-1":
            return [], 401
        return [{"vm_id": "vm", "is_default": True, "vm_auth_token": f"bearer-for-{access}", "vm_name": "vm"}], 200

    def refresh(*args, **kwargs):
        if meanwhile == "paired again":   # in another process
            config.save_pairing(_owner_record(2))
        else:
            rotated = {**config.load_json(config.PAIRING_FILE), "access_token": "synthetic-2", "refresh_token": "r2"}
            with config.owner_lock():
                config.save_json(config.PAIRING_FILE, rotated)
        return None, None

    monkeypatch.setattr(service_module.tls, "client_context", lambda: None)
    monkeypatch.setattr(service_module.muse_api, "fetch_vms_with_status", fetched)
    monkeypatch.setattr(service_module.muse_api, "refresh_device_token", refresh)
    monkeypatch.setattr(service_module, "LinkSession", LocalSession)

    async def scenario():
        config.save_pairing(_owner_record(1))
        daemon = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        task = asyncio.create_task(daemon.run())
        for _ in range(300):
            if sessions:
                break
            await asyncio.sleep(0.01)
        daemon.stop()
        await asyncio.wait_for(task, 3)
        assert sessions == ["bearer-for-synthetic-2"]

    asyncio.run(scenario())


def test_the_vm_chosen_and_its_session_id_match_the_esp32():
    # protocols/test-vectors/vm-select-v1.json, which esp32/tests/test_vm_select_vectors.py runs too: the same
    # account entries and setup hint pick the same VM, named by the same id, on both clients.
    vectors = Path(__file__).resolve().parents[2] / "protocols" / "test-vectors" / "vm-select-v1.json"
    for case in json.loads(vectors.read_text())["cases"]:
        vms = [{**vm, "vm_auth_token": "token"} for vm in case["vms"]]
        chosen = service_module.select_vm(vms, case["preferred"])
        assert chosen["vm_name"] == case["expect"]["vm_name"], case["name"]
        assert (muse_api.vm_session_id(chosen) or None) == case["expect"]["session_id"], case["name"]


def test_a_session_names_a_vm_listed_without_an_id_by_its_url(tmp_path, monkeypatch):
    # The id the session connects with is the one the VM was chosen by (vm-select-v1.json): never its name.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    named = []

    class LocalSession:
        def __init__(self, **kwargs):
            named.append(kwargs["vm_id"])
            self.registered_at = None
            self.registered = asyncio.Event()

        async def run(self, stop):
            return Outcome.CLOSED

    monkeypatch.setattr(service_module, "LinkSession", LocalSession)

    async def scenario():
        daemon = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        vm = {"vm_id": "", "vm_name": "Kitchen", "vm_url": "wss://vm-two.example/", "vm_auth_token": "t"}
        await daemon._session(vm, {"access_token": "a", "refresh_token": "r"})
        bare = {"vm_id": "", "vm_name": "Bare", "vm_url": "wss://localhost/", "vm_auth_token": "t"}
        daemon._owner_gone = True   # the last session ended for an owner change: this attempt backs off, never spins
        assert (await daemon._session(bare, {"access_token": "a", "refresh_token": "r"}))[0] is Outcome.CLOSED
        assert named == ["vm-two"] and not daemon._owner_gone   # and none for a VM with no id to take

    asyncio.run(scenario())


def test_a_message_waiting_to_go_never_goes_to_an_owner_who_left_meanwhile(monkeypatch):
    # The session is taken when the request comes; the pairing can change while it waits (for the chat, or its
    # subscription): at the send, it goes only to the session of the pairing there is then.
    async def scenario():
        daemon = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        session = FakeSession()
        answers = iter([session, None])   # routable when asked, gone by the send
        monkeypatch.setattr(daemon, "_routable", lambda: next(answers))
        with pytest.raises(ConnectionError):
            await daemon._local_request(json.dumps({"message": "hello"}).encode())
        assert session.sent == []

    asyncio.run(scenario())



@pytest.fixture
def no_wake_jitter(monkeypatch):
    monkeypatch.setattr(service_module, "_wake_jitter", lambda: 0.0)


@pytest.mark.parametrize("wake_status", [200, 401, 404, 429, 502, None])
def test_an_unreachable_vm_is_woken_at_most_once_per_interval(paired_device, no_wake_jitter, monkeypatch, caplog,
                                                                 wake_status):
    clock = [100.0]
    monkeypatch.setattr(service_module, "time", SimpleNamespace(
        time=time.time, monotonic=lambda: clock[0],
    ))
    woken, refreshed = [], []
    monkeypatch.setattr(muse_api, "wake_vm", lambda token, vm_id, api: woken.append((token, vm_id, clock[0]))
                        or muse_api.WakeAnswer(wake_status))
    monkeypatch.setattr(muse_api, "refresh_device_token",
                        lambda *args, **kwargs: refreshed.append(args) or (None, 500))
    pending = iter([Outcome.UNREACHABLE] * 5 + [Outcome.CLOSED])
    waited = []

    class Lamp(Service):
        async def serve(self, session, vm, stop):
            return next(pending, Outcome.STOPPED)

        async def _sleep(self, seconds):
            waited.append(seconds)
            if self._wake_task is not None:     # its answer lands before the clock moves on
                await asyncio.gather(self._wake_task, return_exceptions=True)
            clock[0] += seconds
            await asyncio.sleep(0)

    async def scenario():
        lamp = Lamp(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        await asyncio.wait_for(lamp.run(), 3)

    asyncio.run(scenario())
    # Waking changes nothing about the reconnect delay. The attempts come at
    # 100, 102, 106, 114 and 130 s: the fifth is the first 30 s after a wake,
    # unless the API refused it or has no wake for it (10 minutes), or limited it (60 s without a Retry-After).
    assert waited == [2, 4, 8, 16, 32, 60]
    if wake_status in (401, 404, 429):
        assert woken == [("a", "vm-1", 100.0)]
        logged = {401: "didn't let this device wake its Muse", 404: "has no wake for this device's Muse",
                  429: "limited VM wakes"}[wake_status]
        assert caplog.text.count(logged) == 1
    else:
        assert woken == [("a", "vm-1", 100.0), ("a", "vm-1", 130.0)]
    assert refreshed == []      # no wake's answer is a refused token


def test_a_limited_wake_waits_its_retry_after_else_backs_off(paired_device, no_wake_jitter, monkeypatch, caplog):
    clock = [1000.0]
    monkeypatch.setattr(service_module, "time", SimpleNamespace(time=time.time, monotonic=lambda: clock[0]))
    answers, refreshed = [], []
    monkeypatch.setattr(muse_api, "wake_vm", lambda *args: answers.pop(0))
    monkeypatch.setattr(muse_api, "refresh_device_token", lambda *args, **kwargs: refreshed.append(args) or (None, 500))
    vm = {"vm_id": "vm-1", "vm_name": "muse", "vm_auth_token": "vm-token"}

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        pairing = config.load_json(config.PAIRING_FILE)
        service._wake_owner = config.pairing_owner(pairing)   # as _start_wake sets it

        async def wake(status, retry_after=None):
            answers.append(muse_api.WakeAnswer(status, retry_after))
            service._next_wake = clock[0] + service_module.WAKE_INTERVAL_S   # as _start_wake sets it
            await service._wake(vm, pairing, "https://api.example")
            return service._wake_due("vm-1") - clock[0]

        # Its Retry-After, at least the 30 s floor and at most an hour.
        assert [await wake(429, s) for s in (120.0, 5.0, 0.0, 86400.0)] == [120, 30, 30, 3600]
        # Without one: twice the last such wait, up to an hour.
        assert [await wake(429) for _ in range(8)] == [60, 120, 240, 480, 960, 1920, 3600, 3600]
        assert await wake(200) == 30                            # a working wake starts it over
        assert await wake(429) == 60
        # No answer, or a 5xx (the API's own trouble), says nothing of the limit: the floor for it, and the
        # backoff carries on.
        assert [await wake(None), await wake(502), await wake(429)] == [30, 30, 120]
        # A 404 holds the next off like a refusal, logged once, and ends the limit too.
        assert [await wake(404), await wake(404), await wake(429)] == [600, 600, 60]
        assert [await wake(401), await wake(429)] == [600, 60]
        # A 503 that says when to come back is waited out like a limit, and leaves the backoff as it was; one that
        # doesn't is the API's own trouble: the floor.
        assert [await wake(429), await wake(503, 300.0), await wake(503), await wake(429)] == [120, 300, 30, 240]

    asyncio.run(scenario())
    assert answers == [] and refreshed == []
    assert caplog.text.count("has no wake for this device's Muse") == 1


def test_wake_limits_and_holds_are_the_owners_who_got_them(paired_device, no_wake_jitter, monkeypatch):
    # A limit or a hold that owner A's wake got never holds off the wakes of owner B, paired over A with the service
    # running; a token rotation keeps the owner's. A's answer arriving after B's first wake request holds nothing off.
    clock = [1000.0]
    monkeypatch.setattr(service_module, "time", SimpleNamespace(time=time.time, monotonic=lambda: clock[0]))
    woken, answers = [], []
    monkeypatch.setattr(muse_api, "wake_vm", lambda token, vm_id, api: woken.append(token) or answers.pop(0))
    vm = {"vm_id": "vm-1", "vm_name": "muse", "vm_auth_token": "vm-token"}

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        a = config.load_json(config.PAIRING_FILE)

        async def wake(pairing, answer):
            answers.append(answer)
            service._start_wake(vm, pairing, "https://api.example")
            if service._wake_task is not None:
                await asyncio.wait([service._wake_task])
            return service._wake_due("vm-1") - clock[0]

        assert await wake(a, muse_api.WakeAnswer(429, 3600.0)) == 3600
        rotated = {**a, "access_token": "a2", "refresh_token": "r2", "pairing_id": config.pairing_owner(a)}
        config.save_json(config.PAIRING_FILE, rotated)
        answers.append(muse_api.WakeAnswer(200))
        service._start_wake(vm, rotated, "https://api.example")   # the same owner: still held off
        assert woken == ["a"]
        answers.clear()
        b = {**fresh_pairing(), "access_token": "b", "refresh_token": "rb", "pairing_id": "owner-b"}
        config.save_json(config.PAIRING_FILE, b)
        assert await wake(b, muse_api.WakeAnswer(404)) == 600   # another owner: asked at once
        assert woken == ["a", "b"]

        # A's 429 landing once B's wakes have begun holds nothing off for B.
        config.save_json(config.PAIRING_FILE, a)
        service._next_wake = float("-inf")
        service._wake_owner, service._wake_holds = config.pairing_owner(a), {}
        late = []

        asked = threading.Event()

        def slow_wake(token, vm_id, api):
            late.append(token)
            asked.set()
            return muse_api.WakeAnswer(429, 3600.0)

        monkeypatch.setattr(muse_api, "wake_vm", slow_wake)
        held = asyncio.get_running_loop().create_future()
        real_to_thread = asyncio.to_thread

        async def to_thread(fn, *args):
            result = await real_to_thread(fn, *args)
            await held   # A's answer comes back only after B's first wake request
            return result

        monkeypatch.setattr(service_module.asyncio, "to_thread", to_thread)
        service._start_wake(vm, a, "https://api.example")
        assert await real_to_thread(asked.wait, 5)   # A's wake has gone out (its answer waits on `held`)
        config.save_json(config.PAIRING_FILE, b)
        service._start_wake(vm, b, "https://api.example")   # A's still pending: B's state starts afresh
        held.set_result(None)
        await asyncio.wait([service._wake_task])
        assert late == ["a"] and service._wake_due("vm-1") == float("-inf") and service._wake_owner == "owner-b"

    asyncio.run(scenario())


def test_wake_holds_are_each_vms_and_a_late_refusal_holds_nothing_off(paired_device, no_wake_jitter, monkeypatch):
    # A hold one VM's wake got never holds off another VM's (a reconnect that picked another, say), past the 30 s
    # floor for any wake, and going back to the first VM finds its hold still there. A refusal that comes back once
    # the pairing is gone (removed or replaced while the wake was out) holds nothing off.
    clock = [1000.0]
    monkeypatch.setattr(service_module, "time", SimpleNamespace(time=time.time, monotonic=lambda: clock[0]))
    woken, answers = [], []

    def wake_vm(token, vm_id, api):
        woken.append(vm_id)
        answer, then = answers.pop(0)
        if then:
            then()
        return answer

    monkeypatch.setattr(muse_api, "wake_vm", wake_vm)

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        pairing = config.load_json(config.PAIRING_FILE)

        async def wake(vm_id, answer, then=None):
            answers[:] = [(answer, then)]
            service._start_wake({"vm_id": vm_id, "vm_name": "muse", "vm_auth_token": "t"}, pairing,
                                "https://api.example")
            if service._wake_task is not None and not service._wake_task.done():
                await asyncio.wait([service._wake_task])
            return service._wake_due(vm_id) - clock[0]

        WakeAnswer = muse_api.WakeAnswer
        assert await wake("vm-1", WakeAnswer(429, 3600.0)) == 3600
        clock[0] += 2
        assert await wake("vm-2", WakeAnswer(404)) == 28 and woken == ["vm-1"]   # the floor, whichever VM
        clock[0] += 29
        assert await wake("vm-2", WakeAnswer(404)) == 600 and woken == ["vm-1", "vm-2"]   # vm-1's hold isn't vm-2's
        clock[0] += 31
        assert await wake("vm-1", WakeAnswer(200)) == 3600 - 62 and woken == ["vm-1", "vm-2"]   # vm-1's, still
        # However many VMs the service moves through, a hold that hasn't ended stays.
        for n in range(3, 3 + service_module.WAKE_HOLD_VMS + 4):
            clock[0] += 31
            assert await wake(f"vm-{n}", WakeAnswer(429, 3600.0)) == 3600
        clock[0] += 31
        assert await wake("vm-1", WakeAnswer(200)) > 0 and "vm-1" in service._wake_holds
        assert woken.count("vm-1") == 1
        clock[0] += 3600   # every hold has ended: the next VM's makes room
        assert await wake("vm-new", WakeAnswer(404)) == 600 and len(service._wake_holds) == 1
        clock[0] += 700
        replaced = {**pairing, "refresh_token": "r2", "pairing_id": "owner-b"}
        await wake("vm-2", WakeAnswer(401), lambda: config.save_json(config.PAIRING_FILE, replaced))
        pairing = replaced   # the new owner's first wake goes at once: the late refusal was the old owner's
        assert await wake("vm-2", WakeAnswer(200)) == 30 and woken[-2:] == ["vm-2", "vm-2"]

    asyncio.run(scenario())


def test_wake_jitter_spreads_every_wait_up_to_a_quarter(paired_device, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(service_module, "time", SimpleNamespace(time=time.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(service_module, "_wake_jitter", lambda: 1.0)   # the longest
    answers = []
    monkeypatch.setattr(muse_api, "wake_vm", lambda *args: answers.pop(0))
    vm = {"vm_id": "vm-1", "vm_name": "muse", "vm_auth_token": "vm-token"}

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        pairing = config.load_json(config.PAIRING_FILE)
        waits = []
        for answer in (muse_api.WakeAnswer(200), muse_api.WakeAnswer(429), muse_api.WakeAnswer(429, 100.0),
                       muse_api.WakeAnswer(404)):
            answers.append(answer)
            clock[0] = max(clock[0], service._wake_due("vm-1"))
            service._start_wake(vm, pairing, "https://api.example")
            await asyncio.wait([service._wake_task])
            waits.append(service._wake_due("vm-1") - clock[0])
        return waits

    assert asyncio.run(scenario()) == [37.5, 75.0, 125.0, 750.0]


def test_a_pairing_read_failing_after_the_answer_keeps_its_limit(paired_device, no_wake_jitter, monkeypatch):
    # The pairing is checked before the wake goes, never after the answer: a read that fails then (EIO) isn't a new
    # owner, and the limit stays.
    clock = [1000.0]
    monkeypatch.setattr(service_module, "time", SimpleNamespace(time=time.time, monotonic=lambda: clock[0]))
    def wake_vm(*args):
        monkeypatch.setattr(config, "pairing_is", lambda owner: False)   # every read from now on fails
        return muse_api.WakeAnswer(429, 3600.0)

    monkeypatch.setattr(muse_api, "wake_vm", wake_vm)
    vm = {"vm_id": "vm-1", "vm_name": "muse", "vm_auth_token": "vm-token"}

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        service._start_wake(vm, config.load_json(config.PAIRING_FILE), "https://api.example")
        await asyncio.wait([service._wake_task])
        return service._wake_due("vm-1") - clock[0]

    assert asyncio.run(scenario()) == 3600


def test_a_wake_stopped_while_its_pairing_is_checked_is_never_sent(paired_device, monkeypatch):
    # The service stopping while the worker thread reads the pairing: the stop is the last thing checked.
    woken = []
    monkeypatch.setattr(muse_api, "wake_vm", lambda *args: woken.append(args) or muse_api.WakeAnswer(200))
    vm = {"vm_id": "vm-1", "vm_name": "muse", "vm_auth_token": "vm-token"}

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        real_pairing_is = config.pairing_is

        def pairing_is(owner):
            service._stop.set()
            return real_pairing_is(owner)

        monkeypatch.setattr(config, "pairing_is", pairing_is)
        await service._wake(vm, config.load_json(config.PAIRING_FILE), "https://api.example")

    asyncio.run(scenario())
    assert woken == []


def test_a_wake_cancelled_at_stop_is_never_sent(paired_device, monkeypatch):
    woken = []
    monkeypatch.setattr(muse_api, "wake_vm", lambda *args: woken.append(args) or muse_api.WakeAnswer(200))
    vm = {"vm_id": "vm-1", "vm_name": "muse", "vm_auth_token": "vm-token"}

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        service.stop()
        await service._wake(vm, config.load_json(config.PAIRING_FILE), "https://api.example")

    asyncio.run(scenario())
    assert woken == []


def test_no_wake_storm_behind_an_unreachable_edge(paired_device, monkeypatch):
    # The edge answers every reconnect with a 502 (Outcome.UNREACHABLE) for an hour; the API limits wakes with a
    # 429 now and then and fails with its own 502 in between. Wakes never come more often than every 30 s, and the
    # 429s' backoff keeps growing through the 502s.
    clock = [0.0]
    monkeypatch.setattr(service_module, "time", SimpleNamespace(time=time.time, monotonic=lambda: clock[0]))
    statuses = iter([429, 502] * 10)
    woken = []
    monkeypatch.setattr(muse_api, "wake_vm",
                        lambda *args: woken.append(clock[0]) or muse_api.WakeAnswer(next(statuses)))

    class Lamp(Service):
        async def serve(self, session, vm, stop):
            return Outcome.UNREACHABLE if clock[0] < 3600 else Outcome.STOPPED

        async def _sleep(self, seconds):
            if self._wake_task is not None:
                await asyncio.wait([self._wake_task])
                self._wake_task.result()   # a wake that raised fails the test
            clock[0] += seconds
            await asyncio.sleep(0)

    async def scenario():
        lamp = Lamp(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        await asyncio.wait_for(lamp.run(), 10)

    asyncio.run(scenario())
    assert len(woken) >= 6, woken   # the 429s and 502s were all asked about
    gaps = [b - a for a, b in zip(woken, woken[1:])]
    assert all(gap >= 30 for gap in gaps), gaps
    after_limit = gaps[0::2]   # the waits after each 429: 60, 120, 240, ... s at least
    assert all(gap >= 60 * 2 ** i for i, gap in enumerate(after_limit)), after_limit
    assert len(woken) <= 12, woken


def test_the_reconnect_backoff_does_not_wait_for_the_wake(paired_device, monkeypatch):
    sleeping = threading.Event()
    asked = threading.Event()
    answered = []

    def wake_vm(token, vm_id, api):
        asked.set()
        answered.append(sleeping.wait(2))   # the API answers only once the backoff has started
        return muse_api.WakeAnswer(200)

    monkeypatch.setattr(muse_api, "wake_vm", wake_vm)
    sessions = []

    class Lamp(Service):
        async def serve(self, session, vm, stop):
            sessions.append(vm)
            if len(sessions) == 1:
                return Outcome.UNREACHABLE
            # The service stops only once the wake has gone: a stop before its worker thread starts drops it (as
            # it should), which says nothing about the backoff.
            assert await asyncio.to_thread(asked.wait, 5)
            return Outcome.STOPPED

        async def _sleep(self, seconds):
            sleeping.set()
            await asyncio.sleep(0)

    async def scenario():
        lamp = Lamp(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        await asyncio.wait_for(lamp.run(), 3)

    asyncio.run(scenario())
    assert answered == [True]


def test_no_wake_goes_for_a_pairing_replaced_meanwhile(paired_device, monkeypatch):
    woken = []
    monkeypatch.setattr(muse_api, "wake_vm", lambda *args: woken.append(args) or muse_api.WakeAnswer(200))
    vm = {"vm_id": "vm-1", "vm_name": "muse", "vm_auth_token": "vm-token"}

    async def scenario():
        service = Service(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        old = config.load_json(config.PAIRING_FILE)
        await service._wake(vm, old, "https://api.example")
        config.save_json(config.PAIRING_FILE, {**fresh_pairing(), "refresh_token": "r2", "pairing_id": "new"})
        await service._wake(vm, old, "https://api.example")

    asyncio.run(scenario())
    assert woken == [("a", "vm-1", "https://api.example")]


def test_a_vm_that_was_reached_is_not_woken(paired_device, monkeypatch):
    woken = []
    monkeypatch.setattr(muse_api, "wake_vm", lambda *args: woken.append(args) or muse_api.WakeAnswer(200))
    pending = iter([Outcome.CLOSED, Outcome.AUTH_REJECTED, Outcome.FORBIDDEN])

    class Lamp(Service):
        async def serve(self, session, vm, stop):
            return next(pending, Outcome.STOPPED)

        async def _sleep(self, seconds):
            await asyncio.sleep(0)

    async def scenario():
        lamp = Lamp(identity=Identity("02:00:00:00:00:01"), executor=Executor(Account.current()))
        await asyncio.wait_for(lamp.run(), 3)

    asyncio.run(scenario())
    assert woken == []
