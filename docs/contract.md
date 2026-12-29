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
| `account_request` | object or null | `null` | One sign-in step, see [Account](#account). A new `id` runs it once. |
| `relay_nws_tests` | boolean | `false` | Relay NWS weekly radio tests for the account's saved places. |
| `test_request` | object or null | `null` | `{"id": "<string, 1 to 64 chars>"}`. A new id asks the service for one test message. |

Default `event_types`: `TO.W`, `SV.W`, `FF.W`, `EW.W`, `HU.W`, `BZ.W`, `IS.W`,
`SQ.W`, `TS.W` (tornado, severe thunderstorm, flash flood, extreme wind,
hurricane, blizzard, ice storm, snow squall, tsunami warnings).

Unknown keys are ignored by the service and preserved by the page. A key with
a wrong type or out of range value falls back to its default and is reported
in `config_errors`; transmission is blocked while any error is present.

## Account

Signing in is OAuth 2.0 with PKCE, using a public client. Every Repeater has
its own address, so the sign-in service always returns to
`https://wxalerts.org/openhop/return/`, which shows the operator which Repeater
is being connected and sends the result back to the page.

1. The page writes `{"id", "action": "sign_in", "return_url", "name"}`.
   `return_url` is the page's own address and `name` is the Repeater's node name.
2. The service creates the PKCE verifier and the state, and reports
   `account.authorize_url`. The page opens it.
3. The browser comes back with `code` and `state` in the URL fragment. The page
   clears them from the address bar and writes
   `{"id", "action": "finish", "code", "state"}` (no `code` if the sign-in was
   refused or cancelled).
4. The service checks the state, exchanges the code, registers this Repeater on
   the account and stores the login it gets.

`{"id", "action": "sign_out"}` removes this Repeater from the account, revokes
the sign-in and deletes it here. Remove companion does the same.

The verifier, the tokens and the feed login stay in `account.json` in the data
directory, readable only by the service's user. They are never in
`config.json`, `runtime.json` or the log. A code in `config.json` works once,
for a few minutes, and only with the verifier.

While signed in, the service holds an MQTT connection to WxAlerts open and
listens on its own status topic. At start, every five minutes, and within 15
seconds of a lost connection or a notice that its login was turned off, it
reports to the account and reads back its standing. A Repeater removed on wxalerts.org signs out and never signs
itself back in. One the plan no longer covers is paused and resumes by itself.

| `account` key | Meaning |
| --- | --- |
| `state` | `signed_out`, `signing_in`, `signed_in` or `paused`. |
| `code` | null, `plan_required`, `instance_limit` or `still_listed` (signed out here, but the account may still list this Repeater). |
| `detail` | Empty, or one sentence for the operator. |
| `request_id` | The last `account_request.id` that finished. |
| `authorize_url` | Where to sign in, while a sign-in is waiting. |

`connection` in `runtime.json` is the state of the MQTT connection: `state` is
`off` (not signed in, or paused), `connecting`, `connected` or `disconnected`,
and `detail` is empty or one sentence for the operator.

## Live feed

On the same connection the service subscribes to `V2/{account}/NWS/#`, where
`{account}` is the login's `v2_key`, else its `v2_user_id`. That topic carries
the alerts of the account's saved places, so those places are the Repeater's
area. The plugin writes each message's text
itself from `phenomena`, `significance`, `ugc`, `ends` (or `expires`),
`geometry_source`, `threat` and `origin` (see
[Mesh warning narratives](mesh-narratives.md)). An alert it has no wording for,
or with no known county or zone code, is ignored. `threat.level` ranks the
warning: a higher one than already handled for that alert is an upgrade. A
message whose `status` is not `active` drops anything still waiting for that
alert. Nothing is retained or backfilled, and a warning first issued longer ago
than `stale_after_seconds` is not announced unless its `threat.level` is set.

The service also subscribes to `V2/{account}/TEST/#`, where NWS weekly radio
tests for those places arrive. With `relay_nws_tests` on, one is relayed as a
`TEST ONLY: ` line under the same spacing, age and duplicate rules as a warning,
and shows in recent activity as `nws_test`. A server that does not allow that
topic yet leaves the warnings working. Not every NWS office issues a text test.

Every request has a time limit. An HTTPS step gets 15 seconds and the whole
request 30. Opening the MQTT connection gets 30 seconds, and a silent one is
noticed within about 45 seconds. It is tried again after 2 seconds, then less
often, up to every two minutes.

## Alert narrative contract

The plugin writes the warning text from the alert's fields. See
[Mesh warning narratives](mesh-narratives.md) for the editorial rules and the
136-byte budget. Cancellations and expirations do not produce a broadcast.

## runtime.json

Written atomically at least every 15 seconds and on every change.

```json
{
  "version": "0.3.0",
  "updated_at": 1798560000.0,
  "companion": {
    "state": "connected",
    "host": "127.0.0.1",
    "port": 5050,
    "node_name": "WxAlerts",
    "last_error": null,
    "channels": [{"index": 0, "name": "Public"}]
  },
  "account": {"state": "signed_out", "code": null, "detail": "", "request_id": null, "authorize_url": null},
  "connection": {"state": "off", "detail": ""},
  "feed": {"source": "live", "state": "not_configured", "detail": "Sign in to receive warnings."},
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
- `feed.source`: `live` for the WxAlerts feed, or `developer` for the local
  test file. A connected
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
