"""Warnings from WxAlerts, as they arrive on the account's alert topics. See docs/contract.md."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime

from .compose import HAZARDS, compose, threat_level
from .events import AlertEvent, parse_event
from .link import Link, alerts_topic

log = logging.getLogger(__name__)

SIGN_IN = "Sign in to receive warnings."
NO_TOPIC = "WxAlerts has not given this Repeater a warning feed. Sign out, then sign in again."


def _time(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("a time is missing")
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("a time has no zone")
    return moment


def event_from_alert(payload: bytes) -> AlertEvent | None:
    """One alert message as an event, or None when there is nothing to do with it."""
    data = json.loads(payload)
    if not isinstance(data, dict) or data.get("v") != 2:
        raise ValueError("not a version 2 alert message")
    ended = data.get("status") != "active"
    level = threat_level(data.get("threat"))
    # A higher threat is news now, however long ago the warning was first issued.
    issued = _time(data.get("published_at" if level else "issued_at"))
    ends = _time(data.get("ends") or data.get("expires") or data.get("published_at"))
    text = ""
    if not ended:
        first = data.get("issued_at")
        text = compose(data, None if first is None else _time(first), ends)
        if text is None:
            if data.get("significance") == "W" and data.get("phenomena") in HAZARDS:
                log.warning("No message could be written for warning %s", data.get("id"))
            return None
    return parse_event(
        {
            "alert_id": data.get("id"),
            "kind": "cancel" if ended else "new",
            "revision": level,
            "event_type": f"{data.get('phenomena')}.{data.get('significance')}",
            "mesh_text": text,
            "issued_at": issued.timestamp(),
            "expires_at": ends.timestamp(),
        }
    )


class LiveFeed:
    source = "live"

    def __init__(self):
        self.link: Link | None = None
        self._on_event = None

    @property
    def state(self) -> str:
        state = "off" if self.link is None else self.link.state
        if state == "connected" and alerts_topic(self.link.login) is None:
            return "disconnected"
        return "not_configured" if state == "off" else state

    @property
    def detail(self) -> str:
        if self.state == "not_configured":
            return SIGN_IN
        if self.link.state == "connected" and self.state == "disconnected":
            return NO_TOPIC
        return self.link.detail

    def receive(self, payload: bytes) -> None:
        if self._on_event is None:
            return
        try:
            event = event_from_alert(payload)
        except (ValueError, OverflowError, RecursionError) as error:
            log.warning("A warning message was not understood: %s", error)
            return
        if event is not None:
            self._on_event(event)

    async def run(self, on_event) -> None:
        self._on_event = on_event
        await asyncio.Event().wait()
