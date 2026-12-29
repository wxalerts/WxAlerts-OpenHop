from __future__ import annotations

import pytest

from wxalerts_openhop.events import DEFAULT_EVENT_TYPES, EVENT_TYPE_NAMES, parse_event
from wxalerts_openhop.text import fits, message_body, same_text, text_budget

GOOD = {
    "alert_id": "a.b_c:d-1",
    "kind": "new",
    "revision": 0,
    "event_type": "TO.W",
    "mesh_text": "Tornado Warning",
    "issued_at": 1,
    "expires_at": 2.5,
}


def test_parse_good_event():
    event = parse_event(GOOD)
    assert (event.alert_id, event.issued_at, event.expires_at) == ("a.b_c:d-1", 1.0, 2.5)


def test_cancel_needs_no_text():
    data = {**GOOD, "kind": "cancel"}
    del data["mesh_text"]
    assert parse_event(data).mesh_text == ""


@pytest.mark.parametrize(
    "change",
    [
        {"alert_id": ""},
        {"alert_id": "x" * 65},
        {"alert_id": "a b"},
        {"alert_id": "a\n"},
        {"kind": "test"},
        {"revision": -1},
        {"revision": True},
        {"revision": 1.0},
        {"event_type": "TOW"},
        {"mesh_text": ""},
        {"mesh_text": "  "},
        {"mesh_text": "a\nb"},
        {"mesh_text": "a\x00"},
        {"mesh_text": "a\u2028b"},
        {"mesh_text": "\ud800"},
        {"mesh_text": None},
        {"issued_at": "1"},
        {"expires_at": float("inf")},
        {"expires_at": True},
        {"expires_at": 10**400},
    ],
)
def test_parse_rejects(change):
    with pytest.raises(ValueError):
        parse_event({**GOOD, **change})


def test_parse_rejects_non_object():
    with pytest.raises(ValueError):
        parse_event([GOOD])


def test_nine_default_types_have_names():
    assert len(DEFAULT_EVENT_TYPES) == 9
    assert set(DEFAULT_EVENT_TYPES) == set(EVENT_TYPE_NAMES)


def test_budget_counts_bytes():
    assert text_budget("WxAlerts") == 150
    assert text_budget("é" * 11) == 136
    assert text_budget("x" * 200) == 0
    assert fits("é" * 68, 136)
    assert not fits("é" * 68 + "a", 136)


@pytest.mark.parametrize(
    ("received", "body"),
    [
        ("Bob: hello", "hello"),
        ("Bob: Warning: take cover", "Warning: take cover"),
        ("Ünï 📡: Tornado ⚠ \x00\x00 ", "Tornado ⚠"),
        ("no separator ", "no separator"),
    ],
)
def test_message_body(received, body):
    assert message_body(received) == body


def test_same_text_ignores_trailing_padding_only():
    assert same_text("abc \x00", "abc")
    assert not same_text(" abc", "abc")
