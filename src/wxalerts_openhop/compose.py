"""Writes the channel text for a warning. See docs/mesh-narratives.md.

Every repeater must write the same bytes for the same warning, so nothing here depends on the
account or on the repeater's clock. When a faithful message cannot fit there is none: it is
never cut.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .places import Place, lookup
from .text import MESH_TEXT_MAX_BYTES, fits

# threat.level, lowest first. A higher rank is sent again.
LEVELS = ("observed", "considerable", "destructive", "pds", "emergency")

# Warning name, the protective action, and a shorter one for when space is tight.
HAZARDS = {
    "TO": (
        "Tornado Warning",
        "Shelter now in a lowest-floor interior room.",
        "Take shelter now.",
    ),
    "SV": ("Severe Thunderstorm Warning", "Get inside, away from windows.", "Get inside now."),
    "FF": (
        "Flash Flood Warning",
        "Move to higher ground. Never drive into water.",
        "Seek higher ground.",
    ),
    "EW": (
        "Extreme Wind Warning",
        "Shelter now in an interior room away from windows.",
        "Take shelter now.",
    ),
    "HU": ("Hurricane Warning", "Follow local evacuation orders.", "Follow local orders."),
    "BZ": ("Blizzard Warning", "Whiteout conditions. Avoid travel.", "Avoid travel."),
    "IS": ("Ice Storm Warning", "Ice on roads and power lines. Avoid travel.", "Avoid travel."),
    "SQ": ("Snow Squall Warning", "Sudden whiteouts and icy roads. Delay travel.", "Delay travel."),
    "TS": (
        "Tsunami Warning",
        "If near the coast, move inland or to high ground now.",
        "Move to high ground.",
    ),
}


def radio_test_text(office: str) -> str:
    return f"TEST ONLY: NWS {office} weekly radio test relayed by WxAlerts. No weather emergency."


def threat_level(threat: object) -> int:
    value = threat.get("level") if isinstance(threat, dict) else None
    return LEVELS.index(value) + 1 if value in LEVELS else 0


def _wording(phenomena: str, name: str, threat: dict) -> tuple[str, str, str]:
    """The title, the threat sentences that must be said, and those that may be dropped."""

    def is_(key: str, value: str) -> bool:
        tag = threat.get(key)
        return isinstance(tag, str) and tag.lower() == value

    def number(key: str) -> float | None:
        value = threat.get(key)
        return value if type(value) in (int, float) else None

    emergency = threat.get("tornado_emergency") is True
    title = f"NWS {name}"
    if phenomena == "TO" and emergency:
        title = "NWS TORNADO EMERGENCY"
    elif phenomena == "FF" and threat.get("flash_flood_emergency") is True:
        title = "NWS FLASH FLOOD EMERGENCY"
    must, may = [], []
    if phenomena == "TO":
        if is_("tornado_detection", "observed"):
            must.append("Tornado observed.")
        elif is_("tornado_detection", "radar indicated"):
            must.append("Radar indicated.")
        if threat.get("pds") is True and not emergency:
            must.append("Particularly dangerous.")
    elif phenomena == "FF" and is_("flash_flood_detection", "observed"):
        must.append("Flooding observed.")
    damage = ("thunderstorm_damage_threat", "flash_flood_damage_threat")
    if any(is_(key, "destructive") for key in damage):
        must.append("Destructive threat.")
    elif any(is_(key, "considerable") for key in damage):
        must.append("Considerable damage threat.")
    if phenomena == "SV":
        if (wind := number("max_wind_gust_mph")) is not None:
            may.append(f"{wind:g} mph wind.")
        if (hail := number("max_hail_size_in")) is not None and hail >= 1:
            may.append(f"{hail:g} inch hail.")
    return title, " ".join(must), " ".join(may)


def _list(names: list[str]) -> str:
    """`A, B and C`."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _group(places: list[Place]) -> str:
    """`Sedgwick and Harvey counties, KS`, one group per state and kind."""
    groups: dict[tuple[str, bool], list[str]] = {}
    for place in places:
        groups.setdefault((place.code[:2], place.code[2] == "C"), []).append(place.name)
    parts = []
    for (state, county), names in groups.items():
        one = len(names) == 1
        if not county or state == "AK":
            kind = ""
        elif state == "LA":
            kind = " Parish" if one else " parishes"
        else:
            kind = " County" if one else " counties"
        parts.append(f"{_list(names)}{kind}, {state}")
    return "; ".join(parts)


def _wheres(named: list[Place], total: int, partial: bool):
    """The ways to say where, fullest first. A code with no name is counted, not guessed."""
    prefix = "parts of " if partial else ""
    for count in range(len(named), 0, -1):
        more = f" and {total - count} more" if total > count else ""
        yield f"{prefix}{_group(named[:count])}{more}"


def _clock(ends: datetime, issued: datetime | None, time_zone: str) -> str:
    """`6:45 PM CDT`, with the weekday when the end is far enough off to be read as today."""
    local = ends.astimezone(ZoneInfo(time_zone))
    minutes = f":{local.minute:02}" if local.minute else ""
    text = f"{local.hour % 12 or 12}{minutes} {'PM' if local.hour >= 12 else 'AM'} {local.tzname()}"
    far = issued is None or ends - issued > timedelta(hours=18)
    return f"{text} {local:%a}" if far else text


def compose(alert: dict, issued: datetime | None, ends: datetime) -> str | None:
    """The text for one alert message, or None when this alert gets none."""
    phenomena = alert.get("phenomena")
    if (
        alert.get("significance") != "W"
        or alert.get("origin", "nws") != "nws"
        or not isinstance(phenomena, str)
        or phenomena not in HAZARDS
    ):
        return None
    ugc = alert.get("ugc")
    if not isinstance(ugc, list):
        return None
    named = [place for code in ugc if (place := lookup(code))]
    if not named:
        return None
    name, long, short = HAZARDS[phenomena]
    threat = alert.get("threat")
    title, must, may = _wording(phenomena, name, threat if isinstance(threat, dict) else {})
    # The local time of the first named place; the zone is always written out.
    until = _clock(ends, issued, named[0].time_zone)
    # A polygon covers only parts of the named places.
    partial = alert.get("geometry_source") != "ugc"
    for where in _wheres(named, len(ugc), partial):
        for extra, action in ((may, long), (may, short), ("", short)):
            tail = " ".join(s for s in (must, extra, action) if s)
            text = f"{title}: {where} until {until}. {tail}"
            if fits(text, MESH_TEXT_MAX_BYTES):
                return text
    return None
