import os
import threading
import time
from datetime import date
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from extract import split_receipts
from images import MAX_IMAGES, decode_image
from limits import Limits
from pipeline import process_receipts
from suite import load_cases, load_photo_cases, run_suite

load_dotenv()

# Public-site safeguards: kill switch, daily cap, per-visitor cap, suite on/off. See limits.py.
limits = Limits.from_env()

MAX_INPUT_CHARS = 4000
MAX_RECEIPTS = 10

# The test suite makes one model call per case, so it is limited to one run at a time
# and one run per cooldown period.
SUITE_COOLDOWN_SECONDS = 60
_suite_lock = threading.Lock()
_last_suite_finished = float("-inf")

# The key is read from the environment on the server. It never reaches the browser.
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", "missing"), max_retries=4)

# How many receipts are sent to the model at the same time (MODEL_WORKERS, 1 to 8, default 4).
# One at a time is slowest and gentlest. If the model ever answers "too many requests", lower it.
def _workers(value):
    try:
        return max(1, min(8, int(str(value).strip())))
    except ValueError:
        return 4


MODEL_WORKERS = _workers(os.environ.get("MODEL_WORKERS", "4"))

app = FastAPI()


def resolve_period(start, end):
    """Use the reporting period the page sent. With no dates there is no period check at all."""
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise HTTPException(status_code=422, detail="Give both a start and an end date for the period.")
    if start > end:
        raise HTTPException(status_code=422, detail="The period start must be on or before its end.")
    return (start, end)


class CheckRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_INPUT_CHARS)
    period_start: date | None = None
    period_end: date | None = None


@app.post("/api/check")
def check(req: CheckRequest, request: Request):
    period = resolve_period(req.period_start, req.period_end)
    chunks = split_receipts(req.text)
    if not chunks:
        raise HTTPException(status_code=422, detail="No receipts found.")
    if len(chunks) > MAX_RECEIPTS:
        raise HTTPException(status_code=422, detail=f"At most {MAX_RECEIPTS} receipts per run.")
    limits.charge(limits.visitor_id(request), len(chunks))
    return process_receipts(client, chunks, period, workers=MODEL_WORKERS)


class PhotoRequest(BaseModel):
    # Each item is one photo as base64 text. Sizes are checked again in decode_image.
    images: list[str] = Field(..., min_length=1, max_length=MAX_IMAGES)
    period_start: date | None = None
    period_end: date | None = None


@app.post("/api/check-photos")
def check_photos(req: PhotoRequest, request: Request):
    period = resolve_period(req.period_start, req.period_end)
    try:
        items = [decode_image(text) for text in req.images]
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    limits.charge(limits.visitor_id(request), len(items))
    # The photos are read from the request, sent to the model, and dropped. Nothing is saved.
    return process_receipts(client, items, period, workers=MODEL_WORKERS)


def run_guarded(make_result):
    """Run a suite one at a time, at most once per cooldown. Shared by the text and photo suites."""
    global _last_suite_finished

    limits.require_suite()
    wait = SUITE_COOLDOWN_SECONDS - (time.monotonic() - _last_suite_finished)
    if wait > 0:
        raise HTTPException(status_code=429, detail=f"Wait {int(wait) + 1} more seconds before running the suite again.")
    if not _suite_lock.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="A suite run is already in progress.")
    started = False
    try:
        limits.charge_suite()  # counts one run for today, or refuses
        started = True
        return make_result()
    finally:
        if started:
            _last_suite_finished = time.monotonic()
        _suite_lock.release()


@app.post("/api/suite")
def suite():
    return run_guarded(lambda: run_suite(client, load_cases(), workers=MODEL_WORKERS))


@app.post("/api/suite-photos")
def suite_photos():
    try:
        data = load_photo_cases()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Photo cases not found. Run: python data/generate_images.py")
    return run_guarded(lambda: run_suite(client, data, photos=True, workers=MODEL_WORKERS))


# Keep this last so the API routes above are matched first.
app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")