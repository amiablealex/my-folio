"""Interest on savings, and 0% card debt matched by savings.

Everything here is an estimate: each month's balance at that month's rate, with
later months assuming the last balance stays as it is.
"""

from calendar import monthrange

from sqlalchemy import select

from .. import money
from ..book import shows_holdings
from ..models import Rate

COLOURS = ["#2a6fb0", "#e07a2c", "#149080", "#d99e16", "#c4528c"]
OTHERS = "#9aa59f"  # any more than five share a colour, on the chart and in the list
CARD_COLOURS = ["#a65a3d", "#cf9478", "#7d3f28", "#e0b8a3"]


def is_open(account):
    return any(not h.sold_month for h in account.holdings)


class Savings:
    def __init__(self, session, book):
        self.book, self.today = book, money.today()
        self.now = money.year_start(book.now)
        self.rates = {}
        for r in session.scalars(select(Rate).order_by(Rate.month)):
            self.rates.setdefault(r.account_id, {})[r.month] = r.bp
        plain = [a for a in book.accounts if not (a.type.owed or shows_holdings(a))]
        savers = [a for a in plain if a.type.page == "savings"]
        added = [a for a in plain if a.id in self.rates and a not in savers]
        self.accounts = savers + added
        # Each keeps its colour on every year and page.
        self.colours = {
            a.id: COLOURS[i] if i < len(COLOURS) else OTHERS for i, a in enumerate(self.accounts)
        }
        self.others = [
            a
            for a in plain
            if a not in self.accounts and a.type.asset_class.name == "Cash" and is_open(a)
        ]

    @property
    def years(self):
        """From the first year with a balance to next year, for planning ahead."""
        first = [
            min(m) for a in self.accounts for h in a.holdings if (m := self.book.amounts[h.id])
        ]
        start = money.year_start(min(first)) if first else self.now
        return range(min(start, self.now), self.now + 2)

    # ── One account ──────────────────────────────────────────────────────

    def rate(self, account, month):
        """The rate that month. Months before the first one typed use that one."""
        known = self.rates.get(account.id)
        if not known:
            return None
        return known[max((m for m in known if m <= month), default=min(known))]

    def rate_on(self, account, day):
        """The rate on a day, allowing for a fixed rate that has matured."""
        if account.ends and day >= account.ends:
            return account.after_bp or 0
        return self.rate(account, money.this_month(day)) or 0

    def interest(self, account, month):
        """A month's interest in pence, not rounded. In the month a fixed rate
        matures, each part of the month counts at its own rate."""
        fixed = 1
        if account.ends:
            matures = money.this_month(account.ends)
            if month == matures:
                fixed = (account.ends.day - 1) / days_in(account.ends)
            else:
                fixed = int(month < matures)
        rate, after = self.rate(account, month) or 0, account.after_bp or 0
        balance = self.book.account_value(account, month)
        return balance * (rate * fixed + after * (1 - fixed)) / 10000 / 12

    # ── A financial year ─────────────────────────────────────────────────

    def year(self, year):
        months = money.year_months(year)
        at = min(months[-1], self.book.latest or self.book.now)
        rows = []
        for a in self.accounts:
            held = any(self.book.held(h, m) for h in a.holdings for m in months)
            if not held and not (is_open(a) and year >= self.now):
                continue
            monthly = [self.interest(a, m) for m in months]
            rows.append({
                "account": a, "monthly": monthly, "interest": round(sum(monthly)),
                "balance": self.book.account_value(a, max(at, months[0])),
                "rate": self.rate(a, self.month_for(year)),
                "colour": self.colours[a.id],
                "added": a.type.page != "savings",
            })  # fmt: skip
        totals = [sum(r["monthly"][i] for r in rows) for i in range(12)]
        return {
            "rows": rows,
            "total": round(sum(totals)),
            "so_far": round(self.so_far(months, totals)) if year == self.now else None,
            "tax": self.by_tax(rows),
            "chart": self.chart(rows, totals, year),
        }

    def month_for(self, year):
        """The month a rate typed on a year's page counts from."""
        return min(max(self.book.now, f"{year}-04"), f"{year + 1}-03")

    def so_far(self, months, totals):
        part = self.today.day / days_in(self.today)
        return sum(
            t * (1 if m < self.book.now else part if m == self.book.now else 0)
            for m, t in zip(months, totals, strict=True)
        )

    @staticmethod
    def by_tax(rows):
        """Interest by tax status, when there is more than one."""
        found = {}
        for r in rows:
            if r["interest"]:
                name = r["account"].type.tax.name
                found[name] = found.get(name, 0) + r["interest"]
        return sorted(found.items(), key=lambda t: -t[1]) if len(found) > 1 else []

    def chart(self, rows, totals, year):
        """Interest building up over the year, one layer for each account."""
        whole = sum(totals)
        if whole <= 0:
            return None
        layers = {}
        for r in rows:
            so_far = layers.get(r["colour"], [0] * 12)
            layers[r["colour"]] = [a + b for a, b in zip(so_far, r["monthly"], strict=True)]
        below, paths = [0] * 13, []

        def points(line):
            return [
                f"{round(100 * i / 12, 2)} {round(100 - 92 * v / whole, 2)}"
                for i, v in enumerate(line)
            ]

        for colour, layer in layers.items():
            top = [b + v for b, v in zip(below, running(layer), strict=True)]
            if any(layer):
                shape = " L".join(points(top) + points(below)[::-1])
                paths.append({"d": f"M{shape} Z", "colour": colour})
            below = top
        begins, ends = money.year_begins(year), money.year_begins(year + 1)

        def across(day):
            return round(100 * (day - begins).days / (ends - begins).days, 2)

        up_to = running(totals)
        return {
            "paths": paths,
            "today": across(self.today) if begins <= self.today < ends else None,
            "matures": [
                {"name": r["account"].name, "x": across(r["account"].ends)}
                for r in rows
                if r["account"].ends and begins < r["account"].ends < ends
            ],
            "months": [
                {"month": m, "x": round(100 * i / 12, 2), "total": round(up_to[i + 1])}
                for i, m in enumerate(money.year_months(year))
            ],
        }


