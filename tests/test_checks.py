import json
from datetime import date
from pathlib import Path

from checks import run_checks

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
    """Feed the true printed values from cases.json to the checks and compare with the key."""
    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    cases = data["cases"]
    period = (date.fromisoformat(data["period"]["start"]), date.fromisoformat(data["period"]["end"]))

    results = run_checks([c["expected"] for c in cases], *period)

    for case, flags in zip(cases, results):
        assert sorted(flags) == sorted(case["expected_flags"]), case["id"]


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