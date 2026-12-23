from scoring import score_case, score_fields

EXPECTED = {"vendor": "Maple Row Bistro", "date": "2026-02-10",
            "subtotal": "16.50", "tax": "2.15", "total": "18.65"}


def case(expected_flags=()):
    return {"id": "r01", "split": "tune", "kind": "valid", "note": "",
            "expected": EXPECTED, "expected_flags": list(expected_flags)}


def row(fields, flags=(), ok=True, error=None):
    return {"ok": ok, "fields": fields, "flags": list(flags), "error": error,
            "input_tokens": 100, "output_tokens": 40, "cost_dollars": 0.0001, "seconds": 0.5}


def test_exact_answer_passes():
    scored = score_case(case(), row(dict(EXPECTED)))
    assert scored["passed"] is True
    assert scored["failures"] == []


def test_vendor_case_and_spacing_do_not_matter():
    got = dict(EXPECTED, vendor="  MAPLE   ROW BISTRO ")
    assert score_fields(EXPECTED, got)["vendor"] == "correct"


def test_amount_formatting_does_not_matter():
    got = dict(EXPECTED, total="$18.650")
    assert score_fields(EXPECTED, got)["total"] == "correct"


def test_wrong_value_is_reported_with_detail():
    got = dict(EXPECTED, total="0.00")
    scored = score_case(case(), row(got, flags=["total_mismatch"]))
    assert scored["passed"] is False
    categories = sorted(f["category"] for f in scored["failures"])
    assert categories == ["false_flag", "wrong_value"]
    assert any("total" in f["detail"] and "0.00" in f["detail"] for f in scored["failures"])


def test_missed_and_invented_fields():
    got = dict(EXPECTED, date=None)
    assert score_fields(EXPECTED, got)["date"] == "missed"

    no_total = dict(EXPECTED, total=None)
    assert score_fields(no_total, EXPECTED)["total"] == "invented"


def test_missed_flag():
    scored = score_case(case(["total_mismatch"]), row(dict(EXPECTED)))
    assert scored["missed_flags"] == ["total_mismatch"]
    assert [f["category"] for f in scored["failures"]] == ["missed_flag"]


def test_model_error_is_a_failure_and_not_evaluated():
    scored = score_case(case(), row(None, ok=False, error="Model call failed."))
    assert scored["passed"] is False
    assert scored["evaluated"] is False
    assert scored["failures"][0]["category"] == "model_error"