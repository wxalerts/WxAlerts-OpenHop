"""Our client against openhop-core's own frame server. Packets are captured, never sent."""

from __future__ import annotations

import asyncio
import hashlib

import pytest

pytest.importorskip("openhop_core")

from openhop_core import LocalIdentity  # noqa: E402
from openhop_core.companion import CompanionBridge, CompanionFrameServer  # noqa: E402

from wxalerts_openhop.channels import channel_key  # noqa: E402
from wxalerts_openhop.companion import CompanionClient  # noqa: E402

TEXT = (
    "NWS Tornado Warning: parts of Sedgwick County, KS until 6:45 PM CDT. "
    "Shelter now in a sturdy building's lowest-floor interior room."
)


def make_bridge(name: str, sent: list) -> CompanionBridge:
    async def capture(packet, wait_for_ack=False):
        sent.append(packet)
        return True

    bridge = CompanionBridge(LocalIdentity(), capture, node_name=name)
    assert bridge.set_channel(0, "Public", bytes(15) + b"\x01")
    assert bridge.set_channel(2, "WxTest", bytes(range(16)))
    return bridge


async def until(condition):
    for _ in range(500):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


async def test_handshake_send_and_receive_with_the_real_server():
    ours_sent: list = []
    theirs_sent: list = []
    ours = make_bridge("WxAlerts", ours_sent)
    theirs = make_bridge("OtherRepeater", theirs_sent)
    heard_by_them: list[str] = []
    theirs.on_channel_message_received(lambda *args: heard_by_them.append(args[2]))
    server = CompanionFrameServer(ours, "00", port=0, bind_address="127.0.0.1")
    await server.start()
    port = server._server.sockets[0].getsockname()[1]
    received: list[tuple[int, str, bool]] = []
    client = CompanionClient("127.0.0.1", port, lambda *args: received.append(args), lambda: None)
    task = asyncio.create_task(client.run())
    try:
        await until(lambda: client.state == "connected")
        assert client.node_name == "WxAlerts"
        assert client.channels == [(0, "Public"), (2, "WxTest")]

        assert await client.send_channel_text(2, TEXT)
        await theirs.process_received_packet(ours_sent[-1])
        await until(lambda: heard_by_them)
        assert heard_by_them == [f"WxAlerts: {TEXT}"]

        assert not await client.send_channel_text(5, "empty channel")
        assert client.state == "connected"

        assert await theirs.send_channel_message(2, TEXT)
        await ours.process_received_packet(theirs_sent[-1])
        await until(lambda: received)
        assert received == [(2, f"OtherRepeater: {TEXT}", False)]
    finally:
        await client.close()
        await asyncio.wait([task])
        await server.stop()


async def test_prepares_a_hashtag_channel_on_the_real_server():
    ours_sent: list = []
    ours = make_bridge("WxAlerts", ours_sent)
    theirs = make_bridge("OtherRepeater", [])
    key = hashlib.sha256(b"#wxtest").digest()[:16]
    assert theirs.set_channel(1, "#wxtest", key)
    heard_by_them: list[str] = []
    theirs.on_channel_message_received(lambda *args: heard_by_them.append(args[2]))
    server = CompanionFrameServer(ours, "00", port=0, bind_address="127.0.0.1")
    await server.start()
    port = server._server.sockets[0].getsockname()[1]
    client = CompanionClient(
        "127.0.0.1",
        port,
        lambda *args: None,
        lambda: None,
        channel_name="#wxtest",
        path_hash_mode=1,
    )
    task = asyncio.create_task(client.run())
    try:
        await until(lambda: client.state == "connected")
        assert (client.prepared.index, client.prepared.reason) == (1, None)
        assert client.channels == [(0, "Public"), (1, "#wxtest"), (2, "WxTest")]
        assert ours.get_channel(1).secret[:16] == channel_key("#wxtest") == key
        assert ours.prefs.path_hash_mode == 1

        assert await client.send_channel_text(1, TEXT)
        await theirs.process_received_packet(ours_sent[-1])
        await until(lambda: heard_by_them)
        assert heard_by_them == [f"WxAlerts: {TEXT}"]

        # This server's slot 0 is named Public but has another key.
        client.configure("Public", 1)
        await until(lambda: client.prepared and client.prepared.name == "Public")
        assert "different key" in client.prepared.reason
        assert not await client.send_channel_text(0, TEXT)
    finally:
        await client.close()
        await asyncio.wait([task])
        await server.stop()
