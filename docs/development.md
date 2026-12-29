# Development guide

[Back to the project overview](../README.md)

This guide is for contributors who want to run, test or build the plugin
from source. Run the commands below from the repository root.

## Local development

The service needs Python 3.10 or newer and `paho-mqtt`, for the connection to
WxAlerts.

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check .
.venv/bin/pytest
.venv/bin/python -m build --wheel
.venv/bin/python tests/check_wheel.py dist/*.whl
```

Work on the dashboard page without a Repeater:

```sh
python3 tools/ui_dev_server.py
```

Then open the address it prints. `--scenario` picks `setup`, `ready`,
`fresh`, `disconnected` or `blocked`.

The dashboard shows live-warning readiness independently of the relay switch.
The message preview uses illustrative text only; selecting a sample never
transmits it. The actual test transmission still requires a separate
confirmation and a prepared, enabled channel.

Run the local dashboard checks (Node.js 22 or newer):

```sh
node --test tests/dashboard_unit.cjs
npm install --no-save --no-package-lock playwright@1.62.1
npx playwright install chromium
node --test tests/dashboard_browser.cjs
```

The browser checks use the offline developer server, not a repeater or radio.
CI also runs them and publishes desktop and mobile preview screenshots.

The settings and status files the service and the page share are described in
[settings and status contract](contract.md).

To feed the service by hand, set `WXALERTS_OPENHOP_DEV_FEED` to a file and
append one JSON event per line:

```json
{"alert_id": "demo1", "kind": "new", "revision": 0, "event_type": "TO.W", "mesh_text": "DEMO ONLY: Tornado Warning for Example County, KS until 10:30 AM CST. In a real warning, shelter in a sturdy building.", "issued_at": 1798560000, "expires_at": 1798561800}
```

The text must start with `DEMO ONLY: ` or `TEST ONLY: `, or the line is
skipped. The example uses invented warning details and a fixed historical
timestamp; use current test timestamps only for a dry run. Keep transmission
off when injecting simulated warnings. The operator-requested test message is clearly
marked as a test; use a dedicated test channel and coordinate with local mesh
operators before on-air testing.

## Further reference

- [Mesh warning narratives](mesh-narratives.md) — recipient-facing message
  content and byte limits.
- [Settings and status contract](contract.md) — configuration and runtime
  contract between the service and dashboard.
- [Plugin manifest](../openhop-plugin.json) — plugin identity and entrypoints.

## Contributing

Issues and pull requests are welcome; contributions are accepted under the
GNU Affero General Public License, version 3. See [LICENSE](../LICENSE).
