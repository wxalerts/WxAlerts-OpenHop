from __future__ import annotations

from dataclasses import replace

from engine_rig import Rig


async def test_upgrade_replaces_a_waiting_revision(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.held = True
    rig.engine.handle(rig.event())
    await rig.settle()
    rig.engine.handle(rig.event(kind="upgrade", revision=1))
    await rig.finish()
    assert rig.sender.sent == [(1, "Warning a1 r1")]
    assert rig.outcomes() == [("a1", "sent")]


async def test_older_revision_does_not_replace_newer(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.held = True
    rig.engine.handle(rig.event(kind="upgrade", revision=2))
    rig.engine.handle(rig.event(revision=0))
    await rig.finish()
    assert rig.sender.sent == [(1, "Warning a1 r2")]


async def test_overflow_drops_the_oldest(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.held = True
    for number in range(5):
        rig.engine.handle(rig.event(f"a{number}"))
        await rig.settle()
    assert rig.outcomes() == [("a0", "rate_limited")]
    await rig.finish()
    assert [text for _, text in rig.sender.sent] == [f"Warning a{n} r0" for n in range(1, 5)]


async def test_min_interval_is_waited_for(tmp_path, clock):
    rig = Rig(tmp_path, clock, send_jitter_seconds=0)
    start = clock.now
    rig.engine.handle(rig.event("a1"))
    rig.engine.handle(rig.event("a2"))
    await rig.settle()
    assert len(rig.sender.sent) == 2
    assert clock.now - start == 30


async def test_hourly_cap_does_not_wait_for_the_window(tmp_path, clock):
    rig = Rig(tmp_path, clock, max_sends_per_hour=1, send_jitter_seconds=0)
    rig.engine.handle(rig.event("a1"))
    rig.engine.handle(rig.event("a2"))
    await rig.settle()
    assert rig.outcomes() == [("a1", "sent"), ("a2", "rate_limited")]
    assert rig.sleeps == []


async def test_turning_transmission_off_drops_waiting(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.held = True
    rig.engine.handle(rig.event("a1"))
    rig.engine.handle(rig.event("a2"))
    await rig.settle()
    rig.engine.reconfigure(replace(rig.config, transmit_enabled=False), [])
    assert rig.outcomes() == [("a1", "transmit_off"), ("a2", "transmit_off")]
    await rig.settle()
    assert rig.engine.worker.done()
    assert rig.sender.sent == []


async def test_config_errors_drop_waiting(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.held = True
    rig.engine.handle(rig.event())
    rig.engine.reconfigure(rig.config, ["log_level is wrong."])
    await rig.finish()
    assert rig.outcomes() == [("a1", "transmit_off")] and rig.sender.sent == []


async def test_block_found_just_before_sending(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.held = True
    rig.engine.handle(rig.event())
    await rig.settle()
    rig.sender.channels = []
    await rig.finish()
    assert rig.outcomes() == [("a1", "transmit_off")] and rig.sender.sent == []


async def test_stop_drops_waiting_without_history(tmp_path, clock):
    rig = Rig(tmp_path, clock)
    rig.held = True
    rig.engine.handle(rig.event())
    await rig.settle()
    await rig.engine.stop()
    assert rig.sender.sent == [] and rig.outcomes() == []
