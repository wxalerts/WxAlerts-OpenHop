from __future__ import annotations

import json

from wxalerts_openhop.ledger import MAX_ENTRIES, HeardCache, SentLedger
from wxalerts_openhop.limiter import SendLimiter


def test_min_interval(clock):
    limiter = SendLimiter(5, 30, clock)
    assert limiter.seconds_until_allowed() == 0
    limiter.record()
    assert limiter.seconds_until_allowed() == 30
    clock.now += 29
    assert limiter.seconds_until_allowed() == 1
    clock.now += 1
    assert limiter.seconds_until_allowed() == 0


def test_hourly_window_slides_and_reconfigure_keeps_history(clock):
    limiter = SendLimiter(2, 5, clock)
    limiter.record()
    clock.now += 100
    limiter.record()
    clock.now += 100
    assert limiter.seconds_until_allowed() is None
    limiter.reconfigure(3, 5)
    assert limiter.seconds_until_allowed() == 0
    assert limiter.count_last_hour() == 2
    limiter.reconfigure(2, 5)
    clock.now += 3399.9
    assert limiter.seconds_until_allowed() is None
    clock.now += 0.1
    assert limiter.seconds_until_allowed() == 0
    assert limiter.count_last_hour() == 1


def test_ledger_persists_and_prunes(tmp_path, clock):
    path = tmp_path / "state.json"
    ledger = SentLedger(path, clock)
    assert ledger.mark_handled("a", 0, clock.now + 100)
    ledger.set_last_test_request_id("t1")
    again = SentLedger(path, clock)
    assert again.is_handled("a", 0)
    assert not again.is_handled("a", 1)
    assert again.mark_handled("a", 2, clock.now + 100)
    # Every revision up to the highest one handled counts as handled.
    assert again.is_handled("a", 1) and not again.is_handled("a", 3)
    assert again.last_test_request_id == "t1"
    clock.now += 100 + 3600
    assert not again.is_handled("a", 0)


def test_ledger_tolerates_corrupt_file(tmp_path, clock):
    path = tmp_path / "state.json"
    bad = ("{", "[]", '{"handled": {"a": "x"}}', '{"handled": {"a": [0]}}', '{"handled": 3}')
    for content in bad:
        path.write_text(content)
        ledger = SentLedger(path, clock)
        assert not ledger.is_handled("a", 0)
    assert ledger.mark_handled("a", 0, clock.now)


def test_ledger_reports_a_failed_save(tmp_path, clock):
    ledger = SentLedger(tmp_path / "missing" / "state.json", clock)
    assert not ledger.mark_handled("a", 0, clock.now)


def test_ledger_is_capped(tmp_path, clock):
    path = tmp_path / "state.json"
    handled = {f"a{i}": [0, clock.now + 10 + i] for i in range(MAX_ENTRIES + 5)}
    path.write_text(json.dumps({"handled": handled}))
    ledger = SentLedger(path, clock)
    assert not ledger.is_handled("a0", 0)
    assert ledger.is_handled(f"a{MAX_ENTRIES + 4}", 0)


def test_heard_cache_ttl_channel_and_cap(clock):
    cache = HeardCache(clock, ttl=10, max_entries=2)
    cache.add(1, "one ")
    assert cache.heard(1, "one")
    assert not cache.heard(2, "one")
    clock.now += 10
    assert not cache.heard(1, "one")
    for body in ("a", "b", "c"):
        cache.add(0, body)
    assert not cache.heard(0, "a")
    assert cache.heard(0, "c")


def test_sends_survive_a_restart(tmp_path, clock):
    path = tmp_path / "state.json"
    ledger = SentLedger(path, clock)
    ledger.record_send()
    clock.now += 600
    ledger.record_send()
    clock.now += 100
    again = SentLedger(path, clock)
    assert again.send_ages() == [700, 100]
    limiter = SendLimiter(2, 30, clock)
    limiter.seed(again.send_ages())
    assert limiter.count_last_hour() == 2 and limiter.seconds_until_allowed() is None
    clock.now += 2900
    assert SentLedger(path, clock).send_ages() == [3000]
    assert limiter.seconds_until_allowed() == 0
