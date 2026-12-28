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

"""Media address selection without a live DNS or ICE endpoint."""

import asyncio
import socket
import struct

import pytest

from musegadget.rtc.join import JoinAnswer, JoinOffer
from musegadget.rtc.media import MediaSession, _Path
from rtc_fake_edge import _success


@pytest.mark.parametrize("ipv4,ipv6,family,expected", [
    ("192.0.2.1", "", socket.AF_INET, "192.0.2.1"),
    ("", "2001:db8::1", socket.AF_INET6, "2001:db8::1"),
])
def test_advertised_media_address_is_tried_when_dns_fails(monkeypatch, ipv4, ipv6, family, expected):
    async def scenario():
        offer = JoinOffer(b"", "client", "server", "clientpwd", "serverpwd", bytes(30), "1", 1)
        answer = JoinAnswer("server", 200, ipv4, ipv6)
        session = MediaSession(offer, answer, "media.example", 3478, tcp=False)
        tried = []

        async def fail_dns(*args, **kwargs):
            raise socket.gaierror(socket.EAI_AGAIN, "temporary DNS failure")

        async def open_udp(address_family, addr):
            tried.append((address_family, addr))
            path = _Path("udp", session)
            session._paths.append(path)
            session._selected = path
            session._connected.set()

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fail_dns)
        monkeypatch.setattr(session, "_open_udp", open_udp)
        try:
            assert await session.connect(timeout=1) == "udp"
            assert tried == [(family, (expected, 3478))]
        finally:
            await session.close()

    asyncio.run(scenario())


def test_dns_failure_without_advertised_addresses_is_not_hidden(monkeypatch):
    async def scenario():
        offer = JoinOffer(b"", "client", "server", "clientpwd", "serverpwd", bytes(30), "1", 1)
        session = MediaSession(offer, JoinAnswer("server", 200, "", ""), "media.example", 3478)

        async def fail_dns(*args, **kwargs):
            raise socket.gaierror(socket.EAI_AGAIN, "temporary DNS failure")

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fail_dns)
        try:
            with pytest.raises(socket.gaierror):
                await session.connect(timeout=1)
        finally:
            await session.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("advertised", [True, False])
def test_slow_dns_does_not_block_ice_or_extend_timeout(monkeypatch, advertised):
    async def scenario():
        offer = JoinOffer(b"", "client", "server", "clientpwd", "serverpwd", bytes(30), "1", 1)
        answer = JoinAnswer("server", 200, "192.0.2.1" if advertised else "", "")
        session = MediaSession(offer, answer, "media.example", 3478, tcp=False)
        dns_started, dns_finished = asyncio.Event(), asyncio.Event()
        tried = []

        async def slow_dns(*args, **kwargs):
            dns_started.set()
            try:
                await asyncio.Event().wait()
            finally:
                dns_finished.set()

        async def open_udp(family, addr):
            await dns_started.wait()
            tried.append((family, addr))
            path = _Path("udp", session)
            session._paths.append(path)
            session._selected = path
            session._connected.set()

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", slow_dns)
        monkeypatch.setattr(session, "_open_udp", open_udp)
        try:
            if advertised:
                assert await asyncio.wait_for(session.connect(timeout=0.2), 1) == "udp"
                assert tried == [(socket.AF_INET, ("192.0.2.1", 3478))]
            else:
                with pytest.raises(ConnectionError, match="no ICE connectivity"):
                    await asyncio.wait_for(session.connect(timeout=0.05), 1)
                assert session._closed and not tried
            assert dns_finished.is_set()
        finally:
            await session.close()

    asyncio.run(scenario())


def test_dns_and_advertised_address_are_deduplicated(monkeypatch):
    async def scenario():
        offer = JoinOffer(b"", "client", "server", "clientpwd", "serverpwd", bytes(30), "1", 1)
        session = MediaSession(offer, JoinAnswer("server", 200, "192.0.2.1", ""),
                               "media.example", 3478, tcp=False)
        tried = []

        async def resolve(*args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 3478))
                    for ip in ("192.0.2.1", "192.0.2.2", "192.0.2.2")]

        async def open_udp(family, addr):
            tried.append(addr)
            if addr[0] == "192.0.2.2":
                path = _Path("udp", session)
                session._paths.append(path)
                session._selected = path
                session._connected.set()

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        monkeypatch.setattr(session, "_open_udp", open_udp)
        try:
            assert await session.connect(timeout=1) == "udp"
            assert tried == [("192.0.2.1", 3478), ("192.0.2.2", 3478)]
        finally:
            await session.close()

    asyncio.run(scenario())


def test_tcp_eof_after_ice_response_during_dns_cleanup(monkeypatch):
    async def scenario():
        offer = JoinOffer(b"", "client", "server", "clientpwd", "serverpwd", bytes(30), "1", 1)
        answer = JoinAnswer("server", 200, "192.0.2.1", "")
        session = MediaSession(offer, answer, "media.example", 3478, udp=False)
        reader = asyncio.StreamReader()
        closed = asyncio.Event()

        class Writer:
            def write(self, packet):
                # Read the successful check and EOF in the same event loop turn.
                reply = _success(packet[2:], offer.server_pwd)
                reader.feed_data(struct.pack("!H", len(reply)) + reply)
                reader.feed_eof()

            def close(self):
                closed.set()

        async def open_connection(host, port):
            return reader, Writer()

        async def slow_dns(*args, **kwargs):
            await asyncio.Event().wait()

        monkeypatch.setattr(asyncio, "open_connection", open_connection)
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", slow_dns)
        with pytest.raises(ConnectionError):
            await session.connect(timeout=2)
        assert session.lost.is_set() and closed.is_set()
        await session.close()  # VideoCall also closes media during cleanup.

    asyncio.run(asyncio.wait_for(scenario(), 5))
