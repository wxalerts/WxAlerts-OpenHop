"""Companion client: handshake, channel list, send, receive, reconnect."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from . import protocol as p
from .connection import Connection

log = logging.getLogger(__name__)

MAX_LISTED_CHANNELS = 40
MAX_DRAIN = 500
MAX_BACKOFF = 60.0
CHANNEL_REFRESH_SECONDS = 60.0

MessageCallback = Callable[[int, str, bool], None]


class CompanionClient:
    def __init__(
        self,
        host: str,
        port: int,
        on_channel_message: MessageCallback,
        on_state_change: Callable[[], None],
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        command_timeout: float = 10.0,
        connect_timeout: float = 5.0,
        channel_refresh: float = CHANNEL_REFRESH_SECONDS,
    ):
        self.host = host
        self.port = port
        self.state = "connecting"
        self.node_name: str | None = None
        self.channels: list[tuple[int, str]] = []
        self.last_error: str | None = None
        self._on_message = on_channel_message
        self._on_state = on_state_change
        self._clock = clock
        self._sleep = sleep
        self._command_timeout = command_timeout
        self._connect_timeout = connect_timeout
        self._channel_refresh = channel_refresh
        self._max_channels = 0
        self._connection: Connection | None = None
        self._task: asyncio.Task | None = None
        self._closed = False
        self._backoff = 1.0

    def _set_state(self, state: str, error: str | None) -> None:
        if (state, error) == (self.state, self.last_error):
            return
        self.state, self.last_error = state, error
        self._on_state()

    async def run(self) -> None:
        self._task = asyncio.current_task()
        while not self._closed:
            self._set_state("connecting", self.last_error)
            error = await self._session()
            if self._closed:
                break
            self.node_name, self.channels = None, []
            self._set_state("disconnected", error)
            await self._sleep(self._backoff)
            self._backoff = min(self._backoff * 2, MAX_BACKOFF)

    async def _session(self) -> str:
        """One connection from start to loss. Returns why it ended."""
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self._connect_timeout
            )
        except (OSError, asyncio.TimeoutError, ValueError):
            return "Could not connect to the companion."
        connection = Connection(reader, writer, self._command_timeout)
        try:
            await self._handshake(connection)
            # Messages queued before we connected are history.
            await self._drain(connection, backlog=True)
            self._connection = connection
            self._backoff = 1.0
            self._set_state("connected", None)
            await self._serve(connection)
        except (p.ProtocolError, ConnectionError) as exc:
            return connection.error or str(exc)
        finally:
            self._connection = None
            await connection.close()

    async def _handshake(self, connection: Connection) -> None:
        answer = await connection.command(p.device_query(), p.RESP_CODE_DEVICE_INFO)
        self._max_channels = min(p.parse_max_channels(answer), MAX_LISTED_CHANNELS)
        answer = await connection.command(p.app_start(), p.RESP_CODE_SELF_INFO)
        node_name = p.parse_node_name(answer)
        self.node_name, self.channels = node_name, await self._list_channels(connection)

    async def _list_channels(self, connection: Connection) -> list[tuple[int, str]]:
        channels = []
        for index in range(self._max_channels):
            answer = await connection.command(p.get_channel(index), p.RESP_CODE_CHANNEL_INFO)
            if answer[0] == p.RESP_CODE_ERR:
                continue
            name = p.parse_channel_name(answer, index)
            if name:
                channels.append((index, name))
        return channels

    async def _serve(self, connection: Connection) -> None:
        closed = asyncio.ensure_future(connection.closed.wait())
        waiting = None
        try:
            while True:
                waiting = asyncio.ensure_future(connection.message_waiting.wait())
                done, _ = await asyncio.wait(
                    [closed, waiting],
                    timeout=self._channel_refresh,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                waiting.cancel()
                if connection.closed.is_set():
                    raise ConnectionError(connection.error)
                if done:
                    await self._drain(connection, backlog=False)
                    continue
                # Channels can be added or removed on the companion while we run.
                channels = await self._list_channels(connection)
                if channels != self.channels:
                    self.channels = channels
                    self._on_state()
        finally:
            closed.cancel()
            if waiting is not None:
                waiting.cancel()

    async def _drain(self, connection: Connection, backlog: bool) -> None:
        connection.message_waiting.clear()
        for _ in range(MAX_DRAIN):
            answer = await connection.command(
                p.sync_next_message(), p.RESP_CODE_NO_MORE_MESSAGES, *p.MESSAGE_CODES
            )
            if answer[0] in (p.RESP_CODE_NO_MORE_MESSAGES, p.RESP_CODE_ERR):
                return
            message = p.parse_channel_message(answer)
            if message is not None:
                self._on_message(message.channel_index, message.text, backlog)
        connection.abort("The companion message queue did not end.")

    async def send_channel_text(self, index: int, text: str) -> bool:
        connection = self._connection
        if connection is None or self.state != "connected":
            return False
        try:
            payload = p.send_channel_text(index, int(self._clock()), text)
            answer = await connection.command(payload, p.RESP_CODE_OK)
        except (p.ProtocolError, ConnectionError, UnicodeError, ValueError) as exc:
            log.warning("Send failed: %s", exc)
            return False
        if answer[0] != p.RESP_CODE_OK:
            code = answer[1] if len(answer) > 1 else "unknown"
            log.warning("The companion refused the message, error code %s", code)
            return False
        return True

    async def close(self) -> None:
        self._closed = True
        task = self._task
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
            await asyncio.wait([task])
        self.node_name, self.channels = None, []
        self._set_state("disconnected", None)
