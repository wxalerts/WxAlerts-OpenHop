from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from wxalerts_openhop import wxapi
from wxalerts_openhop.account import Account, AccountRequest, valid_return_url

PAGE = "http://192.168.1.20:8000/plugins/wxalerts.alerts/"
SECRETS = ("access-", "refresh-", "broker-password", "the-code")


class FakeWxAlerts:
    """Stands in for the sign-in service and the account API."""

    def __init__(self):
        self.calls = []
        self.issued = 0
        self.challenge = None
        self.answers = {}  # "register", "heartbeat", "remove", "refresh": (status, body)
        self.offline = False

    def __call__(self, method, url, headers, body):
        if self.offline:
            raise OSError("no route")
        assert headers["User-Agent"].startswith("wxalerts-openhop/")
        if url in (wxapi.TOKEN_URL, wxapi.REVOKE_URL):
            form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
            assert form["client_id"] == wxapi.CLIENT_ID
            if url == wxapi.REVOKE_URL:
                return self.answer("revoke", form["token"], (200, {}))
            if form["grant_type"] == "authorization_code":
                digest = hashlib.sha256(form["code_verifier"].encode()).digest()
                proof = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
                if form["code"] != "the-code" or proof != self.challenge:
                    return 400, b'{"error": "invalid_grant"}'
                assert form["redirect_uri"] == wxapi.REDIRECT_URI
                return self.answer("exchange", form["code"], (200, self.tokens()))
            return self.answer("refresh", form["refresh_token"], (200, None))
        token = headers["Authorization"].removeprefix("Bearer ")
        if url == wxapi.INSTANCES_URL:
            login = {"username": "ha-abc", "password": "broker-password"}
            return self.answer("register", (token, json.loads(body)), (201, login))
        if url.endswith("/heartbeat"):
            return self.answer("heartbeat", token, (200, {"active": True}))
        assert method == "DELETE"
        return self.answer("remove", token, (204, {}))

    def tokens(self):
        self.issued += 1
        return {
            "access_token": f"access-{self.issued}",
            "refresh_token": f"refresh-{self.issued}",
            "expires_in": 3600,
        }

    def answer(self, name, argument, default):
        self.calls.append((name, argument))
        answer = self.answers.get(name, default)
        if isinstance(answer, list):
            answer = answer.pop(0) if answer else default
        status, data = answer
        return status, json.dumps(self.tokens() if data is None else data).encode()

    def names(self):
        return [name for name, _ in self.calls]


def refusal(status, code):
    return status, {"detail": {"code": code, "message": "m"}}


@pytest.fixture
def server():
    return FakeWxAlerts()


def make(tmp_path, server, clock):
    return Account(tmp_path / "account.json", wxapi.WxApi(server), lambda: None, clock)


async def begin(account, server, request_id="r1"):
    await account._handle(AccountRequest(request_id, "sign_in", return_url=PAGE, name="Hilltop"))
    query = parse_qs(urlsplit(account.snapshot()["authorize_url"]).query)
    server.challenge = query["code_challenge"][0]
    return query["state"][0]


async def sign_in(account, server):
    state = await begin(account, server)
    await account._handle(AccountRequest("r2", "finish", code="the-code", state=state))


async def test_sign_in_registers_this_repeater_and_keeps_secrets_private(
    tmp_path, server, clock, caplog
):
    caplog.set_level(logging.DEBUG)
    account = make(tmp_path, server, clock)
    state = await begin(account, server)
    url = urlsplit(account.snapshot()["authorize_url"])
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert f"{url.scheme}://{url.netloc}{url.path}" == wxapi.AUTHORIZE_URL
    assert query["redirect_uri"] == "https://wxalerts.org/openhop/return/"
    assert (query["response_type"], query["response_mode"]) == ("code", "fragment")
    assert query["code_challenge_method"] == "S256" and "offline_access" in query["scope"]
    nonce, target = state.split(".")
    assert len(nonce) == 43
    assert base64.urlsafe_b64decode(target + "=" * (-len(target) % 4)).decode() == PAGE
    assert account.snapshot()["request_id"] == "r1" and account.state == "signed_out"

    await account._handle(AccountRequest("r2", "finish", code="the-code", state=state))
    assert account.snapshot() == {
        "state": "signed_in",
        "code": None,
        "detail": "",
        "request_id": "r2",
        "authorize_url": None,
    }
    token, body = server.calls[-1][1]
    assert token == "access-1" and body["name"] == "Hilltop"
    assert body["instance_id"].startswith("openhop-")
    path = tmp_path / "account.json"
    assert path.stat().st_mode & 0o777 == 0o600
    saved = json.loads(path.read_text())
    assert saved["broker"]["password"] == "broker-password" and "pending" not in saved
    shown = json.dumps(account.snapshot()) + caplog.text
    assert not any(secret in shown for secret in SECRETS)

    again = make(tmp_path, server, clock)
    assert again.state == "signed_in"
    assert again._data["instance_id"] == body["instance_id"]


