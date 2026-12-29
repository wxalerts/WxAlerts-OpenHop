"""Wires the parts together and applies config changes while running."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from .account import Account
from .companion import CompanionClient
from .config import Config, load_config
from .engine import Engine
from .feed import make_feed
from .ledger import HeardCache, SentLedger
from .limiter import SendLimiter
from .link import Link, PahoSession, Session
from .livefeed import LiveFeed
from .status import StatusRecorder
from .text import MESH_TEXT_MAX_BYTES, text_budget
from .wxapi import WxApi

log = logging.getLogger(__name__)

POLL_SECONDS = 2.0


class App:
    def __init__(
        self,
        data_dir: Path,
        environ: Mapping[str, str],
        poll_seconds: float = POLL_SECONDS,
        api: WxApi | None = None,
        session: Callable[..., Session] = PahoSession,
    ):
        data_dir.mkdir(parents=True, exist_ok=True)
        self._config_path = data_dir / "config.json"
        self._poll_seconds = poll_seconds
        self._signature = self._stat_config()
        config, errors = load_config(self._config_path)
        self._apply_log_level(config, errors)
        self.feed = make_feed(environ)
        self.status = StatusRecorder(data_dir / "runtime.json", time.time)
        self.status.snapshot = self.snapshot
        self.account = Account(data_dir / "account.json", api or WxApi(), self._on_account)
        live = self.feed if isinstance(self.feed, LiveFeed) else None
        self.link = Link(
            lambda: self.account.login,
            self.account.check_soon,
            self.status.request_write,
            session,
            on_alert=live.receive if live else None,
        )
        if live:
            live.link = self.link
        # Monotonic, so a wall clock jump cannot shorten the spacing.
        self.limiter = SendLimiter(config.min_seconds_between_sends, time.monotonic)
        ledger = SentLedger(data_dir / "state.json", time.time)
        self.limiter.seed(ledger.send_ages())
        self.client = self._make_client(config)
        self.engine = Engine(
            config,
            errors,
            self.client,
            self.limiter,
            ledger,
            HeardCache(time.monotonic),
            self.status,
            time.time,
            random.random,
        )
        self._client_task: asyncio.Task | None = None
        self._logged_state: tuple[str, str | None] | None = None

    def _make_client(self, config: Config) -> CompanionClient:
        return CompanionClient(
            config.companion_host,
            config.companion_port,
            lambda index, text, backlog: self.engine.on_channel_message(index, text, backlog),
            self._on_companion_state,
            channel_name=config.channel_name,
            path_hash_mode=config.path_hash_mode,
        )

    def _on_account(self) -> None:
        self.link.refresh()
        self.status.request_write()

    def _on_companion_state(self) -> None:
        client = self.engine.sender
        state = (client.state, client.last_error)
        # A retry passes through "connecting" each time; only log real changes.
        if client.state != "connecting" and state != self._logged_state:
            self._logged_state = state
            log.info("Companion %s %s", client.state, client.last_error or "")
        self.status.request_write()

    def _apply_log_level(self, config: Config, errors: list[str]) -> None:
        logging.getLogger().setLevel(config.log_level)
        for error in errors:
            log.warning("Settings: %s", error)

    def _stat_config(self) -> tuple[int, int] | None:
        try:
            info = self._config_path.stat()
        except OSError:
            return None
        return info.st_mtime_ns, info.st_size

    def snapshot(self) -> dict:
        engine, client = self.engine, self.engine.sender
        config = engine.config
        name = client.node_name
        return {
            "companion": {
                "state": client.state,
                "host": config.companion_host,
                "port": config.companion_port,
                "node_name": name,
                "last_error": client.last_error,
                "channels": [{"index": i, "name": n} for i, n in client.channels],
            },
            "account": self.account.snapshot(),
            "connection": self.link.snapshot(),
            "feed": {
                "source": self.feed.source,
                "state": self.feed.state,
                "detail": self.feed.detail,
            },
            "transmit": {
                "enabled": config.transmit_enabled,
                "warning_types_enabled": len(config.event_types),
                "blocked_reason": engine.blocked_reason() if config.transmit_enabled else None,
                "channel_name": config.channel_name,
                "channel_index": engine.channel_index,
                "text_budget_bytes": MESH_TEXT_MAX_BYTES if name is None else text_budget(name),
            },
            "config_errors": engine.errors,
        }

    async def reload_if_changed(self) -> None:
        signature = self._stat_config()
        if signature == self._signature:
            return
        self._signature = signature
        config, errors = load_config(self._config_path)
        old = self.engine.config
        self._apply_log_level(config, errors)
        log.info("Settings changed")
        self.limiter.reconfigure(config.min_seconds_between_sends)
        moved = (config.companion_host, config.companion_port) != (
            old.companion_host,
            old.companion_port,
        )
        if not moved:
            self.client.configure(config.channel_name, config.path_hash_mode)
        self.engine.reconfigure(config, errors)
        if moved:
            await self.client.close()
            self.client = self._make_client(config)
            self.engine.sender = self.client
            self._client_task = asyncio.create_task(self.client.run())
        self._handle_requests(config)
        self.status.request_write()

    def _handle_requests(self, config: Config) -> None:
        self.account.submit(config.account_request)
        if config.test_request_id is not None:
            self.engine.request_test(config.test_request_id)

    async def run(self, stop: asyncio.Event) -> None:
        self._client_task = asyncio.create_task(self.client.run())
        tasks = [
            asyncio.create_task(self.feed.run(self.engine.handle)),
            asyncio.create_task(self.status.run()),
            asyncio.create_task(self.account.run()),
            asyncio.create_task(self.link.run()),
        ]
        stopping = asyncio.create_task(stop.wait())
        try:
            self._handle_requests(self.engine.config)
            while not stop.is_set():
                await asyncio.wait([stopping], timeout=self._poll_seconds)
                if stop.is_set():
                    break
                for task in [*tasks, self._client_task]:
                    if task.done():
                        task.result()
                        raise RuntimeError("A service task ended unexpectedly")
                await self.reload_if_changed()
        finally:
            stopping.cancel()
            await self.engine.stop()
            for task in tasks:
                task.cancel()
            await self.client.close()
            await asyncio.wait([stopping, self._client_task, *tasks])
            self.status.write_now()
