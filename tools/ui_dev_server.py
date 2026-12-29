#!/usr/bin/env python3
"""Serve ui/ with an in-memory stand-in for the Repeater plugin API.

Open http://127.0.0.1:8765/ to sign in, or add ?scenario=NAME to switch between
setup, ready, fresh, disconnected and blocked. &go=1 jumps straight to the page.
"""

import argparse
import copy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "/plugins/wxalerts.alerts/"
PLUGIN_ID = "wxalerts.alerts"
SCENARIOS = ("setup", "ready", "fresh", "disconnected", "blocked")
FILES = {
    "": ("index.html", "text/html"),
    "index.html": ("index.html", "text/html"),
    "app.js": ("app.js", "text/javascript"),
    "view.js": ("view.js", "text/javascript"),
    "setup.js": ("setup.js", "text/javascript"),
    "account.js": ("account.js", "text/javascript"),
    "styles.css": ("styles.css", "text/css"),
    "logo.webp": ("logo.webp", "image/webp"),
}
DEFAULTS = {
    "companion_host": "127.0.0.1",
    "companion_port": 5050,
    "transmit_enabled": False,
    "channel_name": None,
    "path_hash_mode": None,
    "event_types": ["TO.W", "SV.W", "FF.W", "EW.W", "HU.W", "BZ.W", "IS.W", "SQ.W", "TS.W"],
    "min_seconds_between_sends": 30,
    "send_jitter_seconds": 8,
    "stale_after_seconds": 300,
    "log_level": "INFO",
    "test_request": None,
    "account_request": None,
}
CHANNELS = ["Public", "#wxalerts-test", "#emergency"]
HELPER = """<!doctype html>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>UI dev server</title>
<h1>UI dev server</h1>
<p><a href="/plugins/wxalerts.alerts/">Open the plugin page</a></p>
<p>Scenario: %s</p>
<p><a href="/?scenario=setup">setup</a> <a href="/?scenario=ready">ready</a>
<a href="/?scenario=fresh">fresh</a>
<a href="/?scenario=disconnected">disconnected</a> <a href="/?scenario=blocked">blocked</a></p>
<script>
localStorage.setItem("pymc_jwt_token", "dev");
if (new URLSearchParams(location.search).has("go")) location.replace("/plugins/wxalerts.alerts/");
</script>
"""

# The dev server has no radio connection; these examples are fabricated.
TEST_TEXT = (
    "TEST ONLY: WxAlerts is testing mesh warning delivery. "
    "No weather emergency is being reported by this message."
)

LOCK = threading.Lock()
STATE = {}


def seed_settings():
    path = ROOT / "config.default.json"
    settings = copy.deepcopy(DEFAULTS)
    if path.exists():
        settings.update(json.loads(path.read_text(encoding="utf-8")))
    return settings


def entry(age, kind, event_type, text, outcome, detail="", request_id=None):
    return {
        "at": time.time() - age,
        "kind": kind,
        "alert_id": "a1b2c3d4",
        "event_type": event_type,
        "text": text,
        "outcome": outcome,
        "detail": detail,
        "request_id": request_id,
    }


def seed_history():
    rows = [
        (
            "new",
            "TO.W",
            "NWS Tornado Warning: parts of Sedgwick County, KS until 6:45 PM CDT. Shelter now "
            "in a sturdy building's lowest-floor interior room.",
            "sent",
        ),
        (
            "upgrade",
            "TO.W",
            "NWS Tornado Warning: parts of Sedgwick County, KS until 7 PM CDT. Tornado "
            "confirmed. Shelter now in a lowest-floor interior room.",
            "sent",
        ),
        (
            "new",
            "SV.W",
            "NWS Severe Thunderstorm Warning until 7:15 PM CDT for parts of Harvey County, KS. "
            "Get inside and stay away from windows.",
            "heard_on_mesh",
        ),
        (
            "new",
            "FF.W",
            "NWS Flash Flood Warning until 9:30 PM CDT for parts of Reno County, KS. Move to "
            "higher ground. Never drive through floodwater.",
            "sent",
        ),
        (
            "new",
            "SQ.W",
            "NWS Snow Squall Warning until 4 PM CST for parts of Ellis County, KS. Sudden "
            "whiteouts and icy roads. Delay travel.",
            "stale",
        ),
        (
            "new",
            "BZ.W",
            "NWS Blizzard Warning for parts of Sherman, Wallace and Thomas counties, KS until "
            "8 PM CST. Whiteout conditions likely. Avoid travel.",
            "dry_run",
        ),
        (
            "new",
            "IS.W",
            "NWS Ice Storm Warning until 6 AM CST for parts of Saline County, KS. Dangerous "
            "ice on roads and power lines. Avoid travel.",
            "transmit_off",
        ),
        (
            "new",
            "EW.W",
            "NWS Extreme Wind Warning until 2 AM EDT for parts of Monroe County, FL. Shelter "
            "now in an interior room away from windows.",
            "failed",
        ),
        (
            "new",
            "HU.W",
            "NWS Hurricane Warning for parts of coastal Florida until 8 PM EDT Tue. Follow "
            "local officials' instructions and evacuation orders.",
            "dry_run",
        ),
        (
            "new",
            "TS.W",
            "NWS Tsunami Warning for coastal Example County until 8 PM PDT. If in a tsunami "
            "hazard zone, move inland or to higher ground now.",
            "dry_run",
        ),
        (
            "new",
            "BZ.W",
            "DEMO ONLY: This deliberately oversized message simulates a warning whose text "
            "cannot be transmitted in one packet. It must be rejected without truncation. No "
            "real alert.",
            "too_long",
            "The text is 169 bytes and the limit is 136.",
        ),
        (
            "new",
            "SV.W",
            "DEMO ONLY: Severe Thunderstorm Warning for parts of Example County until",
            "rejected",
            "It does not end in a complete sentence.",
        ),
        ("test", None, TEST_TEXT, "dry_run"),
    ]
    return [entry(600 * (i + 1), *row) for i, row in enumerate(rows)]


