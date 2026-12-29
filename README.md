# WxAlerts for openHop

**Life-threatening weather warnings, delivered to your mesh.**

When severe weather threatens your community, not everyone has a reliable
cellular signal or internet connection. A working MeshCore network can help
keep weather information within reach.

[WxAlerts](https://wxalerts.org) for [openHop](https://docs.openhop.dev) is being
built to bring official National Weather Service warnings to MeshCore networks.
A connected openHop Repeater will relay short, actionable warnings to a channel
your community already uses. People on the selected channel within reach of the mesh can read those
messages on a MeshCore device without needing a mobile data connection of
their own.

> [!IMPORTANT]
> **Currently in development.** The dashboard, companion setup, account
> sign-in, test messaging and the live weather feed are implemented. Warnings
> follow the saved places on your WxAlerts account. There is no public release to
> install, and the plugin should not be relied on for live weather warnings.

## What a warning will look like

Plain language, with no link you have to open to find out what to do. Just the
warning, the affected area, when it ends, and a clear action to stay safe.

**Illustrative example — not an active warning:**

> NWS Tornado Warning: parts of Sedgwick County, KS until 6:45 PM CDT. Shelter now in a sturdy building's lowest-floor interior room.

Every message is designed to fit into a single mesh transmission and make
sense on its own, including when a recipient has no access to the original
warning. Significant upgrades, such as an observed tornado or a Particularly
Dangerous Situation designation, will be relayed as updated warnings.

## Which warnings will be supported?

The plugin is focused on urgent warnings, rather than routine weather updates
or forecasts.

- Tornado Warning
- Severe Thunderstorm Warning
- Flash Flood Warning
- Extreme Wind Warning
- Hurricane Warning
- Blizzard Warning
- Ice Storm Warning
- Snow Squall Warning
- Tsunami Warning

Operators can select the warning types they want to relay. Once the live feed
is available, the plugin will relay new warnings and significant upgrades,
not cancellations, expirations, forecasts or routine updates.

## Designed for mesh operators

Manage WxAlerts directly from the openHop Repeater dashboard. There's no
separate configuration file to edit for normal operation.

- **At-a-glance status:** See whether the weather feed, repeater companion and
  selected channel are ready to deliver live warnings.
- **Your channel, your choice:** Select the Public channel or a hashtag
  channel such as `#weather`.
- **Message previews:** Explore examples of the supported warning types
  without sending anything over the air.
- **Test transmission:** Send a clearly identified test message after
  confirming your destination.
- **Recent activity:** See what the plugin attempted to send, which messages
  were skipped and why. A message accepted by the companion is not a
  guarantee that anyone on the mesh received it.

The dashboard supports light and dark themes and works on smaller screens.

## Respecting your mesh

Mesh airtime is shared by everyone. WxAlerts is designed to get important
warnings out without flooding the network.

- Transmission starts off and stays off until the operator enables it.
- Messages are spaced apart, with an optional short random delay to give
  nearby repeaters a chance to relay a warning first.
- If the companion hears the same warning on the selected channel, the
  plugin can skip its duplicate.
- Old or expired warnings are not sent. Warnings are not repeatedly
  rebroadcast just because they are still active.

There is no fixed hourly warning quota. Transmission remains subject to
channel availability, message checks, freshness and the mesh's shared airtime.

## Getting started

Public installation will be available through this project's
[GitHub releases](https://github.com/wxalerts/WxAlerts-OpenHop/releases). The
plugin is not currently listed in the openHop plugin catalogue.

Once an installable release is available, follow these steps to set up and
test the relay:

1. Download the plugin package from the releases page and install it through
   the openHop Repeater's **Plugins** page.
2. Open **WxAlerts** and select **Set up**. The plugin creates its own
   companion identity; you don't need to enter a host or port.
3. Select **Sign in** and connect your WxAlerts account. Your browser opens
   wxalerts.org and returns to your Repeater.
4. Select your destination channel and the warning types to relay.
5. Enable **Relay weather warnings** and save your settings. If testing,
   use a dedicated test channel and let your mesh community know.
6. Check the dashboard status and, if desired, confirm a test transmission.

A Personal or Family WxAlerts account connects one repeater. The plugin never
sees your password, and you can disconnect the repeater from its dashboard or
from your account on wxalerts.org.

Selecting the area to monitor is planned for the live-feed integration. Until
then, the dashboard can be used for testing, but an enabled relay does **not**
mean live weather warnings are being received.

When live delivery becomes available, the repeater will need a working
connection to the WxAlerts service. MeshCore radio coverage and equipment
availability also affect whether the messages reach recipients.

### Removing WxAlerts

Open **Advanced transmission settings** in the WxAlerts dashboard and choose
the option to remove the companion. This turns transmission off, disconnects
your WxAlerts account and removes the WxAlerts companion identity. You can then uninstall the plugin from the
Repeater's Plugins page.

## An additional layer of weather awareness

WxAlerts is intended to supplement, not replace, existing emergency warning
systems. The National Weather Service remains the official warning authority.
Mesh delivery is best-effort and should never be your only way of receiving
life-threatening weather warnings.

Keep other warning sources available, including the WxAlerts mobile app,  NOAA Weather Radio, Wireless
Emergency Alerts and official local emergency information.

## Follow the project

- Visit [WxAlerts.org](https://wxalerts.org) to learn more about WxAlerts.
- Follow [GitHub releases](https://github.com/wxalerts/WxAlerts-OpenHop/releases)
  for installable versions.
- Share feedback or report problems through
  [GitHub issues](https://github.com/wxalerts/WxAlerts-OpenHop/issues).

## For developers and contributors

Want to help improve the plugin? See the
[development guide](docs/development.md), the
[mesh warning narrative standard](docs/mesh-narratives.md) and the
[settings and status contract](docs/contract.md).

Copyright (c) 2026 WX Alerts, Inc. This project is licensed under the GNU
Affero General Public License, version 3. See [LICENSE](LICENSE). Issues and
pull requests are welcome; contributions are accepted under the same license.

Use of the WxAlerts service through this plugin is subject to the
[WxAlerts Terms of Service](https://wxalerts.org/terms).
