from __future__ import annotations

import json

import pytest

from wxalerts_openhop.config import LABELS, Config, load_config


def load(tmp_path, data):
    path = tmp_path / "config.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return load_config(path)


def test_missing_file_is_defaults(tmp_path):
    assert load_config(tmp_path / "none.json") == (Config(), [])


@pytest.mark.parametrize("data", ["{not json", "[1]", "null", ""])
def test_corrupt_file_is_defaults_with_an_error(tmp_path, data):
    config, errors = load(tmp_path, data)
    assert config == Config()
    assert len(errors) == 1


@pytest.mark.parametrize(
    ("key", "low", "high"),
    [
        ("companion_port", 1, 65535),
        ("channel_index", 0, 39),
        ("max_sends_per_hour", 1, 30),
        ("min_seconds_between_sends", 5, 600),
        ("send_jitter_seconds", 0, 30),
        ("stale_after_seconds", 60, 1800),
    ],
)
def test_integer_bounds(tmp_path, key, low, high):
    for good in (low, high):
        config, errors = load(tmp_path, {key: good})
        assert (getattr(config, key), errors) == (good, [])
    for bad in (low - 1, high + 1, True, 1.5, "10"):
        config, errors = load(tmp_path, {key: bad})
        assert getattr(config, key) == getattr(Config(), key)
        assert len(errors) == 1 and errors[0].startswith(LABELS[key])


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("companion_host", ""),
        ("companion_host", 5),
        ("transmit_enabled", 1),
        ("transmit_enabled", "true"),
        ("event_types", "TO.W"),
        ("event_types", ["TO.W", "to.w"]),
        ("event_types", ["TO.W\n"]),
        ("event_types", [1]),
        ("log_level", "info"),
        ("test_request", "x"),
        ("test_request", {"id": ""}),
        ("test_request", {"id": "x" * 65}),
    ],
)
def test_bad_values_fall_back(tmp_path, key, bad):
    config, errors = load(tmp_path, {key: bad})
    assert config == Config()
    assert len(errors) == 1 and errors[0].startswith(LABELS[key])


def test_valid_values_duplicates_and_unknown_keys(tmp_path):
    config, errors = load(
        tmp_path,
        {
            "event_types": ["TO.W", "TO.W", "SV.W"],
            "test_request": {"id": "abc"},
            "channel_index": None,
            "other": 1,
        },
    )
    assert errors == []
    assert config.event_types == ("TO.W", "SV.W")
    assert config.test_request_id == "abc"
