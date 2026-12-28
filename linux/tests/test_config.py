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

import errno
import json
import os
from pathlib import Path

import pytest

from musegadget import config

TOKEN = "mgst_" + "A" * 42 + "w"


def test_sdk_token_is_absent_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv(config.SDK_TOKEN_ENV, raising=False)
    assert config.sdk_token(tmp_path) is None


def test_sdk_token_reads_the_state_file(tmp_path, monkeypatch):
    monkeypatch.delenv(config.SDK_TOKEN_ENV, raising=False)
    (tmp_path / config.SDK_TOKEN_FILE).write_text(TOKEN + "\n")
    assert config.sdk_token(tmp_path) == TOKEN


def test_sdk_token_environment_overrides_the_file(tmp_path, monkeypatch):
    (tmp_path / config.SDK_TOKEN_FILE).write_text("mgst_" + "B" * 43)
    monkeypatch.setenv(config.SDK_TOKEN_ENV, TOKEN)
    assert config.sdk_token(tmp_path) == TOKEN


@pytest.mark.parametrize("bad", ["mgst_short", "mgst_" + "A" * 43 + "x", "mgst_" + "A" * 42 + "B"])
def test_sdk_token_rejects_tokens_gadgets_could_not_issue(tmp_path, monkeypatch, bad):
    monkeypatch.setenv(config.SDK_TOKEN_ENV, bad)
    with pytest.raises(ValueError):
        config.sdk_token(tmp_path)


def test_load_json_treats_undecodable_bytes_as_missing(tmp_path):
    (tmp_path / "pairing.json").write_bytes(bytes.fromhex("fffe") + b'{"mac": "x"}')
    assert config.load_json("pairing.json", tmp_path) is None


@pytest.mark.skipif(
    os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0,
    reason="needs POSIX file modes and a user the mode applies to",
)
def test_load_json_does_not_mistake_permission_denied_for_missing(tmp_path):
    path = tmp_path / "identity.json"
    path.write_text('{"mac": "x"}')
    path.chmod(0)
    try:
        with pytest.raises(PermissionError):
            config.load_json("identity.json", tmp_path)
    finally:
        path.chmod(0o600)


def _owned(tmp_path):
    (tmp_path / config.OWNED_MARK_FILE).touch()   # as when this package makes the directory
    return tmp_path