class Cards:
    """Only the totals have to match: any savings can stand against any card."""

    def __init__(self, savings):
        book, today = savings.book, savings.today
        month = self.month = book.latest or book.now
        cards = [a for a in book.accounts if a.type.page == "cards" and is_open(a)]
        self.debt = sum(-book.account_value(a, month) for a in cards)
        matched = [a for a in savings.accounts if a.matched and is_open(a)]
        self.saved = sum(book.account_value(a, month) for a in matched)
        yearly = sum(book.account_value(a, month) * savings.rate_on(a, today) for a in matched)
        self.rate = yearly / self.saved if self.saved > 0 else 0  # hundredths of a percent
        covered = max(0, min(self.debt, self.saved))
        self.earns = round(covered * self.rate / 10000)
        self.spare = self.saved - self.debt
        whole = max(self.debt, self.saved, 1)

        self.rows = []
        for i, a in enumerate(cards):
            owed = -book.account_value(a, month)
            left = max(0, (a.ends - today).days) if a.ends else None
            says = "" if left is None else time_left(left) if left else "Ended"
            part = owed / self.debt if self.debt > 0 else 0
            self.rows.append({
                "account": a, "owed": owed, "left": says,
                "soon": left is not None and left < 90 and owed > 0,
                "width": round(100 * max(0, owed) / whole, 2),
                "colour": CARD_COLOURS[i % len(CARD_COLOURS)],
                "earns": round(self.earns * part * (left or 0) / 365),
            })  # fmt: skip
        ends = [r["account"].ends for r in self.rows if r["owed"] > 0 and r["account"].ends]
        self.savings = []
        for a in savings.accounts:
            if not is_open(a):
                continue
            value = book.account_value(a, month)
            self.savings.append({
                "account": a, "value": value, "rate": savings.rate_on(a, today),
                "width": round(100 * max(0, value) / whole, 2),
                "colour": savings.colours[a.id],
                # Money that is still tied up when the first card has to be repaid.
                "locked": bool(ends and a.ends and a.ends > max(min(ends), today)),
            })  # fmt: skip


def ending(accounts, today, days=300):
    """Fixed rates maturing and 0% deals ending in the months ahead."""
    return [
        a
        for a in accounts
        if a.type.page and a.ends and is_open(a) and 0 <= (a.ends - today).days <= days
    ]


def time_left(days):
    if days < 60:
        return f"{days} day{'s' if days != 1 else ''}"
    return f"{round(days / 30.44)} months"


def running(values):
    """[1, 2, 3] -> [0, 1, 3, 6]"""
    out = [0]
    for v in values:
        out.append(out[-1] + v)
    return out


def days_in(day):
    return monthrange(day.year, day.month)[1]
