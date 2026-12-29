"""Hourly cap and minimum spacing for sends."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable

WINDOW_SECONDS = 3600.0


class SendLimiter:
    def __init__(self, max_per_hour: int, min_interval: float, clock: Callable[[], float]):
        self.max_per_hour = max_per_hour
        self.min_interval = min_interval
        self._clock = clock
        self._sends: deque[float] = deque()

    def reconfigure(self, max_per_hour: int, min_interval: float) -> None:
        self.max_per_hour = max_per_hour
        self.min_interval = min_interval

    def seed(self, ages: list[float]) -> None:
        """Start from earlier sends, given as seconds ago."""
        now = self._clock()
        self._sends = deque(sorted(now - max(0.0, age) for age in ages))

    def _prune(self) -> float:
        now = self._clock()
        while self._sends and self._sends[0] <= now - WINDOW_SECONDS:
            self._sends.popleft()
        return now

    def seconds_until_allowed(self) -> float | None:
        """0 if a send is allowed now, None if the hourly cap blocks it."""
        now = self._prune()
        if len(self._sends) >= self.max_per_hour:
            return None
        if not self._sends:
            return 0.0
        return max(0.0, self._sends[-1] + self.min_interval - now)

    def record(self) -> None:
        self._sends.append(self._prune())

    def count_last_hour(self) -> int:
        self._prune()
        return len(self._sends)
