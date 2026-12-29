"""Size and comparison rules for channel messages."""

from __future__ import annotations

# The mesh caps "<node name>: <text>" at this many UTF-8 bytes and cuts silently.
MAX_CHANNEL_CONTENT_BYTES = 160
MESH_TEXT_MAX_BYTES = 136
MAX_NODE_NAME_BYTES = 22

_TRAILING = "\0 \t\r\n"


def utf8_len(value: str) -> int:
    return len(value.encode("utf-8", "replace"))


def text_budget(node_name: str) -> int:
    return max(0, MAX_CHANNEL_CONTENT_BYTES - utf8_len(node_name) - 2)


def fits(text: str, budget: int) -> bool:
    return utf8_len(text) <= budget


def normalise(text: str) -> str:
    return text.rstrip(_TRAILING)


def message_body(received_text: str) -> str:
    _, separator, body = received_text.partition(": ")
    return normalise(body if separator else received_text)


def same_text(a: str, b: str) -> bool:
    return normalise(a) == normalise(b)
