from __future__ import annotations

import json

from wxalerts_openhop.events import RADIO_TEST
from wxalerts_openhop.link import nws_test_topic
from wxalerts_openhop.livefeed import event_from_alert
from wxalerts_openhop.narrative import check


def message(**changes):
    body = {
        "v": 2,
        "id": 17360461,
        "type": "RWT",
        "office": "KLBF",
        "published_at": "2026-12-23T17:38:04Z",
    }
    return json.dumps(body | changes).encode()


def test_a_weekly_test_becomes_a_marked_test_event():
    event = event_from_alert(message())
    assert (event.alert_id, event.kind, event.revision) == ("rwt-17360461", RADIO_TEST, 0)
    assert event.mesh_text.startswith("TEST ONLY: NWS KLBF weekly radio test")
    assert check(event.mesh_text) is None


def test_the_test_topic_is_the_same_account():
    assert nws_test_topic("V2/k7m2xq9dwp4n/NWS/#") == "V2/k7m2xq9dwp4n/TEST/#"
