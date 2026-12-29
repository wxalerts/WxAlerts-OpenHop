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
        ("path_hash_mode", 0, 2),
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
            "channel_name": None,
            "other": 1,
        },
    )
    assert errors == []
    assert config.event_types == ("TO.W", "SV.W")
    assert config.test_request_id == "abc"


@pytest.mark.parametrize("name", [None, "Public", "#a", "#wx-alerts-9", "#" + "a" * 30])
def test_valid_channel_names(tmp_path, name):
    config, errors = load(tmp_path, {"channel_name": name})
    assert (config.channel_name, errors) == (name, [])


@pytest.mark.parametrize(
    "name",
    ["#A", "#", "weather", "public", "Public ", "#a b", "#a_b", "#a\n", "#" + "a" * 31, "", 1],
)
def test_invalid_channel_names(tmp_path, name):
    config, errors = load(tmp_path, {"channel_name": name})
    assert config.channel_name is None
    assert len(errors) == 1 and errors[0].startswith(LABELS["channel_name"] + " ")


def test_account_request(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"account_request": {"id": "a", "action": "finish", "code": "c", "state": "s"}})
    )
    config, errors = load_config(path)
    assert errors == []
    request = config.account_request
    assert (request.id, request.action, request.code, request.state) == ("a", "finish", "c", "s")
    for bad in (5, {}, {"id": "a"}, {"id": "a", "action": "x"}, {"id": "", "action": "sign_out"}):
        path.write_text(json.dumps({"account_request": bad}))
        config, errors = load_config(path)
        assert config.account_request is None and len(errors) == 1
    path.write_text(
        json.dumps({"account_request": {"id": "a", "action": "finish", "state": "s" * 2049}})
    )
    assert load_config(path)[1]
