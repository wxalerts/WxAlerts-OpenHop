"""The WxAlerts account this Repeater is signed in to. See docs/contract.md."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from . import wxapi
from .fileio import write_json_atomic

log = logging.getLogger(__name__)

PAGE_PATH = "/plugins/wxalerts.alerts/"
DEFAULT_NAME = "openHop Repeater"
PENDING_SECONDS = 900
CHECK_SECONDS = 300
CHECK_SPACING_SECONDS = 15
TOKEN_SLACK_SECONDS = 60
MAX_HANDLED = 20

NOT_FINISHED = "Sign-in was not finished."
START_AGAIN = "Sign-in could not be completed. Start again."
UNREACHABLE = "WxAlerts could not complete the sign-in. Try again later."
NOT_SAVED = "The sign-in could not be saved on this Repeater."
EXPIRED = "Your WxAlerts sign-in has expired. Sign in again."
REMOVED = "This Repeater was removed from your WxAlerts account. Sign in to add it back."
PLAN_REQUIRED = "Your WxAlerts account needs a Personal or Family plan to connect a Repeater."
IN_USE = "Another Repeater is connected to this account. Remove it on wxalerts.org, then sign in."
NOT_CHECKED = "The account could not be checked. WxAlerts will try again."
STILL_LISTED = "Signed out here. Remove this Repeater on wxalerts.org to finish."


@dataclass(frozen=True)
class AccountRequest:
    """One action asked for by the page, through config.json."""

    id: str
    action: str  # sign_in, finish or sign_out
    return_url: str = ""
    name: str = ""
    code: str = ""
    state: str = ""


def valid_return_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018  raises on a bad port
    except ValueError:
        return False
    return (
        parts.scheme in ("http", "https")
        and bool(parts.hostname)
        and "@" not in parts.netloc
        and parts.path == PAGE_PATH
        and not parts.query
        and not parts.fragment
        and url.isascii()
        and url.isprintable()
    )


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Account:
    def __init__(
        self,
        path: Path,
        api: wxapi.WxApi,
        on_change: Callable[[], None],
        clock: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self._path = path
        self._api = api
        self._on_change = on_change
        self._clock = clock
        self._monotonic = monotonic
        self._check_at = self._checked_at = float("-inf")
        self._requests: list[AccountRequest] = []
        self._wake = asyncio.Event()
        self._data = self._load()
        self._authorize_url: str | None = None
        self._request_id: str | None = None
        self._code: str | None = None
        self._detail = ""
        self.state = "signed_in" if self.signed_in else "signed_out"

    @property
    def signed_in(self) -> bool:
        return isinstance(self._data.get("token"), dict)

    @property
    def login(self) -> dict | None:
        """The broker login, while the account lets this Repeater use it."""
        return self._data.get("broker") if self.signed_in and self.state == "signed_in" else None

    def snapshot(self) -> dict:
        return {
            "state": self.state,
            "code": self._code,
            "detail": self._detail,
            "request_id": self._request_id,
            "authorize_url": self._authorize_url,
        }

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError, RecursionError):
            log.warning("The saved sign-in could not be read")
            data = {}
        if not isinstance(data, dict):
            data = {}
        if not isinstance(data.get("instance_id"), str):
            data = {"instance_id": f"openhop-{secrets.token_hex(16)}"}
        token, broker = data.get("token"), data.get("broker")
        if not (
            isinstance(token, dict)
            and isinstance(token.get("access_token"), str)
            and isinstance(token.get("refresh_token"), str)
            and isinstance(token.get("expires_at"), (int, float))
            and isinstance(broker, dict)
        ):
            data.pop("token", None)
            data.pop("broker", None)
        if not isinstance(data.get("handled"), list):
            data["handled"] = []
        return data

    def _save(self) -> bool:
        try:
            write_json_atomic(self._path, self._data, mode=0o600)
        except (OSError, ValueError) as error:
            log.error("Could not write %s: %s", self._path.name, type(error).__name__)
            return False
        return True

    def _set(self, state: str, detail: str = "", code: str | None = None) -> None:
        self.state, self._detail, self._code = state, detail, code
        self._on_change()

    def _forget(self, detail: str = "", code: str | None = None) -> None:
        self._data.pop("token", None)
        self._data.pop("broker", None)
        self._save()
        self._set("signed_out", detail, code)

    def submit(self, request: AccountRequest | None) -> None:
        """Queue a request once. An old one can come back in a later settings save."""
        if request is None or request.id in self._data["handled"]:
            return
        if any(waiting.id == request.id for waiting in self._requests):
            return
        self._requests.append(request)
        self._wake.set()

    def check_soon(self) -> None:
        """Something suggests the account changed. Calls close together make one check."""
        self._check_at = min(self._check_at, self._checked_at + CHECK_SPACING_SECONDS)
        self._wake.set()

    async def run(self) -> None:
        while True:
            if not self._requests:
                delay = max(0.0, self._check_at - self._monotonic())
                waiter = asyncio.create_task(self._wake.wait())
                try:
                    await asyncio.wait([waiter], timeout=delay if self.signed_in else None)
                finally:
                    waiter.cancel()
            self._wake.clear()
            try:
                if self._requests:
                    await self._handle(self._requests.pop(0))
                    self._check_at = self._monotonic() + CHECK_SECONDS
                elif self.signed_in and self._monotonic() >= self._check_at:
                    self._checked_at = self._monotonic()
                    self._check_at = self._checked_at + CHECK_SECONDS
                    await self._check()
            except Exception as error:
                # The relay must keep running whatever goes wrong here.
                log.error("Account step failed: %s", type(error).__name__)
                self._set("signed_in" if self.signed_in else "signed_out", START_AGAIN)
                self._check_at = self._monotonic() + CHECK_SECONDS

    async def _handle(self, request: AccountRequest) -> None:
        self._data["handled"] = [*self._data["handled"], request.id][-MAX_HANDLED:]
        if request.action == "sign_in":
            self._begin(request)
        elif request.action == "finish":
            await self._finish(request)
        else:
            await self._sign_out(request)

    def _done(self, request: AccountRequest) -> None:
        """The page waits for this id, so set it only once the result is in place."""
        self._request_id = request.id
        self._on_change()

    def _begin(self, request: AccountRequest) -> None:
        if not valid_return_url(request.return_url):
            self._set(self.state, START_AGAIN)
            self._done(request)
            return
        verifier = secrets.token_urlsafe(48)
        state = f"{secrets.token_urlsafe(32)}.{_b64(request.return_url.encode())}"
        self._data["pending"] = {
            "state": state,
            "verifier": verifier,
            "name": request.name or DEFAULT_NAME,
            "at": self._clock(),
        }
        self._save()
        query = {
            "response_type": "code",
            "response_mode": "fragment",
            "client_id": wxapi.CLIENT_ID,
            "redirect_uri": wxapi.REDIRECT_URI,
            "scope": wxapi.SCOPES,
            "state": state,
            "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
            "code_challenge_method": "S256",
        }
        self._authorize_url = f"{wxapi.AUTHORIZE_URL}?{urlencode(query)}"
        self._set(self.state)
        self._done(request)

    async def _finish(self, request: AccountRequest) -> None:
        pending = self._data.pop("pending", None)
        self._authorize_url = None
        self._save()
        resting = self.state
        try:
            if not self._matches(pending, request.state):
                self._set(resting, START_AGAIN)
            elif not request.code:
                self._set(resting, NOT_FINISHED)
            else:
                self._set("signing_in")
                await self._connect(request.code, pending)
        except wxapi.SignInExpired:
            self._set(resting, START_AGAIN)
        except wxapi.ApiError as error:
            log.warning("Sign-in failed: %s", error)
            self._set(resting, UNREACHABLE)
        self._done(request)

    def _matches(self, pending: object, state: str) -> bool:
        if not isinstance(pending, dict):
            return False
        try:
            age = self._clock() - pending["at"]
            same = hmac.compare_digest(pending["state"].encode(), state.encode())
        except (KeyError, TypeError, AttributeError, UnicodeError):
            return False
        return same and 0 <= age <= PENDING_SECONDS

    async def _connect(self, code: str, pending: dict) -> None:
        token = self._token(await self._api.exchange(code, pending["verifier"]))
        name = pending["name"]
        try:
            broker = await self._api.register(
                token["access_token"], self._data["instance_id"], name
            )
        except wxapi.PlanRequired:
            await self._discard(token)
            self._forget(PLAN_REQUIRED, "plan_required")
            return
        except wxapi.InstanceLimit:
            await self._discard(token)
            self._forget(IN_USE, "instance_limit")
            return
        except wxapi.ApiError:
            await self._discard(token)
            raise
        self._data.update(token=token, broker=broker, name=name)
        if not self._save():
            await self._leave()
            self._forget(NOT_SAVED)
            return
        log.info("Signed in to WxAlerts")
        self._set("signed_in")

    def _token(self, answer: dict, old: dict | None = None) -> dict:
        refresh = answer.get("refresh_token") or (old or {}).get("refresh_token")
        if not isinstance(refresh, str):
            raise wxapi.Unavailable("no refresh token was issued")
        lifetime = answer.get("expires_in")
        if isinstance(lifetime, bool) or not isinstance(lifetime, (int, float)):
            lifetime = 0
        return {
            "access_token": answer["access_token"],
            "refresh_token": refresh,
            "expires_at": self._clock() + lifetime,
        }

    async def _discard(self, token: dict) -> None:
        try:
            await self._api.revoke(token["refresh_token"])
        except wxapi.ApiError as error:
            log.warning("The sign-in was not revoked: %s", error)

    async def _refresh(self) -> str:
        old = self._data["token"]
        self._data["token"] = self._token(await self._api.refresh(old["refresh_token"]), old)
        self._save()  # The old refresh token stops working once it is used.
        return self._data["token"]["access_token"]

    async def _authorized(self, call):
        """Run call(access_token), refreshing when it is old and once if it is refused."""
        token = self._data["token"]
        if token["expires_at"] - TOKEN_SLACK_SECONDS > self._clock():
            try:
                return await call(token["access_token"])
            except wxapi.Unauthorized:
                pass
        return await call(await self._refresh())

    async def _check(self) -> None:
        """Report in and read back this Repeater's standing."""
        instance_id, name = self._data["instance_id"], self._data.get("name") or DEFAULT_NAME
        try:
            standing = await self._authorized(
                lambda token: self._api.heartbeat(token, instance_id, name)
            )
        except wxapi.SignInExpired:
            self._forget(EXPIRED)
            return
        except wxapi.InstanceNotFound:
            standing = {"active": False, "deactivated_reason": "revoked"}
        except wxapi.ApiError as error:
            log.warning("Account check failed: %s", error)
            self._set(self.state, self._detail or NOT_CHECKED, self._code)
            return
        reason = standing.get("deactivated_reason")
        if standing.get("active") is True:
            self._follow_topics(standing)
            self._set("signed_in")
        elif reason == "revoked":
            # Never signs itself back up: the person removed it on purpose.
            await self._discard(self._data["token"])
            self._forget(REMOVED)
        elif reason == "over_limit":
            self._set("paused", IN_USE, "instance_limit")
        elif reason == "plan_lapsed":
            self._set("paused", PLAN_REQUIRED, "plan_required")
        else:
            self._set(self.state, NOT_CHECKED)

    def _follow_topics(self, standing: dict) -> None:
        """The account's topic name can change. The password does not come with it."""
        broker = self._data["broker"]
        changed = {
            key: standing[key]
            for key in ("v2_key", "v2_user_id")
            if standing.get(key) is not None and standing[key] != broker.get(key)
        }
        if changed:
            self._data["broker"] = broker | changed
            self._save()

    async def _leave(self) -> bool:
        """Free the account's place. False when it may still be listed there."""
        instance_id = self._data["instance_id"]
        left = True
        try:
            await self._authorized(lambda token: self._api.remove(token, instance_id))
        except wxapi.InstanceNotFound:
            pass
        except wxapi.ApiError as error:
            log.warning("This Repeater was not removed from the account: %s", error)
            left = False
        await self._discard(self._data["token"])
        return left

    async def _sign_out(self, request: AccountRequest) -> None:
        self._data.pop("pending", None)
        self._authorize_url = None
        left = await self._leave() if self.signed_in else True
        self._forget("" if left else STILL_LISTED, None if left else "still_listed")
        self._done(request)
