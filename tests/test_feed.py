from __future__ import annotations

import json

from wxalerts_openhop.feed import DevFileFeed, NullFeed, make_feed


def line(alert_id):
    return json.dumps(
        {
            "alert_id": alert_id,
            "kind": "new",
            "revision": 0,
            "event_type": "TO.W",
            "mesh_text": "text",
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