def companion_entry(name, port):
    settings = {"node_name": "WxAlerts", "tcp_port": port, "bind_address": "127.0.0.1"}
    return {"name": name, "settings": settings, "registered": True}


def set_scenario(name):
    settings = seed_settings()
    settings["dev_unknown_key"] = {"kept": True}
    if name in ("ready", "blocked", "disconnected"):
        settings.update(transmit_enabled=True, channel_name="Public")
    elif name == "setup":
        settings = {}  # nothing has been saved yet
    STATE.update(
        scenario=name,
        settings=settings,
        seen=set(),
        companions=[] if name == "setup" else [companion_entry("wxalerts", 5050)],
        busy_ports=set(),
        created_at=0.0,
        account=account_status("signed_out"),
        history=[] if name in ("setup", "fresh") else seed_history(),
    )


def account_status(state, detail="", code=None, request_id=None, url=None):
    return {
        "state": state,
        "detail": detail,
        "code": code,
        "request_id": request_id,
        "authorize_url": url,
    }


def finish_account(request):
    """Codes: "plan" and "used" are refused, no code is a cancelled sign-in, others work."""
    result = account_status("signed_out", request_id=request["id"])
    if request["action"] == "sign_in":
        result["authorize_url"] = "https://auth.wxalerts.org/application/o/authorize/?state=dev"
    elif request["action"] == "finish":
        code = request.get("code")
        if code == "plan":
            result.update(
                code="plan_required",
                detail="Your WxAlerts account needs a Personal or Family plan to connect a "
                "Repeater.",
            )
        elif code == "used":
            result.update(
                code="instance_limit",
                detail="Another Repeater is connected to this account. Remove it on "
                "wxalerts.org, then sign in.",
            )
        elif code:
            result["state"] = "signed_in"
        else:
            result["detail"] = "Sign-in was not finished."
    with LOCK:
        STATE["account"] = result


def own_companion():
    return next((c for c in STATE["companions"] if c["name"] == "wxalerts"), None)


def connected():
    own = own_companion()
    return (
        STATE["scenario"] != "disconnected"
        and own is not None
        and time.time() - STATE["created_at"] >= 2
        and STATE["settings"].get("companion_port", 5050) == own["settings"]["tcp_port"]
    )


def channel_names():
    base = ["Public"] if STATE["scenario"] == "setup" else list(CHANNELS)
    chosen = STATE["settings"].get("channel_name")
    if chosen and chosen not in base:
        base.append(chosen)
    return base


def blocked_reason():
    settings = STATE["settings"]
    if not settings.get("transmit_enabled"):
        return None
    if STATE["scenario"] == "blocked":
        return "The companion name is too long for warning messages."
    return None if settings.get("channel_name") else "No channel is chosen."


def runtime():
    settings, scenario = STATE["settings"], STATE["scenario"]
    up = connected()
    name = settings.get("channel_name")
    names = channel_names() if up else []
    return {
        "version": "0.2.0",
        "updated_at": time.time() - (600 if scenario == "disconnected" else 2),
        "companion": {
            "state": "connected" if up else "disconnected",
            "host": settings.get("companion_host", "127.0.0.1"),
            "port": settings.get("companion_port", 5050),
            "node_name": "WxAlerts" if up else None,
            "last_error": None if up else "Connection refused",
            "channels": [{"index": i, "name": n} for i, n in enumerate(names)],
        },
        "account": STATE["account"],
        "feed": {
            "source": "none",
            "state": "not_configured",
            "detail": "Live warnings are not available in this version.",
        },
        "transmit": {
            "enabled": bool(settings.get("transmit_enabled")),
            "warning_types_enabled": len(settings.get("event_types", DEFAULTS["event_types"])),
            "blocked_reason": blocked_reason(),
            "channel_name": name,
            "channel_index": names.index(name) if name in names else None,
            "text_budget_bytes": 128 if scenario == "blocked" else 150,
        },
        "config_errors": ["stale_after_seconds is out of range; using 300."]
        if scenario == "blocked"
        else [],
        "history": STATE["history"][:50],
    }


