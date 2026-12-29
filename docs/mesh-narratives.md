# Mesh warning narratives

## Audience and editorial contract

Write for someone who may have only a MeshCore receiver and no internet,
radar, original warning, or weather training. The text is a public safety
message, not a meteorological bulletin or an operator log. The National
Weather Service (NWS) remains the warning authority; WxAlerts relays its
information in plain English.

Each new or upgraded warning must stand on its own and answer:

1. **What:** the official warning type and critical, verified threat or
   escalation, including an official emergency designation when applicable.
2. **Where:** recognizable geographic names with state or other disambiguation.
   Say "parts of" where the warning polygon covers only part of a county;
   never imply all of a county or all mesh recipients are under a warning.
3. **When:** the warning's applicable end time in local time with the time
   zone; include the date/day if necessary to avoid ambiguity. Do not invent
   a deadline when the source gives none.
4. **What to do:** a direct, hazard-specific protective action consistent with
   the source warning and official safety guidance.

Use natural sentences and a calm, urgent tone. Preserve radar-indicated versus
confirmed or observed status, official emergency/PDS designations, and relevant
verified impacts when supplied. Never add unverified observations, severity,
places, times, impacts or evacuation orders. Reserve "confirmed" for source
material that actually confirms the hazard. Do not rely on a URL or a prior
message for essential safety instructions. Do not expose alert IDs, VTEC codes,
revision numbers, or delivery state in the broadcast.

## Feed and size contract

The plugin writes the text from the alert data WxAlerts sends
(`src/wxalerts_openhop/compose.py`). Nothing in it depends on the account or the
repeater, so repeaters on the same version produce the same text for the same
warning and the text-based duplicate suppression works. An upgraded message must
still identify the warning and area, not merely say "upgrade."

County and zone names and time zones come from the bundled
`ugc.tsv`, built by `tools/make_ugc_table.py` from the
[NWS zone and county correlation file](https://www.weather.gov/gis/ZoneCounty)
(16 April 2026 edition). Times are shown in the first named place's zone.

Use at most **136 UTF-8 bytes** for canonical messages, including punctuation
and spaces. The transport permits 160 bytes for the node name, ": ", and text
combined; the plugin applies its existing per-node budget and refuses anything
that does not fit. Shorten redundant wording or use accurate compact place
descriptions before sacrificing protective action. Do not blindly truncate or
invent a geographic simplification. If a faithful warning cannot be expressed
within the budget, report the inability to produce a canonical message rather
than knowingly sending misleading text.

When space is short the message names fewer places and counts the rest, then
drops optional hail and wind detail and uses a shorter action. If it still does
not fit, or no code is known, nothing is sent and the service logs it.

## What the plugin checks

The relay cannot judge whether a narrative is true to its warning; that is the
feed's job. It does refuse text that could not have come from this standard.
A new or upgraded message is not sent when it:

| Check | Outcome |
| --- | --- |
| is longer than 136 UTF-8 bytes | `too_long` |
| does not name the National Weather Service (`NWS` or the full name) | `rejected` |
| does not end in a complete sentence (`.` or `!`, no trailing ellipsis) | `rejected` |
| contains a web address | `rejected` |
| contains a warning code such as a VTEC string | `rejected` |

Control characters and line breaks are refused when the event is read. A
refused message appears in the page's recent activity with the reason. Nothing
is trimmed or reworded to make it pass, and the spacing between sends and
duplicate suppression apply unchanged to everything that does pass.

## Illustrative examples

These are fabricated development examples, not active warnings or a fixed
template to broadcast with these values. Place names, timing, threat details
and advice must come from validated warning data and appropriate guidance.
The example messages are all within the canonical byte budget.

| Event type | Kind | Example mesh text |
| --- | --- | --- |
| `TO.W` | new | NWS Tornado Warning: parts of Sedgwick County, KS until 6:45 PM CDT. Shelter now in a sturdy building's lowest-floor interior room. |
| `TO.W` | upgrade | NWS Tornado Warning: parts of Sedgwick County, KS until 7 PM CDT. Tornado confirmed. Shelter now in a lowest-floor interior room. |
| `SV.W` | new | NWS Severe Thunderstorm Warning until 7:15 PM CDT for parts of Harvey County, KS. Get inside and stay away from windows. |
| `FF.W` | new | NWS Flash Flood Warning until 9:30 PM CDT for parts of Reno County, KS. Move to higher ground. Never drive through floodwater. |
| `SQ.W` | new | NWS Snow Squall Warning until 4 PM CST for parts of Ellis County, KS. Sudden whiteouts and icy roads. Delay travel. |
| `BZ.W` | new | NWS Blizzard Warning for parts of Sherman, Wallace and Thomas counties, KS until 8 PM CST. Whiteout conditions likely. Avoid travel. |
| `IS.W` | new | NWS Ice Storm Warning until 6 AM CST for parts of Saline County, KS. Dangerous ice on roads and power lines. Avoid travel. |
| `EW.W` | new | NWS Extreme Wind Warning until 2 AM EDT for parts of Monroe County, FL. Shelter now in an interior room away from windows. |
| `HU.W` | new | NWS Hurricane Warning for parts of coastal Florida until 8 PM EDT Tue. Follow local officials' instructions and evacuation orders. |
| `TS.W` | new | NWS Tsunami Warning for coastal Example County until 8 PM PDT. If in a tsunami hazard zone, move inland or to higher ground now. |

An operator-requested test transmission must be clearly distinguished from a
weather emergency:

> TEST ONLY: WxAlerts is testing mesh warning delivery. No weather emergency is being reported by this message.

An NWS weekly radio test, when the operator has turned those on, names the
issuing office:

> TEST ONLY: NWS KLBF weekly radio test relayed by WxAlerts. No weather emergency.

The developer feed is held to the same rule. It only passes a line whose text
starts with `DEMO ONLY: ` or `TEST ONLY: `; any other line is skipped and
logged. Text marked this way is a demonstration, so it is not required to name
the National Weather Service and should not.

For protective-action guidance, see [NWS weather safety](https://www.weather.gov/safety/),
[NWS snow squall safety](https://www.weather.gov/safety/winter-snow-squall), and
[NWS tsunami safety](https://www.weather.gov/safety/tsunami-during).
The official warning and local emergency officials remain authoritative.
