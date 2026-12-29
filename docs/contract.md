# Settings and status files

The service and the dashboard page share two JSON files in the plugin's data
directory (`$OPENHOP_PLUGIN_DATA`). The Repeater's settings API replaces
`config.json` whole; the service never writes it. The service writes
`runtime.json`; the page only reads it.

Plugin id: `wxalerts.alerts`.

## Setup

The operator is never asked where the Repeater or the companion is. The page,
using the operator's dashboard sign-in, adds one companion identity to the
Repeater (registration name `wxalerts`, node name `WxAlerts`, bound to
`127.0.0.1` on a port no other companion uses), writes that port to
`companion_port`, and copies the Repeater's path hash mode to
`path_hash_mode`. The service holds no Repeater credential: it only uses the
companion's frame port. Remove on the page turns transmission off and deletes
that companion.

When the service connects, and whenever the settings change, it applies
`path_hash_mode` and makes sure the chosen channel exists on the companion:

- `Public` uses the mesh's well-known public key.
- `#name` is a hashtag channel; its key is the first 16 bytes of
  SHA-256 of the name including the `#`.
- A missing channel is added in the first free place. A channel that is there
  under that name with a different key blocks transmission: nothing is ever
  sent to a channel whose key is not the expected one.

## config.json

| Key | Type | Default | Range and meaning |
| --- | --- | --- | --- |
| `companion_host` | string | `"127.0.0.1"` | Host of the companion frame server. Set by the page at setup, never asked of the operator. |
| `companion_port` | integer | `5050` | 1 to 65535. Set by the page at setup. |
| `path_hash_mode` | integer or null | `null` | 0, 1 or 2. The Repeater's own mode, copied by the page at setup; the service applies it to the companion. Null leaves the companion as it is. |
| `transmit_enabled` | boolean | `false` | Nothing is sent on the mesh while false. |
| `channel_name` | string or null | `null` | `Public`, or `#` followed by 1 to 30 of `a-z`, `0-9` and `-`. Null means not chosen. The service finds or adds it on the companion. |
| `event_types` | array of strings | the nine below | VTEC `phenomenon.significance` pairs to send, for example `TO.W`. |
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

## Alert narrative contract

New and upgrade events supply the canonical `mesh_text` from the WxAlerts
feed. See [Mesh warning narratives](mesh-narratives.md) for the recipient-facing
editorial rules and 136-byte canonical budget. The relay does not rewrite the
warning. Cancellations and expirations do not produce a broadcast.

## runtime.json

Written atomically at least every 15 seconds and on every change.

```json
{
  "version": "0.1.1",
  "updated_at": 1798560000.0,
  "companion": {
    "state": "connected",
    "host": "127.0.0.1",
    "port": 5050,
    "node_name": "WxAlerts",
    "last_error": null,
    "channels": [{"index": 0, "name": "Public"}]
  },
  "feed": {"source": "none", "state": "not_configured", "detail": "Account sign-in is not available in this version."},
  "transmit": {
    "enabled": false,
    "warning_types_enabled": 9,
    "blocked_reason": null,
    "channel_name": null,
    "channel_index": null,
    "text_budget_bytes": 150
  },
  "config_errors": [],
  "history": [
    {
      "at": 1798559990.0,
      "kind": "new",
      "alert_id": "a1b2c3d4",
      "event_type": "TO.W",
      "text": "NWS Tornado Warning: parts of Sedgwick County, KS until 6:45 PM CDT. Shelter now in a sturdy building's lowest-floor interior room.",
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
- `feed.source`: `none` for the unconfigured feed, `developer` for the local
  test file, or `live` for a future authenticated production feed. A connected
  developer or unidentified feed does not establish live warning readiness.
- `transmit.warning_types_enabled`: the number of configured warning types
  currently applied by the service (zero means no warnings are selected).
- `transmit.blocked_reason`: null, or one short sentence saying why nothing can
  be sent even though `enabled` is true (no channel chosen, companion name too
  long, settings errors, the channel has a different key on the companion, the
  companion has no free place for the channel, the channel is still being set
  up).
- `transmit.channel_name` is the chosen name; `transmit.channel_index` is where
  it is on the companion, or null while it is not there.
- The dashboard reports readiness only from a fresh service status, the live
  feed, an enabled relay, a prepared companion/channel, and a nonzero warning
  type count. Readiness does not guarantee reception by a mesh radio. The preview
  uses illustrative examples locally; selecting an example never requests a send.
- `history`: newest first, at most 50 entries. `kind` is `new`, `upgrade` or
  `test`. `request_id` is the `test_request.id` for a test, otherwise null.
- `outcome`:

| Value | Meaning |
| --- | --- |
| `sent` | The companion accepted the message for transmission. |
| `dry_run` | Transmission is off; this is what would have been sent. |
| `heard_on_mesh` | Another repeater already sent the same text. |
| `stale` | Too old, or already expired, when its turn came. |
| `too_long` | The text is over 136 UTF-8 bytes, or does not fit one packet with this companion name. |
| `rejected` | The text did not pass a relay check; `detail` says which. See [Mesh warning narratives](mesh-narratives.md). |
| `transmit_off` | Transmission was turned off or blocked while it waited. |
| `failed` | The companion refused it or the connection dropped. |
