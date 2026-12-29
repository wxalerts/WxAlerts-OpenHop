"""In-process companion frame server on 127.0.0.1 for tests."""

from __future__ import annotations

import asyncio
import struct

from wxalerts_openhop import protocol as p
from wxalerts_openhop.channels import channel_key

SECRET = b"S3CRET-S3CRET-16"


def channel_info(index: int, name: str, secret: bytes) -> bytes:
    return bytes([18, index]) + name.encode().ljust(32, b"\0") + secret


def channel_message(index: int, text: str) -> bytes:
    return bytes([17, 4, 0, 0, index, 0, 0]) + struct.pack("<I", 1) + text.encode()


class FakeCompanion:
    def __init__(self, channels=None, node_name="WxAlerts"):
        self.channels = {0: "Public", 2: "Alerts"} if channels is None else channels
        self.node_name = node_name
        # Public and hashtag names get their expected key, others an unrelated one.
        self.secrets = {
            index: channel_key(name) if name == "Public" or name.startswith("#") else SECRET
            for index, name in self.channels.items()
        }
        self.set_answer = bytes([0])
        self.path_answer = bytes([0])
        self.received: list[bytes] = []
        self.inbox: list[bytes] = []
        self.connections = 0
        self.send_answer: bytes | None = bytes([0])
        self.noise: list[bytes] = []
        self._writers: list[asyncio.StreamWriter] = []

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.drop()
        self.server.close()
        await self.server.wait_closed()

    def drop(self):
        for writer in self._writers:
            writer.close()
        self._writers.clear()

    def push(self, payload: bytes):
        for writer in self._writers:
            writer.write(p.encode_frame(payload, p.SERVER_PREFIX))

    async def _serve(self, reader, writer):
        self.connections += 1
        self._writers.append(writer)
        try:
            while True:
                prefix, length = struct.unpack("<BH", await reader.readexactly(3))
                assert prefix == 0x3C
                command = await reader.readexactly(length)
                self.received.append(command)
                answer = self._answer(command)
                for frame in [*self.noise, answer]:
                    if frame is not None:
                        writer.write(p.encode_frame(frame, p.SERVER_PREFIX))
        except (OSError, EOFError):
            pass

    def _answer(self, command: bytes) -> bytes | None:
        code = command[0]
        if code == 22:
            return bytes([13, 8, 50, 4]) + bytes(20)
        if code == 1:
            return bytes([5]) + bytes(57) + self.node_name.encode()
        if code == 31:
            index = command[1]
            if index >= 4:
                return bytes([1, 2])
            name = self.channels.get(index, "")
            return channel_info(index, name, self.secrets.get(index, bytes(16)))
        if code == 32:
            assert len(command) == 50
            if self.set_answer == bytes([0]):
                self.channels[command[1]] = command[2:34].rstrip(b"\0").decode()
                self.secrets[command[1]] = command[34:]
            return self.set_answer
        if code == 61:
            return self.path_answer
        if code == 10:
            return self.inbox.pop(0) if self.inbox else bytes([10])
        if code == 3:
            return self.send_answer
        return bytes([1, 1])
