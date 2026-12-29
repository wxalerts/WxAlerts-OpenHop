# Settings and status files

The service and the dashboard page share two JSON files in the plugin's data
directory (`$OPENHOP_PLUGIN_DATA`). The Repeater's settings API replaces
`config.json` whole; the service never writes it. The service writes
`runtime.json`; the page only reads it.

Plugin id: `wxalerts.alerts`.

## config.json

| Key | Type | Default | Range and meaning |
| --- | --- | --- | --- |
| `companion_host` | string | `"127.0.0.1"` | Host of the Repeater companion frame server. |
| `companion_port` | integer | `5050` | 1 to 65535. |
| `transmit_enabled` | boolean | `false` | Nothing is sent on the mesh while false. |
| `channel_index` | integer or null | `null` | 0 to 39. The channel slot of the companion to send on. Null means not chosen. |
| `event_types` | array of strings | the nine below | VTEC `phenomenon.significance` pairs to send, for example `TO.W`. |
| `max_sends_per_hour` | integer | `12` | 1 to 30. Counts every packet, test messages included. |
| `min_seconds_between_sends` | integer | `30` | 5 to 600. |
| `send_jitter_seconds` | integer | `8` | 0 to 30. Random wait before a send, so another repeater's copy can be heard first. |
| `stale_after_seconds` | integer | `300` | 60 to 1800. An alert older than this is dropped, never sent late. |
| `log_level` | string | `"INFO"` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |
| `test_request` | object or null | `null` | `{"id": "<string, 1 to 64 chars>"}`. A new id asks the service for one test message. |

Default `event_types`: `TO.W`, `SV.W`, `FF.W`, `EW.W`, `HU.W`, `BZ.W`, `IS.W`,
`SQ.W`, `TS.W` (tornado, severe thunderstorm, flash flood, extreme wind,
hurricane, blizzard, ice storm, snow squall, tsunami warnings).

Unknown keys are ignored by the service and preserved by the page. A key with
a wrong type or out of range value falls back to its default and is reported
in `config_errors`; transmission is blocked while any error is present.

## runtime.json

Written atomically at least every 15 seconds and on every change.

```json
{
  "version": "0.1.0",
  "updated_at": 1798560000.0,
  "companion": {
    "state": "connected",
    "host": "127.0.0.1",
    "port": 5050,
    "node_name": "WxAlerts",
    "last_error": null,
    "channels": [{"index": 0, "name": "Public"}]
  },
  "feed": {"state": "not_configured", "detail": "Account sign-in is not available in this version."},
  "transmit": {
    "enabled": false,
    "blocked_reason": null,
    "channel_index": null,
    "channel_name": null,
    "text_budget_bytes": 150,
    "sends_last_hour": 0,
    "max_sends_per_hour": 12
  },
  "config_errors": [],
  "history": [
    {
      "at": 1798559990.0,
      "kind": "new",
      "alert_id": "a1b2c3d4",
      "event_type": "TO.W",
      "text": "Tornado Warning ...",
      "outcome": "dry_run",
      "detail": "",
      "request_id": null
    }
  ]
}
```

- Times are Unix seconds.
- `companion.state`: `connecting`, `connected` or `disconnected`.
- `feed.state`: `not_configured`, `connecting`, `connected` or `disconnected`.
- `transmit.blocked_reason`: null, or one short sentence saying why nothing can
  be sent even though `enabled` is true (no channel chosen, companion name too
  long, configuration errors, channel slot empty).
- `history`: newest first, at most 50 entries. `kind` is `new`, `upgrade` or
  `test`. `request_id` is the `test_request.id` for a test, otherwise null.
- `outcome`:

| Value | Meaning |
| --- | --- |
| `sent` | The companion accepted the message for transmission. |
| `dry_run` | Transmission is off; this is what would have been sent. |
| `heard_on_mesh` | Another repeater already sent the same text. |
| `rate_limited` | The hourly cap was reached. |
| `stale` | Too old, or already expired, when its turn came. |
| `too_long` | The text does not fit one packet with this companion name. |
| `transmit_off` | Transmission was turned off or blocked while it waited. |
| `failed` | The companion refused it or the connection dropped. |
