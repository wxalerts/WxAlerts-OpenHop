from __future__ import annotations

import hashlib

import pytest
from fake_server import SECRET, FakeCompanion
from test_companion import running, until

from wxalerts_openhop import protocol as p
from wxalerts_openhop.channels import PUBLIC_KEY, channel_key


def test_keys():
    assert PUBLIC_KEY.hex() == "8b3387e9c5cdea6ac9e5edbaa115cd72"
    assert channel_key("Public") == PUBLIC_KEY
    assert channel_key("#wx") == hashlib.sha256(b"#wx").digest()[:16]


def test_new_command_bytes():
    key = bytes(range(16))
    assert p.set_channel(3, "#wx", key) == b"\x20\x03#wx" + bytes(29) + key
    assert p.set_path_hash_mode(2) == b"\x3d\x00\x02"
    with pytest.raises(p.ProtocolError):
        p.set_channel(0, "x" * 33, key)
    # A frame without a secret never matches.
    assert not p.channel_has_key(bytes([18, 0]) + bytes(32), 0, key)


def writes(server):
    return [c for c in server.received if c[0] == 32]


async def ready(client, name):
    await until(lambda: client.state == "connected" and client.prepared is not None)
    await until(lambda: client.prepared and client.prepared.name == name)
    return client.prepared


async def test_found_channel_is_used_as_is():
    async with FakeCompanion({0: "Public", 3: "#wx"}) as server:
        async with running(server, channel_name="#wx") as (client, _):
            prepared = await ready(client, "#wx")
            assert (prepared.index, prepared.reason, writes(server)) == (3, None, [])
            assert channel_key("#wx").hex() not in repr(vars(client))


@pytest.mark.parametrize(
    ("existing", "name", "index"),
    [
        ({}, "#wx", 1),
        ({}, "Public", 0),
        ({1: "#a", 3: "#b"}, "#wx", 2),
        ({0: "#a"}, "Public", 1),
    ],
)
async def test_missing_channel_is_added_in_the_lowest_free_place(existing, name, index):
    async with FakeCompanion(existing) as server:
        async with running(server, channel_name=name) as (client, _):
            prepared = await ready(client, name)
            assert (prepared.index, prepared.reason) == (index, None)
            assert writes(server) == [p.set_channel(index, name, channel_key(name))]
            assert (index, name) in client.channels


async def test_different_key_blocks_and_nothing_is_written():
    async with FakeCompanion({1: "#wx"}) as server:
        server.secrets[1] = SECRET
        async with running(server, channel_name="#wx") as (client, _):
            prepared = await ready(client, "#wx")
            assert prepared.index is None
            assert prepared.reason == "The channel #wx on the companion has a different key."
            assert not await client.send_channel_text(1, "hi")
            assert writes(server) == []
            assert SECRET.decode() not in repr(vars(client))


async def test_key_changed_after_preparation_is_not_sent_to():
    async with FakeCompanion({1: "#wx"}) as server:
        async with running(server, channel_name="#wx") as (client, _):
            await ready(client, "#wx")
            server.secrets[1] = SECRET
            assert not await client.send_channel_text(1, "hi")
            assert not [c for c in server.received if c[0] == 3]
            await until(lambda: client.prepared.reason)


async def test_no_free_channel():
    async with FakeCompanion({1: "#a", 2: "#b", 3: "#c"}) as server:
        async with running(server, channel_name="#wx") as (client, _):
            prepared = await ready(client, "#wx")
            assert prepared.reason == "The companion has no free channel."
            assert writes(server) == []


async def test_refused_channel():
    async with FakeCompanion() as server:
        server.set_answer = bytes([1, 2])
        async with running(server, channel_name="#wx") as (client, _):
            prepared = await ready(client, "#wx")
            assert prepared.reason == "The companion did not accept the channel."
            assert client.state == "connected"


async def test_removed_channel_is_added_again_after_a_refresh():
    async with FakeCompanion() as server:
        async with running(server, channel_name="#wx", channel_refresh=0.01) as (client, _):
            await ready(client, "#wx")
            del server.channels[1]
            await until(lambda: len(writes(server)) == 2 and (1, "#wx") in client.channels)


async def test_path_hash_mode_is_sent_once_per_value():
    def modes():
        return [c[2] for c in server.received if c[0] == 61]

    async with FakeCompanion() as server:
        server.path_answer = bytes([1, 6])
        async with running(server, path_hash_mode=1, channel_refresh=0.01) as (client, _):
            await until(lambda: client.state == "connected")
            client.configure("Public", 1)
            await ready(client, "Public")
            assert modes() == [1] and client.state == "connected"
            client.configure("Public", 2)
            await until(lambda: modes() == [1, 2])
            server.drop()
            await until(lambda: modes() == [1, 2, 2])


async def test_settings_changed_during_a_preparation_run_again():
    async with FakeCompanion() as server:
        async with running(server, channel_name="#one") as (client, _):
            await until(lambda: any(c[0] == 32 for c in server.received))
            client.configure("#two", None)
            prepared = await ready(client, "#two")
            assert prepared.reason is None
            assert [c[2:6] for c in writes(server)] == [b"#one", b"#two"]