def test_unpairing_keeps_only_the_device_files(tmp_path):
    _owned(tmp_path)
    # Everything an owner left goes, a file no one listed included; the identity, the SDK token and the run record stay.
    for name in (*config.KEEP_FILES, config.PAIRING_FILE, "a_gadgets_own_notes.json"):
        (tmp_path / name).write_text("{}")
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "clip").write_text("1")
    config.forget_owner(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(config.KEEP_FILES)
    # The command guard example's ledger where its earlier versions kept it is among them: an upgrade keeps its chain.
    assert "guard-ledger.jsonl" in config.KEEP_FILES


def test_unpairing_a_directory_this_package_didnt_make_takes_only_the_pairing(tmp_path):
    # MUSEGADGET_STATE_DIR pointed at another directory: pairing there (which gives it a device identity) and then
    # unpairing takes only the pairing; the rest of it stays.
    (tmp_path / "project.json").write_text("{}")
    (tmp_path / "src").mkdir()
    (tmp_path / config.IDENTITY_FILE).write_text("{}")
    config.save_pairing({"access_token": "a"}, tmp_path)
    assert (tmp_path / "project.json").exists() and (tmp_path / "src").is_dir()
    config.forget_owner(tmp_path)
    assert {p.name for p in tmp_path.iterdir()} - {config.OWNER_LOCK_FILE} == {"project.json", "src", config.IDENTITY_FILE}


def test_a_state_directory_this_package_makes_is_swept(tmp_path):
    d = tmp_path / "state"
    config.save_json(config.IDENTITY_FILE, {}, d)
    config.save_pairing({"access_token": "a"}, d)
    config.save_json("notes.json", {}, d)
    config.forget_owner(d)
    assert sorted(p.name for p in d.iterdir()) == sorted({config.IDENTITY_FILE, config.OWNED_MARK_FILE,
                                                           config.OWNER_LOCK_FILE})


def test_a_pairing_saved_meanwhile_stays(tmp_path):
    _owned(tmp_path)
    # An unpair for the pairing a session ran with, after a new pairing was saved: the new owner's state stays.
    (tmp_path / config.IDENTITY_FILE).write_text("{}")
    config.save_json(config.PAIRING_FILE, {"access_token": "new"}, tmp_path)
    config.save_json("notes.json", {}, tmp_path)
    assert not config.forget_owner(tmp_path, pairing={"access_token": "old"})
    assert config.load_json(config.PAIRING_FILE, tmp_path) and config.load_json("notes.json", tmp_path) == {}
    assert config.forget_owner(tmp_path, pairing={"access_token": "new"})
    assert config.load_json(config.PAIRING_FILE, tmp_path) is None


def test_pairing_waits_for_an_unpair_under_way(tmp_path):
    _owned(tmp_path)
    # The lock orders them across processes: a save can't land inside the sweep, where it would be taken with it.
    import select, subprocess, sys, textwrap
    (tmp_path / config.IDENTITY_FILE).write_text("{}")
    with config.owner_lock(tmp_path):
        child = subprocess.Popen([sys.executable, "-c", textwrap.dedent(f"""
            import sys, time
            sys.path.insert(0, {str(config.__file__.rsplit("/musegadget/", 1)[0])!r})
            from pathlib import Path
            from musegadget import config
            print("ready", flush=True)
            t = time.monotonic()
            with config.owner_lock(Path({str(tmp_path)!r})):
                print(round(time.monotonic() - t, 1))
        """)], stdout=subprocess.PIPE, text=True)
        # Hold the lock from when the child asks for it: starting Python can outlast the hold on a slow board.
        assert select.select([child.stdout], [], [], 10)[0] and child.stdout.readline() == "ready\n"
        import time
        time.sleep(0.5)
    assert float(child.communicate(timeout=10)[0]) >= 0.4


def test_unpairing_without_a_state_directory_does_nothing(tmp_path):
    config.forget_owner(tmp_path / "missing")


def test_unpairing_takes_the_pairing_last(tmp_path, monkeypatch):
    _owned(tmp_path)
    # Cut short, the device is still paired, so the next unpair finishes it.
    (tmp_path / config.IDENTITY_FILE).write_text("{}")
    (tmp_path / config.PAIRING_FILE).write_text("{}")
    (tmp_path / "notes.json").write_text("{}")
    order = []
    real = config.Path.unlink
    monkeypatch.setattr(config.Path, "unlink", lambda self, *a, **k: (order.append(self.name), real(self, *a, **k)))
    config.forget_owner(tmp_path)
    assert order == ["notes.json", config.PAIRING_FILE]


def test_a_new_pairing_starts_from_the_devices_files(tmp_path):
    _owned(tmp_path)
    # First or forced over another (`musegadget pair --force`): what an earlier owner left doesn't reach the new one.
    (tmp_path / config.IDENTITY_FILE).write_text("{}")
    config.save_json(config.PAIRING_FILE, {"access_token": "theirs"}, tmp_path)
    config.save_json("notes.json", {"x": 1}, tmp_path)
    config.save_pairing({"access_token": "mine"}, tmp_path)
    assert config.load_json(config.PAIRING_FILE, tmp_path)["access_token"] == "mine"
    assert config.load_json("notes.json", tmp_path) is None and config.load_json(config.IDENTITY_FILE, tmp_path) == {}
    assert not (tmp_path / ".pairing.next").exists()


def test_a_forced_pairing_that_fails_to_save_keeps_the_old_one_and_its_files(tmp_path, monkeypatch):
    # The new pairing is written before anything of the old owner's goes: a write that fails (a full disk) leaves the
    # old pairing and its files, never one without the other.
    _owned(tmp_path)
    config.save_pairing({"access_token": "theirs", "refresh_token": "r"}, tmp_path)
    config.save_json("notes.json", {"note": "theirs"}, tmp_path)
    old = config.load_json(config.PAIRING_FILE, tmp_path)

    def full(*args, **kwargs):
        raise OSError(28, "no space")
    monkeypatch.setattr(config.os, "replace", full)
    with pytest.raises(OSError):
        config.save_pairing({"access_token": "mine", "refresh_token": "s"}, tmp_path)
    monkeypatch.undo()
    assert config.load_json(config.PAIRING_FILE, tmp_path) == old
    assert config.load_json("notes.json", tmp_path) == {"note": "theirs"}


def _without_id(record: dict) -> dict:
    """A saved pairing without the id save_pairing() gives it."""
    return {k: v for k, v in record.items() if k != "pairing_id"}


def _a_pairing() -> dict:
    return {"access_token": "a", "refresh_token": "r", "access_token_saved_at": 1, "node_id": "gadget-000001"}


def test_a_removed_pairing_stays_rejected_when_its_cleanup_is_cut_short(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    assert config.mark_rejected(pairing)
    real_unlink = Path.unlink

    def stuck(self, *args, **kwargs):   # the pairing won't go
        if self.name == config.PAIRING_FILE:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_unlink(self, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", stuck)
    with pytest.raises(OSError):
        config.forget_owner(pairing=pairing)
    monkeypatch.setattr(Path, "unlink", real_unlink)
    assert config.pairing_state() == (config.REJECTED, pairing)   # as a restart reads it


def test_a_new_pairing_that_fails_to_save_leaves_the_removed_one_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    old = _a_pairing()
    config.save_json(config.PAIRING_FILE, old)
    config.mark_rejected(old)
    real_save = config.save_json

    def failing(name, *args, **kwargs):   # the new pairing, written beside the old one first
        if name == config._NEXT_PAIRING_FILE:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real_save(name, *args, **kwargs)
    monkeypatch.setattr(config, "save_json", failing)
    with pytest.raises(OSError):
        config.save_pairing({**old, "access_token": "new"})
    assert config.pairing_state() == (config.REJECTED, old)
    monkeypatch.setattr(config, "save_json", real_save)
    config.save_pairing({**old, "access_token": "new"})
    state, saved = config.pairing_state()
    assert state == config.VALID and _without_id(saved) == {**old, "access_token": "new"}


def test_a_state_directory_this_package_didn_t_make_takes_no_removal_mark(tmp_path, monkeypatch):
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / config.REJECTED_FILE).write_text("the user's own")
    monkeypatch.setenv(config.STATE_DIR_ENV, str(custom))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    assert not config.mark_rejected(pairing)
    assert (custom / config.REJECTED_FILE).read_text() == "the user's own"
    assert config.pairing_state() == (config.VALID, pairing)   # nor is that file read as one


def test_a_new_pairing_leaves_a_user_s_rejected_json_in_a_directory_the_package_didn_t_make(tmp_path, monkeypatch):
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / config.REJECTED_FILE).write_text("the user's own")
    monkeypatch.setenv(config.STATE_DIR_ENV, str(custom))
    config.save_pairing(_a_pairing())
    assert (custom / config.REJECTED_FILE).read_text() == "the user's own"


def test_a_state_directory_whose_ownership_can_t_be_told_takes_nothing_as_certain(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    config.mark_rejected(pairing)
    mark = tmp_path / "state" / config.OWNED_MARK_FILE
    real_stat = os.stat

    def eio(path, *args, **kwargs):
        if str(path) == str(mark):
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_stat(path, *args, **kwargs)
    monkeypatch.setattr(config.os, "stat", eio)
    assert config.pairing_state() == (config.UNCLEAR, pairing)   # not taken as valid
    with pytest.raises(OSError):
        config.mark_rejected(pairing)
    with pytest.raises(OSError):
        config.forget_owner(pairing=pairing)
    monkeypatch.setattr(config.os, "stat", real_stat)
    assert config.pairing_state() == (config.REJECTED, pairing)


def test_a_reader_racing_the_cleanup_never_takes_the_removed_pairing_for_valid(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    config.mark_rejected(pairing)
    real_load, raced = config.load_json, []

    def racing(name, *args, **kwargs):   # the cleanup runs right after the pairing is read
        result = real_load(name, *args, **kwargs)
        if name == config.PAIRING_FILE and not raced:
            raced.append(True)
            config.forget_owner(pairing=pairing)
        return result
    monkeypatch.setattr(config, "load_json", racing)
    assert config.pairing_state()[0] in (config.REJECTED, config.GONE)
    assert raced


def test_a_pairing_file_that_starts_with_a_byte_order_mark_holds_no_record(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    config.save_json(config.IDENTITY_FILE, {})
    (tmp_path / "state" / config.PAIRING_FILE).write_bytes(b"\xef\xbb\xbf" + json.dumps(_a_pairing()).encode())
    assert config.pairing_state() == (config.INVALID, None)


def test_a_setup_s_save_that_can_t_read_the_saved_pairing_replaces_nothing(tmp_path, monkeypatch):
    # Setup opened with no pairing; another saved B since; the guard's own
    # read of the pairing fails.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    b = _a_pairing()
    config.save_json(config.PAIRING_FILE, b)
    config.save_json("b-notes.json", {"kept": True})
    real_bytes, real_text = Path.read_bytes, Path.read_text

    def eio_bytes(self, *args, **kwargs):
        if self.name == config.PAIRING_FILE:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_bytes(self, *args, **kwargs)

    def eio_text(self, *args, **kwargs):
        if self.name == config.PAIRING_FILE:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_text(self, *args, **kwargs)
    monkeypatch.setattr(Path, "read_bytes", eio_bytes)
    monkeypatch.setattr(Path, "read_text", eio_text)
    with pytest.raises(config.PairedMeanwhile):
        config.save_pairing({**b, "access_token": "this one"}, replacing=None)
    monkeypatch.setattr(Path, "read_bytes", real_bytes)
    monkeypatch.setattr(Path, "read_text", real_text)
    assert config.load_json(config.PAIRING_FILE) == b and config.load_json("b-notes.json") == {"kept": True}


def test_a_setup_opened_over_a_removed_pairing_saves_once_the_service_removed_it(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    a = _a_pairing()
    config.save_json(config.PAIRING_FILE, a)
    config.mark_rejected(a)
    assert config.reject(a)   # the service's cleanup, before this setup commits
    config.save_pairing({**a, "access_token": "new"}, replacing=a)
    state, saved = config.pairing_state()
    assert state == config.VALID and _without_id(saved) == {**a, "access_token": "new"}


def test_forget_owner_without_blocking_raises_while_the_lock_is_held_elsewhere(tmp_path, monkeypatch):
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    held, release = threading.Event(), threading.Event()

    def holder():
        with config.owner_lock():
            held.set()
            release.wait(10)
    keeper = threading.Thread(target=holder)
    keeper.start()
    try:
        assert held.wait(10)
        with pytest.raises(BlockingIOError):
            config.forget_owner(blocking=False)
        assert config.load_json(config.PAIRING_FILE) == pairing
    finally:
        release.set()
        keeper.join(10)


def test_a_removal_lasts_through_a_power_loss_in_order(tmp_path, monkeypatch):
    # The mark's rename is synced before the pairing goes, and the pairing's
    # removal before the mark goes.
    import stat as stat_module

    state = tmp_path / "state"
    monkeypatch.setenv(config.STATE_DIR_ENV, str(state))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    (state / config.OWNED_MARK_FILE).touch()
    events = []
    real_replace, real_fsync, real_unlink = os.replace, os.fsync, Path.unlink

    def replace(src, dst, *args, **kwargs):
        real_replace(src, dst, *args, **kwargs)
        if str(dst).endswith(config.REJECTED_FILE):
            events.append("mark renamed")

    def fsync(fd):
        if stat_module.S_ISDIR(os.fstat(fd).st_mode):
            events.append("directory synced")
        return real_fsync(fd)

    def unlink(self, *args, **kwargs):
        if self.name in (config.PAIRING_FILE, config.REJECTED_FILE):
            events.append(f"{self.name} removed")
        return real_unlink(self, *args, **kwargs)
    monkeypatch.setattr(config.os, "replace", replace)
    monkeypatch.setattr(config.os, "fsync", fsync)
    monkeypatch.setattr(Path, "unlink", unlink)
    assert config.reject(pairing)
    assert events == ["mark renamed", "directory synced", f"{config.PAIRING_FILE} removed", "directory synced",
                      f"{config.REJECTED_FILE} removed"]


def test_a_removal_with_no_room_for_its_mark_still_syncs_the_pairing_s_removal(tmp_path, monkeypatch):
    import stat as stat_module

    state = tmp_path / "state"
    monkeypatch.setenv(config.STATE_DIR_ENV, str(state))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    (state / config.OWNED_MARK_FILE).touch()
    events = []
    real_save, real_fsync, real_unlink = config.save_json, os.fsync, Path.unlink

    def no_room(name, *args, **kwargs):
        if name == config.REJECTED_FILE:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real_save(name, *args, **kwargs)

    def fsync(fd):
        if stat_module.S_ISDIR(os.fstat(fd).st_mode):
            events.append("directory synced")
        return real_fsync(fd)

    def unlink(self, *args, **kwargs):
        if self.name == config.PAIRING_FILE:
            events.append("pairing removed")
        return real_unlink(self, *args, **kwargs)
    monkeypatch.setattr(config, "save_json", no_room)
    monkeypatch.setattr(config.os, "fsync", fsync)
    monkeypatch.setattr(Path, "unlink", unlink)
    assert config.reject(pairing)
    assert events == ["pairing removed", "directory synced"] and not (state / config.PAIRING_FILE).exists()


def test_the_default_state_directory_is_told_by_identity(tmp_path, monkeypatch):
    # Reached through another path (a bind mount, simulated: a spelling that
    # doesn't resolve to it), it is still the default, and keeps the mark; a
    # failed look at it (EIO) reads as can't tell, never a valid pairing.
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    (tmp_path / "alias").symlink_to(real)
    monkeypatch.setattr(config, "DEFAULT_STATE_DIR", real)
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "alias"))
    monkeypatch.setattr(Path, "resolve", lambda self, *args, **kwargs: self)   # the alias's spelling stays
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    (real / config.OWNED_MARK_FILE).unlink(missing_ok=True)   # the installer made it: no ownership file
    config.mark_rejected(pairing, real)
    assert config.pairing_state() == (config.REJECTED, pairing)
    real_stat = config.os.stat

    def eio(path, *args, **kwargs):
        if str(path) == str(real):
            raise OSError(5, "Input/output error")
        return real_stat(path, *args, **kwargs)
    monkeypatch.setattr(config.os, "stat", eio)
    assert config.pairing_state()[0] == config.UNCLEAR


def test_a_removal_heard_twice_is_done_the_second_time(tmp_path, monkeypatch):
    # The service's retry while the worker is still on the first: nothing is
    # left, which is not another pairing saved meanwhile.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    assert config.reject(pairing) is True and config.reject(pairing) is True


def test_each_pairing_has_its_own_owner_whatever_its_tokens(tmp_path):
    # What a running service follows (service.py): a new pairing is another owner; a token rotation isn't.
    _owned(tmp_path)
    config.save_pairing({"access_token": "a", "refresh_token": "r"}, tmp_path)
    first = config.load_json(config.PAIRING_FILE, tmp_path)
    rotated = {**first, "access_token": "b", "refresh_token": "s"}
    assert config.pairing_owner(rotated) == config.pairing_owner(first)
    config.save_pairing({"access_token": "a", "refresh_token": "r"}, tmp_path)
    assert config.pairing_owner(config.load_json(config.PAIRING_FILE, tmp_path)) != config.pairing_owner(first)
    assert config.pairing_owner(None) is None
    # One saved before pairings had ids: named by its refresh token, never holding it.
    legacy = config.pairing_owner({"access_token": "a", "refresh_token": "synthetic-refresh"})
    assert legacy and "synthetic-refresh" not in legacy
    assert legacy == config.pairing_owner({"access_token": "b", "refresh_token": "synthetic-refresh"})


def test_a_waiting_crash_report_goes_with_the_owner(tmp_path):
    # Neither a report waiting to be sent nor the run record a stopped or crashed service left (its next start would
    # report it) reaches the next owner, in a directory this package made or another.
    for owned in (True, False):
        for change in ("unpair", "pair"):
            d = tmp_path / f"{owned}-{change}"
            d.mkdir()
            if owned:
                _owned(d)
            config.save_json(config.PAIRING_FILE, {"access_token": "a", "refresh_token": "r"}, d)
            config.save_json(config.ERROR_REPORT_FILE, {"run": {"version": "1", "fault": {"cause": "E"}},
                                                        "pending": {"reason": "panic"}}, d)
            if change == "unpair":
                config.forget_owner(d)
            else:
                config.save_pairing({"access_token": "b", "refresh_token": "s"}, d)
            assert config.load_json(config.ERROR_REPORT_FILE, d) is None, (owned, change)


def test_unpairing_a_directory_this_package_didnt_make_takes_a_pairing_cut_short_too(tmp_path):
    # A new pairing a cut stopped writing (beside the old one) goes with the pairing, never left to be found later.
    (tmp_path / "project.json").write_text("{}")
    config.save_json(config.PAIRING_FILE, {"access_token": "a", "refresh_token": "r"}, tmp_path)
    config.save_json(".pairing.next", {"access_token": "b", "refresh_token": "s"}, tmp_path)
    config.forget_owner(tmp_path)
    assert not (tmp_path / ".pairing.next").exists() and not (tmp_path / config.PAIRING_FILE).exists()
    assert (tmp_path / "project.json").exists()


def test_a_new_pairing_that_cant_take_the_old_ones_place_leaves_no_pairing(tmp_path, monkeypatch):
    # The earlier owner's files went before the last step: if the new pairing can't be put in place, the old pairing
    # goes too (as an unpair leaves the device), never kept without its files.
    _owned(tmp_path)
    config.save_json(config.PAIRING_FILE, {"access_token": "a", "refresh_token": "r"}, tmp_path)
    (tmp_path / "notes.txt").write_text("the earlier owner's")
    real = os.replace

    def replace(src, dst):
        if Path(dst).name == config.PAIRING_FILE:
            raise OSError(errno.EIO, "final step")
        return real(src, dst)
    monkeypatch.setattr(config.os, "replace", replace)
    with pytest.raises(OSError):
        config.save_pairing({"access_token": "b", "refresh_token": "s"}, tmp_path)
    assert not (tmp_path / config.PAIRING_FILE).exists() and not (tmp_path / ".pairing.next").exists()
    assert not (tmp_path / "notes.txt").exists()


@pytest.mark.parametrize("change", ["unpair", "pair"])
def test_a_crash_record_that_cant_be_read_goes_at_an_owner_change(tmp_path, change):
    # It can't be told from a report waiting for the last owner, so it never stays to be read later for the next.
    config.save_json(config.PAIRING_FILE, {"access_token": "a", "refresh_token": "r"}, tmp_path)
    (tmp_path / config.ERROR_REPORT_FILE).write_bytes(b'{"pending": {"reason": "pan')
    if change == "unpair":
        config.forget_owner(tmp_path)
    else:
        config.save_pairing({"access_token": "b", "refresh_token": "s"}, tmp_path)
    assert not (tmp_path / config.ERROR_REPORT_FILE).exists()


@pytest.mark.parametrize("change", ["unpair", "pair"])
def test_a_pairing_a_cut_left_mid_write_goes_from_a_directory_this_package_didnt_make(tmp_path, change):
    # Stopped between writing a pairing's copy and putting it in place (a new pairing's, a token rotation's), the copy
    # holds tokens: an unpair takes it, and a new pairing takes the earlier owner's.
    (tmp_path / "project.json").write_text("{}")
    config.save_json(config.PAIRING_FILE, {"access_token": "a", "refresh_token": "r"}, tmp_path)
    for name in (".pairing.next.tmp", config.PAIRING_FILE + ".tmp"):
        (tmp_path / name).write_text('{"access_token": "cut", "refresh_token": "cut"}')
    if change == "unpair":
        config.forget_owner(tmp_path)
    else:
        config.save_pairing({"access_token": "b", "refresh_token": "s"}, tmp_path)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert not any(name.endswith(".tmp") for name in left), left
    assert (tmp_path / "project.json").exists()


def test_writers_saving_one_file_at_once_each_land_whole(tmp_path):
    # Two processes starting at once (the installer's service and its pairing) both save; each save is atomic.
    import threading

    errors, records = [], [{"writer": n, "pad": "x" * 4096} for n in range(4)]
    start = threading.Barrier(len(records))

    def writer(record):
        try:
            start.wait()
            for _ in range(200):
                config.save_json("shared.json", record, tmp_path)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
    threads = [threading.Thread(target=writer, args=(r,)) for r in records]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert config.load_json("shared.json", tmp_path) in records
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")) == []
    config.save_json("n" * 245 + ".json", {"x": 1}, tmp_path)   # a copy's name fits whatever the file's
    assert config.load_json("n" * 245 + ".json", tmp_path) == {"x": 1}
    (tmp_path / "profiles").mkdir()
    config.save_json("profiles/ui.json", {"y": 2}, tmp_path)   # and goes beside it
    assert config.load_json("profiles/ui.json", tmp_path) == {"y": 2}
    assert sorted(p.name for p in (tmp_path / "profiles").iterdir()) == ["ui.json"]


def test_a_pairing_the_muse_removed_or_that_can_t_be_told_is_nobody_s(tmp_path, monkeypatch):
    # What acts for an owner (a session's sends and commands, a voice call's audio) asks config.pairing_is(): a
    # pairing marked removed is nobody's while its file is still there, and so is one whose mark can't be read.
    state = tmp_path / "state"
    monkeypatch.setenv(config.STATE_DIR_ENV, str(state))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    owner = config.pairing_owner(pairing)
    assert config.pairing_is(owner)
    assert config.mark_rejected(pairing)
    assert not config.pairing_is(owner) and config.load_json(config.PAIRING_FILE) == pairing
    (state / config.REJECTED_FILE).write_text("{")   # a mark that can't be read
    assert not config.pairing_is(owner)
    (state / config.REJECTED_FILE).unlink()
    assert config.pairing_is(owner)


@pytest.mark.parametrize("hold", [False, True])
def test_a_removal_that_can_t_read_the_pairing_or_its_directory_is_still_to_do(tmp_path, monkeypatch, hold):
    # A transient EIO is no other pairing: the removal is still to do (None), never "paired again" (False), and
    # nothing is marked, set aside or removed meanwhile. Set aside (hold) or not, the same checks.
    state = tmp_path / "state"
    monkeypatch.setenv(config.STATE_DIR_ENV, str(state))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    real_load, real_stat = config.load_json, os.stat

    def unreadable(name, *args, **kwargs):   # an EIO reads as nothing (load_json)
        return None if name == config.PAIRING_FILE else real_load(name, *args, **kwargs)
    monkeypatch.setattr(config, "load_json", unreadable)
    assert config.reject(pairing, hold=hold) is None
    monkeypatch.setattr(config, "load_json", real_load)

    def directory_eio(path, *args, **kwargs):
        if Path(path) == state:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_stat(path, *args, **kwargs)
    monkeypatch.setattr(config.os, "stat", directory_eio)
    assert config.reject(pairing, hold=hold) is None
    monkeypatch.setattr(config.os, "stat", real_stat)
    assert config.pairing_state() == (config.VALID, pairing) and config.held_pairing() is None
    assert config.reject(pairing, hold=hold) is True   # read again: done
    assert config.pairing_state() == (config.GONE, None)
    assert (config.held_pairing() is not None) is hold


def test_a_held_removal_without_blocking_raises_while_the_lock_is_held_elsewhere(tmp_path, monkeypatch):
    import threading

    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    held, release = threading.Event(), threading.Event()

    def holder():
        with config.owner_lock():
            held.set()
            release.wait(10)
    keeper = threading.Thread(target=holder)
    keeper.start()
    try:
        assert held.wait(10)
        with pytest.raises(BlockingIOError):
            config.reject(pairing, blocking=False, hold=True)
        assert config.load_json(config.PAIRING_FILE) == pairing and config.held_pairing() is None
    finally:
        release.set()
        keeper.join(10)


def test_a_held_removal_in_a_directory_the_package_didn_t_make_lasts_through_a_power_loss(tmp_path, monkeypatch):
    # Only the pairing's own files go there, and its removal is synced; the note set aside stays.
    import stat as stat_module

    state = tmp_path / "state"
    state.mkdir()   # a MUSEGADGET_STATE_DIR this package didn't make
    monkeypatch.setenv(config.STATE_DIR_ENV, str(state))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    with config.owner_lock():
        assert not config.begin_rotation(pairing)
    events = []
    real_fsync, real_unlink = os.fsync, Path.unlink

    def fsync(fd):
        if stat_module.S_ISDIR(os.fstat(fd).st_mode):
            events.append("directory synced")
        return real_fsync(fd)

    def unlink(self, *args, **kwargs):
        if self.name == config.PAIRING_FILE:
            events.append("pairing removed")
        return real_unlink(self, *args, **kwargs)
    monkeypatch.setattr(config.os, "fsync", fsync)
    monkeypatch.setattr(Path, "unlink", unlink)
    assert config.reject(pairing, hold=True)
    assert events[-2:] == ["pairing removed", "directory synced"]
    assert config.held_pairing() is not None and not (state / config.ROTATION_FILE).exists()
    assert config.pairing_state() == (config.GONE, None)


def test_a_note_set_aside_stays_when_its_removal_is_tried_again_without_hold(tmp_path, monkeypatch):
    # The note is written, then the removal is cut short (the pairing won't go). Tried again as a plain removal
    # (from the mark, after a restart), it keeps the note: one there is this pairing's.
    monkeypatch.setenv(config.STATE_DIR_ENV, str(tmp_path / "state"))
    pairing = _a_pairing()
    config.save_json(config.PAIRING_FILE, pairing)
    real_unlink = Path.unlink

    def stuck(self, *args, **kwargs):
        if self.name == config.PAIRING_FILE:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_unlink(self, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", stuck)
    with pytest.raises(OSError):
        config.reject(pairing, hold=True)
    monkeypatch.setattr(Path, "unlink", real_unlink)
    assert config.pairing_state() == (config.REJECTED, pairing) and config.held_pairing() is not None
    assert config.reject(pairing) is True
    assert config.pairing_state() == (config.GONE, None) and config.held_pairing() is not None
