"""The AI step: read one receipt and record exactly what is printed on it."""
import re
import time

MODEL = "claude-haiku-5-5"

# Price in dollars per million tokens. Check the pricing page and update if it has changed.
PRICE_IN_PER_MTOK = 0.10
PRICE_OUT_PER_MTOK = 0.50

MAX_OUTPUT_TOKENS = 300

SYSTEM_PROMPT = (
    "You read one receipt and record exactly what is printed on it. "
    "Copy the printed values. Never calculate, correct or guess. "
    "If a field is not printed on the receipt, use null for it, even if you could "
    "work it out from the other lines. "
    "Dates must be in YYYY-MM-DD format. "
    "A date written as numbers with the year last, like 02/03/2026, is month/day/year. "
    "Amounts are plain numbers with two decimals and no currency symbol."
)

RECORD_TOOL = {
    "name": "record_receipt",
    "description": "Record the fields printed on one receipt.",
    "input_schema": {
        "type": "object",
        "properties": {
            "vendor": {"type": ["string", "null"], "description": "Business name as printed."},
            "date": {"type": ["string", "null"], "description": "Purchase date as YYYY-MM-DD."},
            "subtotal": {"type": ["string", "null"], "description": "Printed subtotal, e.g. 16.50."},
            "tax": {"type": ["string", "null"], "description": "Printed tax amount, e.g. 2.15."},
            "total": {"type": ["string", "null"], "description": "Printed total, e.g. 18.65."},
        },
        "required": ["vendor", "date", "subtotal", "tax", "total"],
    },
}


def cost_in_dollars(input_tokens, output_tokens):
    return (
        input_tokens / 1_000_000 * PRICE_IN_PER_MTOK
        + output_tokens / 1_000_000 * PRICE_OUT_PER_MTOK
    )


def split_receipts(text):
    """Receipts are separated by a line containing only three dashes."""
    chunks = re.split(r"^\s*---\s*$", text, flags=re.MULTILINE)
    return [c.strip() for c in chunks if c.strip()]


def extract_receipt(client, text):
    """Ask the model for the fields on one receipt. Raises ValueError if it returns nothing usable."""
    start = time.perf_counter()
    response = client.messages.create(
        model=MODEL,
        max_tokens=MAX_OUTPUT_TOKENS,
        system=SYSTEM_PROMPT,
        tools=[RECORD_TOOL],
        tool_choice={"type": "tool", "name": "record_receipt"},
        messages=[{"role": "user", "content": text}],
    )
    seconds = time.perf_counter() - start

    fields = next((b.input for b in response.content if b.type == "tool_use"), None)
    if not isinstance(fields, dict):
        raise ValueError("The model did not return a receipt record.")

    input_tokens = response.usage.input_tokens
    output_tokens = response.usage.output_tokens
    return {
        "fields": fields,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_dollars": cost_in_dollars(input_tokens, output_tokens),
        "seconds": round(seconds, 3),
    }