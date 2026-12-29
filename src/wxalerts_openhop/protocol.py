"""MeshCore companion frame codec. The byte layouts are a contract."""

from __future__ import annotations

import asyncio
import hmac
import struct
from dataclasses import dataclass

CLIENT_PREFIX = 0x3C
SERVER_PREFIX = 0x3E
MAX_PAYLOAD = 176
APP_VERSION = 3
APP_NAME = b"WxAlerts"

CMD_APP_START = 1
CMD_SEND_CHANNEL_TXT_MSG = 3
CMD_SYNC_NEXT_MESSAGE = 10
CMD_DEVICE_QUERY = 22
CMD_GET_CHANNEL = 31
CMD_SET_CHANNEL = 32
CMD_SET_PATH_HASH_MODE = 61

RESP_CODE_OK = 0
RESP_CODE_ERR = 1
RESP_CODE_SELF_INFO = 5
RESP_CODE_CONTACT_MSG_RECV = 7
RESP_CODE_CHANNEL_MSG_RECV = 8
RESP_CODE_CURR_TIME = 9
RESP_CODE_NO_MORE_MESSAGES = 10
RESP_CODE_DEVICE_INFO = 13
RESP_CODE_CONTACT_MSG_RECV_V3 = 16
RESP_CODE_CHANNEL_MSG_RECV_V3 = 17
RESP_CODE_CHANNEL_INFO = 18
RESP_CODE_CHANNEL_DATA_RECV = 27
PUSH_CODE_MSG_WAITING = 0x83
FIRST_PUSH_CODE = 0x80

MESSAGE_CODES = (
    RESP_CODE_CONTACT_MSG_RECV,
    RESP_CODE_CHANNEL_MSG_RECV,
    RESP_CODE_CONTACT_MSG_RECV_V3,
    RESP_CODE_CHANNEL_MSG_RECV_V3,
    RESP_CODE_CHANNEL_DATA_RECV,
)

SELF_INFO_NAME_OFFSET = 58
CHANNEL_NAME_SIZE = 32
CHANNEL_KEY_SIZE = 16


class ProtocolError(Exception):
    pass


@dataclass(frozen=True)
class ChannelMessage:
    channel_index: int
    text: str


def encode_frame(payload: bytes, prefix: int = CLIENT_PREFIX) -> bytes:
    if not 0 < len(payload) <= MAX_PAYLOAD:
        raise ProtocolError("payload size out of range")
    return struct.pack("<BH", prefix, len(payload)) + payload


async def read_frame(reader: asyncio.StreamReader) -> bytes:
    """Read one server to client frame and return its payload."""
    prefix, length = struct.unpack("<BH", await reader.readexactly(3))
    if prefix != SERVER_PREFIX:
        raise ProtocolError("bad frame prefix")
    if not 0 < length <= MAX_PAYLOAD:
        raise ProtocolError("bad frame length")
    return await reader.readexactly(length)


def device_query() -> bytes:
    return bytes([CMD_DEVICE_QUERY, APP_VERSION])


def app_start() -> bytes:
    return bytes([CMD_APP_START]) + bytes(7) + APP_NAME


def get_channel(index: int) -> bytes:
    return bytes([CMD_GET_CHANNEL, index])


def set_channel(index: int, name: str, key: bytes) -> bytes:
    encoded = name.encode("utf-8")
    if len(encoded) > CHANNEL_NAME_SIZE or len(key) != CHANNEL_KEY_SIZE:
        raise ProtocolError("bad channel definition")
    padded = encoded.ljust(CHANNEL_NAME_SIZE, b"\0")
    return bytes([CMD_SET_CHANNEL, index]) + padded + key


def set_path_hash_mode(mode: int) -> bytes:
    return bytes([CMD_SET_PATH_HASH_MODE, 0, mode])


def sync_next_message() -> bytes:
    return bytes([CMD_SYNC_NEXT_MESSAGE])


def send_channel_text(index: int, timestamp: int, text: str) -> bytes:
    header = struct.pack("<BBBI", CMD_SEND_CHANNEL_TXT_MSG, 0, index, timestamp & 0xFFFFFFFF)
    return header + text.encode("utf-8")


def parse_max_channels(payload: bytes) -> int:
    if len(payload) < 4 or payload[0] != RESP_CODE_DEVICE_INFO:
        raise ProtocolError("bad device info")
    return payload[3]


def parse_node_name(payload: bytes) -> str:
    if len(payload) < SELF_INFO_NAME_OFFSET or payload[0] != RESP_CODE_SELF_INFO:
        raise ProtocolError("bad self info")
    return payload[SELF_INFO_NAME_OFFSET:].decode("utf-8", "replace").rstrip("\0")


def parse_channel_name(payload: bytes, index: int) -> str:
    """Name of the slot, empty when unused."""
    if len(payload) < 34 or payload[0] != RESP_CODE_CHANNEL_INFO or payload[1] != index:
        raise ProtocolError("bad channel info")
    return payload[2:34].split(b"\0", 1)[0].decode("utf-8", "replace")


def channel_has_key(payload: bytes, index: int, key: bytes) -> bool:
    """Compares the slot's secret in place, so it is never copied out of the frame."""
    parse_channel_name(payload, index)
    secret = memoryview(payload)[34 : 34 + CHANNEL_KEY_SIZE]
    return hmac.compare_digest(secret, key)


def parse_channel_message(payload: bytes) -> ChannelMessage | None:
    """None for message frames that are not channel text."""
    if payload[0] == RESP_CODE_CHANNEL_MSG_RECV_V3:
        index_at, text_at = 4, 11
    elif payload[0] == RESP_CODE_CHANNEL_MSG_RECV:
        index_at, text_at = 1, 8
    else:
        return None
    if len(payload) < text_at:
        return None
    text = payload[text_at:].decode("utf-8", "replace").rstrip("\0")
    return ChannelMessage(payload[index_at], text)
