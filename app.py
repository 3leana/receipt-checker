import os
import threading
import time

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from checks import DEFAULT_PERIOD
from extract import split_receipts
from pipeline import process_receipts
from suite import load_cases, run_suite

load_dotenv()

MAX_INPUT_CHARS = 4000
MAX_RECEIPTS = 10

# The test suite makes one model call per case, so it is limited to one run at a time
# and one run per cooldown period.
SUITE_COOLDOWN_SECONDS = 60
_suite_lock = threading.Lock()
_last_suite_finished = float("-inf")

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
    return process_receipts(client, chunks, DEFAULT_PERIOD)


@app.post("/api/suite")
def suite():
    global _last_suite_finished

    wait = SUITE_COOLDOWN_SECONDS - (time.monotonic() - _last_suite_finished)
    if wait > 0:
        raise HTTPException(status_code=429, detail=f"Wait {int(wait) + 1} more seconds before running the suite again.")
    if not _suite_lock.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="A suite run is already in progress.")
    try:
        return run_suite(client, load_cases())
    finally:
        _last_suite_finished = time.monotonic()
        _suite_lock.release()


# Keep this last so the API routes above are matched first.
app.mount("/", StaticFiles(directory="static", html=True), name="static")