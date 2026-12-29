from __future__ import annotations

import asyncio
import struct
from contextlib import asynccontextmanager

import pytest
from fake_server import SECRET, FakeCompanion, channel_message

from wxalerts_openhop import protocol as p
from wxalerts_openhop.companion import CompanionClient


async def until(condition):
    for _ in range(2000):
        if condition():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("condition not reached")


@asynccontextmanager
async def running(server, **kwargs):
    messages: list[tuple[int, str, bool]] = []
    client = CompanionClient(
        "127.0.0.1",
        server.port,
        lambda *args: messages.append(args),
        lambda: None,
        clock=lambda: 1_800_000_000.0,
        **kwargs,
    )
    task = asyncio.create_task(client.run())
    try:
        yield client, messages
    finally:
        await client.close()
        await asyncio.wait([task])


def test_codec_bytes():
    assert p.encode_frame(p.device_query()) == b"\x3c\x02\x00\x16\x03"
    assert p.app_start() == b"\x01" + bytes(7) + b"WxAlerts"
    assert p.send_channel_text(2, 0x01020304, "hi") == b"\x03\x00\x02\x04\x03\x02\x01hi"
    old = bytes([8, 3, 0, 0]) + struct.pack("<I", 1) + b"A: b"
    assert p.parse_channel_message(old) == p.ChannelMessage(3, "A: b")
    assert p.parse_channel_message(bytes([16]) + bytes(20)) is None
    with pytest.raises(p.ProtocolError):
        p.encode_frame(bytes(177))


async def test_handshake_and_channel_list():
    async with FakeCompanion() as server, running(server) as (client, _):
        await until(lambda: client.state == "connected")
        assert client.node_name == "WxAlerts"
        assert client.channels == [(0, "Public"), (2, "Alerts")]
        assert server.received[:2] == [p.device_query(), p.app_start()]
        assert [c[1] for c in server.received if c[0] == 31] == [0, 1, 2, 3]
        assert SECRET.decode() not in repr(vars(client))


async def test_send_ok_err_and_oversize():
    async with FakeCompanion() as server, running(server) as (client, _):
        await until(lambda: client.state == "connected")
        assert await client.send_channel_text(2, "hello")
        assert server.received[-1] == p.send_channel_text(2, 1_800_000_000, "hello")
        server.send_answer = bytes([1, 2])
        assert not await client.send_channel_text(2, "hello")
        assert not await client.send_channel_text(2, "x" * 200)
        assert client.state == "connected"


async def test_send_when_not_connected():
    client = CompanionClient("127.0.0.1", 1, lambda *a: None, lambda: None)
    assert not await client.send_channel_text(0, "x")


async def test_pushes_and_heartbeats_while_awaiting_an_answer():
    async with FakeCompanion() as server:
        server.noise = [bytes([9, 0, 0, 0, 0]), bytes([0x80, 1])]
        async with running(server) as (client, _):
            await until(lambda: client.state == "connected")
            server.noise.append(bytes([0x83]))
            assert await client.send_channel_text(0, "hi")
            assert client.state == "connected"


async def test_backlog_then_live_messages():
    async with FakeCompanion() as server:
        server.inbox = [channel_message(2, "Old: earlier"), bytes([7]) + bytes(10)]
        async with running(server) as (client, messages):
            await until(lambda: client.state == "connected")
            assert messages == [(2, "Old: earlier", True)]
            server.inbox = [channel_message(2, "New: now")]
            server.push(bytes([0x83]))
            await until(lambda: len(messages) == 2)
            assert messages[1] == (2, "New: now", False)


async def test_reconnects_with_backoff():
    delays: list[float] = []

    async def sleep(seconds):
        delays.append(seconds)

    async with FakeCompanion() as server, running(server, sleep=sleep) as (client, _):
        await until(lambda: client.state == "connected")
        server.drop()
        await until(lambda: server.connections == 2 and client.state == "connected")
        assert delays == [1.0]


async def test_backoff_doubles_to_a_cap():
    delays: list[float] = []

    async def sleep(seconds):
        delays.append(seconds)
        if len(delays) >= 8:
            await asyncio.Event().wait()

    async with FakeCompanion() as server:
        port = server.port
    client = CompanionClient("127.0.0.1", port, lambda *a: None, lambda: None, sleep=sleep)
    task = asyncio.create_task(client.run())
    await until(lambda: len(delays) == 8)
    assert delays == [1, 2, 4, 8, 16, 32, 60, 60]
    assert client.state == "disconnected" and client.last_error
    await client.close()
    await asyncio.wait([task])


async def test_command_timeout_drops_the_connection():
    async def sleep(seconds):
        await asyncio.Event().wait()

    async with (
        FakeCompanion() as server,
        running(server, command_timeout=0.05, sleep=sleep) as (client, _),
    ):
        await until(lambda: client.state == "connected")
        server.send_answer = None
        assert not await client.send_channel_text(0, "hi")
        await until(lambda: client.state == "disconnected")
        assert "in time" in client.last_error


async def test_bad_prefix_drops_the_connection():
    async def sleep(seconds):
        await asyncio.Event().wait()

    async with FakeCompanion() as server, running(server, sleep=sleep) as (client, _):
        await until(lambda: client.state == "connected")
        for writer in server._writers:
            writer.write(b"\x00\x01\x00\x00")
        await until(lambda: client.state == "disconnected")
        assert "prefix" in client.last_error


async def test_channel_list_is_refreshed():
    async with FakeCompanion() as server:
        async with running(server, channel_refresh=0.01) as (client, _):
            await until(lambda: client.state == "connected")
            server.channels[3] = "Later"
            await until(lambda: (3, "Later") in client.channels)
            del server.channels[0]
            await until(lambda: (0, "Public") not in client.channels)


async def test_close_finishes_when_a_cancellation_is_swallowed():
    swallowed = []

    async def stubborn(connection):
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            swallowed.append(True)
        await asyncio.sleep(3600)

    async with FakeCompanion() as server, running(server) as (client, _):
        client._serve = stubborn
        await until(lambda: client.state == "connected")
        await asyncio.wait_for(client.close(), 5)
        assert swallowed == [True]
        assert client.state == "disconnected"
