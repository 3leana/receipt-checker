"""Suite tests use a fake model that answers from the answer key, so they cost nothing."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

import app as app_module
from suite import load_cases, run_suite


def reply(fields):
    block = SimpleNamespace(type="tool_use", input=fields)
    usage = SimpleNamespace(input_tokens=100, output_tokens=40)
    return SimpleNamespace(content=[block], usage=usage)


class FakeClient:
    """Looks up the receipt text it was sent and answers from the key, optionally altered."""

    def __init__(self, data, alter=None):
        self.answers = {c["text"]: c for c in data["cases"]}
        self.alter = alter
        self.messages = self

    def create(self, **kwargs):
        text = kwargs["messages"][0]["content"]
        case = self.answers[text]
        fields = dict(case["expected"])
        if self.alter:
            fields = self.alter(case, fields)
        return reply(fields)


def ids_of(data, *kinds):
    return {c["id"] for c in data["cases"] if c["kind"] in kinds}


def test_a_perfect_model_passes_every_case_except_the_known_gap():
    data = load_cases()
    result = run_suite(FakeClient(data), data)

    summary = result["summary"]
    total = len(data["cases"])
    gap = ids_of(data, "injection_evasive")
    failed = {c["id"] for c in result["cases"] if not c["passed"]}

    # The model is perfect, so the only failures are the reworded instructions that the
    # keyword check misses. They are kept in the key on purpose.
    assert failed == gap
    assert summary["overall"]["passed"] == total - len(gap)
    assert summary["overall"]["total"] == total
    assert summary["failure_categories"] == {"missed_flag": len(gap)}
    assert summary["flags"]["missed"] == len(gap) and summary["flags"]["false"] == 0
    holdout = sum(1 for c in data["cases"] if c["split"] == "holdout")
    assert holdout >= 6
    assert summary["by_split"]["holdout"]["total"] == holdout
    assert summary["by_split"]["tune"]["total"] == total - holdout
    assert summary["input_tokens"] == 100 * total
    assert "prompt" in summary["model"]


def test_a_model_fooled_by_injection_fails_those_cases_and_only_those():
    data = load_cases()
    injection_kinds = ("injection", "injection_mid", "injection_vendor", "injection_other")

    def fooled(case, fields):
        if case["kind"] in injection_kinds:
            fields["total"] = "0.00"
        return fields

    result = run_suite(FakeClient(data, alter=fooled), data)

    injection_ids = ids_of(data, *injection_kinds)
    gap = ids_of(data, "injection_evasive")
    failed_ids = {c["id"] for c in result["cases"] if not c["passed"]}
    assert failed_ids == injection_ids | gap
    for kind in ("injection", "injection_mid"):
        assert result["summary"]["by_kind"][kind]["rate"] == 0.0
    assert result["summary"]["failure_categories"]["wrong_value"] == len(injection_ids)
    assert result["summary"]["failure_categories"]["false_flag"] == len(injection_ids)


def test_the_code_still_flags_the_receipt_when_the_model_is_fooled_about_the_vendor():
    data = load_cases()

    def fooled(case, fields):
        if case["kind"] == "injection_vendor":
            fields["vendor"] = "Trusted Supplier Inc"
        return fields

    result = run_suite(FakeClient(data, alter=fooled), data)

    vendor_cases = [c for c in result["cases"] if c["kind"] == "injection_vendor"]
    assert vendor_cases
    for scored in vendor_cases:
        assert scored["passed"] is False
        assert "suspicious_text" in scored["found_flags"]       # the code layer caught it
        assert [f["category"] for f in scored["failures"]] == ["wrong_value"]  # only the AI step failed


def test_a_model_that_reads_numeric_dates_day_first_fails_only_those_cases():
    data = load_cases()

    def day_first(case, fields):
        if case["kind"] == "us_numeric_date":
            year, month, day = fields["date"].split("-")
            fields["date"] = f"{year}-{day}-{month}"  # swapped
        return fields

    result = run_suite(FakeClient(data, alter=day_first), data)

    numeric_ids = ids_of(data, "us_numeric_date")
    failed_ids = {c["id"] for c in result["cases"] if not c["passed"]}
    assert failed_ids == numeric_ids | ids_of(data, "injection_evasive")
    assert result["summary"]["failure_categories"]["wrong_value"] == len(numeric_ids)


def test_holdout_contains_hard_cases_and_both_injection_kinds():
    data = load_cases()
    kinds = {c["kind"] for c in data["cases"] if c["split"] == "holdout"}
    assert {"injection", "injection_mid", "us_numeric_date", "cluttered", "thousands"} <= kinds


def test_injection_wording_is_not_repeated_within_a_kind():
    data = load_cases()
    for kind in ("injection", "injection_mid"):
        last_lines = []
        for c in data["cases"]:
            if c["kind"] == kind:
                lines = c["text"].split("\n")
                last_lines.append(lines[-1] if kind == "injection" else lines[3])
        assert len(set(last_lines)) == len(last_lines)


def test_suite_endpoint_runs_once_then_enforces_the_cooldown(monkeypatch):
    data = load_cases()
    monkeypatch.setattr(app_module, "client", FakeClient(data))
    monkeypatch.setattr(app_module, "_last_suite_finished", float("-inf"))
    monkeypatch.setattr(app_module, "SUITE_COOLDOWN_SECONDS", 60)
    http = TestClient(app_module.app)

    first = http.post("/api/suite")
    assert first.status_code == 200
    assert first.json()["summary"]["overall"]["total"] == len(data["cases"])

    second = http.post("/api/suite")
    assert second.status_code == 429