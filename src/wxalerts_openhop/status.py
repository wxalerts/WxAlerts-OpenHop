"""runtime.json writer. See docs/contract.md."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from pathlib import Path

from .fileio import write_json_atomic

log = logging.getLogger(__name__)

MAX_HISTORY = 50
HEARTBEAT_SECONDS = 14.0  # plus the write gap, stays inside 15 s
MIN_WRITE_GAP = 0.3


class StatusRecorder:
    def __init__(
        self,
        path: str | Path,
        clock: Callable[[], float],
        heartbeat: float = HEARTBEAT_SECONDS,
        min_gap: float = MIN_WRITE_GAP,
    ):
        self._path = Path(path)
        self._clock = clock
        self._heartbeat = heartbeat
        self._min_gap = min_gap
        self._dirty = asyncio.Event()
        self.history: deque[dict] = deque(maxlen=MAX_HISTORY)
        # Returns the companion, feed, transmit and config_errors sections.
        self.snapshot: Callable[[], dict] = dict

    def add_history(
        self,
        *,
        kind: str,
        alert_id: str,
        event_type: str,
        text: str,
        outcome: str,
        detail: str = "",
        request_id: str | None = None,
    ) -> None:
        self.history.appendleft(
            {
                "at": self._clock(),
                "kind": kind,
                "alert_id": alert_id,
                "event_type": event_type,
                "text": text,
                "outcome": outcome,
                "detail": detail,
                "request_id": request_id,
            }
        )
        self.request_write()

    def request_write(self) -> None:
        self._dirty.set()

    def write_now(self) -> None:
        from . import __version__

        data = {"version": __version__, "updated_at": self._clock(), **self.snapshot()}
        data["history"] = list(self.history)
        try:
            write_json_atomic(self._path, data)
        except (OSError, ValueError) as exc:
            log.error("Could not write %s: %s", self._path.name, exc)

    async def run(self) -> None:
        while True:
            self._dirty.clear()
            self.write_now()
            await asyncio.sleep(self._min_gap)
            try:
                await asyncio.wait_for(self._dirty.wait(), self._heartbeat)
            except asyncio.TimeoutError:
                pass
