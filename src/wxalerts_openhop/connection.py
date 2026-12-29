"""One TCP connection to the companion frame server."""

from __future__ import annotations

import asyncio
import socket

from . import protocol as p


class Connection:
    """Routes incoming frames and runs one command at a time."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, timeout: float):
        self._reader = reader
        self._writer = writer
        self._timeout = timeout
        self._lock = asyncio.Lock()
        self._pending: asyncio.Future[bytes] | None = None
        self.message_waiting = asyncio.Event()
        self.closed = asyncio.Event()
        self.error = ""
        sock = writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            for name, value in (("TCP_KEEPIDLE", 60), ("TCP_KEEPINTVL", 15), ("TCP_KEEPCNT", 4)):
                if hasattr(socket, name):
                    sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
        self._task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        try:
            while True:
                payload = await p.read_frame(self._reader)
                code = payload[0]
                if code == p.PUSH_CODE_MSG_WAITING:
                    self.message_waiting.set()
                elif code >= p.FIRST_PUSH_CODE or code == p.RESP_CODE_CURR_TIME:
                    continue
                elif self._pending is not None and not self._pending.done():
                    self._pending.set_result(payload)
        except p.ProtocolError as exc:
            self.abort(f"Companion protocol error: {exc}.")
        except (OSError, EOFError):
            self.abort("The companion closed the connection.")

    def abort(self, reason: str) -> None:
        if self.closed.is_set():
            return
        self.error = reason
        self.closed.set()
        if self._pending is not None and not self._pending.done():
            self._pending.set_exception(ConnectionError(reason))
        self._writer.close()

    async def command(self, payload: bytes, *expected: int) -> bytes:
        """Send a command and return its answer: one of `expected`, or an error frame."""
        frame = p.encode_frame(payload)
        async with self._lock:
            if self.closed.is_set():
                raise ConnectionError(self.error)
            self._pending = asyncio.get_running_loop().create_future()
            try:
                self._writer.write(frame)
                answer = await asyncio.wait_for(self._exchange(self._pending), self._timeout)
            except asyncio.TimeoutError:
                self.abort("The companion did not answer in time.")
                raise ConnectionError(self.error) from None
            except OSError:
                self.abort("The companion connection failed.")
                raise ConnectionError(self.error) from None
            finally:
                self._pending = None
            if answer[0] != p.RESP_CODE_ERR and answer[0] not in expected:
                self.abort("Companion protocol error: unexpected answer.")
                raise p.ProtocolError(self.error)
            return answer

    async def _exchange(self, pending: asyncio.Future[bytes]) -> bytes:
        await self._writer.drain()
        return await pending

    async def close(self) -> None:
        self.abort("Closed.")
        self._task.cancel()
        await asyncio.wait([self._task])
