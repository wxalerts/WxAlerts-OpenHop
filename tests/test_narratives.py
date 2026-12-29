"""Keep simulated public-facing warning examples within the canonical budget."""

from __future__ import annotations

import runpy
from pathlib import Path

from wxalerts_openhop.engine import TEST_TEXT
from wxalerts_openhop.events import DEFAULT_EVENT_TYPES, EVENT_TYPE_NAMES, parse_event
from wxalerts_openhop.narrative import check
from wxalerts_openhop.text import MESH_TEXT_MAX_BYTES, fits

ROOT = Path(__file__).resolve().parent.parent


def test_public_narrative_examples():
    # Run only the offline developer fixture, never its HTTP server.
    dev = runpy.run_path(str(ROOT / "tools" / "ui_dev_server.py"))
    entries = dev["seed_history"]()
    document = (ROOT / "docs" / "mesh-narratives.md").read_text(encoding="utf-8")
    types = set()
    upgrades = 0
    oversized = 0
    rejected = 0
    for entry in entries:
        text = entry["text"]
        if entry["kind"] == "test":
            assert text == TEST_TEXT
            assert text.startswith("TEST ONLY:")
            assert fits(text, MESH_TEXT_MAX_BYTES)
            continue
        if entry["outcome"] == "too_long":
            oversized += 1
            assert text.startswith("DEMO ONLY:")
            assert not fits(text, 150)
            assert check(text) == ("too_long", entry["detail"])
            continue
        if entry["outcome"] == "rejected":
            rejected += 1
            assert text.startswith("DEMO ONLY:")
            assert check(text) == ("rejected", entry["detail"])
            continue
        event_type = entry["event_type"]
        types.add(event_type)
        upgrades += entry["kind"] == "upgrade"
        assert text.startswith("NWS " + EVENT_TYPE_NAMES[event_type])
        assert fits(text, MESH_TEXT_MAX_BYTES)
        assert check(text) is None
        assert f"| `{event_type}` | {entry['kind']} | {text} |" in document
        event = parse_event(
            {
                "alert_id": entry["alert_id"],
                "kind": entry["kind"],
                "revision": int(entry["kind"] == "upgrade"),
                "event_type": event_type,
                "mesh_text": text,
                "issued_at": 1,
                "expires_at": 2,
            }
        )
        assert event.mesh_text == text
    assert types == set(DEFAULT_EVENT_TYPES)
    assert upgrades >= 1
    assert oversized == 1
    assert rejected == 1


def test_test_message_matches_documented_copy():
    doc = (ROOT / "docs" / "mesh-narratives.md").read_text(encoding="utf-8")
    assert f"> {TEST_TEXT}" in doc
    assert fits(TEST_TEXT, MESH_TEXT_MAX_BYTES)
