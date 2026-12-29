# WxAlerts for openHop

An [openHop Repeater](https://docs.openhop.dev) plugin that sends new
life-threatening National Weather Service warnings for your repeater's area to
a MeshCore channel, from your [WxAlerts](https://wxalerts.org) account.

**Status: in development. There is no release to install yet.**

## What it will do

- Sign in to a WxAlerts account (Personal or Family, one repeater per account).
- Let you pick the area, the channel and the warning types on its own page in
  the Repeater dashboard.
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
plugin catalogue.

Official NWS warnings are authoritative. This plugin relays them and is not a
substitute for a NOAA Weather Radio or Wireless Emergency Alerts.

## License and contributing

Free to install and run as published. The source is public so you can read
it, but it is not open source: modified versions may not be run or
distributed. See [LICENSE](LICENSE). Issues and pull requests are welcome.
