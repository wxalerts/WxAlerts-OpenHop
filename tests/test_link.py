from __future__ import annotations

import asyncio
import json
import time

import pytest

from wxalerts_openhop import link as link_module
from wxalerts_openhop.link import REFUSED, RETRYING, Link, LoginRefused, PahoSession, usable

LOGIN = {
    "username": "ha-abc",
    "password": "broker-password",
    "host": "mqtt.example",
    "port": 443,
    "ws_path": "/mqtt",
    "transport": "websockets",
    "tls": True,
    "topic_prefix": "wxalerts/u/ha-abc/",
}


class FakeSession:
    def __init__(self, login, on_status, failure, on_alert=None):
        self.login, self.on_status, self.failure = login, on_status, failure
        self.dropped = asyncio.Event()
        self.closed = False

    async def open(self):
        if isinstance(self.failure, Exception):
            raise self.failure
        if self.failure == "hang":
            await asyncio.Event().wait()

    async def wait_closed(self):
        await self.dropped.wait()

    async def close(self):
        self.closed = True


class Rig:
    def __init__(self):
        self.login = dict(LOGIN)
        self.failures = []
        self.sessions = []
        self.notices = 0
        self.delays = []
        self.now = 0.0
        self.hold = False
        self.task = None
        self.link = Link(
            lambda: self.login,
            self.notice,
            lambda: None,
            self.make,
            self.sleep,
            lambda: self.now,
            lambda: 1.0,
        )

    def notice(self):
        self.notices += 1

    def make(self, login, on_status, on_alert=None):
        failure = self.failures.pop(0) if self.failures else None
        self.sessions.append(FakeSession(login, on_status, failure, on_alert))
        return self.sessions[-1]

    async def sleep(self, seconds):
        self.delays.append(seconds)
        if self.hold:
            await asyncio.Event().wait()

    async def until(self, condition):
        # Started here, so a test can set up its failures first.
        self.task = self.task or asyncio.create_task(self.link.run())
        for _ in range(2000):
            if condition():
                return
            await asyncio.sleep(0.001)
        raise AssertionError("condition not reached")


@pytest.fixture
async def rig():
    rig = Rig()
    yield rig
    rig.task.cancel()
    await asyncio.wait([rig.task])
    assert all(session.closed for session in rig.sessions)


async def test_a_lost_connection_is_reported_and_opened_again(rig):
    await rig.until(lambda: rig.link.state == "connected")
    rig.hold = True
    rig.now = 3600
    rig.sessions[0].dropped.set()
    await rig.until(lambda: rig.delays)
    assert rig.link.snapshot() == {"state": "disconnected", "detail": RETRYING}
    assert (rig.notices, rig.delays) == (1, [2])


async def test_the_wait_grows_and_stops_growing(rig):
    rig.failures = [OSError()] * 9
    await rig.until(lambda: rig.link.state == "connected")
    assert rig.delays == [2, 4, 8, 16, 32, 64, 120, 120, 120]


async def test_a_turned_off_login_asks_for_an_account_check(rig):
    await rig.until(lambda: rig.link.state == "connected")
    say = rig.sessions[0].on_status
    for harmless in (b'{"online": true}', b"[]", b"{", b'{"reason": "revoked"}'):
        say(harmless)
    assert rig.notices == 0
    say(json.dumps({"online": False, "reason": "revoked"}).encode())
    assert rig.notices == 1
    rig.login = None  # What the check does when the Repeater was removed.
    rig.link.refresh()
    await rig.until(lambda: rig.link.state == "off")
    assert rig.sessions[0].closed and len(rig.sessions) == 1


async def test_refusals_are_explained_only_when_they_repeat(rig):
    rig.failures = [LoginRefused("x"), LoginRefused("x")]
    details = []
    rig.link._on_change = lambda: details.append(rig.link.detail)
    await rig.until(lambda: rig.link.state == "connected")
    assert [d for d in details if d] == [RETRYING, REFUSED]


async def test_a_new_login_replaces_the_connection_and_the_same_one_does_not(rig):
    await rig.until(lambda: rig.link.state == "connected")
    rig.link.refresh()
    await asyncio.sleep(0.01)
    assert len(rig.sessions) == 1
    rig.login = {**LOGIN, "password": "new"}
    rig.link.refresh()
    await rig.until(lambda: len(rig.sessions) == 2 and rig.link.state == "connected")
    assert rig.sessions[1].login["password"] == "new" and rig.notices == 0


async def test_opening_has_a_time_limit(rig, monkeypatch):
    monkeypatch.setattr(link_module, "OPEN_SECONDS", 0.02)
    rig.failures = ["hang"]
    await rig.until(lambda: rig.link.state == "connected" and len(rig.sessions) == 2)
    assert rig.delays == [2]


async def test_a_silent_server_cannot_hold_the_real_client():
    async def silent(reader, writer):
        await reader.read()
        writer.close()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    session = PahoSession({**LOGIN, "host": "127.0.0.1", "port": port}, lambda payload: None)
    began = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(session.open(), 0.3)
    await session.close()
    assert time.monotonic() - began < link_module.CLOSE_SECONDS + 2
    server.close()


def test_only_an_encrypted_complete_login_is_used():
    assert usable(LOGIN)
    for change in ({"tls": False}, {"port": "443"}, {"host": ""}, {"transport": "tcp"}):
        assert not usable({**LOGIN, **change})
    assert not usable(None)
