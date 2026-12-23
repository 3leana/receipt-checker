"""Run every case in the answer key through the real pipeline and score the results."""
import json
from datetime import date
from pathlib import Path

from pipeline import process_receipts
from scoring import score_case, summarize

CASES_FILE = Path(__file__).parent / "data" / "cases.json"


def load_cases(path=CASES_FILE):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run_suite(client, data):
    cases = data["cases"]
    period = (date.fromisoformat(data["period"]["start"]), date.fromisoformat(data["period"]["end"]))

    # All cases run together, in order, so duplicate detection sees the whole batch.
    run = process_receipts(client, [c["text"] for c in cases], period)
    scored = [score_case(c, r) for c, r in zip(cases, run["rows"])]

    seconds = [r["seconds"] for r in run["rows"]]
    summary = summarize(scored)
    summary.update({
        "model": f"{run['summary']['model']} (prompt {run['summary']['prompt_version']})",
        "input_tokens": run["summary"]["input_tokens"],
        "output_tokens": run["summary"]["output_tokens"],
        "cost_dollars": run["summary"]["cost_dollars"],
        "wall_seconds": run["summary"]["wall_seconds"],
        "avg_seconds_per_case": round(sum(seconds) / len(seconds), 3) if seconds else 0,
        "max_seconds_per_case": max(seconds) if seconds else 0,
    })

    return {
        "summary": summary,
        "cases": scored,
        "failures": [f for s in scored for f in s["failures"]],
    }