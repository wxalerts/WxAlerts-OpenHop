"""HTTPS calls to the WxAlerts sign-in service and account API."""

from __future__ import annotations

import asyncio
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import TypeVar

from . import __version__

# A public client: there is no secret, and PKCE protects the code.
CLIENT_ID = "f27036201acf56143a4e9aad906ef8e47da6a0e3"
SCOPES = "openid profile email offline_access"
# One fixed address, because every Repeater has its own. It hands the result back.
REDIRECT_URI = "https://wxalerts.org/openhop/return/"
OAUTH_BASE = "https://auth.wxalerts.org/application/o/"
AUTHORIZE_URL = OAUTH_BASE + "authorize/"
TOKEN_URL = OAUTH_BASE + "token/"
REVOKE_URL = OAUTH_BASE + "revoke/"
INSTANCES_URL = "https://api.wxalerts.org/integrations/openhop/instances"

TIMEOUT_SECONDS = 15  # Any one step: connecting, sending, reading.
TOTAL_SECONDS = 30  # The whole request, name lookup included.
MAX_RESPONSE_BYTES = 65536

T = TypeVar("T")


class ApiError(Exception):
    """Messages never hold a token, a code or a password."""


class Unavailable(ApiError):
    """No usable answer. Trying again later may work."""


class SignInExpired(ApiError):
    """The code or the refresh token is no longer good."""


class Unauthorized(ApiError):
    """The API refused the access token."""


class PlanRequired(ApiError):
    """The account's plan does not include a Repeater."""


class InstanceLimit(ApiError):
    """Another Repeater holds the account's place."""


class InstanceNotFound(ApiError):
    """The account has no such Repeater."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the token to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


Transport = Callable[[str, str, dict[str, str], "bytes | None"], "tuple[int, bytes]"]


def http_transport(
    method: str, url: str, headers: dict[str, str], body: bytes | None
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, response.read(MAX_RESPONSE_BYTES)
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read(MAX_RESPONSE_BYTES)


async def in_thread(call: Callable[[], T]) -> T:
    """Like asyncio.to_thread, but a slow request never holds up a stop."""
    loop = asyncio.get_running_loop()
    future: asyncio.Future[T] = loop.create_future()

    def settle(result: T | None, error: Exception | None) -> None:
        if future.done():
            return
        if error is None:
            future.set_result(result)
        else:
            future.set_exception(error)

    def work() -> None:
        result, error = None, None
        try:
            result = call()
        except Exception as exc:
            error = exc
        try:
            loop.call_soon_threadsafe(settle, result, error)
        except RuntimeError:
            pass  # The loop closed while the request was out.

    threading.Thread(target=work, daemon=True, name="wxalerts-net").start()
    return await future


def _object(body: bytes) -> dict:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


class WxApi:
    def __init__(self, transport: Transport = http_transport):
        self._transport = transport

    async def _send(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, dict]:
        headers = {
            "Accept": "application/json",
            "User-Agent": f"wxalerts-openhop/{__version__}",
            **headers,
        }
        try:
            status, raw = await asyncio.wait_for(
                in_thread(lambda: self._transport(method, url, headers, body)), TOTAL_SECONDS
            )
        except Exception as error:
            raise Unavailable(f"request failed: {type(error).__name__}") from None
        return status, _object(raw)

    async def _form(self, url: str, fields: dict[str, str]) -> tuple[int, dict]:
        body = urllib.parse.urlencode({"client_id": CLIENT_ID, **fields}).encode()
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        return await self._send("POST", url, headers, body)

    async def _token(self, fields: dict[str, str]) -> dict:
        status, data = await self._form(TOKEN_URL, fields)
        if status == 200 and isinstance(data.get("access_token"), str):
            return data
        if data.get("error") == "invalid_grant":
            raise SignInExpired("invalid_grant")
        raise Unavailable(f"token endpoint: HTTP {status}")

    async def exchange(self, code: str, verifier: str) -> dict:
        return await self._token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": REDIRECT_URI,
            }
        )

    async def refresh(self, refresh_token: str) -> dict:
        return await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    async def revoke(self, refresh_token: str) -> None:
        status, _ = await self._form(REVOKE_URL, {"token": refresh_token})
        if status != 200:
            raise Unavailable(f"revoke endpoint: HTTP {status}")

    async def _account(
        self, method: str, url: str, access_token: str, payload: dict | None = None
    ) -> dict:
        headers = {"Authorization": f"Bearer {access_token}"}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        status, data = await self._send(method, url, headers, body)
        if 200 <= status < 300:
            return data
        detail = data.get("detail")
        code = detail.get("code") if isinstance(detail, dict) else None
        if status == 401:
            raise Unauthorized("HTTP 401")
        if status == 403 and code == "plan_required":
            raise PlanRequired(code)
        if status == 409 and code == "instance_limit":
            raise InstanceLimit(code)
        # Only this code: a bare 404 means the route is missing, not the Repeater.
        if status == 404 and code == "instance_not_found":
            raise InstanceNotFound(code)
        raise Unavailable(f"account API: HTTP {status}")

    async def register(self, access_token: str, instance_id: str, name: str) -> dict:
        payload = {"instance_id": instance_id, "name": name}
        data = await self._account("POST", INSTANCES_URL, access_token, payload)
        if not all(
            isinstance(data.get(key), str) and data[key] for key in ("username", "password")
        ):
            raise Unavailable("registration returned no login")
        return data

    async def heartbeat(self, access_token: str, instance_id: str, name: str) -> dict:
        url = f"{INSTANCES_URL}/{instance_id}/heartbeat"
        return await self._account("POST", url, access_token, {"name": name})

    async def remove(self, access_token: str, instance_id: str) -> None:
        await self._account("DELETE", f"{INSTANCES_URL}/{instance_id}", access_token)
