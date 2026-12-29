"""Minimum spacing between sends. There is no cap on how many are sent."""

from __future__ import annotations

from collections.abc import Callable


class SendLimiter:
    def __init__(self, min_interval: float, clock: Callable[[], float]):
        self.min_interval = min_interval
        self._clock = clock
        self._last: float | None = None

    def reconfigure(self, min_interval: float) -> None:
        self.min_interval = min_interval

    def seed(self, ages: list[float]) -> None:
        """Start from earlier sends, given as seconds ago."""
        self._last = self._clock() - max(0.0, min(ages)) if ages else None

    def seconds_until_allowed(self) -> float:
        if self._last is None:
            return 0.0
        return max(0.0, self._last + self.min_interval - self._clock())

    def record(self) -> None:
        self._last = self._clock()
