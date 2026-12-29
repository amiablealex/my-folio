"""Sums and formatting. Plain functions, so every one of them is tested."""

from collections import defaultdict
from datetime import date

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
LONG_MONTHS = (
    "January February March April May June July August September October November December"
).split()


def pounds(pence, sign=False):
    """123456 -> £1,235. With sign=True a rise is shown as +£1,235."""
    whole = (abs(pence) + 50) // 100
    lead = "\u2212" if pence < 0 and whole else "+" if sign and whole else ""
    return f"{lead}£{whole:,}"


def my_share(pence, share_bp):
    """My part of a balance, to the nearest penny. 5000 basis points = 50%."""
    part = (abs(pence) * share_bp + 5000) // 10000
    return -part if pence < 0 else part


def net_worth(rows):
    """{month: total pence} from (month, pence, share_bp) rows."""
    totals = defaultdict(int)
    for month, pence, share_bp in rows:
        totals[month] += my_share(pence, share_bp)
    return dict(sorted(totals.items()))


def group(rows):
    """Totals per name, largest first, from (name, pence, share_bp) rows."""
    totals = defaultdict(int)
    for name, pence, share_bp in rows:
        totals[name] += my_share(pence, share_bp)
    return sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))


def shares(totals):
    """Each total as a percentage of everything owned, ignoring debts."""
    owned = sum(v for _, v in totals if v > 0)
    return [round(100 * v / owned) if owned else 0 for _, v in totals]


# ── Months ("2026-11") and financial years (April to March) ──────────────


def add_months(month, n):
    y, m = map(int, month.split("-"))
    i = y * 12 + m - 1 + n
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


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


def year_months(start):
    return [add_months(f"{start}-04", i) for i in range(12)]
