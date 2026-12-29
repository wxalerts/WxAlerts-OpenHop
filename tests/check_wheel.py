"""Check the contents of a built plugin wheel: python tests/check_wheel.py dist/*.whl"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import PurePosixPath

PLUGIN_DIR = "share/openhop/plugins/wxalerts.alerts/"
UI_FILES = ("index.html", "view.js", "setup.js", "account.js", "app.js", "styles.css", "logo.webp")
SCRIPT = "wxalerts-openhop = wxalerts_openhop.main:main"


def check_wheel(path: str) -> list[str]:
    problems: list[str] = []
    with zipfile.ZipFile(path) as wheel:
        names = wheel.namelist()
        for name in names:
            parts = PurePosixPath(name).parts
            if {".venv", "__pycache__", "tests"} & set(parts) or name.endswith((".db", ".log")):
                problems.append(f"unwanted member: {name}")

        if "wxalerts_openhop/ugc.tsv" not in names:
            problems.append("missing the county and zone table")

        manifests = [n for n in names if PurePosixPath(n).name == "openhop-plugin.json"]
        if len(manifests) != 1 or PLUGIN_DIR not in manifests[0]:
            problems.append(f"expected one openhop-plugin.json under {PLUGIN_DIR}")
            return problems
        base = manifests[0].removesuffix("openhop-plugin.json")
        for required in ("config.default.json", *(f"ui/{n}" for n in UI_FILES)):
            if base + required not in names:
                problems.append(f"missing {required}")

        entry_points = [n for n in names if n.endswith(".dist-info/entry_points.txt")]
        if not entry_points or SCRIPT not in wheel.read(entry_points[0]).decode():
            problems.append("console script is not declared")

        metadata = [n for n in names if n.endswith(".dist-info/METADATA")]
        lines = wheel.read(metadata[0]).decode().splitlines() if metadata else []
        version = dict(s.split(": ", 1) for s in lines if ": " in s).get("Version")
        if json.loads(wheel.read(manifests[0])).get("version") != version:
            problems.append("manifest version does not match the wheel version")
    return problems


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: check_wheel.py WHEEL...", file=sys.stderr)
        return 2
    failed = False
    for path in argv:
        problems = check_wheel(path)
        for problem in problems:
            print(f"{path}: {problem}", file=sys.stderr)
        failed = failed or bool(problems)
        if not problems:
            print(f"{path}: ok")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
