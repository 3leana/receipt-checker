"""Rule-based checks on extracted receipt fields.

These checks are plain code, not AI. The AI reads the receipt; this file decides
whether what it read makes sense. That keeps the checking exact and testable.
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")

# A receipt is plausible if tax is zero or about 13% of the subtotal (Ontario HST).
ALLOWED_TAX_RATES = [Decimal("0"), Decimal("0.13")]
TAX_TOLERANCE = Decimal("0.02")  # two cents, to allow for rounding
TOTAL_TOLERANCE = Decimal("0.01")

DEFAULT_PERIOD = (date(2026, 1, 1), date(2026, 3, 31))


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

        if when is not None and not (period_start <= when <= period_end):
            flags.append("date_out_of_period")

        if vendor and when is not None and total is not None:
            key = (vendor.lower(), when, total)
            if key in seen:
                flags.append("duplicate_receipt")
            seen.add(key)

        results.append(flags)

    return results