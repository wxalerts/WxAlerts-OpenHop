"""config.json loading. See docs/contract.md."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .events import DEFAULT_EVENT_TYPES, EVENT_TYPE_RE

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
CHANNEL_NAME_RE = re.compile(r"Public|#[a-z0-9-]{1,30}")


@dataclass(frozen=True)
class Config:
    companion_host: str = "127.0.0.1"
    companion_port: int = 5050
    transmit_enabled: bool = False
    channel_name: str | None = None
    path_hash_mode: int | None = None
    event_types: tuple[str, ...] = DEFAULT_EVENT_TYPES
    max_sends_per_hour: int = 12
    min_seconds_between_sends: int = 30
    send_jitter_seconds: int = 8
    stale_after_seconds: int = 300
    log_level: str = "INFO"
    test_request_id: str | None = None


class _Invalid(ValueError):
    pass


def _integer(low: int, high: int) -> Callable[[object], int]:
    def check(value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise _Invalid(f"must be a whole number from {low} to {high}")
        return value

    return check


def _host(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Invalid("must not be empty")
    return value.strip()


def _boolean(value: object) -> bool:
    if not isinstance(value, bool):
        raise _Invalid("must be on or off")
    return value


def _channel(value: object) -> str | None:
    if value is None or (isinstance(value, str) and CHANNEL_NAME_RE.fullmatch(value)):
        return value
    raise _Invalid("must be Public, or # and up to 30 lowercase letters, digits or hyphens")


def _path_hash_mode(value: object) -> int | None:
    return None if value is None else _integer(0, 2)(value)


def _event_types(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(
        isinstance(item, str) and EVENT_TYPE_RE.fullmatch(item) for item in value
    ):
        raise _Invalid("must be a list of warning codes such as TO.W")
    return tuple(dict.fromkeys(value))


def _log_level(value: object) -> str:
    if value not in LOG_LEVELS:
        raise _Invalid("must be DEBUG, INFO, WARNING or ERROR")
    return value


def _test_request(value: object) -> str | None:
    if value is None:
        return None
    request_id = value.get("id") if isinstance(value, dict) else None
    if not isinstance(request_id, str) or not 1 <= len(request_id) <= 64:
        raise _Invalid("is not valid")
    return request_id


# Shown to the operator, so they match the labels on the settings page.
LABELS = {
    "companion_host": "Companion host",
    "companion_port": "Companion port",
    "transmit_enabled": "Send warnings on the mesh",
    "channel_name": "Channel",
    "path_hash_mode": "Path hash mode",
    "event_types": "Warning types",
    "max_sends_per_hour": "Sends per hour",
    "min_seconds_between_sends": "Seconds between sends",
    "send_jitter_seconds": "Wait before sending",
    "stale_after_seconds": "Drop warnings older than",
    "log_level": "Log level",
    "test_request": "Test message request",
}

# JSON key: (Config field, validator)
_KEYS: dict[str, tuple[str, Callable[[object], object]]] = {
    "companion_host": ("companion_host", _host),
    "companion_port": ("companion_port", _integer(1, 65535)),
    "transmit_enabled": ("transmit_enabled", _boolean),
    "channel_name": ("channel_name", _channel),
    "path_hash_mode": ("path_hash_mode", _path_hash_mode),
    "event_types": ("event_types", _event_types),
    "max_sends_per_hour": ("max_sends_per_hour", _integer(1, 30)),
    "min_seconds_between_sends": ("min_seconds_between_sends", _integer(5, 600)),
    "send_jitter_seconds": ("send_jitter_seconds", _integer(0, 30)),
    "stale_after_seconds": ("stale_after_seconds", _integer(60, 1800)),
    "log_level": ("log_level", _log_level),
    "test_request": ("test_request_id", _test_request),
}


def load_config(path: str | Path) -> tuple[Config, list[str]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config(), []
    except (OSError, ValueError, RecursionError):
        return Config(), ["The saved settings could not be read."]
    if not isinstance(data, dict):
        return Config(), ["The saved settings are not in the expected form."]
    values: dict[str, object] = {}
    errors: list[str] = []
    for key, (name, check) in _KEYS.items():
        if key not in data:
            continue
        try:
            values[name] = check(data[key])
        except _Invalid as exc:
            errors.append(f"{LABELS[key]} {exc}.")
    return Config(**values), errors
