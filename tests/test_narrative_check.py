"""What the relay refuses to send, and what it must not refuse."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from wxalerts_openhop.engine import TEST_TEXT
from wxalerts_openhop.narrative import TEST_MARKERS, check, is_marked_test

ROOT = Path(__file__).resolve().parent.parent
GOOD = "NWS Tornado Warning: parts of Sedgwick County, KS until 6:45 PM CDT. Shelter now."
LOCAL_TIME = re.compile(r"\b\d{1,2}(:\d{2})? (AM|PM) (E|C|M|P|AK|H)[SD]?T\b")


def documented_examples():
    doc = (ROOT / "docs" / "mesh-narratives.md").read_text(encoding="utf-8")
    return re.findall(r"^\| `[A-Z]{2}\.[A-Z]` \| \w+ \| (.+) \|$", doc, re.MULTILINE)


def guide_feed_line():
    guide = (ROOT / "docs" / "development.md").read_text(encoding="utf-8")
    return json.loads(re.search(r"```json\n(.*?)\n```", guide, re.DOTALL).group(1))


def test_a_complete_narrative_passes():
    assert check(GOOD) is None
    assert check(GOOD.replace("NWS", "National Weather Service")) is None
    assert check("NWS Tornado Warning for Wichita, KS. Take shelter now!") is None


def test_the_size_limit_is_136_utf8_bytes():
    assert check("NWS " + "é" * 65 + "x.") is None
    assert check("NWS " + "é" * 66 + ".") == (
        "too_long",
        "The text is 137 bytes and the limit is 136.",
    )


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (GOOD.replace("NWS ", ""), "It does not name the National Weather Service."),
        ("NWSTornado Warning for Wichita.", "It does not name the National Weather Service."),
        ("NWS Tornado Warning for Wichita until", "It does not end in a complete sentence."),
        ("NWS Tornado Warning for Wichita...", "It does not end in a complete sentence."),
        (
            "DEMO ONLY: Tornado Warning for Example County until",
            "It does not end in a complete sentence.",
        ),
        ("NWS Tornado Warning for Wichita. See wxalerts.org.", "It contains a web address."),
        ("NWS Tornado Warning. https://example.test/a.", "It contains a web address."),
        ("NWS TO.W for Wichita until 6:45 PM CDT.", "It contains a warning code."),
        ("NWS /O.NEW.KICT.TO.W.0012.", "It contains a warning code."),
    ],
)
def test_what_is_rejected(text, reason):
    assert check(text) == ("rejected", reason)


def test_ordinary_wording_is_not_taken_for_a_code_or_an_address():
    for text in (
        "NWS Flash Flood Warning for U.S. 54 near Kingman, KS until 9:30 P.M. CDT. Turn around.",
        "NWS Snow Squall Warning for I-70 near Hays, KS until 4 PM CST. Slow down.",
        "NWS Tornado Warning for St. Marys, KS until 6:45 PM CDT. Take shelter now.",
    ):
        assert check(text) is None


def test_documented_examples_pass_and_say_when():
    examples = documented_examples()
    assert len(examples) >= 10
    for text in examples:
        assert check(text) is None, text
        assert LOCAL_TIME.search(text), text
        assert len(re.findall(r"[.!](?: |$)", text)) >= 2, text


def test_tests_and_demonstrations_are_marked_and_do_not_claim_the_authority():
    assert is_marked_test(TEST_TEXT)
    assert check(TEST_TEXT) is None
    assert all(marker.isupper() and "ONLY" in marker for marker in TEST_MARKERS)
    demo = guide_feed_line()["mesh_text"]
    assert is_marked_test(demo)
    assert check(demo) is None
    assert not is_marked_test("NWS Tornado Warning. TEST ONLY: no.")
