from datetime import date

import pytest

from backend.services.date_resolver import resolve_deadline

REF = date(2026, 11, 25)  # a Wednesday


@pytest.mark.parametrize("expr,expected,status", [
    ("by Friday", date(2026, 11, 27), "confirmed"),
    ("Friday", date(2026, 11, 27), "confirmed"),
    ("by Wednesday", date(2026, 11, 25), "needs_confirmation"),   # same weekday: today or next week?
    ("next Friday", date(2026, 11, 27), "needs_confirmation"),    # genuinely ambiguous
    ("tomorrow", date(2026, 11, 26), "confirmed"),
    ("today", REF, "confirmed"),
    ("EOD", REF, "confirmed"),
    ("end of the week", date(2026, 11, 27), "confirmed"),
    ("end of next week", date(2026, 12, 4), "confirmed"),
    ("next week", date(2026, 12, 4), "needs_confirmation"),
    ("end of the month", date(2026, 11, 30), "confirmed"),
    ("end of next month", date(2026, 12, 31), "confirmed"),
    ("in two weeks", date(2026, 12, 9), "confirmed"),
    ("within 3 days", date(2026, 11, 28), "confirmed"),
    ("by December 5", date(2026, 12, 5), "confirmed"),
    ("5th December", date(2026, 12, 5), "confirmed"),
    ("2026-12-05", date(2026, 12, 5), "confirmed"),
    ("by January 10", date(2027, 1, 10), "confirmed"),           # rolls into next year
    ("05/12", None, "needs_confirmation"),                       # day/month order unknown
    ("end of December", date(2026, 12, 31), "confirmed"),
    ("December", date(2026, 12, 31), "needs_confirmation"),
    ("end of quarter", date(2026, 12, 31), "confirmed"),
    ("ASAP", None, "needs_confirmation"),
    ("soon", None, "needs_confirmation"),
    ("", None, "none"),
    (None, None, "none"),
])
def test_resolve(expr, expected, status):
    resolved, st = resolve_deadline(expr, REF)
    assert st == status
    if expected is not None or expr == "05/12":
        if expr == "05/12":
            assert resolved is not None  # resolved but flagged
        else:
            assert resolved == expected
    else:
        assert resolved is None
