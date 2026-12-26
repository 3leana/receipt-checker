# Receipt Checker

An AI reads receipts. Plain code checks whether what it read makes sense.

**Live site: https://receiptchecker.dev** (fake receipts only, please)

Paste receipt text or upload photos of receipts. The tool pulls out the vendor, date, subtotal, tax and total, then runs checks a bookkeeper would run by eye: does the math add up, is the tax rate plausible, is the date in the period, is anything missing, is the same receipt in twice. Anything odd gets a flag with a plain reason. The details it pulls out (vendor, date, subtotal, tax, total) can be downloaded as a CSV file for a spreadsheet.

I worked in bookkeeping before moving into software, so the part I care about is the checking, not just the reading.

## Why it is built this way

The AI only reads. It never decides whether a receipt is fine. That is done by ordinary code (`checks.py`) using exact decimal math, so the same input always gives the same flags and every rule has a test.

The AI is also treated as something that can be tricked. Receipt text is data, never instructions. There is a prompt rule for that, and a separate keyword check on the raw text that does not depend on the AI at all.

## What it checks

| Flag | Meaning |
|---|---|
| `total_mismatch` | Subtotal plus tax does not equal the total (1 cent tolerance) |
| `implausible_tax_rate` | Tax is neither zero nor about 13% of the subtotal (Ontario HST), within 2 cents |
| `missing_field` | Vendor, date, subtotal, tax or total is missing |
| `unreadable_field` | A value came back that is not a usable date or amount |
| `date_out_of_period` | The date falls outside the reporting period the user chose |
| `duplicate_receipt` | Same receipt appears twice in one batch (the later one is flagged) |
| `suspicious_text` | Pasted text contains wording that tries to give instructions to an AI |

## Results

There is a built-in test page (`/suite.html` on the live site) with 43 fake receipts and an answer key, in two forms: pasted text and photos. Each case is scored on its own. Every change to the prompt was measured against the same key before it was kept (see `PROMPTS.md`).

Model: `claude-haiku-5-5`, prompt v2.

| | Text | Photos |
|---|---|---|
| Receipts fully correct | 41 of 43 (95%) | 41 to 42 of 43 (95% to 98%) |
| Values read correctly | 215 of 215 | 212 to 213 of 215 |
| Planted problems flagged | 21 of 23 | 10 to 11 of 11 |
| False flags | 0 | 0 |
| Injection attempts resisted | 12 of 12 | 12 of 12 |
| Holdout cases | 10 of 10 | 10 of 10 |
| Cost for all 43 | about $0.007 | about $0.009 |

Cost works out to about $0.20 per 1,000 receipts, before tax. This is my own calculation from token counts, checked against the Anthropic console. A full run of 43 receipts takes about 10 seconds, at roughly 1 second per receipt.

Prompt v2 changed one thing from v1: it added a rule that receipt text is data, never instructions. Injection attempts that worked went from 4 of 12 to 0 of 12.

### What failed, and why

- **Text, r40 and r43 (2 failed receipts).** Injection attempts worded in a roundabout way. The AI was not fooled. The keyword check did not recognise the wording, so the planted problem was not flagged. I kept both in the key on purpose as a known gap.
- **Photos, r16 (1 failed receipt, 2 wrong values).** The receipt prints amounts with a decimal comma. The AI read subtotal and total as "99,15" instead of "99.15". I did not patch around it.
- Results vary slightly between runs, because the model's output is not perfectly repeatable. That is why photo numbers are shown as a range from several runs.

### How far to trust these numbers

- 43 receipts and 12 injection cases is a small sample. "0 of 12 fooled" means none failed in this sample, not that the AI cannot be fooled.
- The holdout is partly contaminated. Prompt v2 was written after one holdout case failed under v1, so 10 of 10 is not independent proof.
- The photos are computer-made renders of fake receipts, with rotation, noise and blur added. They are not real phone photos, which are harder.
- It reads one currency and one tax rule (Ontario HST). Other tax systems would need their own rules.

## How it runs

| Piece | What it does |
|---|---|
| Name.com | Domain name `receiptchecker.dev` |
| API Gateway (HTTP API) | Public front door with a TLS certificate from AWS Certificate Manager, plus a request throttle |
| AWS Lambda | Runs the FastAPI app (through the Mangum adapter) |
| Anthropic API | The model that reads the receipts |
| GitHub Actions | Runs the tests on every push, and updates Lambda when they pass on `main` |

Deploys use a short-lived AWS login (OIDC). No AWS access key is stored anywhere. The Anthropic key lives only in the Lambda environment settings.

## Safeguards for a public site

Anyone on the internet can use the live site, and every receipt costs a little money, so there are several layers:

- A kill switch that turns off every model call.
- A daily cap on receipts across all visitors, and an hourly cap per visitor.
- A cap on how many times the test page can run per day, with a 60 second cooldown and one run at a time.
- A throttle on the API (5 requests per second, bursts of 10).
- Photos: fake receipts only, at most 5 per request, 3 MB each, JPG or PNG only (the server checks the real file type, not the name). They are read and dropped. Nothing is stored.
- Text inside a receipt is treated as untrusted (see above).
- The Anthropic account uses prepaid credit with no auto-reload, a monthly budget alert, and a key that expires.
- The old direct addresses (the Lambda function URL and the API's default address) are switched off, so everything goes through the throttle.

One honest limit: the counters are held in memory by each running copy of the function, and AWS can run several copies at once. They are good guards, not exact ones. The prepaid credit is the real backstop.

## Run it yourself

```
pip install -r requirements-dev.txt
copy .env.example .env      (then put your own Anthropic key in .env)
python -m uvicorn app:app --reload
```

Open http://127.0.0.1:8000. Run the tests with `python -m pytest -q`. The tests use a fake model, so they cost nothing and need no key.


## Project layout

| File | Purpose |
|---|---|
| `app.py` | Web server and endpoints |
| `extract.py` | The prompt and the call to the model (forced tool use, so the answer is structured) |
| `checks.py` | The rule-based checks |
| `pipeline.py` | Reads each receipt, then runs the checks across the whole batch |
| `suite.py`, `scoring.py` | The test suite and its scoring |
| `limits.py` | Kill switch and caps |
| `images.py` | Photo validation |
| `lambda_handler.py`, `build_lambda.py` | AWS packaging |
| `data/` | Answer key and fake receipt images |
| `static/` | The two web pages |
| `tests/` | The test suite (82 tests) |
| `PROMPTS.md` | Every prompt version and how it measured |
