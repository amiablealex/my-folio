"""Sums and formatting. Plain functions, so every one of them is tested."""

import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .problem import Problem

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
LONG_MONTHS = (
    "January February March April May June July August September October November December"
).split()


def pounds(pence, sign=False):
    """123456 -> £1,235. With sign=True a rise is shown as +£1,235."""
    whole = (abs(pence) + 50) // 100
    lead = "\u2212" if pence < 0 and whole else "+" if sign and whole else ""
    return f"{lead}£{whole:,}"


UNIT_PLACES = 8  # quantities and prices are kept in hundred-millionths
_NUMBER = r"(?:\d+\.?\d*|\.\d+)"


def parse(text, places=2):
    """Read what someone typed, as whole pence. Small sums work: 1,200+350."""
    text = re.sub(r"[£,\s]", "", str(text or "")).replace("\u2212", "-")
    if len(text) > 100 or not re.fullmatch(rf"[+-]?{_NUMBER}(?:[+-]{_NUMBER})*", text, re.ASCII):
        raise Problem("Enter a number.")
    total = sum(Decimal(part) for part in re.findall(rf"[+-]?{_NUMBER}", text))
    scaled = (total * 10**places).to_integral_value(ROUND_HALF_UP)
    if abs(scaled) >= 10**15:
        raise Problem("That number is too large.")
    return int(scaled)


def box(amount, places=2, least=0):
    """The same number as it should look in a box: 1,234 or 1,234.50.

    With more places, spare zeros go, down to the least number asked for.
    """
    if amount is None:
        return ""
    whole, part = divmod(abs(amount), 10**places)
    text = f"{whole:,}"
    if part:
        digits = f"{part:0{places}d}".rstrip("0")
        text += "." + digits.ljust(2 if places == 2 else least, "0")
    return f"-{text}" if amount < 0 else text


def price_box(price):
    return box(price, UNIT_PLACES, least=2)


def times(quantity, price):
    """A quantity at a price in pounds, both in hundred-millionths, as whole pence."""
    pence = 10 ** (2 * UNIT_PLACES - 2)
    value = (abs(quantity) * price + pence // 2) // pence
    return -value if quantity < 0 else value


def looks_wrong(new, before):
    """More than three times last month's figure, or under a third of it."""
    return before > 100_00 and new > 0 and (new > before * 3 or new * 3 < before)


def my_share(pence, share_bp):
    """My part of a balance, to the nearest penny. 5000 basis points = 50%."""
    part = (abs(pence) * share_bp + 5000) // 10000
    return -part if pence < 0 else part


def shares(totals):
    """Each total as a percentage of everything owned, ignoring debts."""
    owned = sum(v for _, v in totals if v > 0)
    return [round(100 * v / owned) if owned else 0 for _, v in totals]


# ── Months ("2026-11") and financial years (April to March) ──────────────


def add_months(month, n):
    y, m = map(int, month.split("-"))
    i = y * 12 + m - 1 + n
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def today():
    return date.today()


def this_month(today=None):
    return (today or date.today()).strftime("%Y-%m")


def short_month(month):
    y, m = month.split("-")
    return f"{MONTHS[int(m) - 1]} {y}"


def long_month(month):
    y, m = month.split("-")
    return f"{LONG_MONTHS[int(m) - 1]} {y}"


def year_start(month):
    """The April that began this month's financial year, as a number: 2026."""
    y, m = map(int, month.split("-"))
    return y if m >= 4 else y - 1


def year_name(start):
    return f"{start}/{(start + 1) % 100:02d}"


def year_begins(start):
    return date(start, 4, 1)


def on_day(day, year):
    """The same day in another year. 29 February becomes the 28th."""
    try:
        return day.replace(year=year)
    except ValueError:
        return day.replace(year=year, day=28)


def paid_a_year_early(rows):
    """Before 0.14 a payment counted for the next date, even one far into the next
    financial year. It was this year's bill that was paid. Takes the bill, the date it
    was for and the day it was paid, and gives those to move with their new date."""
    rows = list(rows)
    kept = {(bill, year_start(this_month(due))) for bill, due, _ in rows}
    return [
        (bill, due, on_day(due, due.year - 1))
        for bill, due, paid in rows
        if year_start(this_month(paid)) < year_start(this_month(due))
        and (due - paid).days > 120
        and (bill, year_start(this_month(due)) - 1) not in kept
    ]


def month_end(month):
    y, m = map(int, add_months(month, 1).split("-"))
    return date(y, m, 1) - timedelta(days=1)


def short_day(day):
    return f"{day.day} {MONTHS[day.month - 1]}"


def twelfth(pence):
    """A year's amount as a monthly one, to the nearest penny."""
    part = (abs(pence) + 6) // 12
    return -part if pence < 0 else part


def year_months(start):
    return [add_months(f"{start}-04", i) for i in range(12)]
