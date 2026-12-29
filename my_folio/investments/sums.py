"""Investments, the ISA mix and the ISA allowance."""

from collections import defaultdict

from sqlalchemy import select

from .. import money
from ..book import asset_class, shows_holdings, title
from ..models import IsaPaid, Setting

KINDS = ["Fund", "ETF", "Share", "Investment trust", "Bond", "Cash", "Crypto"]
UNSET = "Not set"

FULL = 10000  # 100% in hundredths of a percent
STEP = 500  # suggest payments in steps of £5
MOST_MONTHS = 120


def is_investment(h):
    if h.account.type.owed:
        return False
    return shows_holdings(h.account) or asset_class(h).invested


def current(book):
    """The month investments are valued at, and what is held then or since."""
    month = book.latest or book.now
    return month, [
        h
        for h in book.holdings
        if is_investment(h) and not (h.sold_month and h.sold_month <= month)
    ]


def total_by(rows, name_of):
    """(holding, value) rows added up by name, biggest first, as bars."""
    totals = defaultdict(int)
    for h, value in rows:
        totals[name_of(h)] += value
    return as_bars(totals)


def countries(rows, names):
    """What the holdings are really in. Whatever isn't filled in says so, and a
    split that comes to more than 100% is scaled back to it."""
    totals = defaultdict(float)
    for h, value in rows:
        whole = sum(r.bp for r in h.regions)
        for r in h.regions:
            if r.bp:
                totals[names[r.region_id]] += value * r.bp / max(FULL, whole)
        if whole < FULL:
            totals["Crypto" if h.kind == "Crypto" and not whole else UNSET] += (
                value * (FULL - whole) / FULL
            )
    return as_bars({name: round(v) for name, v in totals.items() if round(v)})


def as_bars(totals):
    ranked = sorted(totals.items(), key=lambda t: (-t[1], t[0]))
    biggest = max((v for _, v in ranked), default=0) or 1
    return [
        {"name": n, "value": v, "percent": p, "width": round(100 * max(0, v) / biggest, 2)}
        for (n, v), p in zip(ranked, money.shares(ranked), strict=True)
    ]


# ── The ISA mix ──────────────────────────────────────────────────────────


def in_isa(h):
    return h.account.type.isa and is_investment(h)


