from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest
from check_wheel import check_wheel

import wxalerts_openhop
from wxalerts_openhop.config import Config, load_config

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = "share/openhop/plugins/wxalerts.alerts"


def pyproject() -> str:
    return (ROOT / "pyproject.toml").read_text()


def test_versions_match():
    version = re.search(r'^version = "([^"]+)"', pyproject(), re.M).group(1)
    manifest = json.loads((ROOT / "openhop-plugin.json").read_text())
    assert version == manifest["version"] == wxalerts_openhop.__version__


def test_default_config_file_equals_the_defaults():
    data = json.loads((ROOT / "config.default.json").read_text())
    assert load_config(ROOT / "config.default.json") == (Config(), [])
    expected = {k: v for k, v in vars(Config()).items() if k != "test_request_id"}
    expected["event_types"] = list(expected["event_types"])
    expected["test_request"] = None
    assert data == expected


def test_data_files():
    section = pyproject().split("[tool.setuptools.data-files]")[1].split("\n[")[0]
    found = re.findall(r'"([^"]+)" = (\[.*\])', section)
    entries = {key: json.loads(value) for key, value in found}
    assert entries == {
        PLUGIN_DIR: ["openhop-plugin.json", "config.default.json"],
        f"{PLUGIN_DIR}/ui": [
            "ui/index.html",
            "ui/view.js",
            "ui/setup.js",
            "ui/app.js",
            "ui/styles.css",
            "ui/logo.webp",
        ],
    }
    if not (ROOT / "ui" / "index.html").exists():
        pytest.skip("the ui files are not present yet")
    for files in entries.values():
        assert all((ROOT / name).is_file() for name in files)
    # Every file of the page must be in the wheel.
    assert {f"ui/{p.name}" for p in (ROOT / "ui").iterdir()} == set(entries[f"{PLUGIN_DIR}/ui"])


def build_fake_wheel(path: Path, version="0.1.0", extra=()):
    base = f"wxalerts_openhop-0.1.0.data/data/{PLUGIN_DIR}/"
    info = "wxalerts_openhop-0.1.0.dist-info/"
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr(base + "openhop-plugin.json", json.dumps({"version": version}))
        ui = [
            f"ui/{name}"
            for name in ("index.html", "view.js", "setup.js", "app.js", "styles.css", "logo.webp")
        ]
        for name in ("config.default.json", *ui):
            wheel.writestr(base + name, "")
        wheel.writestr(info + "METADATA", "Name: wxalerts-openhop\nVersion: 0.1.0\n")
        wheel.writestr(
            info + "entry_points.txt",
            "[console_scripts]\nwxalerts-openhop = wxalerts_openhop.main:main\n",
        )
        for name in extra:
            wheel.writestr(name, "")


def test_wheel_checker(tmp_path):
    path = tmp_path / "x.whl"
    build_fake_wheel(path)
    assert check_wheel(str(path)) == []
    build_fake_wheel(path, version="9.9.9", extra=["tests/a.py", "x.log"])
    assert len(check_wheel(str(path))) == 3
