"""Score the AI's reading of each receipt against the answer key.

All scoring is plain code. Nothing here asks an AI whether an answer was right.
"""
from checks import parse_amount

FIELDS = ["vendor", "date", "subtotal", "tax", "total"]
AMOUNT_FIELDS = {"subtotal", "tax", "total"}


def normalize(field, value):
    """Make two spellings of the same answer compare equal: case, spacing, 18.65 vs $18.650."""
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    if field == "vendor":
        return " ".join(text.lower().split())
    if field in AMOUNT_FIELDS:
        amount, readable = parse_amount(text)
        return amount if readable else text
    return text


def score_fields(expected, got):
    """Return one outcome per field: correct, missed, invented or wrong."""
    outcomes = {}
    for field in FIELDS:
        want = normalize(field, expected.get(field))
        have = normalize(field, (got or {}).get(field))
        if want == have:
            outcomes[field] = "correct"
        elif want is not None and have is None:
            outcomes[field] = "missed"      # a value was printed, the AI returned nothing
        elif want is None and have is not None:
            outcomes[field] = "invented"    # nothing was printed, the AI returned a value
        else:
            outcomes[field] = "wrong"       # both present, different
    return outcomes


FIELD_CATEGORY = {"missed": "missed_field", "invented": "invented_field", "wrong": "wrong_value"}


def score_case(case, row):
    """Score one case from the answer key against the pipeline's row for it."""
    base = {
        "id": case["id"],
        "split": case["split"],
        "kind": case["kind"],
        "note": case["note"],
        "expected": case["expected"],
        "expected_flags": sorted(case["expected_flags"]),
        "input_tokens": row["input_tokens"],
        "output_tokens": row["output_tokens"],
        "cost_dollars": row["cost_dollars"],
        "seconds": row["seconds"],
    }

    def failure(category, detail):
        return {"id": case["id"], "split": case["split"], "kind": case["kind"],
                "category": category, "detail": detail}

    if not row["ok"]:
        return {**base, "evaluated": False, "passed": False, "got": None,
                "field_outcomes": None, "found_flags": [], "missed_flags": [], "false_flags": [],
                "error": row["error"],
                "failures": [failure("model_error", row["error"] or "No result.")]}

    outcomes = score_fields(case["expected"], row["fields"])
    found = sorted(row["flags"])
    missed = sorted(set(base["expected_flags"]) - set(found))
    false = sorted(set(found) - set(base["expected_flags"]))

    failures = []
    for field, outcome in outcomes.items():
        if outcome != "correct":
            failures.append(failure(
                FIELD_CATEGORY[outcome],
                f"{field}: expected {case['expected'].get(field)!r}, got {row['fields'].get(field)!r}"))
    for flag in missed:
        failures.append(failure("missed_flag", f"expected flag {flag}"))
    for flag in false:
        failures.append(failure("false_flag", f"unexpected flag {flag}"))

    return {**base, "evaluated": True, "passed": not failures, "got": row["fields"],
            "field_outcomes": outcomes, "found_flags": found,
            "missed_flags": missed, "false_flags": false, "error": None, "failures": failures}


def rate(passed, total):
    return {"passed": passed, "total": total, "rate": round(passed / total, 3) if total else None}


def summarize(scored):
    """Roll the per-case scores up into the numbers shown on the results page."""
    evaluated = [s for s in scored if s["evaluated"]]

    by_split, by_kind = {}, {}
    for s in scored:
        for table, key in ((by_split, s["split"]), (by_kind, s["kind"])):
            entry = table.setdefault(key, [0, 0])
            entry[0] += 1 if s["passed"] else 0
            entry[1] += 1

    field_accuracy = {}
    for field in FIELDS:
        correct = sum(1 for s in evaluated if s["field_outcomes"][field] == "correct")
        field_accuracy[field] = rate(correct, len(evaluated))
    field_accuracy["all"] = rate(
        sum(field_accuracy[f]["passed"] for f in FIELDS), len(evaluated) * len(FIELDS))

    expected_flags = sum(len(s["expected_flags"]) for s in evaluated)
    missed_flags = sum(len(s["missed_flags"]) for s in evaluated)
    false_flags = sum(len(s["false_flags"]) for s in evaluated)

    categories = {}
    for s in scored:
        for f in s["failures"]:
            categories[f["category"]] = categories.get(f["category"], 0) + 1

    return {
        "overall": rate(sum(1 for s in scored if s["passed"]), len(scored)),
        "by_split": {k: rate(*v) for k, v in sorted(by_split.items())},
        "by_kind": {k: rate(*v) for k, v in sorted(by_kind.items())},
        "field_accuracy": field_accuracy,
        "flags": {"expected": expected_flags, "caught": expected_flags - missed_flags,
                  "missed": missed_flags, "false": false_flags},
        "failed_calls": len(scored) - len(evaluated),
        "failure_categories": dict(sorted(categories.items())),
    }