"""Decides what is sent, and when. Nothing is retried."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

from .channels import Prepared
from .config import Config
from .events import RADIO_TEST, SEND_KINDS, AlertEvent
from .ledger import HeardCache, SentLedger
from .limiter import SendLimiter
from .narrative import check
from .status import StatusRecorder
from .text import MAX_NODE_NAME_BYTES, fits, message_body, text_budget, utf8_len

log = logging.getLogger(__name__)

TEST_TEXT = (
    "TEST ONLY: WxAlerts is testing mesh warning delivery. "
    "No weather emergency is being reported by this message."
)
MAX_WAITING = 32
COMPANION_WAIT_SECONDS = 1.0


class Sender(Protocol):
    state: str
    node_name: str | None
    prepared: Prepared | None

    async def send_channel_text(self, index: int, text: str) -> bool: ...


@dataclass(eq=False)
class Pending:
    kind: str
    text: str
    issued_at: float
    expires_at: float
    alert_id: str = ""
    event_type: str = ""
    revision: int = 0
    request_id: str | None = None
    gone: asyncio.Event = field(default_factory=asyncio.Event)


class Engine:
    def __init__(
        self,
        config: Config,
        errors: list[str],
        sender: Sender,
        limiter: SendLimiter,
        ledger: SentLedger,
        heard: HeardCache,
        status: StatusRecorder,
        clock: Callable[[], float],
        rng: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.config = config
        self.errors = list(errors)
        self.sender = sender
        self._limiter = limiter
        self._ledger = ledger
        self._heard = heard
        self._status = status
        self._clock = clock
        self._rng = rng
        self._sleep = sleep
        self.waiting: list[Pending] = []
        self.worker: asyncio.Task | None = None
        self._stopped = False

    # Inputs

    def handle(self, event: AlertEvent) -> None:
        if self._stopped:
            return
        if event.kind == RADIO_TEST:
            wanted = self.config.relay_nws_tests
        elif event.kind in SEND_KINDS:
            wanted = event.event_type in self.config.event_types
        else:
            for item in [w for w in self.waiting if w.alert_id == event.alert_id]:
                self._remove(item)
            return
        if not wanted:
            return
        if self._ledger.is_handled(event.alert_id, event.revision):
            return
        # Already handled at a lower level, so this one reports a higher threat.
        kind = "upgrade" if self._ledger.is_handled(event.alert_id, 0) else event.kind
        saved = self._ledger.mark_handled(event.alert_id, event.revision, event.expires_at)
        older = next((w for w in self.waiting if w.alert_id == event.alert_id), None)
        if older is not None and older.revision >= event.revision:
            return
        position = None
        if older is not None:
            position = self.waiting.index(older)
            self._remove(older)
        item = Pending(
            kind=kind,
            text=event.mesh_text,
            issued_at=event.issued_at,
            expires_at=event.expires_at,
            alert_id=event.alert_id,
            event_type=event.event_type,
            revision=event.revision,
        )
        if not saved:
            self._finish(item, "failed", "Could not save the send record.")
        elif refused := check(item.text):
            self._finish(item, *refused)
        elif self._is_stale(item):
            self._finish(item, "stale", "Too old or already expired.")
        else:
            self._admit(item, position)

    def request_test(self, request_id: str) -> None:
        if self._stopped or request_id == self._ledger.last_test_request_id:
            return
        saved = self._ledger.set_last_test_request_id(request_id)
        now = self._clock()
        item = Pending(
            kind="test",
            text=TEST_TEXT,
            issued_at=now,
            expires_at=now + self.config.stale_after_seconds,
            request_id=request_id,
        )
        if not saved:
            self._finish(item, "failed", "Could not save the send record.")
        else:
            self._admit(item, None)

    def on_channel_message(self, index: int, text: str, backlog: bool) -> None:
        self._heard.add(index, message_body(text))

    def reconfigure(self, config: Config, errors: list[str]) -> None:
        moved = config.channel_name != self.config.channel_name
        self.config = config
        self.errors = list(errors)
        reason = self._hard_block()
        if config.transmit_enabled and reason is None and not moved:
            return
        if not config.transmit_enabled:
            detail = "Transmission was turned off."
        else:
            detail = "The channel was changed." if moved else reason
        for item in list(self.waiting):
            self._remove(item)
            self._finish(item, "transmit_off", detail or "")

    async def stop(self) -> None:
        self._stopped = True
        for item in list(self.waiting):
            self._remove(item)
        if self.worker is not None:
            self.worker.cancel()
            await asyncio.wait([self.worker])
            self.worker = None

    # State

    @property
    def channel_index(self) -> int | None:
        """Where the chosen channel is on the companion, once prepared."""
        prepared = self.sender.prepared
        if prepared is None or prepared.name != self.config.channel_name or prepared.reason:
            return None
        return prepared.index

    def blocked_reason(self) -> str | None:
        """Why nothing can be sent right now, for the status page."""
        reason = self._hard_block()
        if reason is None and self.sender.state == "connected" and not self._ready():
            return "The channel is being set up."
        return reason

    def _hard_block(self) -> str | None:
        """A reason that waiting will not fix."""
        if self.errors:
            return "The settings have errors."
        channel = self.config.channel_name
        if channel is None:
            return "No channel is chosen."
        name = self.sender.node_name
        if name is not None and utf8_len(name) > MAX_NODE_NAME_BYTES:
            return f"The companion name is longer than {MAX_NODE_NAME_BYTES} bytes."
        prepared = self.sender.prepared
        if self.sender.state == "connected" and prepared is not None and prepared.name == channel:
            return prepared.reason
        return None

    def _ready(self) -> bool:
        return self.sender.state == "connected" and self.channel_index is not None

    def _is_stale(self, item: Pending) -> bool:
        now = self._clock()
        return now - item.issued_at > self.config.stale_after_seconds or item.expires_at <= now

    def _was_heard(self, item: Pending) -> bool:
        # A test is always the operator's own request, whatever others sent.
        index = self.channel_index
        if item.kind == "test" or index is None:
            return False
        return self._heard.heard(index, item.text)

    def _too_long(self, item: Pending) -> str | None:
        if self.sender.node_name is None:
            return None
        budget = text_budget(self.sender.node_name)
        if fits(item.text, budget):
            return None
        return f"The text is {utf8_len(item.text)} bytes and the limit is {budget}."

    # Queue

    def _finish(self, item: Pending, outcome: str, detail: str = "") -> None:
        log.info("%s %s: %s", item.kind, item.alert_id or item.request_id, outcome)
        self._status.add_history(
            kind=item.kind,
            alert_id=item.alert_id,
            event_type=item.event_type,
            text=item.text,
            outcome=outcome,
            detail=detail,
            request_id=item.request_id,
        )

    def _remove(self, item: Pending) -> None:
        if item in self.waiting:
            self.waiting.remove(item)
        item.gone.set()

    def _admit(self, item: Pending, position: int | None) -> None:
        if not self.config.transmit_enabled:
            self._finish(item, "dry_run")
        elif reason := self._hard_block():
            self._finish(item, "transmit_off", reason)
        elif detail := self._too_long(item):
            self._finish(item, "too_long", detail)
        elif self._was_heard(item):
            self._finish(item, "heard_on_mesh")
        else:
            if len(self.waiting) >= MAX_WAITING:
                oldest = self.waiting[0]
                self._remove(oldest)
                self._finish(oldest, "failed", "Too many messages were waiting.")
                position = None if position is None else max(0, position - 1)
            self.waiting.insert(len(self.waiting) if position is None else position, item)
            if self.worker is None or self.worker.done():
                self.worker = asyncio.create_task(self._work())

    async def _work(self) -> None:
        while self.waiting:
            item = self.waiting[0]
            try:
                await self._process(item)
            except Exception:
                log.exception("Send processing failed")
                self._remove(item)

    async def _pause(self, item: Pending, seconds: float) -> bool:
        """Wait, unless the item is removed first. True when it is still waiting."""
        tasks = [
            asyncio.ensure_future(self._sleep(seconds)),
            asyncio.ensure_future(item.gone.wait()),
        ]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
        return not item.gone.is_set()

    async def _process(self, item: Pending) -> None:
        if item.kind != "test":
            jitter = self._rng() * self.config.send_jitter_seconds
            if jitter > 0 and not await self._pause(item, jitter):
                return
        while (delay := self._limiter.seconds_until_allowed()) > 0:
            if not await self._pause(item, delay):
                return
        # A reconnect or a channel still being set up is worth a short wait, not a lost warning.
        while (
            self.config.transmit_enabled
            and not self._hard_block()
            and not self._ready()
            and not self._is_stale(item)
        ):
            if not await self._pause(item, COMPANION_WAIT_SECONDS):
                return
        self._remove(item)
        if not self.config.transmit_enabled or self._hard_block():
            reason = self._hard_block() if self.config.transmit_enabled else None
            self._finish(item, "transmit_off", reason or "Transmission was turned off.")
        elif self._is_stale(item):
            self._finish(item, "stale", "Too old or already expired.")
        elif self._was_heard(item):
            self._finish(item, "heard_on_mesh")
        elif detail := self._too_long(item):
            # The companion may have been renamed while this waited.
            self._finish(item, "too_long", detail)
        elif (index := self.channel_index) is None:
            self._finish(item, "failed", "The companion is not connected.")
        else:
            self._limiter.record()
            self._ledger.record_send()
            if await self.sender.send_channel_text(index, item.text):
                self._finish(item, "sent")
            else:
                self._finish(item, "failed", "The companion did not accept the message.")
