from __future__ import annotations

from engine_rig import Rig

from wxalerts_openhop.channels import Prepared
from wxalerts_openhop.engine import TEST_TEXT


async def test_sends_after_jitter(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.engine.handle(rig.event())
    await rig.settle()
    assert rig.sender.sent == [(1, "NWS warning a1 r0.")]
    assert rig.sleeps == [4.0]
    assert rig.outcomes() == [("a1", "sent")]


async def test_cancel_expire_and_unselected_types_are_silent(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.engine.handle(rig.event(kind="cancel"))
    rig.engine.handle(rig.event(kind="expire"))
    rig.engine.handle(rig.event(event_type="FL.W"))
    await rig.settle()
    assert rig.sender.sent == [] and rig.outcomes() == []


async def test_cancel_removes_a_waiting_send(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.held = True
    rig.engine.handle(rig.event())
    await rig.settle()
    rig.engine.handle(rig.event(kind="cancel", revision=1))
    await rig.finish()
    assert rig.sender.sent == [] and rig.outcomes() == []


async def test_duplicates_are_ignored_even_after_restart(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    event = rig.event()
    rig.engine.handle(event)
    rig.engine.handle(event)
    await rig.settle()
    rig.engine.handle(event)
    again = Rig(tmp_path, clock)
    again.engine.handle(event)
    await again.settle()
    assert len(rig.sender.sent) == 1 and len(rig.status.history) == 1
    assert again.sender.sent == [] and again.outcomes() == []


async def test_handled_before_the_send(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.held = True
    event = rig.event()
    rig.engine.handle(event)
    await rig.engine.stop()
    again = Rig(tmp_path, clock)
    again.engine.handle(event)
    await again.settle()
    assert rig.sender.sent == [] and again.sender.sent == []
    assert rig.outcomes() == []


async def test_stale_boundary(tmp_path, clock):
    rig = Rig(tmp_path, clock, send_jitter_seconds=0)
    rig.engine.handle(rig.event("old", issued_at=clock.now - 301))
    rig.engine.handle(rig.event("gone", expires_at=clock.now))
    rig.engine.handle(rig.event("edge", issued_at=clock.now - 300))
    await rig.settle()
    assert rig.outcomes() == [("old", "stale"), ("gone", "stale"), ("edge", "sent")]


async def test_goes_stale_while_waiting(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.engine.handle(rig.event(issued_at=clock.now - 298))
    await rig.settle()
    assert rig.outcomes() == [("a1", "stale")]


async def test_transmission_off_is_a_dry_run(tmp_path, clock):
    rig = Rig(tmp_path, clock, transmit_enabled=False, channel_name=None)
    rig.engine.handle(rig.event())
    await rig.settle()
    assert rig.outcomes() == [("a1", "dry_run")]
    assert rig.status.history[0]["text"] == "NWS warning a1 r0."
    assert rig.sender.sent == []


async def test_blocked_reasons(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    assert rig.engine.blocked_reason() is None
    rig.engine.errors = ["bad"]
    assert "errors" in rig.engine.blocked_reason()
    rig.engine.errors = []
    rig.sender.prepared = None
    assert rig.engine.blocked_reason() == "The channel is being set up."
    rig.sender.prepared = Prepared("#other", 1)
    assert rig.engine.blocked_reason() == "The channel is being set up."
    assert rig.engine.channel_index is None
    rig.sender.prepared = Prepared("#alerts", reason="The companion has no free channel.")
    assert rig.engine.blocked_reason() == "The companion has no free channel."
    assert rig.engine.channel_index is None
    rig.sender.node_name = "x" * 23
    assert "longer" in rig.engine.blocked_reason()
    rig.sender.node_name = "WxAlerts"
    rig.sender.state = "disconnected"
    assert rig.engine.blocked_reason() is None
    rig.sender.node_name = "x" * 22
    assert rig.engine.blocked_reason() is None
    rig.sender.node_name = "x" * 23
    assert "longer" in rig.engine.blocked_reason()
    rig.engine.handle(rig.event())
    assert rig.outcomes() == [("a1", "transmit_off")]
    assert "longer" in rig.status.history[0]["detail"]


async def test_no_channel_chosen(tmp_path, clock):
    rig = Rig(tmp_path, clock, channel_name=None)
    assert rig.engine.blocked_reason() == "No channel is chosen."


async def test_too_long_is_never_truncated(tmp_path, clock):
    rig = Rig(tmp_path, clock, send_jitter_seconds=0, min_seconds_between_sends=5)
    rig.engine.handle(rig.event("long", text="NWS " + "é" * 66 + "."))
    rig.engine.handle(rig.event("fits", text="NWS " + "é" * 65 + "x."))
    await rig.settle()
    assert rig.outcomes() == [("long", "too_long"), ("fits", "sent")]
    assert rig.status.history[1]["detail"] == "The text is 137 bytes and the limit is 136."


async def test_text_that_fails_the_narrative_check_is_not_sent(tmp_path, clock):
    rig = Rig(tmp_path, clock, send_jitter_seconds=0)
    rig.engine.handle(rig.event("a1", text="Tornado Warning for Wichita until 6:45 PM CDT."))
    rig.engine.handle(rig.event("a1", text="Tornado Warning for Wichita until 6:45 PM CDT."))
    await rig.settle()
    assert rig.sender.sent == []
    assert rig.outcomes() == [("a1", "rejected")]
    assert rig.status.history[0]["detail"] == "It does not name the National Weather Service."


async def test_rejected_text_is_reported_while_transmission_is_off(tmp_path, clock):
    rig = Rig(tmp_path, clock, transmit_enabled=False)
    rig.engine.handle(rig.event("a1", text="NWS Tornado Warning for Wichita until"))
    assert rig.outcomes() == [("a1", "rejected")]


async def test_heard_before_and_during_jitter(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.engine.on_channel_message(1, "Other: NWS warning a1 r0.", True)
    rig.engine.handle(rig.event("a1"))
    rig.held = True
    rig.engine.handle(rig.event("a2"))
    await rig.settle()
    rig.engine.on_channel_message(1, "Other: NWS warning a2 r0.\x00", False)
    await rig.finish()
    assert rig.outcomes() == [("a1", "heard_on_mesh"), ("a2", "heard_on_mesh")]
    assert rig.sender.sent == []


async def test_failed_send_is_not_retried(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.sender.result = False
    rig.engine.handle(rig.event())
    await rig.settle()
    assert rig.outcomes() == [("a1", "failed")]
    assert len(rig.sender.sent) == 1 and len(rig.ledger.send_ages()) == 1


async def test_test_request_is_handled_once(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.engine.request_test("t1")
    rig.engine.request_test("t1")
    await rig.settle()
    assert rig.sender.sent == [(1, TEST_TEXT)]
    assert rig.sleeps == []
    entry = rig.status.history[0]
    assert (entry["kind"], entry["request_id"], entry["outcome"]) == ("test", "t1", "sent")
    again = Rig(tmp_path, clock)
    again.engine.request_test("t1")
    await again.settle()
    assert again.sender.sent == []
    clock.now += 60
    again.engine.request_test("t2")
    await again.settle()
    assert again.sender.sent == [(1, TEST_TEXT)]


async def test_test_request_while_off_is_a_dry_run(tmp_path, clock):
    rig = Rig(tmp_path, clock, transmit_enabled=False)
    rig.engine.request_test("t1")
    assert rig.status.history[0]["outcome"] == "dry_run"


async def test_unsaved_record_means_no_send(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    (tmp_path / "state.json").mkdir()
    rig.engine.handle(rig.event())
    await rig.settle()
    assert rig.outcomes() == [("a1", "failed")] and rig.sender.sent == []


async def test_an_older_revision_after_an_upgrade_is_ignored(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.engine.handle(rig.event(kind="upgrade", revision=2))
    await rig.settle()
    rig.engine.handle(rig.event(kind="upgrade", revision=1))
    rig.engine.handle(rig.event(revision=0))
    await rig.settle()
    assert rig.sender.sent == [(1, "NWS warning a1 r2.")]


async def test_a_test_is_sent_even_if_another_test_was_heard(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.engine.on_channel_message(1, f"Other: {TEST_TEXT}", False)
    rig.engine.request_test("t1")
    await rig.settle()
    assert rig.sender.sent == [(1, TEST_TEXT)]


async def test_a_send_is_recorded_for_the_next_start(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.engine.handle(rig.event())
    await rig.settle()
    assert Rig(tmp_path, clock).ledger.send_ages() == [0]


async def test_a_weekly_test_is_relayed_only_when_turned_on(tmp_path, clock):
    (tmp_path / "off").mkdir()
    (tmp_path / "on").mkdir()
    off = Rig(tmp_path / "off", clock)
    text = "TEST ONLY: weekly radio test."
    off.engine.handle(off.event("rwt-1", kind="nws_test", text=text, event_type=""))
    assert off.engine.waiting == []
    # Warning types do not apply to a test.
    on = Rig(tmp_path / "on", clock, relay_nws_tests=True, event_types=())
    on.engine.handle(on.event("rwt-1", kind="nws_test", text=text, event_type=""))
    assert [(w.kind, w.text) for w in on.engine.waiting] == [("nws_test", text)]
    await on.finish()
    await off.finish()
