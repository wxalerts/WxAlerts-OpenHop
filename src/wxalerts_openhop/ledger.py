"""What has already been handled (persisted) and heard on the mesh (in memory)."""

from __future__ import annotations

import json
import logging
import math
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

from .fileio import write_json_atomic
from .text import normalise

log = logging.getLogger(__name__)

MAX_ENTRIES = 2000
KEEP_AFTER_EXPIRY = 3600.0
SEND_WINDOW = 3600.0


class SentLedger:
    def __init__(self, path: str | Path, clock: Callable[[], float]):
        self._path = Path(path)
        self._clock = clock
        # alert id to (highest revision handled, when to forget it)
        self._handled: dict[str, tuple[int, float]] = {}
        self._sends: list[float] = []
        self.last_test_request_id: str | None = None
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            handled = {
                str(key): (int(revision), float(expiry))
                for key, (revision, expiry) in data["handled"].items()
                if math.isfinite(float(expiry))
            }
            sends = [float(at) for at in data.get("sends", []) if math.isfinite(float(at))]
            last = data.get("last_test_request_id")
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            log.warning("%s is unreadable, starting with an empty record", self._path.name)
            return
        self._handled = handled
        self._sends = sends
        self.last_test_request_id = last if isinstance(last, str) else None
        self._prune()

    def _prune(self) -> None:
        now = self._clock()
        live = {key: entry for key, entry in self._handled.items() if entry[1] > now}
        if len(live) > MAX_ENTRIES:
            keep = sorted(live.items(), key=lambda item: item[1][1])[-MAX_ENTRIES:]
            live = dict(keep)
        self._handled = live
        self._sends = [at for at in self._sends if now - SEND_WINDOW < at <= now]

    def _save(self) -> bool:
        data = {
            "handled": self._handled,
            "sends": self._sends,
            "last_test_request_id": self.last_test_request_id,
        }
        try:
            write_json_atomic(self._path, data)
        except (OSError, ValueError) as exc:
            log.error("Could not save %s: %s", self._path.name, exc)
            return False
        return True

    def is_handled(self, alert_id: str, revision: int) -> bool:
        """True for this revision and every earlier one, so an old copy is never sent late."""
        self._prune()
        entry = self._handled.get(alert_id)
        return entry is not None and entry[0] >= revision

    def mark_handled(self, alert_id: str, revision: int, expires_at: float) -> bool:
        """Returns False when the record could not be saved."""
        # An already expired alert is still remembered for a while.
        expiry = max(expires_at, self._clock()) + KEEP_AFTER_EXPIRY
        previous = self._handled.get(alert_id, (revision, expiry))
        self._handled[alert_id] = (max(revision, previous[0]), max(expiry, previous[1]))
        self._prune()
        return self._save()

    def record_send(self) -> None:
        """Remember a send so a restart does not reopen the hourly limit."""
        self._sends.append(self._clock())
        self._prune()
        self._save()

    def send_ages(self) -> list[float]:
        """Seconds since each send of the last hour, oldest first."""
        self._prune()
        now = self._clock()
        return sorted((now - at for at in self._sends), reverse=True)

    def set_last_test_request_id(self, request_id: str) -> bool:
        self.last_test_request_id = request_id
        return self._save()


class HeardCache:
    def __init__(self, clock: Callable[[], float], ttl: float = 1800, max_entries: int = 200):
        self._clock = clock
        self._ttl = ttl
        self._max = max_entries
        self._heard: OrderedDict[tuple[int, str], float] = OrderedDict()

    def add(self, channel_index: int, body: str) -> None:
        key = (channel_index, normalise(body))
        self._heard[key] = self._clock()
        self._heard.move_to_end(key)
        while len(self._heard) > self._max:
            self._heard.popitem(last=False)

    def heard(self, channel_index: int, body: str) -> bool:
        at = self._heard.get((channel_index, normalise(body)))
        return at is not None and self._clock() - at < self._ttl
