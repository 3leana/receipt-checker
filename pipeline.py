"""One shared path from receipt text to checked rows.

The web page and the test suite both use this, so the suite tests exactly what ships.
"""
import time
from concurrent.futures import ThreadPoolExecutor

import anthropic

from checks import run_checks, text_flags
from extract import MODEL, extract_receipt, prompt_version


def read_one(client, index, chunk):
    """Send one receipt to the model and return its row. Never raises for a model or input problem."""
    row = {"index": index, "source": "text" if isinstance(chunk, str) else "photo", "ok": False, "fields": None, "flags": [], "error": None,
           "input_tokens": 0, "output_tokens": 0, "cost_dollars": 0.0, "seconds": 0.0}
    try:
        result = extract_receipt(client, chunk)
        row.update(ok=True, **result)
    except anthropic.APIError as e:
        print(f"Model call failed for receipt {index}: {e}")
        row["error"] = "Model call failed."
    except ValueError as e:
        row["error"] = str(e)
    return row


def process_receipts(client, chunks, period, workers=1):
    """Read each receipt with the model, then run the rule-based checks on the whole batch.

    Each item is pasted text (a string) or a photo (a dict, see extract.user_content).
    With workers above 1, several receipts are sent to the model at the same time. The rows still
    come back in the original order, and the checks still run once over the whole batch.
    """
    period_start, period_end = period if period else (None, None)
    wall_start = time.perf_counter()

    indexed = list(enumerate(chunks, start=1))
    if workers > 1 and len(indexed) > 1:
        with ThreadPoolExecutor(max_workers=min(workers, len(indexed))) as pool:
            rows = list(pool.map(lambda pair: read_one(client, *pair), indexed))
    else:
        rows = [read_one(client, i, chunk) for i, chunk in indexed]

    # Checks run only on receipts that were read, but every receipt keeps its row.
    read_rows = [r for r in rows if r["ok"]]
    all_flags = run_checks([r["fields"] for r in read_rows], period_start, period_end)
    for r, flags in zip(read_rows, all_flags):
        r["flags"] = flags

    # A plain keyword check on the raw text. It does not depend on what the AI read.
    # It only applies to pasted text: code cannot read the words inside a photo.
    for r, chunk in zip(rows, chunks):
        if isinstance(chunk, str):
            r["flags"] = r["flags"] + text_flags(chunk)

    summary = {
        "receipts_in": len(chunks),
        "rows_out": len(rows),
        "read_ok": len(read_rows),
        "failed": len(rows) - len(read_rows),
        "flagged": sum(1 for r in read_rows if r["flags"]),
        "input_tokens": sum(r["input_tokens"] for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
        "cost_dollars": sum(r["cost_dollars"] for r in rows),
        "wall_seconds": round(time.perf_counter() - wall_start, 3),
        "model": MODEL,
        "prompt_version": prompt_version(),
        "period": {"start": period_start.isoformat(), "end": period_end.isoformat()} if period_start else None,
    }
    return {"summary": summary, "rows": rows}