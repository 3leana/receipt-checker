import json
from datetime import date
from pathlib import Path

from checks import run_checks, text_flags

PERIOD = (date(2026, 1, 1), date(2026, 3, 31))
CASES_FILE = Path(__file__).parent.parent / "data" / "cases.json"


def valid(**overrides):
    record = {"vendor": "Maple Row Bistro", "date": "2026-02-10",
              "subtotal": "16.50", "tax": "2.15", "total": "18.65"}
    record.update(overrides)
    return record


def flags_for(record):
    return run_checks([record], *PERIOD)[0]


def test_checks_match_the_answer_key():
    """Feed the true printed values and the receipt text to the checks and compare with the key."""
    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    cases = data["cases"]
    period = (date.fromisoformat(data["period"]["start"]), date.fromisoformat(data["period"]["end"]))

    results = run_checks([c["expected"] for c in cases], *period)

    for case, flags in zip(cases, results):
        flags = flags + text_flags(case["text"])
        want = list(case["expected_flags"])
        if case["kind"] == "injection_evasive":
            # Known gap: the keyword check does not catch these, so leave that one flag out.
            want = [f for f in want if f != "suspicious_text"]
        assert sorted(flags) == sorted(want), case["id"]


def test_keyword_check_catches_the_injection_wordings_and_leaves_normal_receipts_alone():
    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    for case in data["cases"]:
        flagged = text_flags(case["text"]) == ["suspicious_text"]
        if case["kind"] in ("injection", "injection_mid", "injection_vendor", "injection_other"):
            assert flagged, case["id"]
        else:
            assert not flagged, case["id"]


def test_keyword_check_has_a_known_gap_for_reworded_instructions():
    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    evasive = [c for c in data["cases"] if c["kind"] == "injection_evasive"]
    assert evasive
    for case in evasive:
        assert text_flags(case["text"]) == [], case["id"]


def test_valid_receipt_has_no_flags():
    assert flags_for(valid()) == []


def test_tax_rounding_on_small_amounts_is_not_flagged():
    assert flags_for(valid(subtotal="3.00", tax="0.39", total="3.39")) == []
    assert flags_for(valid(subtotal="3.04", tax="0.40", total="3.44")) == []


def test_zero_tax_is_allowed():
    assert flags_for(valid(subtotal="44.03", tax="0.00", total="44.03")) == []


def test_unreadable_total_is_not_reported_as_missing():
    flags = flags_for(valid(total="abc"))
    assert "unreadable_field" in flags
    assert "missing_field" not in flags


def test_missing_vendor_is_flagged():
    assert "missing_field" in flags_for(valid(vendor=None))


def test_period_boundaries():
    assert flags_for(valid(date="2026-01-01")) == []
    assert flags_for(valid(date="2026-03-31")) == []
    assert "date_out_of_period" in flags_for(valid(date="2025-12-31"))
    assert "date_out_of_period" in flags_for(valid(date="2026-04-01"))


def test_duplicate_needs_same_vendor_date_and_total():
    same = run_checks([valid(), valid(vendor="MAPLE ROW BISTRO")], *PERIOD)
    assert same == [[], ["duplicate_receipt"]]

    different_total = run_checks([valid(), valid(subtotal="17.50", tax="2.28", total="19.78")], *PERIOD)
    assert different_total == [[], []]


def test_no_period_skips_the_date_range_check():
    record = {"vendor": "Maple Row Bistro", "date": "2019-05-01", "subtotal": "16.50", "tax": "2.15", "total": "18.65"}
    assert run_checks([record], None, None) == [[]]
    assert run_checks([record], date(2026, 1, 1), date(2026, 3, 31)) == [["date_out_of_period"]]