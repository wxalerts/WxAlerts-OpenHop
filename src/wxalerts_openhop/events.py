"""Alert events as the feed delivers them."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

EVENT_TYPE_NAMES = {
    "TO.W": "Tornado Warning",
    "SV.W": "Severe Thunderstorm Warning",
    "FF.W": "Flash Flood Warning",
    "EW.W": "Extreme Wind Warning",
    "HU.W": "Hurricane Warning",
    "BZ.W": "Blizzard Warning",
    "IS.W": "Ice Storm Warning",
    "SQ.W": "Snow Squall Warning",
    "TS.W": "Tsunami Warning",
}
DEFAULT_EVENT_TYPES = tuple(EVENT_TYPE_NAMES)

KINDS = ("new", "upgrade", "cancel", "expire")
SEND_KINDS = ("new", "upgrade")
# An NWS weekly radio test from the account's TEST topic. Only the live feed makes one.
RADIO_TEST = "nws_test"

ALERT_ID_RE = re.compile(r"[A-Za-z0-9._:-]{1,64}")
EVENT_TYPE_RE = re.compile(r"[A-Z]{2}\.[A-Z]")


@dataclass(frozen=True)
class AlertEvent:
    alert_id: str
    kind: str
    revision: int
    event_type: str
    mesh_text: str
    issued_at: float
    expires_at: float


def _time(obj: dict, key: str) -> float:
    value = obj.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key} must be a number")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError(f"{key} is out of range") from None
    if not math.isfinite(number):
        raise ValueError(f"{key} must be finite")
    return number


def parse_event(obj: object) -> AlertEvent:
    if not isinstance(obj, dict):
        raise ValueError("event must be a JSON object")
    alert_id = obj.get("alert_id")
    if not isinstance(alert_id, str) or not ALERT_ID_RE.fullmatch(alert_id):
        raise ValueError("alert_id must be 1 to 64 characters of A-Z, a-z, 0-9, . _ : -")
    kind = obj.get("kind")
    if kind not in KINDS:
        raise ValueError("kind must be new, upgrade, cancel or expire")
    revision = obj.get("revision")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ValueError("revision must be an integer of 0 or more")
    event_type = obj.get("event_type")
    if not isinstance(event_type, str) or not EVENT_TYPE_RE.fullmatch(event_type):
        raise ValueError("event_type must look like TO.W")
    mesh_text = obj.get("mesh_text", "")
    if not isinstance(mesh_text, str):
        raise ValueError("mesh_text must be a string")
    if kind in SEND_KINDS:
        if not mesh_text.strip():
            raise ValueError("mesh_text is required for new and upgrade")
        if any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in mesh_text):
            raise ValueError("mesh_text must not contain control characters or newlines")
    return AlertEvent(
        alert_id=alert_id,
        kind=kind,
        revision=revision,
        event_type=event_type,
        mesh_text=mesh_text,
        issued_at=_time(obj, "issued_at"),
        expires_at=_time(obj, "expires_at"),
    )