def create_identity(body, fail):
    port = body["settings"]["tcp_port"]
    used = {c["settings"]["tcp_port"] for c in STATE["companions"]}
    if fail or own_companion() or port in used | STATE["busy_ports"]:
        return {"success": False, "error": "Could not create the identity."}
    STATE["companions"].append(companion_entry(body["name"], port))
    STATE["created_at"] = time.time()
    return {"success": True, "data": {"name": body["name"]}}


def delete_identity(name):
    found = next((c for c in STATE["companions"] if c["name"] == name), None)
    if not found:
        return {"success": False, "error": "Identity not found."}
    STATE["companions"].remove(found)
    STATE["busy_ports"].add(found["settings"]["tcp_port"])
    return {"success": True, "data": {}}


def finish_test(request_id):
    with LOCK:
        ok = STATE["settings"].get("transmit_enabled") and not blocked_reason()
        STATE["history"].insert(
            0,
            entry(
                0,
                "test",
                None,
                TEST_TEXT,
                "sent" if ok else "transmit_off",
                request_id=request_id,
            ),
        )


def save(config):
    STATE["settings"] = config
    request = config.get("test_request")
    if isinstance(request, dict) and request.get("id") not in STATE["seen"]:
        STATE["seen"].add(request.get("id"))
        threading.Timer(1.0, finish_test, [request.get("id")]).start()
    request = config.get("account_request")
    if isinstance(request, dict) and request["id"] not in STATE["seen"]:
        STATE["seen"].add(request["id"])
        threading.Timer(0.5, finish_account, [request]).start()


def get_data(path):
    if path == "/api/plugins/settings":
        return {"config": STATE["settings"]}
    if path == "/api/plugins/runtime":
        return {"id": PLUGIN_ID, "path": "runtime.json", "exists": True, "runtime": runtime()}
    if path == "/api/identities":
        return {"configured_companions": STATE["companions"]}
    if path == "/api/stats":
        return {"config": {"node_name": "Hilltop", "mesh": {"path_hash_mode": 1}}}
    return None


class Handler(BaseHTTPRequestHandler):
    auth = True
    fail_create = False

    def reply(self, status, body, content_type="application/json", csp=False):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if csp:
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        if not self.auth or self.headers.get("Authorization") == "Bearer dev":
            return True
        self.reply(401, {"success": False, "error": "Unauthorized"})
        return False

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path == "/":
            with LOCK:
                name = query.get("scenario", [None])[0]
                if name in SCENARIOS:
                    set_scenario(name)
                page = HELPER % STATE["scenario"]
            self.reply(200, page.encode(), "text/html")
        elif url.path.startswith(PREFIX) and url.path[len(PREFIX) :] in FILES:
            filename, content_type = FILES[url.path[len(PREFIX) :]]
            self.reply(200, (ROOT / "ui" / filename).read_bytes(), content_type, csp=True)
        elif self.allowed():
            with LOCK:
                data = get_data(url.path)
                if data is not None:
                    self.reply(200, {"success": True, "data": data})
                    return
            self.reply(404, {"success": False, "error": "Not found"})

    def read_json(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))

    def do_POST(self):
        path = urlparse(self.path).path
        if not self.allowed():
            return
        try:
            body = self.read_json()
            with LOCK:
                if path == "/api/create_identity" and body["type"] == "companion":
                    self.reply(200, create_identity(body, self.fail_create))
                elif path == "/api/plugins/settings" and body["id"] == PLUGIN_ID:
                    save(dict(body["config"]))
                    self.reply(200, {"success": True, "data": {}})
                else:
                    self.reply(404, {"success": False, "error": "Not found"})
        except (ValueError, KeyError, TypeError):
            self.reply(400, {"success": False, "error": "Bad request."})

    def do_DELETE(self):
        url = urlparse(self.path)
        if not self.allowed():
            return
        if url.path != "/api/delete_identity":
            self.reply(404, {"success": False, "error": "Not found"})
            return
        with LOCK:
            self.reply(200, delete_identity(parse_qs(url.query).get("name", [""])[0]))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--scenario", choices=SCENARIOS, default="ready")
    parser.add_argument("--no-auth", action="store_true", help="accept calls without a token")
    parser.add_argument("--fail-create", action="store_true", help="refuse new companions")
    args = parser.parse_args()
    Handler.fail_create = args.fail_create
    Handler.auth = not args.no_auth
    set_scenario(args.scenario)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"http://127.0.0.1:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
