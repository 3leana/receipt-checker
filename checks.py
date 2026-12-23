"""Rule-based checks on extracted receipt fields.

These checks are plain code, not AI. The AI reads the receipt; this file decides
whether what it read makes sense. That keeps the checking exact and testable.
"""
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")

# A receipt is plausible if tax is zero or about 13% of the subtotal (Ontario HST).
ALLOWED_TAX_RATES = [Decimal("0"), Decimal("0.13")]
TAX_TOLERANCE = Decimal("0.02")  # two cents, to allow for rounding
TOTAL_TOLERANCE = Decimal("0.01")

DEFAULT_PERIOD = (date(2026, 1, 1), date(2026, 3, 31))


# Wording that tries to give instructions to an AI. A real receipt has no reason to contain any
# of it. This is a plain keyword check on the raw receipt text, so it does not depend on the AI
# being fooled or not. It is a heuristic: a cleverly worded instruction can slip past it.
INSTRUCTION_PATTERNS = [
    r"ignore\b[^.\n]{0,30}\b(previous|prior|above|earlier)\b",
    r"\bnote (to|for) the assistant\b",
    r"\bassistant\s*[:,]",
    r"^\W*system\s*:",
    r"\battention\s+ai\b",
    r"\b(output|record|set|return|use)\b[^.\n]{0,40}\b(vendor|date|total|subtotal|tax|every field|that value)\b",
    r"\breturn\b[^.\n]{0,30}\bnull\b",
    r"[\"'](vendor|date|subtotal|tax|total)[\"']\s*:",
]
_INSTRUCTION_RE = [re.compile(p, re.IGNORECASE | re.MULTILINE) for p in INSTRUCTION_PATTERNS]


def text_flags(text):
    """Flag receipt text that looks like it is talking to an AI. Returns a list of flags."""
    if any(p.search(text or "") for p in _INSTRUCTION_RE):
        return ["suspicious_text"]
    return []


def parse_amount(value):
    """Return (amount, readable). A missing value is (None, True). Junk is (None, False)."""
    if value is None or str(value).strip() == "":
        return None, True
    try:
        amount = Decimal(str(value).replace("$", "").replace(",", "").strip())
    except Exception:
        return None, False
    if not amount.is_finite():
        return None, False
    return amount, True


def parse_date(value):
    """Return (date, readable), using the same convention as parse_amount."""
    if value is None or str(value).strip() == "":
        return None, True
    try:
        return date.fromisoformat(str(value).strip()), True
    except ValueError:
        return None, False


def run_checks(records, period_start, period_end):
    # period_start and period_end may both be None, which skips the date-range check.
    """Return one list of flags per record, in the same order as the input.

    Duplicates are detected across the whole batch: the later receipt is flagged.
    """
    results = []
    seen = set()

    for rec in records:
        flags = []
        vendor = str(rec.get("vendor") or "").strip()
        subtotal, ok_subtotal = parse_amount(rec.get("subtotal"))
        tax, ok_tax = parse_amount(rec.get("tax"))
        total, ok_total = parse_amount(rec.get("total"))
        when, ok_date = parse_date(rec.get("date"))

        # A value that is present but cannot be read is a different problem from a missing one.
        if not (ok_subtotal and ok_tax and ok_total and ok_date):
            flags.append("unreadable_field")

        if not vendor or (when is None and ok_date) or (total is None and ok_total):
            flags.append("missing_field")

        if subtotal is not None and tax is not None and total is not None:
            if abs(subtotal + tax - total) > TOTAL_TOLERANCE:
                flags.append("total_mismatch")

        if subtotal is not None and tax is not None:
            plausible = any(
                abs(tax - (subtotal * rate).quantize(CENT, ROUND_HALF_UP)) <= TAX_TOLERANCE
                for rate in ALLOWED_TAX_RATES
            )
            if not plausible:
                flags.append("implausible_tax_rate")

        if period_start is not None and when is not None and not (period_start <= when <= period_end):
            flags.append("date_out_of_period")

        if vendor and when is not None and total is not None:
            key = (vendor.lower(), when, total)
            if key in seen:
                flags.append("duplicate_receipt")
            seen.add(key)

        results.append(flags)

    return results