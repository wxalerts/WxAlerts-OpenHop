#!/usr/bin/env python3
"""Serve ui/ with an in-memory stand-in for the Repeater plugin API.

Open http://127.0.0.1:8765/ to sign in, or add ?scenario=NAME to switch between
ready, fresh, disconnected and blocked. &go=1 jumps straight to the page.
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
SCENARIOS = ("ready", "fresh", "disconnected", "blocked")
FILES = {
    "": ("index.html", "text/html"),
    "index.html": ("index.html", "text/html"),
    "app.js": ("app.js", "text/javascript"),
    "view.js": ("view.js", "text/javascript"),
    "styles.css": ("styles.css", "text/css"),
}
DEFAULTS = {
    "companion_host": "127.0.0.1",
    "companion_port": 5050,
    "transmit_enabled": False,
    "channel_index": None,
    "event_types": ["TO.W", "SV.W", "FF.W", "EW.W", "HU.W", "BZ.W", "IS.W", "SQ.W", "TS.W"],
    "max_sends_per_hour": 12,
    "min_seconds_between_sends": 30,
    "send_jitter_seconds": 8,
    "stale_after_seconds": 300,
    "log_level": "INFO",
    "test_request": None,
}
CHANNELS = [
    {"index": 0, "name": "Public"},
    {"index": 1, "name": "WxAlerts-Test"},
    {"index": 2, "name": "Emergency"},
]
HELPER = """<!doctype html>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>UI dev server</title>
<h1>UI dev server</h1>
<p><a href="/plugins/wxalerts.alerts/">Open the plugin page</a></p>
<p>Scenario: %s</p>
<p><a href="/?scenario=ready">ready</a> <a href="/?scenario=fresh">fresh</a>
<a href="/?scenario=disconnected">disconnected</a> <a href="/?scenario=blocked">blocked</a></p>
<script>
localStorage.setItem("pymc_jwt_token", "dev");
if (new URLSearchParams(location.search).has("go")) location.replace("/plugins/wxalerts.alerts/");
</script>
"""

LOCK = threading.Lock()
STATE = {}


def seed_settings():
    path = ROOT / "config.default.json"
    settings = copy.deepcopy(DEFAULTS)
    if path.exists():
        settings.update(json.loads(path.read_text(encoding="utf-8")))
    return settings


def entry(age, kind, event_type, text, outcome, request_id=None):
    return {
        "at": time.time() - age,
        "kind": kind,
        "alert_id": "a1b2c3d4",
        "event_type": event_type,
        "text": text,
        "outcome": outcome,
        "detail": "",
        "request_id": request_id,
    }


def seed_history():
    rows = [
        ("new", "TO.W", "Tornado Warning for Sedgwick County until 6:45 PM CDT", "sent"),
        ("upgrade", "TO.W", "Tornado Warning (observed) for Butler County until 7:00 PM", "sent"),
        (
            "new",
            "SV.W",
            "Severe Thunderstorm Warning for Harvey County until 7:15 PM",
            "heard_on_mesh",
        ),
        ("new", "FF.W", "Flash Flood Warning for Reno County until 9:30 PM CDT", "rate_limited"),
        ("new", "SQ.W", "Snow Squall Warning for Ellis County until 4:00 PM CST", "stale"),
        ("new", "BZ.W", "Blizzard Warning for Sherman, Wallace and Thomas Counties", "too_long"),
        ("new", "IS.W", "Ice Storm Warning for Saline County until 6:00 AM CST", "transmit_off"),
        ("new", "EW.W", "Extreme Wind Warning for Monroe County until 2:00 AM EDT", "failed"),
        ("test", None, "WxAlerts test message", "dry_run"),
    ]
    return [
        entry(600 * (i + 1), kind, code, text, outcome)
        for i, (kind, code, text, outcome) in enumerate(rows)
    ]


def set_scenario(name):
    settings = seed_settings()
    settings["dev_unknown_key"] = {"kept": True}
    if name in ("ready", "blocked", "disconnected"):
        settings.update(transmit_enabled=True, channel_index=0)
    else:
        settings.update(transmit_enabled=False, channel_index=None)
    STATE.update(
        scenario=name,
        settings=settings,
        seen=set(),
        history=[] if name == "fresh" else seed_history(),
    )


def blocked_reason():
    settings = STATE["settings"]
    if not settings.get("transmit_enabled"):
        return None
    if STATE["scenario"] == "blocked":
        return "The companion name is too long for warning messages."
    if settings.get("channel_index") is None:
        return "No channel is chosen."
    if settings["channel_index"] not in [channel["index"] for channel in CHANNELS]:
        return "The chosen channel is empty."
    return None


def runtime():
    settings, scenario = STATE["settings"], STATE["scenario"]
    down = scenario == "disconnected"
    index = settings.get("channel_index")
    names = {channel["index"]: channel["name"] for channel in CHANNELS}
    return {
        "version": "0.1.0",
        "updated_at": time.time() - (600 if down else 2),
        "companion": {
            "state": "disconnected" if down else "connected",
            "host": settings.get("companion_host"),
            "port": settings.get("companion_port"),
            "node_name": None if down else "WxAlerts",
            "last_error": "Connection refused" if down else None,
            "channels": [] if down else CHANNELS,
        },
        "feed": {
            "state": "not_configured",
            "detail": "Account sign-in is not available in this version.",
        },
        "transmit": {
            "enabled": bool(settings.get("transmit_enabled")),
            "blocked_reason": blocked_reason(),
            "channel_index": index,
            "channel_name": None if down else names.get(index),
            "text_budget_bytes": 128 if scenario == "blocked" else 150,
            "sends_last_hour": 0 if scenario == "fresh" else 3,
            "max_sends_per_hour": settings.get("max_sends_per_hour"),
        },
        "config_errors": ["stale_after_seconds is out of range; using 300."]
        if scenario == "blocked"
        else [],
        "history": STATE["history"][:50],
    }


def finish_test(request_id):
    with LOCK:
        ok = STATE["settings"].get("transmit_enabled") and not blocked_reason()
        STATE["history"].insert(
            0,
            entry(
                0,
                "test",
                None,
                "WxAlerts test message",
                "sent" if ok else "transmit_off",
                request_id,
            ),
        )


def save(config):
    STATE["settings"] = config
    request = config.get("test_request")
    if isinstance(request, dict) and request.get("id") not in STATE["seen"]:
        STATE["seen"].add(request.get("id"))
        threading.Timer(1.0, finish_test, [request.get("id")]).start()


class Handler(BaseHTTPRequestHandler):
    auth = True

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
        self.reply(401, {"error": "Unauthorized"})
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
        elif url.path == "/api/plugins/settings":
            if self.allowed():
                with LOCK:
                    self.reply(200, {"config": STATE["settings"]})
        elif url.path == "/api/plugins/runtime":
            if self.allowed():
                with LOCK:
                    self.reply(
                        200,
                        {
                            "id": PLUGIN_ID,
                            "path": "runtime.json",
                            "exists": True,
                            "runtime": runtime(),
                        },
                    )
        else:
            self.reply(404, {"error": "Not found"})

    def do_POST(self):
        if urlparse(self.path).path != "/api/plugins/settings":
            self.reply(404, {"error": "Not found"})
            return
        if not self.allowed():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            config = body["config"]
            if body["id"] != PLUGIN_ID or not isinstance(config, dict):
                raise ValueError("bad request")
        except (ValueError, KeyError, TypeError):
            self.reply(400, {"error": "Bad request."})
            return
        with LOCK:
            save(config)
        self.reply(200, {"success": True})


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--scenario", choices=SCENARIOS, default="ready")
    parser.add_argument("--no-auth", action="store_true", help="accept calls without a token")
    args = parser.parse_args()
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
