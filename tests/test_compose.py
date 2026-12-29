from __future__ import annotations

from datetime import datetime

import pytest

from wxalerts_openhop.compose import HAZARDS, compose, threat_level
from wxalerts_openhop.events import DEFAULT_EVENT_TYPES
from wxalerts_openhop.narrative import check
from wxalerts_openhop.places import _table, lookup
from wxalerts_openhop.text import MESH_TEXT_MAX_BYTES, utf8_len

ISSUED = datetime.fromisoformat("2026-06-01T23:00:00+00:00")
ENDS = datetime.fromisoformat("2026-06-01T23:45:00+00:00")


def text(phenomena="TO", ugc=("KSC173",), ends=ENDS, **changes):
    alert = {
        "phenomena": phenomena,
        "significance": "W",
        "ugc": list(ugc),
        "geometry_source": "polygon",
        "origin": "nws",
        "threat": None,
    }
    return compose(alert | changes, ISSUED, ends)


def test_a_tornado_warning_says_what_where_when_and_what_to_do():
    assert text(threat={"tornado_detection": "radar indicated"}) == (
        "NWS Tornado Warning: parts of Sedgwick County, KS until 6:45 PM CDT. "
        "Radar indicated. Shelter now in a lowest-floor interior room."
    )


def test_an_emergency_raises_the_level_and_changes_the_text():
    threat = {"level": "emergency", "tornado_emergency": True, "tornado_detection": "observed"}
    said = text(threat=threat)
    assert said.startswith("NWS TORNADO EMERGENCY: ")
    assert "Tornado observed." in said
    assert threat_level(threat) == 5
    assert threat_level(None) == threat_level({"level": "unknown"}) == 0


def test_hail_and_wind_are_said_when_they_fit():
    said = text("SV", threat={"max_wind_gust_mph": 70, "max_hail_size_in": 1.75})
    assert "70 mph wind. 1.75 inch hail." in said


@pytest.mark.parametrize("phenomena", sorted(HAZARDS))
def test_places_that_do_not_fit_are_counted_and_the_text_passes_the_check(phenomena):
    counties = [code for code in _table() if code.startswith("KSC")][:20]
    said = text(phenomena, counties, geometry_source="ugc")
    assert " more until " in said
    assert utf8_len(said) <= MESH_TEXT_MAX_BYTES
    assert check(said) is None


def test_every_default_event_type_has_wording():
    assert {f"{code}.W" for code in HAZARDS} == set(DEFAULT_EVENT_TYPES)


def test_the_local_time_and_kind_of_place_follow_the_code():
    assert "Phoenix" not in text(ugc=["AZC013"])
    assert "4:45 PM MST." in text(ugc=["AZC013"])
    assert "East Baton Rouge Parish, LA" in text(ugc=["LAC033"])
    far = datetime.fromisoformat("2026-06-03T00:00:00+00:00")
    assert "until 7 PM CDT Tue." in text(ends=far)


def test_nothing_is_written_without_a_name_or_for_another_kind_of_alert():
    assert text(ugc=["ZZZ999"]) is None
    assert text("WS") is None
    assert text(significance="A") is None
    assert text(origin="naad") is None
    assert lookup(None) is None
