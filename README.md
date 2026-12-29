# WxAlerts for openHop

An [openHop Repeater](https://docs.openhop.dev) plugin that sends new
life-threatening National Weather Service warnings for your repeater's area to
a MeshCore channel, from your [WxAlerts](https://wxalerts.org) account.

**Status: in development. There is no release to install yet.**

## What it will do

- Sign in to a WxAlerts account (Personal or Family, one repeater per account).
- Set itself up: one button on its page in the Repeater dashboard adds its
  own companion. You are never asked for a host or a port.
- Let you pick the area, the channel (`Public` or a hashtag channel such as
  `#weather`) and the warning types on that page.
- Send one short text message per warning, and one more each time it is
  upgraded, for example when a tornado becomes observed or a warning becomes a
  Particularly Dangerous Situation. Cancellations and expirations are not
  sent. No reposts, no forecasts, no replies to commands.

## Airtime

The mesh is shared. Transmission is off until you turn it on, sends are capped,
nothing is sent late after a restart or a reconnect, and a repeater that hears
another one send the same warning stays quiet.

## Install

The plugin is distributed from this repository's releases as a Python wheel and
installed through the Repeater's Plugins page. It is not listed in the openHop
plugin catalogue. After installing, open the WxAlerts page and press **Set up**.

## What it changes on your Repeater

Set up adds one companion identity named `wxalerts`, bound to `127.0.0.1`.
The service adds the channel you choose to that companion and nothing else.
It holds no Repeater credential. **Remove**, under Advanced on the page, turns
transmission off and deletes the companion; then uninstall on the Plugins page.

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

The settings and status files the service and the page share are described in
[docs/contract.md](docs/contract.md).

To feed the service by hand, set `WXALERTS_OPENHOP_DEV_FEED` to a file and
append one JSON event per line:

```json
{"alert_id": "demo1", "kind": "new", "revision": 0, "event_type": "TO.W", "mesh_text": "Tornado Warning for Example County until 6:45 PM. demo1", "issued_at": 1798560000, "expires_at": 1798561800}
```

With transmission off, the page shows what would have been sent and nothing
goes on air. Anything sent with transmission on reaches a real, shared mesh:
use a private channel for testing.

## License and contributing

Copyright (c) 2026 WX Alerts, Inc. Licensed under the GNU Affero General
Public License, version 3. See [LICENSE](LICENSE). Issues and pull requests
are welcome; contributions are accepted under the same license.

Use of the WxAlerts service through this plugin is subject to the
[WxAlerts Terms of Service](https://wxalerts.org/terms).
