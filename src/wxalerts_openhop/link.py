"""The MQTT connection to WxAlerts, held open while signed in. See docs/contract.md."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

import paho.mqtt.client as mqtt

from .wxapi import in_thread

log = logging.getLogger(__name__)

KEEPALIVE_SECONDS = 20  # A silent connection is given up on after two of these.
CONNECT_SECONDS = 15
OPEN_SECONDS = 30  # DNS, TCP, TLS, WebSocket, login and subscription together.
CLOSE_SECONDS = 5
FIRST_RETRY_SECONDS = 2
MAX_RETRY_SECONDS = 120
STEADY_SECONDS = 60
MAX_STATUS_BYTES = 4096
MAX_ALERT_BYTES = 1_048_576  # A large warning carries its full text and shape.
ACCOUNT_RE = re.compile(r"[a-z0-9]{1,64}")

RETRYING = "The connection to WxAlerts was lost. It will be tried again."
REFUSED = "WxAlerts refused this Repeater's login. Sign out, then sign in again."


class LoginRefused(ConnectionError):
    """The broker answered and did not accept the login."""


class Session(Protocol):
    async def open(self) -> None: ...

    async def wait_closed(self) -> None: ...

    async def close(self) -> None: ...


def alerts_topic(login: dict | None) -> str | None:
    """The alerts of this account's saved places: by account key, else by account id."""
    login = login or {}
    account = login.get("v2_key") or login.get("v2_user_id")
    account = str(account) if type(account) is int else account
    if not isinstance(account, str) or not ACCOUNT_RE.fullmatch(account):
        return None
    return f"V2/{account}/NWS/#"


def nws_test_topic(alerts: str) -> str:
    """NWS weekly radio tests of the same account."""
    return alerts.removesuffix("NWS/#") + "TEST/#"


class PahoSession:
    """One connection. paho runs in its own thread and reports back to the loop."""

    def __init__(
        self,
        login: dict,
        on_status: Callable[[bytes], None],
        on_alert: Callable[[bytes], None] | None = None,
    ):
        self._login = login
        self._on_status = on_status
        self._on_alert = on_alert
        self._alerts = alerts_topic(login) if on_alert else None
        self._tests = nws_test_topic(self._alerts) if self._alerts else None
        self._loop = asyncio.get_running_loop()
        self._ready: asyncio.Future[None] = self._loop.create_future()
        self._closed = asyncio.Event()
        self._stopping = False
        self._tests_mid: int | None = None
        self._topic = f"{login['topic_prefix']}status"
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"{login['username']}-openhop",
            transport="websockets",
            reconnect_on_failure=False,
        )
        client.connect_timeout = CONNECT_SECONDS
        client.username_pw_set(login["username"], login["password"])
        client.tls_set()
        client.ws_set_options(path=login["ws_path"])
        client.on_connect = self._connected
        client.on_subscribe = self._subscribed
        client.on_message = self._message
        client.on_disconnect = self._disconnected
        self._client = client

    def _post(self, call: Callable, *args) -> None:
        try:
            self._loop.call_soon_threadsafe(call, *args)
        except RuntimeError:
            pass  # The loop closed while paho was still running.

    def _settle(self, error: Exception | None) -> None:
        if self._ready.done():
            return
        if error is None:
            self._ready.set_result(None)
        else:
            self._ready.set_exception(error)

    def _connected(self, client, userdata, flags, reason, properties) -> None:
        if reason.is_failure:
            refused = reason.getName() in ("Bad user name or password", "Not authorized", "Banned")
            kind = LoginRefused if refused else ConnectionError
            self._post(self._settle, kind(reason.getName()))
            return
        topics = [t for t in (self._topic, self._alerts) if t]
        client.subscribe([(topic, 1) for topic in topics])
        # Asked for on its own: a server that does not allow it yet must not cost the warnings.
        if self._tests:
            _, self._tests_mid = client.subscribe(self._tests, 1)

    def _subscribed(self, client, userdata, mid, reasons, properties) -> None:
        if mid == self._tests_mid:
            return
        failed = any(reason.is_failure for reason in reasons)
        self._post(self._settle, ConnectionError("subscription refused") if failed else None)

    def _message(self, client, userdata, message) -> None:
        if message.topic == self._topic:
            if len(message.payload) <= MAX_STATUS_BYTES:
                self._post(self._on_status, message.payload)
        elif any(
            t and mqtt.topic_matches_sub(t, message.topic) for t in (self._alerts, self._tests)
        ):
            if len(message.payload) <= MAX_ALERT_BYTES:
                self._post(self._on_alert, message.payload)

    def _disconnected(self, client, userdata, flags, reason, properties) -> None:
        self._post(self._settle, ConnectionError("closed while connecting"))
        self._post(self._closed.set)

    async def open(self) -> None:
        def start() -> None:
            self._client.connect(self._login["host"], self._login["port"], KEEPALIVE_SECONDS)
            if not self._stopping:  # Given up on while it was still connecting.
                self._client.loop_start()

        await in_thread(start)
        await self._ready

    async def wait_closed(self) -> None:
        await self._closed.wait()

    async def close(self) -> None:
        self._stopping = True

        def stop() -> None:
            self._client.disconnect()
            self._client.loop_stop()

        try:
            await asyncio.wait_for(in_thread(stop), CLOSE_SECONDS)
        except (asyncio.TimeoutError, OSError, ValueError) as error:
            log.debug("MQTT close: %s", type(error).__name__)
        if not self._ready.cancel() and not self._ready.cancelled():
            self._ready.exception()  # Read, so an unused failure is not logged by asyncio.


