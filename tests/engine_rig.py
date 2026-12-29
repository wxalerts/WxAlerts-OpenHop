"""Engine with fake time and a fake sender."""

from __future__ import annotations

import asyncio

from wxalerts_openhop.channels import Prepared
from wxalerts_openhop.config import Config
from wxalerts_openhop.engine import Engine
from wxalerts_openhop.events import AlertEvent
from wxalerts_openhop.ledger import HeardCache, SentLedger
from wxalerts_openhop.limiter import SendLimiter
from wxalerts_openhop.status import StatusRecorder


class FakeSender:
    def __init__(self):
        self.state = "connected"
        self.node_name = "WxAlerts"
        self.prepared = Prepared("#alerts", 1)
        self.sent: list[tuple[int, str]] = []
        self.result = True

    async def send_channel_text(self, index, text):
        self.sent.append((index, text))
        return self.result


class Rig:
    def __init__(self, tmp_path, clock, **settings):
        self.clock = clock
        self.sender = FakeSender()
        self.sleeps: list[float] = []
        self.held = False
        self.release = asyncio.Event()
        values = {"transmit_enabled": True, "channel_name": "#alerts", **settings}
        self.config = Config(**values)
        self.limiter = SendLimiter(
            self.config.max_sends_per_hour, self.config.min_seconds_between_sends, clock
        )
        self.status = StatusRecorder(tmp_path / "runtime.json", clock)
        self.ledger = SentLedger(tmp_path / "state.json", clock)
        self.engine = Engine(
            self.config,
            [],
            self.sender,
            self.limiter,
            self.ledger,
            HeardCache(clock),
            self.status,
            clock,
            lambda: 0.5,
            self.sleep,
        )

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        if self.held:
            await self.release.wait()
        self.clock.now += seconds

    def event(self, alert_id="a1", kind="new", revision=0, text=None, **changes):
        values = {
            "event_type": "TO.W",
            "issued_at": self.clock.now,
            "expires_at": self.clock.now + 1800,
            **changes,
        }
        text = f"NWS warning {alert_id} r{revision}." if text is None else text
        return AlertEvent(alert_id, kind, revision, mesh_text=text, **values)

    async def settle(self):
        for _ in range(200):
            await asyncio.sleep(0)

    async def finish(self):
        self.held = False
        self.release.set()
        await self.settle()

    def outcomes(self):
        """Oldest first, as (alert_id, outcome)."""
        return [(e["alert_id"], e["outcome"]) for e in reversed(self.status.history)]
