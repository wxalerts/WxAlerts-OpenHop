from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import time

from fake_server import SECRET, FakeCompanion

from wxalerts_openhop import protocol as p
from wxalerts_openhop.app import App
from wxalerts_openhop.channels import channel_key
from wxalerts_openhop.status import StatusRecorder


async def until(condition):
    for _ in range(3000):
        if condition():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("condition not reached")


def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def test_history_is_newest_first_and_capped(tmp_path, clock):
    status = StatusRecorder(tmp_path / "runtime.json", clock)
    for number in range(55):
        status.add_history(
            kind="new", alert_id=str(number), event_type="TO.W", text="t", outcome="sent"
        )
    status.write_now()
    history = read(tmp_path / "runtime.json")["history"]
    assert len(history) == 50 and history[0]["alert_id"] == "54"
    assert list(tmp_path.iterdir()) == [tmp_path / "runtime.json"]


async def test_app_writes_contract_shape_and_applies_changes(tmp_path):
    runtime = tmp_path / "runtime.json"
    config = tmp_path / "config.json"
    async with FakeCompanion() as server, FakeCompanion(node_name="Second") as second:
        settings = {"companion_port": server.port, "channel_name": "Public"}
        config.write_text(json.dumps(settings))
        app = App(tmp_path, {}, poll_seconds=0.01)
        app.status._min_gap = 0.001
        stop = asyncio.Event()
        task = asyncio.create_task(app.run(stop))
        await until(lambda: read(runtime).get("companion", {}).get("state") == "connected")
        data = read(runtime)
        assert set(data) == {
            "version",
            "updated_at",
            "companion",
            "account",
            "connection",
            "feed",
            "transmit",
            "config_errors",
            "history",
        }
        assert data["companion"] == {
            "state": "connected",
            "host": "127.0.0.1",
            "port": server.port,
            "node_name": "WxAlerts",
            "last_error": None,
            "channels": [{"index": 0, "name": "Public"}, {"index": 2, "name": "Alerts"}],
        }
        assert data["account"] == {
            "state": "signed_out",
            "code": None,
            "detail": "",
            "request_id": None,
            "authorize_url": None,
        }
        assert data["feed"] == {
            "state": "not_configured",
            "source": "none",
            "detail": "Live warnings are not available in this version.",
        }
        assert data["transmit"] == {
            "enabled": False,
            "warning_types_enabled": 9,
            "blocked_reason": None,
            "channel_name": "Public",
            "channel_index": 0,
            "text_budget_bytes": 150,
        }
        assert SECRET.decode() not in runtime.read_text()

        settings.update(transmit_enabled=True, test_request={"id": "t1"})
        config.write_text(json.dumps(settings))
        await until(lambda: read(runtime).get("history"))
        entry = read(runtime)["history"][0]
        assert set(entry) == {
            "at",
            "kind",
            "alert_id",
            "event_type",
            "text",
            "outcome",
            "detail",
            "request_id",
        }
        assert (entry["outcome"], entry["request_id"]) == ("sent", "t1")

        settings["companion_port"] = second.port
        config.write_text(json.dumps(settings))
        await until(lambda: read(runtime)["companion"]["node_name"] == "Second")
        assert server.connections == 1 and second.connections == 1

        settings.update(channel_name="#wx", path_hash_mode=1)
        config.write_text(json.dumps(settings))
        await until(lambda: read(runtime)["transmit"]["channel_index"] == 1)
        assert read(runtime)["transmit"]["channel_name"] == "#wx"
        assert channel_key("#wx").hex() not in (tmp_path / "state.json").read_text()
        assert p.set_path_hash_mode(1) in second.received

        config.write_text("{broken")
        await until(lambda: read(runtime)["config_errors"])
        stop.set()
        await asyncio.wait_for(task, 2)
    assert read(runtime)["companion"]["state"] == "disconnected"


def test_missing_data_dir_env_exits_2():
    env = {k: v for k, v in os.environ.items() if k != "OPENHOP_PLUGIN_DATA"}
    result = subprocess.run(
        [sys.executable, "-m", "wxalerts_openhop.main"], env=env, capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "OPENHOP_PLUGIN_DATA" in result.stderr


def test_sigterm_stops_cleanly(tmp_path):
    (tmp_path / "config.json").write_text('{"companion_port": 1}')
    env = {**os.environ, "OPENHOP_PLUGIN_DATA": str(tmp_path)}
    process = subprocess.Popen(
        [sys.executable, "-m", "wxalerts_openhop.main"], env=env, stderr=subprocess.DEVNULL
    )
    try:
        deadline = time.monotonic() + 5
        while not (tmp_path / "runtime.json").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=3) == 0
    finally:
        process.kill()