def usable(login: object) -> bool:
    return (
        isinstance(login, dict)
        and all(
            isinstance(login.get(key), str) and login[key]
            for key in ("username", "password", "host", "ws_path", "topic_prefix")
        )
        and type(login.get("port")) is int
        and login.get("tls") is True
        and login.get("transport") == "websockets"
    )


class Link:
    """Keeps one session open for the login of the account, and says when to check the account."""

    def __init__(
        self,
        login: Callable[[], dict | None],
        on_notice: Callable[[], None],
        on_change: Callable[[], None],
        session: Callable[..., Session] = PahoSession,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        rand: Callable[[], float] = random.random,
        on_alert: Callable[[bytes], None] | None = None,
    ):
        self._on_alert = on_alert
        self._get_login = login
        self._on_notice = on_notice
        self._on_change = on_change
        self._session = session
        self._sleep = sleep
        self._monotonic = monotonic
        self._rand = rand
        self._changed = asyncio.Event()
        self._current: dict | None = None
        self.state = "off"
        self.detail = ""

    @property
    def login(self) -> dict | None:
        """The login the current connection was opened with."""
        return self._current

    def snapshot(self) -> dict:
        return {"state": self.state, "detail": self.detail}

    def refresh(self) -> None:
        """The account changed. Only a different login disturbs the connection."""
        if self._login() != self._current:
            self._changed.set()

    def _login(self) -> dict | None:
        login = self._get_login()
        return login if usable(login) else None

    def _set(self, state: str, detail: str = "") -> None:
        if (state, detail) != (self.state, self.detail):
            if state != self.state and state != "connecting":
                log.info("WxAlerts connection %s", state)
            self.state, self.detail = state, detail
            self._on_change()

    def _status(self, payload: bytes) -> None:
        """WxAlerts says so here when it turns this login off. The account API decides."""
        try:
            data = json.loads(payload)
        except (ValueError, RecursionError):
            return
        if isinstance(data, dict) and data.get("online") is False:
            self._on_notice()

    async def _until_changed(self, other: Awaitable | None = None) -> None:
        tasks = [asyncio.ensure_future(self._changed.wait())]
        if other is not None:
            tasks.append(asyncio.ensure_future(other))
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()

    async def run(self) -> None:
        failures = refusals = 0
        while True:
            self._changed.clear()
            login = self._login()
            if login != self._current:
                self._current, failures, refusals = login, 0, 0
            if login is None:
                self._set("off")
                await self._until_changed()
                continue
            if not failures:
                self._set("connecting")
            started = None
            session = None
            try:
                session = self._session(login, self._status, self._on_alert)
                await asyncio.wait_for(session.open(), OPEN_SECONDS)
                started, refusals = self._monotonic(), 0
                self._set("connected")
                await self._until_changed(session.wait_closed())
            except LoginRefused:
                refusals += 1
            except Exception as error:
                # The relay must keep running whatever goes wrong here.
                log.warning("WxAlerts connection failed: %s", type(error).__name__)
            finally:
                if session is not None:
                    await session.close()
            if self._changed.is_set():
                continue
            if started is not None and self._monotonic() - started >= STEADY_SECONDS:
                failures = 0
            failures += 1
            # One refusal is usually a removal, which the account check is about to report.
            self._set("disconnected", REFUSED if refusals > 1 else RETRYING)
            self._on_notice()
            delay = min(FIRST_RETRY_SECONDS * 2 ** min(failures - 1, 10), MAX_RETRY_SECONDS)
            await self._until_changed(self._sleep(delay * (0.5 + self._rand() / 2)))
