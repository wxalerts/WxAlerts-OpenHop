"""Rebuild the county and zone table from the NWS zone/county correlation file.

Download the current bp*.dbx from https://www.weather.gov/gis/ZoneCounty, then:

    python3 tools/make_ugc_table.py bp16ap26.dbx
"""

from __future__ import annotations

import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "wxalerts_openhop" / "ugc.tsv"

# The file's time zone letters. A split area ("CM") takes its first letter.
ZONES = {
    "E": "America/New_York",
    "e": "America/New_York",
    "C": "America/Chicago",
    "M": "America/Denver",
    "m": "America/Phoenix",
    "P": "America/Los_Angeles",
    "A": "America/Anchorage",
    "H": "Pacific/Honolulu",
    "h": "America/Adak",
    "V": "America/Puerto_Rico",
    "S": "Pacific/Pago_Pago",
    "G": "Pacific/Guam",
    "F": "Pacific/Pohnpei",
    "J": "Pacific/Majuro",
    "K": "Pacific/Majuro",
}
# Where a letter covers places with different clocks.
OVERRIDES = {
    ("FM", "G"): "Pacific/Chuuk",
    ("PW", "J"): "Pacific/Palau",
    ("AKZ742", "h"): "America/Anchorage",  # Copper River is on Alaska time
}


def time_zone(state: str, code: str, letters: str) -> str:
    # The file marks some Arizona areas as keeping daylight time. Writing "MST" stays a correct
    # time everywhere in the state.
    if state == "AZ":
        return "America/Phoenix"
    letter = letters[0]
    return OVERRIDES.get((code, letter)) or OVERRIDES.get((state, letter)) or ZONES[letter]


def table(lines: list[str]) -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[str, str]] = {}
    for line in lines:
        fields = line.rstrip("\r\n").split("|")
        if len(fields) != 11:
            continue
        state, zone, _, zone_name, _, county, fips, letters = fields[:8]
        for code, name in ((f"{state}Z{zone}", zone_name), (f"{state}C{fips[-3:]}", county)):
            if name and letters:
                found.setdefault(code, (name, time_zone(state, code, letters)))
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    found = table(Path(argv[0]).read_text(encoding="latin-1").splitlines())
    text = "".join(f"{code}\t{name}\t{tz}\n" for code, (name, tz) in sorted(found.items()))
    OUT.write_text(text, encoding="utf-8")
    print(f"{OUT}: {len(found)} codes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
