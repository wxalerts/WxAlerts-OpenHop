from __future__ import annotations

import json

from wxalerts_openhop.feed import DevFileFeed, NullFeed, make_feed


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
    assert isinstance(make_feed({}), NullFeed)
    assert isinstance(make_feed({"WXALERTS_OPENHOP_DEV_FEED": ""}), NullFeed)
    assert isinstance(make_feed({"WXALERTS_OPENHOP_DEV_FEED": "/x"}), DevFileFeed)
    assert make_feed({}).source == "none"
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
