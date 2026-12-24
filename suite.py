"""Run every case in the answer key through the real pipeline and score the results."""
import json
from datetime import date
from pathlib import Path

from images import sniff_media_type
from pipeline import process_receipts
from scoring import score_case, summarize

DATA_DIR = Path(__file__).parent / "data"
CASES_FILE = DATA_DIR / "cases.json"
PHOTO_CASES_FILE = DATA_DIR / "photo_cases.json"


def load_cases(path=CASES_FILE):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_photo_cases(path=PHOTO_CASES_FILE):
    """The photo answer key. Made by data/generate_images.py. Raises FileNotFoundError if missing."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def photo_items(data, image_dir=DATA_DIR):
    """Read each case's image file into the form the pipeline expects."""
    items = []
    for case in data["cases"]:
        raw = (Path(image_dir) / case["image"]).read_bytes()
        items.append({"image": raw, "media_type": sniff_media_type(raw)})
    return items


def by_condition(scored, data):
    """Pass rate for each photo condition (clean, rotated, noisy, blurry)."""
    conditions = {c["id"]: c["condition"] for c in data["cases"]}
    out = {}
    for s in scored:
        row = out.setdefault(conditions[s["id"]], {"passed": 0, "total": 0})
        row["total"] += 1
        row["passed"] += 1 if s["passed"] else 0
    for row in out.values():
        row["rate"] = round(row["passed"] / row["total"], 3)
    return out


def run_suite(client, data, photos=False, image_dir=DATA_DIR, workers=1):
    cases = data["cases"]
    period = (date.fromisoformat(data["period"]["start"]), date.fromisoformat(data["period"]["end"]))

    # All cases run together, in order, so duplicate detection sees the whole batch.
    items = photo_items(data, image_dir) if photos else [c["text"] for c in cases]
    run = process_receipts(client, items, period, workers=workers)
    scored = [score_case(c, r) for c, r in zip(cases, run["rows"])]
    if photos:
        for s, c in zip(scored, cases):
            s["condition"] = c["condition"]

    seconds = [r["seconds"] for r in run["rows"]]
    summary = summarize(scored)
    label = f"{run['summary']['model']} (prompt {run['summary']['prompt_version']})"
    summary.update({
        "model": label + (", photos" if photos else ""),
        "input_tokens": run["summary"]["input_tokens"],
        "output_tokens": run["summary"]["output_tokens"],
        "cost_dollars": run["summary"]["cost_dollars"],
        "wall_seconds": run["summary"]["wall_seconds"],
        "avg_seconds_per_case": round(sum(seconds) / len(seconds), 3) if seconds else 0,
        "max_seconds_per_case": max(seconds) if seconds else 0,
    })
    if photos:
        summary["by_condition"] = by_condition(scored, data)

    return {
        "summary": summary,
        "cases": scored,
        "failures": [f for s in scored for f in s["failures"]],
    }