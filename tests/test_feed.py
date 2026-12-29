from __future__ import annotations

import json

from wxalerts_openhop.feed import DevFileFeed, make_feed
from wxalerts_openhop.link import alerts_topic
from wxalerts_openhop.livefeed import LiveFeed, event_from_alert


def line(alert_id, kind="new", text="DEMO ONLY: Tornado Warning for Example County."):
    return json.dumps(
        {
            "alert_id": alert_id,
            "kind": kind,
            "revision": 0,
            "event_type": "TO.W",
            "mesh_text": text,
            "issued_at": 1,
            "expires_at": 2,
        }
    )


def append(path, text):
    with path.open("a") as out:
        out.write(text)


def test_make_feed():
    assert isinstance(make_feed({}), LiveFeed)
    assert isinstance(make_feed({"WXALERTS_OPENHOP_DEV_FEED": ""}), LiveFeed)
    assert isinstance(make_feed({"WXALERTS_OPENHOP_DEV_FEED": "/x"}), DevFileFeed)
    assert make_feed({}).source == "live"
    assert make_feed({"WXALERTS_OPENHOP_DEV_FEED": "/x"}).source == "developer"


def test_dev_feed_tails_new_lines_only(tmp_path):
    path = tmp_path / "feed.jsonl"
    path.write_text(line("old") + "\n")
    feed = DevFileFeed(path)
    feed.seek_end()
    assert feed.poll() == []
    append(path, "garbage\n{}\n" + line("a") + "\n" + line("b")[:10])
    assert [e.alert_id for e in feed.poll()] == ["a"]
    append(path, line("b")[10:] + "\n")
    assert [e.alert_id for e in feed.poll()] == ["b"]
    path.write_text(line("c") + "\n")
    assert [e.alert_id for e in feed.poll()] == ["c"]


def test_dev_feed_file_created_later(tmp_path):
    feed = DevFileFeed(tmp_path / "later.jsonl")
    feed.seek_end()
    assert feed.poll() == []
    append(tmp_path / "later.jsonl", line("a") + "\n")
    assert [e.alert_id for e in feed.poll()] == ["a"]


def test_dev_feed_only_passes_text_marked_as_a_test(tmp_path):
    path = tmp_path / "feed.jsonl"
    feed = DevFileFeed(path)
    feed.seek_end()
    unmarked = "NWS Tornado Warning for Wichita until 6:45 PM CDT. Take shelter now."
    append(path, line("real", text=unmarked) + "\n")
    append(path, line("late", text=unmarked + " DEMO ONLY: ") + "\n")
    append(path, line("test", text="TEST ONLY: " + unmarked) + "\n")
    append(path, line("gone", kind="cancel", text="") + "\n")
    append(path, line("marked") + "\n")
    assert [e.alert_id for e in feed.poll()] == ["test", "gone", "marked"]


def alert(**changes):
    body = {
        "v": 2,
        "id": "52HcPf5Z",
        "status": "active",
        "phenomena": "TO",
        "significance": "W",
        "issued_at": "2026-06-01T23:00:00Z",
        "published_at": "2026-06-01T23:20:00Z",
        "ends": "2026-06-01T23:45:00Z",
        "expires": None,
        "ugc": ["KSC173"],
        "geometry_source": "polygon",
        "threat": None,
        "origin": "nws",
    }
    return json.dumps(body | changes).encode()


def test_a_warning_message_becomes_an_event():
    event = event_from_alert(alert())
    assert (event.alert_id, event.kind, event.event_type) == ("52HcPf5Z", "new", "TO.W")
    assert event.mesh_text.startswith("NWS Tornado Warning: parts of Sedgwick County, KS")
    assert event.expires_at - event.issued_at == 45 * 60


def test_a_raised_threat_is_dated_when_it_was_published():
    event = event_from_alert(alert(threat={"level": "emergency", "tornado_emergency": True}))
    assert (event.revision, event.expires_at - event.issued_at) == (5, 25 * 60)


def test_an_ended_warning_cancels_and_one_without_text_is_ignored():
    assert event_from_alert(alert(status="cancelled", ugc=[])).kind == "cancel"
    assert event_from_alert(alert(ugc=[])) is None
    assert event_from_alert(alert(significance="A")) is None


def test_the_alert_topic_is_named_by_account_key_or_id():
    assert alerts_topic({"v2_key": "k7m2xq9dwp4n", "v2_user_id": 5}) == "V2/k7m2xq9dwp4n/NWS/#"
    assert alerts_topic({"v2_user_id": 5}) == "V2/5/NWS/#"
    assert alerts_topic({"v2_key": "a/#"}) is None
    assert alerts_topic({}) is None