async def test_finish_needs_the_state_this_service_made(tmp_path, server, clock):
    account = make(tmp_path, server, clock)
    await account._handle(AccountRequest("r0", "finish", code="the-code", state="x.y"))
    state = await begin(account, server)
    await account._handle(AccountRequest("r2", "finish", code="the-code", state=state + "x"))
    await account._handle(AccountRequest("r3", "finish", code="the-code", state=state))
    state = await begin(account, server)
    clock.now += 901
    await account._handle(AccountRequest("r4", "finish", code="the-code", state=state))
    assert server.calls == [] and account.state == "signed_out"
    assert account.snapshot()["detail"] == "Sign-in could not be completed. Start again."


async def test_cancelled_and_bad_code(tmp_path, server, clock):
    account = make(tmp_path, server, clock)
    state = await begin(account, server)
    await account._handle(AccountRequest("r2", "finish", state=state))
    assert account.snapshot()["detail"] == "Sign-in was not finished."
    state = await begin(account, server)
    await account._handle(AccountRequest("r3", "finish", code="wrong", state=state))
    assert account.snapshot()["detail"] == "Sign-in could not be completed. Start again."
    assert account.state == "signed_out" and "register" not in server.names()


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (refusal(403, "plan_required"), "plan_required"),
        (refusal(409, "instance_limit"), "instance_limit"),
        ((404, {"detail": "Not Found"}), None),
        ((200, {"username": "ha-abc"}), None),
    ],
)
async def test_refused_registration_keeps_nothing(tmp_path, server, clock, answer, code):
    server.answers["register"] = answer
    account = make(tmp_path, server, clock)
    await sign_in(account, server)
    shown = account.snapshot()
    assert (shown["state"], shown["code"], shown["request_id"]) == ("signed_out", code, "r2")
    assert shown["detail"]
    assert server.calls[-1] == ("revoke", "refresh-1")
    assert "refresh-1" not in (tmp_path / "account.json").read_text()


async def test_heartbeat_refreshes_and_stores_the_rotated_token(tmp_path, server, clock):
    account = make(tmp_path, server, clock)
    await sign_in(account, server)
    await account._check()
    assert server.names()[-1] == "heartbeat" and "refresh" not in server.names()
    clock.now += 6 * 3600
    await account._check()
    assert server.calls[-2:] == [("refresh", "refresh-1"), ("heartbeat", "access-2")]
    saved = json.loads((tmp_path / "account.json").read_text())
    assert saved["token"]["refresh_token"] == "refresh-2"
    server.answers["heartbeat"] = [(401, {})]
    await account._check()
    assert server.names()[-3:] == ["heartbeat", "refresh", "heartbeat"]
    assert account.state == "signed_in"


@pytest.mark.parametrize(
    "answer",
    [(200, {"active": False, "deactivated_reason": "revoked"}), refusal(404, "instance_not_found")],
)
async def test_a_removed_repeater_signs_out_and_never_registers_again(
    tmp_path, server, clock, answer
):
    account = make(tmp_path, server, clock)
    await sign_in(account, server)
    server.answers["heartbeat"] = answer
    await account._check()
    assert account.state == "signed_out" and "removed" in account.snapshot()["detail"]
    assert server.names().count("register") == 1
    assert not make(tmp_path, server, clock).signed_in


async def test_paused_by_the_plan_and_back(tmp_path, server, clock):
    account = make(tmp_path, server, clock)
    await sign_in(account, server)
    server.answers["heartbeat"] = [(200, {"active": False, "deactivated_reason": "plan_lapsed"})]
    await account._check()
    assert (account.state, account.snapshot()["code"]) == ("paused", "plan_required")
    assert account.signed_in
    await account._check()
    assert account.snapshot()["detail"] == "" and account.state == "signed_in"


async def test_outages_never_sign_out_but_a_dead_sign_in_does(tmp_path, server, clock):
    account = make(tmp_path, server, clock)
    await sign_in(account, server)
    server.offline = True
    await account._check()
    server.offline = False
    clock.now += 7200
    for answer in ((500, {}), (400, {"error": "invalid_client"}), (404, {"detail": "Not Found"})):
        name = "heartbeat" if answer[0] == 404 else "refresh"
        server.answers = {name: answer}
        await account._check()
        assert account.state == "signed_in" and account.signed_in
    server.answers = {"refresh": (400, {"error": "invalid_grant"})}
    clock.now += 7200
    await account._check()
    assert account.state == "signed_out" and "expired" in account.snapshot()["detail"]


async def test_sign_out_frees_the_place_and_revokes(tmp_path, server, clock):
    account = make(tmp_path, server, clock)
    await sign_in(account, server)
    await account._handle(AccountRequest("r3", "sign_out"))
    assert server.calls[-2:] == [("remove", "access-1"), ("revoke", "refresh-1")]
    assert account.snapshot()["state"] == "signed_out" and account.snapshot()["code"] is None
    assert "access-1" not in (tmp_path / "account.json").read_text()

    await sign_in(account, server)
    server.offline = True
    await account._handle(AccountRequest("r4", "sign_out"))
    assert not account.signed_in and account.snapshot()["code"] == "still_listed"


