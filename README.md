# WxAlerts for openHop

An [openHop Repeater](https://docs.openhop.dev) plugin that sends new
life-threatening National Weather Service warnings for your repeater's area to
a MeshCore channel, from your [WxAlerts](https://wxalerts.org) account.

**Status: in development. There is no release to install yet.**

## What it will do

- Sign in to a WxAlerts account (Personal or Family, one repeater per account).
  This works; the live warning feed does not exist yet.
- Set itself up: one button on its page in the Repeater dashboard adds its
  own companion. You are never asked for a host or a port.
- Let you pick the area, the channel (`Public` or a hashtag channel such as
  `#weather`) and the warning types on that page.
- Send one short text message per warning, and one more each time it is
  upgraded, for example when a tornado becomes observed or a warning becomes a
  Particularly Dangerous Situation. Cancellations and expirations are not
  sent. No reposts, no forecasts, no replies to commands.

## What a warning looks like

Each message identifies the official warning, the affected area, when the
warning ends, and a practical action to stay safe. It is written for someone
who may not have cellular or internet access. For a simulated example:

> NWS Tornado Warning: parts of Sedgwick County, KS until 6:45 PM CDT. Shelter now in a sturdy building's lowest-floor interior room.

See the [public safety narrative standard](docs/mesh-narratives.md) for the
editorial contract and byte budget. The production WxAlerts feed is not yet
implemented.

## Airtime

The mesh is shared. Transmission is off until you turn it on, sends are spaced
apart, nothing is sent late after a restart or a reconnect, and a repeater that
hears another one send the same warning stays quiet. There is no cap on how
many warnings are sent: every new or upgraded warning goes out.

## Install

The plugin is distributed from this repository's releases as a Python wheel and
installed through the Repeater's Plugins page. It is not listed in the openHop
plugin catalogue. After installing, open the WxAlerts page and press **Set up**.

## What it changes on your Repeater

Set up adds one companion identity named `wxalerts`, bound to `127.0.0.1`.
The service adds the channel you choose to that companion and nothing else.
It holds no Repeater credential. **Remove companion**, under Advanced on the
page, turns transmission off, signs out of WxAlerts and deletes the companion;
then uninstall on the Plugins page.

Signing in opens wxalerts.org in your browser. The plugin never sees your
password. It keeps its own sign-in in its data directory and connects only to
`auth.wxalerts.org` and `api.wxalerts.org`. **Sign out** removes the Repeater
from your account.

Official NWS warnings are authoritative. This plugin relays them and is not a
substitute for a NOAA Weather Radio or Wireless Emergency Alerts.

## Development

The service has no runtime dependencies. Python 3.10 or newer.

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
[docs/contract.md](docs/contract.md).

To feed the service by hand, set `WXALERTS_OPENHOP_DEV_FEED` to a file and
append one JSON event per line:

```json
{"alert_id": "demo1", "kind": "new", "revision": 0, "event_type": "TO.W", "mesh_text": "DEMO ONLY: Tornado Warning for Example County, KS until 10:30 AM CST. In a real warning, shelter in a sturdy building.", "issued_at": 1798560000, "expires_at": 1798561800}
```

The text must start with `DEMO ONLY: ` or `TEST ONLY: `, or the line is
skipped. The example uses invented warning details and a fixed historical
timestamp; use current test timestamps only for a dry run. Keep transmission off when
injecting simulated warnings. The operator-requested test message is clearly
marked as a test; use a private channel for on-air testing.

## License and contributing

Copyright (c) 2026 WX Alerts, Inc. Licensed under the GNU Affero General
Public License, version 3. See [LICENSE](LICENSE). Issues and pull requests
are welcome; contributions are accepted under the same license.

Use of the WxAlerts service through this plugin is subject to the
[WxAlerts Terms of Service](https://wxalerts.org/terms).
