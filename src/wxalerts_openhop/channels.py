"""Prepares the companion: the chosen channel with the right key, and the path hash mode.

Channel secrets are only ever compared here, never kept, logged or returned.
"""

from __future__ import annotations

import base64
import hashlib
import logging
from dataclasses import dataclass

from . import protocol as p
from .connection import Connection

log = logging.getLogger(__name__)

PUBLIC_NAME = "Public"
# The mesh's published key for the Public channel.
PUBLIC_KEY = base64.b64decode("izOH6cXN6mrJ5e26oRXNcg==")


@dataclass(frozen=True)
class Prepared:
    """Result of preparing one channel name. `index` is set only when it is usable."""

    name: str
    index: int | None = None
    reason: str | None = None


def channel_key(name: str) -> bytes:
    if name == PUBLIC_NAME:
        return PUBLIC_KEY
    return hashlib.sha256(name.encode("utf-8")).digest()[: p.CHANNEL_KEY_SIZE]


async def list_channels(
    connection: Connection, max_channels: int
) -> tuple[list[tuple[int, str]], list[int]]:
    """Used slots as (index, name), and the empty indexes."""
    used, empty = [], []
    for index in range(max_channels):
        answer = await connection.command(p.get_channel(index), p.RESP_CODE_CHANNEL_INFO)
        if answer[0] == p.RESP_CODE_ERR:
            continue
        name = p.parse_channel_name(answer, index)
        if name:
            used.append((index, name))
        else:
            empty.append(index)
    return used, empty


async def has_expected_key(connection: Connection, index: int, name: str) -> bool:
    """True when the slot still holds this name with its expected key."""
    answer = await connection.command(p.get_channel(index), p.RESP_CODE_CHANNEL_INFO)
    if answer[0] == p.RESP_CODE_ERR or p.parse_channel_name(answer, index) != name:
        return False
    return p.channel_has_key(answer, index, channel_key(name))


async def _find(connection: Connection, name: str, used: list[tuple[int, str]]) -> Prepared | None:
    matches = [index for index, found in used if found == name]
    for index in matches:
        if await has_expected_key(connection, index, name):
            return Prepared(name, index)
    if matches:
        return Prepared(name, reason=f"The channel {name} on the companion has a different key.")
    return None


async def prepare_channel(
    connection: Connection, name: str, max_channels: int
) -> tuple[Prepared, list[tuple[int, str]]]:
    """Find the channel, or add it in the first free place. Existing slots are never changed."""
    used, empty = await list_channels(connection, max_channels)
    found = await _find(connection, name, used)
    if found is not None:
        return found, used
    # Index 0 is by convention the Public channel.
    free = [index for index in empty if index > 0 or name == PUBLIC_NAME]
    if not free:
        return Prepared(name, reason="The companion has no free channel."), used
    command = p.set_channel(free[0], name, channel_key(name))
    answer = await connection.command(command, p.RESP_CODE_OK)
    if answer[0] == p.RESP_CODE_OK:
        used, _ = await list_channels(connection, max_channels)
        found = await _find(connection, name, used)
        if found is not None:
            log.info("Added the channel %s to the companion", name)
            return found, used
    return Prepared(name, reason="The companion did not accept the channel."), used


async def apply_path_hash_mode(connection: Connection, mode: int) -> None:
    answer = await connection.command(p.set_path_hash_mode(mode), p.RESP_CODE_OK)
    if answer[0] != p.RESP_CODE_OK:
        log.warning("The companion did not accept path hash mode %d", mode)