async def test_run_handles_each_request_once_even_after_a_restart(tmp_path, server, clock):
    async def settle(account, condition):
        task = asyncio.create_task(account.run())
        for _ in range(2000):
            if condition():
                break
            await asyncio.sleep(0.001)
        assert condition()
        task.cancel()
        await asyncio.wait([task], timeout=1)
        assert task.cancelled()

    account = make(tmp_path, server, clock)
    request = AccountRequest("r1", "sign_in", return_url=PAGE)
    account.submit(request)
    account.submit(request)
    await settle(account, lambda: account.snapshot()["request_id"] == "r1")
    first = account.snapshot()["authorize_url"]
    account.submit(request)
    assert account._requests == [] and account.snapshot()["authorize_url"] == first
    restarted = make(tmp_path, server, clock)
    restarted.submit(request)
    assert restarted._requests == []


async def test_run_checks_in_at_start_and_survives_a_fault(tmp_path, server, clock):
    account = make(tmp_path, server, clock)
    await sign_in(account, server)
    account._check = broken = asyncio.Event()  # calling it raises TypeError
    task = asyncio.create_task(account.run())
    await asyncio.sleep(0.05)
    assert not task.done() and not broken.is_set() and account.signed_in
    task.cancel()
    await asyncio.wait([task], timeout=1)


@pytest.mark.parametrize("text", ["{broken", "[]", '{"token": 5}', '{"instance_id": 1}'])
async def test_damaged_file_means_signed_out(tmp_path, server, clock, text):
    (tmp_path / "account.json").write_text(text)
    account = make(tmp_path, server, clock)
    assert account.state == "signed_out"
    await sign_in(account, server)
    assert account.state == "signed_in"


async def test_unwritable_file_undoes_the_sign_in(tmp_path, server, clock, monkeypatch):
    account = make(tmp_path, server, clock)
    monkeypatch.setattr(account, "_save", lambda: False)
    await sign_in(account, server)
    assert account.state == "signed_out" and not account.signed_in
    assert server.names()[-2:] == ["remove", "revoke"]


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        (PAGE, True),
        ("https://mesh.example.org/plugins/wxalerts.alerts/", True),
        ("http://[fd00::1]:8000/plugins/wxalerts.alerts/", True),
        ("javascript:alert(1)", False),
        ("ftp://a/plugins/wxalerts.alerts/", False),
        ("http://wxalerts.org@evil.example/plugins/wxalerts.alerts/", False),
        ("http://a:99999/plugins/wxalerts.alerts/", False),
        ("http://a/other/", False),
        (PAGE + "?x=1", False),
        (PAGE + "#x", False),
        ("", False),
    ],
)
async def test_return_url(tmp_path, server, clock, url, ok):
    assert valid_return_url(url) is ok
    account = make(tmp_path, server, clock)
    await account._handle(AccountRequest("r", "sign_in", return_url=url))
    assert bool(account.snapshot()["authorize_url"]) is ok


async def test_a_redirect_is_not_followed_and_errors_keep_their_body():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.path)
            self.send_response(302 if self.path == "/move" else 409)
            self.send_header("Location", "/stolen")
            self.end_headers()
            self.wfile.write(b'{"detail": {"code": "instance_limit"}}')

        def log_message(self, *args):
            pass

    web = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{web.server_port}"
    try:
        api = wxapi.WxApi()
        with pytest.raises(wxapi.Unavailable):
            await api._account("POST", base + "/move", "t", {})
        with pytest.raises(wxapi.InstanceLimit):
            await api._account("POST", base + "/full", "t", {})
    finally:
        web.shutdown()
        web.server_close()
    assert seen == ["/move", "/full"]


async def test_a_request_that_never_answers_is_given_up(monkeypatch):
    monkeypatch.setattr(wxapi, "TOTAL_SECONDS", 0.05)
    release = threading.Event()

    def stuck(*args):
        release.wait(5)
        return 200, b"{}"

    try:
        with pytest.raises(wxapi.Unavailable, match="TimeoutError"):
            await wxapi.WxApi(stuck).heartbeat("t", "i", "n")
    finally:
        release.set()


async def test_checks_run_on_a_schedule_and_soon_after_a_notice(tmp_path, server, clock):
    ticks = [1000.0]
    account = Account(
        tmp_path / "account.json", wxapi.WxApi(server), lambda: None, clock, lambda: ticks[0]
    )
    await sign_in(account, server)
    assert account.login["username"] == "ha-abc"
    task = asyncio.create_task(account.run())

    async def checks_after(step, poke=False):
        ticks[0] += step
        if poke:
            account.check_soon()
        account._wake.set()
        await asyncio.sleep(0.05)
        return server.names().count("heartbeat")

    try:
        assert await checks_after(0) == 1  # at start
        assert await checks_after(299) == 1
        assert await checks_after(1) == 2
        assert await checks_after(5, poke=True) == 2  # too close to the last one
        assert await checks_after(10) == 3
        server.answers["heartbeat"] = (200, {"active": False, "deactivated_reason": "revoked"})
        assert await checks_after(20, poke=True) == 4
        assert account.state == "signed_out" and account.login is None
        assert await checks_after(9999) == 4
    finally:
        task.cancel()
