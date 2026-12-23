import os
import time

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from checks import DEFAULT_PERIOD, run_checks
from extract import MODEL, extract_receipt, split_receipts

load_dotenv()

MAX_INPUT_CHARS = 4000
MAX_RECEIPTS = 10

# The key is read from the environment on the server. It never reaches the browser.
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", "missing"))

app = FastAPI()


class CheckRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_INPUT_CHARS)


@app.post("/api/check")
def check(req: CheckRequest):
    chunks = split_receipts(req.text)
    if not chunks:
        raise HTTPException(status_code=422, detail="No receipts found.")
    if len(chunks) > MAX_RECEIPTS:
        raise HTTPException(status_code=422, detail=f"At most {MAX_RECEIPTS} receipts per run.")

    wall_start = time.perf_counter()
    rows = []
    for index, chunk in enumerate(chunks, start=1):
        row = {"index": index, "ok": False, "fields": None, "flags": [], "error": None,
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
    period_start, period_end = DEFAULT_PERIOD
    all_flags = run_checks([r["fields"] for r in read_rows], period_start, period_end)
    for r, flags in zip(read_rows, all_flags):
        r["flags"] = flags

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
        "period": {"start": period_start.isoformat(), "end": period_end.isoformat()},
    }
    return {"summary": summary, "rows": rows}


# Keep this last so the API route above is matched first.
app.mount("/", StaticFiles(directory="static", html=True), name="static")