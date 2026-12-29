"""Checks a warning narrative before it is relayed. See docs/mesh-narratives.md."""

from __future__ import annotations

import re

from .text import MESH_TEXT_MAX_BYTES, utf8_len

# Text that starts with one of these is a test or a demonstration, never a warning.
TEST_MARKERS = ("TEST ONLY: ", "DEMO ONLY: ")

_AUTHORITY = re.compile(r"\bNWS\b|\bNational Weather Service\b")
_WEB_ADDRESS = re.compile(r"https?://|\bwww\.|\b[\w-]+\.(?:com|org|gov|net|io)\b", re.IGNORECASE)
_WARNING_CODE = re.compile(r"/[OTEX]\.[A-Z]{3}\.|\b[A-Z]{2}\.[WAYSFON]\b")


def is_marked_test(text: str) -> bool:
    return text.startswith(TEST_MARKERS)


def check(text: str) -> tuple[str, str] | None:
    """The outcome and reason a narrative is not relayed, or None when it may be."""
    size = utf8_len(text)
    if size > MESH_TEXT_MAX_BYTES:
        return "too_long", f"The text is {size} bytes and the limit is {MESH_TEXT_MAX_BYTES}."
    reason = None
    body = text.rstrip()
    # A test or demonstration does not speak for the National Weather Service.
    if not is_marked_test(text) and not _AUTHORITY.search(text):
        reason = "It does not name the National Weather Service."
    elif not body.endswith((".", "!")) or body.endswith(".."):
        reason = "It does not end in a complete sentence."
    elif _WEB_ADDRESS.search(text):
        reason = "It contains a web address."
    elif _WARNING_CODE.search(text):
        reason = "It contains a warning code."
    return ("rejected", reason) if reason else None