def split_payment(needs, monthly):
    """Share a monthly amount out in proportion to what each fund is short of,
    in steps of £5. It always adds up to the amount."""
    whole = sum(needs)
    if monthly <= 0 or whole <= 0:
        return [0] * len(needs)
    exact = [n * monthly / whole for n in needs]
    paid = [int(e // STEP) * STEP for e in exact]
    spare = monthly - sum(paid)
    order = sorted(range(len(needs)), key=lambda i: paid[i] - exact[i])
    for i in order[: spare // STEP]:
        paid[i] += STEP
    paid[max(range(len(needs)), key=lambda i: (paid[i], needs[i]))] += spare % STEP
    return paid


def rebalance(values, targets, monthly, months):
    """New monthly payments that bring the funds closest to their targets after
    a number of months, without selling. No growth is assumed.

    Targets that don't add up to 100% are scaled so that they do.
    """
    whole = sum(targets)
    end = sum(values) + monthly * months
    goals = [end * t / whole if whole else 0 for t in targets]
    new = split_payment(
        [max(0, g - v) for g, v in zip(goals, values, strict=True)], monthly if whole else 0
    )
    return new, [v + n * months for v, n in zip(values, new, strict=True)]


def percents(values):
    whole = sum(values)
    return [100 * v / whole if whole else 0 for v in values]


class Mix:
    """Every ISA holding with a target, whichever provider it is with."""

    def __init__(self, session, book):
        self.month, held = current(book)
        self.holdings = [h for h in held if in_isa(h) and not h.sold_month]
        self.funds = [h for h in self.holdings if h.target_bp is not None]
        self.others = [h for h in self.holdings if h.target_bp is None]
        self.values = [book.value(h, self.month) for h in self.funds]
        self.targets = [h.target_bp for h in self.funds]
        self.paying = [h.monthly or 0 for h in self.funds]
        self.total = sum(self.values)
        typed = session.get(Setting, "rebalance_monthly")
        self.monthly = int(typed.value) if typed else sum(self.paying)
        typed = session.get(Setting, "rebalance_months")
        self.months = int(typed.value) if typed else 12
        self.new, after = rebalance(self.values, self.targets, self.monthly, self.months)
        self.now, self.after = percents(self.values), percents(after)

    @property
    def rows(self):
        goals = [t / 100 for t in self.targets]
        scale = max([1, *goals, *self.now]) * 1.05
        return [
            {
                "h": h, "now": now, "after": after, "paying": paying, "new": new,
                "width": round(100 * now / scale, 2), "goal": round(100 * goal / scale, 2),
            }
            for h, now, after, goal, paying, new in zip(
                self.funds, self.now, self.after, goals, self.paying, self.new, strict=True
            )
        ]  # fmt: skip

    def gap(self, shares):
        """How far the furthest fund is from its target, in percentage points."""
        return max((abs(s - t / 100) for s, t in zip(shares, self.targets, strict=True)), default=0)

    def by_category(self):
        now, goal = defaultdict(float), defaultdict(float)
        for h, share in zip(self.funds, self.now, strict=True):
            name = h.category.name if h.category else title(h)
            now[name] += share
            goal[name] += h.target_bp / 100
        scale = max([1, *now.values(), *goal.values()]) * 1.05
        return [
            {"name": n, "now": now[n], "target": goal[n],
             "width": round(100 * now[n] / scale, 2), "goal": round(100 * goal[n] / scale, 2)}
            for n in sorted(now, key=lambda n: (-goal[n], -now[n], n))
        ]  # fmt: skip


# ── The ISA allowance ────────────────────────────────────────────────────

ALLOWANCE = 20_000_00  # a year, across every kind of ISA, since April 2017


class Isa:
    """What has gone into ISAs in one tax year, and what is still to come.

    Paid in is typed whenever it suits. From then on the monthly payments are
    added to it, so it only needs correcting when something else is paid in.
    """

    def __init__(self, session, book, year):
        self.session, self.year, self.now = session, year, book.now
        self.current = year == money.year_start(book.now)
        self.at = book.now if self.current else f"{year + 1}-03"
        self.accounts = [a for a in book.accounts if a.type.isa]
        self.typed = defaultdict(dict)
        for row in session.scalars(select(IsaPaid).order_by(IsaPaid.month)):
            self.typed[row.account_id][row.month] = row.pence

    @property
    def allowance(self):
        """Kept per year, and carried on to later years."""
        saved = {
            int(s.key[4:]): int(s.value)
            for s in self.session.scalars(select(Setting).where(Setting.key.startswith("isa-")))
        }
        years = [y for y in saved if y <= self.year]
        return saved[max(years)] if years else ALLOWANCE

    @staticmethod
    def monthly(account):
        return sum(h.monthly or 0 for h in account.holdings if not h.sold_month)

    def paid(self, account):
        """(paid in so far, whether it was typed this month). None if unknown."""
        rows = self.typed[account.id]
        begins = f"{self.year}-04"
        known = [m for m in rows if begins <= m <= self.at]
        if known:
            last = known[-1]
            since = months_between(last, self.at)
            return rows[last] + since * self.monthly(account), last == self.at
        if any(m < begins for m in rows):  # a new tax year starts from nothing
            return (months_between(begins, self.at) + 1) * self.monthly(account), False
        return None, False

    @property
    def rows(self):
        out = []
        for a in self.accounts:
            paid, typed = self.paid(a)
            closed = bool(a.holdings) and all(h.sold_month for h in a.holdings)
            if paid is None and (closed or not self.current):
                continue
            out.append({"account": a, "paid": paid, "typed": typed, "monthly": self.monthly(a),
                        "single": None if shows_holdings(a) else a.holdings[0]})  # fmt: skip
        return out

    def summary(self):
        rows = self.rows
        paid = sum(r["paid"] or 0 for r in rows)
        to_go = months_between(self.now, f"{self.year + 1}-03") if self.current else 0
        planned = to_go * sum(r["monthly"] for r in rows)
        allowance = self.allowance
        whole = max(allowance, paid + planned, 1)
        return {
            "year": self.year, "current": self.current, "rows": rows, "allowance": allowance,
            "paid": paid, "planned": planned, "left": allowance - paid - planned,
            "paid_width": round(100 * paid / whole, 2),
            "planned_width": round(100 * planned / whole, 2),
        }  # fmt: skip

    def settle(self, account):
        """Before a monthly payment changes, note what the old one came to."""
        paid, typed = self.paid(account)
        if self.current and account.type.isa and paid is not None and not typed:
            self.session.merge(IsaPaid(account_id=account.id, month=self.now, pence=paid))


def months_between(first, last):
    (a, b), (c, d) = (map(int, m.split("-")) for m in (first, last))
    return (c - a) * 12 + d - b
