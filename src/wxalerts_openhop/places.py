"""Names and time zones of NWS county and zone codes, from ugc.tsv."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path


@dataclass(frozen=True)
class Place:
    code: str
    name: str
    time_zone: str


@cache
def _table() -> dict[str, Place]:
    text = Path(__file__).with_name("ugc.tsv").read_text(encoding="utf-8")
    return {line.split("\t")[0]: Place(*line.split("\t")) for line in text.splitlines()}


def lookup(code: object) -> Place | None:
    return _table().get(code) if isinstance(code, str) else None
