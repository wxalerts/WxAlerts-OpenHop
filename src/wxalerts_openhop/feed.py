"""Where alert events come from."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Protocol

from .events import SEND_KINDS, AlertEvent, parse_event
from .narrative import TEST_MARKERS, is_marked_test

log = logging.getLogger(__name__)

DEV_FEED_ENV = "WXALERTS_OPENHOP_DEV_FEED"
MAX_READ_BYTES = 65536

EventCallback = Callable[[AlertEvent], None]


class Feed(Protocol):
    source: str
    state: str
    detail: str

    async def run(self, on_event: EventCallback) -> None: ...


class NullFeed:
    source = "none"
    state = "not_configured"
    detail = "Account sign-in is not available in this version."

    async def run(self, on_event: EventCallback) -> None:
        await asyncio.Event().wait()


class DevFileFeed:
    """Developers only: tails a JSON lines file."""

    source = "developer"
    state = "connected"
    detail = "Developer file feed."

    def __init__(self, path: str | Path, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self._path = Path(path)
        self._sleep = sleep
        self._offset = 0
        self._partial = b""

    def seek_end(self) -> None:
        self._partial = b""
        try:
            self._offset = self._path.stat().st_size
        except OSError:
            self._offset = 0

    def poll(self) -> list[AlertEvent]:
        try:
            size = self._path.stat().st_size
            if size < self._offset:
                self._offset, self._partial = 0, b""
            with self._path.open("rb") as source:
                source.seek(self._offset)
                chunk = source.read(MAX_READ_BYTES)
        except OSError:
            return []
        self._offset += len(chunk)
        *lines, self._partial = (self._partial + chunk).split(b"\n")
        if len(self._partial) > MAX_READ_BYTES:
            log.warning("Developer feed: line too long, skipped")
            self._partial = b""
        events = []
        for line in lines:
            if not line.strip():
                continue
            try:
                event = parse_event(json.loads(line.decode("utf-8")))
            except (ValueError, RecursionError) as exc:
                log.warning("Developer feed: bad line skipped: %s", exc)
                continue
            if event.kind in SEND_KINDS and not is_marked_test(event.mesh_text):
                log.warning(
                    "Developer feed: line skipped, the text must start with %r", TEST_MARKERS[1]
                )
                continue
            events.append(event)
        return events

    async def run(self, on_event: EventCallback) -> None:
        self.seek_end()
        while True:
            await self._sleep(1.0)
            for event in self.poll():
                on_event(event)


def make_feed(environ: Mapping[str, str]) -> Feed:
    path = environ.get(DEV_FEED_ENV)
    return DevFileFeed(path) if path else NullFeed()
