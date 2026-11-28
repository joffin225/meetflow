"""Resolve spoken deadline expressions ("by Friday", "end of next month") to dates.

Rules from the spec: preserve the original expression, never invent a date, and mark ambiguous
deadlines as needing confirmation. Returns (date | None, status) where status is one of
"confirmed", "needs_confirmation" or "none".
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta

from dateutil import parser as dtparser
from dateutil.relativedelta import relativedelta

WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
           "eight": 8, "nine": 9, "ten": 10, "couple of": 2, "few": 3}
VAGUE = ("asap", "as soon as possible", "soon", "later", "eventually", "when possible", "at some point",
         "next few days", "coming days", "shortly", "in due course", "tbd", "to be decided")
PREFIXES = ("by ", "before ", "on ", "until ", "till ", "no later than ", "due ", "deadline ", "latest by ",
            "by the ", "on the ", "at the ", "for ")

CONFIRMED, NEEDS, NONE = "confirmed", "needs_confirmation", "none"


def _end_of_month(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _week_friday(d: date, weeks_ahead: int = 0) -> date:
    monday = d - timedelta(days=d.weekday()) + timedelta(weeks=weeks_ahead)
    return monday + timedelta(days=4)


def _clean(expr: str) -> str:
    text = expr.lower().strip().strip(".,;!?")
    text = re.sub(r"\s+", " ", text)
    changed = True
    while changed:
        changed = False
        for p in PREFIXES:
            if text.startswith(p):
                text = text[len(p):]
                changed = True
    return text.strip()


def resolve_deadline(expression: str | None, reference: date) -> tuple[date | None, str]:
    if not expression or not expression.strip():
        return None, NONE
    text = _clean(expression)
    if not text:
        return None, NEEDS
    if any(v in text for v in VAGUE):
        return None, NEEDS

    if text in {"today", "tonight", "end of day", "end of the day", "eod", "cob", "close of business", "end of today"}:
        return reference, CONFIRMED
    if text in {"tomorrow", "end of tomorrow", "tomorrow morning", "tomorrow evening"}:
        return reference + timedelta(days=1), CONFIRMED
    if text in {"day after tomorrow", "the day after tomorrow"}:
        return reference + timedelta(days=2), CONFIRMED

    if text in {"end of week", "end of the week", "end of this week", "eow", "this week", "the end of the week"}:
        friday = _week_friday(reference)
        if friday < reference:
            friday = _week_friday(reference, 1)
        return friday, CONFIRMED if "end" in text or text == "eow" else NEEDS
    if text in {"end of next week", "the end of next week"}:
        return _week_friday(reference, 1), CONFIRMED
    if text in {"next week", "sometime next week", "early next week", "mid next week"}:
        return _week_friday(reference, 1), NEEDS

    if text in {"end of month", "end of the month", "end of this month", "eom", "this month", "month end", "month-end"}:
        return _end_of_month(reference), CONFIRMED if text != "this month" else NEEDS
    if text in {"end of next month"}:
        return _end_of_month(reference + relativedelta(months=1)), CONFIRMED
    if text in {"next month", "early next month", "sometime next month"}:
        return _end_of_month(reference + relativedelta(months=1)), NEEDS

    if re.fullmatch(r"(end of )?(the )?(this )?quarter|end of q|eoq", text):
        q_end_month = ((reference.month - 1) // 3 + 1) * 3
        return _end_of_month(reference.replace(month=q_end_month, day=1)), CONFIRMED
    if text in {"end of year", "end of the year", "end of this year", "year end", "year-end", "eoy"}:
        return date(reference.year, 12, 31), CONFIRMED

    m = re.fullmatch(r"(?:in|within|after) (\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|couple of|few) "
                     r"(day|days|week|weeks|month|months)", text)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NUMBERS[m.group(1)]
        unit = m.group(2)
        status = NEEDS if m.group(1) in {"few", "couple of"} else CONFIRMED
        if unit.startswith("day"):
            return reference + timedelta(days=n), status
        if unit.startswith("week"):
            return reference + timedelta(weeks=n), status
        return reference + relativedelta(months=n), status

    m = re.fullmatch(r"(next|this|coming|the coming)?\s*(" + "|".join(WEEKDAYS) + r")(?: morning| afternoon| evening| eod)?", text)
    if m:
        target = WEEKDAYS[m.group(2)]
        days = (target - reference.weekday()) % 7
        qualifier = (m.group(1) or "").strip()
        if qualifier == "next":
            # "next Friday" is genuinely ambiguous (this coming one vs. the one after)
            return reference + timedelta(days=days or 7), NEEDS
        if days == 0:
            return reference, NEEDS  # "by Friday" said on a Friday
        return reference + timedelta(days=days), CONFIRMED

    m = re.fullmatch(r"(?:the )?(?:end|middle|mid|start|beginning) of (" + "|".join(MONTHS) + r")(?: (\d{4}))?", text)
    if m:
        month = MONTHS[m.group(1)]
        year = int(m.group(2)) if m.group(2) else reference.year
        if not m.group(2) and month < reference.month:
            year += 1
        first = date(year, month, 1)
        if text.startswith(("end", "the end")):
            return _end_of_month(first), CONFIRMED
        if "mid" in text or "middle" in text:
            return first.replace(day=15), NEEDS
        return first, NEEDS

    return _explicit_date(text, reference)


def _explicit_date(text: str, reference: date) -> tuple[date | None, str]:
    if not re.search(r"\d", text) and not any(m in text.split() for m in MONTHS):
        return None, NEEDS
    try:
        d1 = dtparser.parse(text, default=datetime(2000, 1, 1), fuzzy=True)
        d2 = dtparser.parse(text, default=datetime(2001, 2, 2), fuzzy=True)
    except (ValueError, OverflowError):
        return None, NEEDS
    status = CONFIRMED
    numeric = re.fullmatch(r"\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?", text)
    if numeric:
        a, b = (int(x) for x in re.split(r"[/.-]", text)[:2])
        if a <= 12 and b <= 12 and a != b:
            status = NEEDS  # 05/12 could be 5 Dec or May 12
    if d1.month != d2.month:  # no month given
        return None, NEEDS
    if d1.day != d2.day:  # month only, e.g. "December"
        year = d1.year if d1.year == d2.year else reference.year
        first = date(year, d1.month, 1)
        if d1.year != d2.year and first < reference.replace(day=1):
            first = first.replace(year=first.year + 1)
        return _end_of_month(first), NEEDS
    if d1.year == d2.year:
        return d1.date(), status
    resolved = date(reference.year, d1.month, d1.day)
    if resolved < reference - timedelta(days=7):
        resolved = resolved.replace(year=resolved.year + 1)
    return resolved, status
