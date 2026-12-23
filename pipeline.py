"""One shared path from receipt text to checked rows.

The web page and the test suite both use this, so the suite tests exactly what ships.
"""
import time

import anthropic

from checks import run_checks, text_flags
from extract import MODEL, extract_receipt, prompt_version


def process_receipts(client, chunks, period):
    """Read each receipt with the model, then run the rule-based checks on the whole batch.

    Each item is pasted text (a string) or a photo (a dict, see extract.user_content).
    """
    period_start, period_end = period if period else (None, None)
    wall_start = time.perf_counter()

    rows = []
    for index, chunk in enumerate(chunks, start=1):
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
        rows.append(row)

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