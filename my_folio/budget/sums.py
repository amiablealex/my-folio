"""The budget, worked out for one financial year at a time.

A year's price carries on into later years until one of them is given its own.
Everything is added up as yearly pence and divided by twelve once, at the end.
"""

from datetime import date
from typing import NamedTuple

from sqlalchemy import select

from .. import money
from ..models import BudgetItem, Category, ItemPrice, Pot, PotMove, Renewal

KINDS = {"need": "Needs", "want": "Wants", "saving": "Saving"}
SOON = 60  # days
LABEL = (25, 15)  # the room a name needs on the chart, in % of its width and height


class Record(NamedTuple):
    """A bill that was paid, renewed or not needed in one financial year."""

    year: int
    due: date | None  # the date it was for
    paid: date
    who: int | None = None  # who paid, for a shared bill
    payment: object = None  # what is owed for it, for an extra


class Budget:
    def __init__(self, session, today=None, house=None):
        self.today = today or date.today()
        self.now = money.year_start(money.this_month(self.today))
        order = lambda m: select(m).order_by(m.position, m.id)  # noqa: E731
        self.house = house
        lines = [self._line(i) for i in session.scalars(order(BudgetItem))]
        self.items = [i for i in lines if i]
        self.categories = session.scalars(order(Category)).all()
        self.pots = session.scalars(order(Pot)).all()
        self.prices = {i.id: {} for i in self.items}
        for p in session.scalars(select(ItemPrice).order_by(ItemPrice.year)):
            self.prices[p.item_id][p.year] = p.pence
        for i in self.items:
            if i.shared_id:
                bill = i.bill
                self.prices[i.id] = house.prices[bill.id] if bill else house.flat_prices()
        self.moves = {}
        for m in session.scalars(select(PotMove).order_by(PotMove.month)):
            self.moves.setdefault(m.pot_id, []).append(m)
        kept = {}
        for t in session.scalars(select(Renewal).order_by(Renewal.due)):
            kept.setdefault(t.item_id, []).append(t)
        self.records = {}  # what has been paid or renewed, oldest first
        for i in self.items:
            if i.bill and i.bill.extra:
                rows = [Record(p.year, p.due, p.paid, p.who, p) for p in house.payments[i.bill.id]]
                self.records[i.id] = rows[::-1]
            else:
                ticks = house.renewals[i.bill.id] if i.bill else kept.get(i.id, [])
                self.records[i.id] = [
                    Record(year_of(t.due), t.due, t.ticked, getattr(t, "who", None)) for t in ticks
                ]
        # Money in comes first, then what is taken off it.
        self.pay = sorted(
            (i for i in self.items if i.category_id is None), key=lambda i: i.kind == "out"
        )

    def _line(self, item):
        """A shared line filled in from its bill, as a copy that is never saved."""
        if not item.shared_id:
            return item
        house, copy = self.house, {"id": item.id, "category_id": item.category_id,
                                   "kind": item.kind, "shared_id": item.shared_id}  # fmt: skip
        if house and item.shared_id == "flat":
            who = house.members[house.other].name
            return BudgetItem(**copy, name=f"{'From' if house.me == 1 else 'To'} {who}")
        bill = house and house.bills.get(item.shared_id)
        if not bill:
            return None
        line = BudgetItem(**copy, name=bill.name, yearly=bill.yearly, due=bill.due)
        line.bill = bill
        return line

    @property
    def years(self):
        """From the first year with a figure to next year, for planning ahead."""
        # Past payments of an extra bill are listed with it, without a page each.
        items = [i for i in self.items if not (i.bill and i.bill.extra)]
        first = min((y for i in items for y in self.prices[i.id]), default=self.now)
        return range(min(first, self.now), self.now + 2)

    def of(self, category):
        return [i for i in self.items if i.category_id == category.id]

    def shows(self, item, year):
        """Leaves out shared bills that cost me nothing: the other person's."""
        if item.bill:
            return self.house.in_budget(item.bill, year)
        return not item.shared_id or bool(self.price(item, year))

    def lines(self, category, year):
        return [i for i in self.of(category) if self.shows(i, year)]

    def in_pot(self, pot):
        mine = {c.id for c in self.categories if c.pot_id == pot.id}
        return [i for i in self.items if i.category_id in mine]

    # ── One item ─────────────────────────────────────────────────────────

    def price(self, item, year):
        """This year's price, or the last one before it. None if there is none."""
        return next((p for y, p in reversed(self.prices[item.id].items()) if y <= year), None)

    def known(self, item, year):
        """False if this year's price is only the one before it, carried on."""
        return year in self.prices[item.id] or any(
            r.due and price_year(item, r.due) == year for r in self.records[item.id]
        )

    def cost(self, item, year):
        """What of its price comes out of this budget: all of it, unless it's shared."""
        price = self.price(item, year) or 0
        return self.house.leaves(price, item.bill, year) if item.bill else price

    def yearly(self, item, year):
        return self.cost(item, year) * (1 if item.yearly else 12)

    def total(self, items, year):
        return sum(self.yearly(i, year) for i in items)

    def due(self, item, year):
        """The day it renews in this financial year, if it does."""
        if not item.due:
            return None
        begins = money.year_begins(year)
        if not item.yearly:
            return item.due if begins <= item.due < money.year_begins(year + 1) else None
        return money.on_day(item.due, year if item.due.month >= 4 else year + 1)

    def record(self, item, year):
        """How a year's bill was dealt with, if it has been."""
        return next((r for r in self.records[item.id] if r.year == year), None)

    def covered(self, item, day):
        """True if a yearly date comes just after a payment for the year before, as
        when a renewal moves from late March to early April."""
        last = self.record(item, year_of(day) - 1)
        return bool(last and last.due and day != item.due and 0 < (day - last.due).days < 183)

    def coming(self, item):
        """When it is next due. A yearly bill comes round every year, so this is the
        first date that hasn't been dealt with and hasn't gone by."""
        due = item.due
        if not (due and item.yearly):
            return due
        dealt = lambda d: self.record(item, year_of(d)) or self.covered(item, d)  # noqa: E731
        if due < self.today and not dealt(due):
            return due
        first = min(due.year, self.today.year)
        days = (money.on_day(due, y) for y in range(first, due.year + 50))
        return next(d for d in days if d >= self.today and not dealt(d))

    def awaiting(self, item):
        """A contract that was renewed and hasn't been given its new end date."""
        last = self.records[item.id][-1:]
        return bool(item.due and not item.yearly and last and last[0].due == item.due)

    # ── The whole year ───────────────────────────────────────────────────

    def take_home(self, year):
        return sum(self.yearly(i, year) * (1 if i.kind == "in" else -1) for i in self.pay)

    def waterfall(self, year):
        """Each line as a bar: pay builds up to take-home, then categories step
        down from it to what's left. Positions are percentages of the widest."""
        level, bars = 0, []
        for item in self.pay:
            if not self.shows(item, year):
                continue
            value = self.yearly(item, year)
            after = level + (value if item.kind == "in" else -value)
            bars.append((item, min(level, after), value))
            level = after
        home = level
        spent = {c.id: self.total(self.of(c), year) for c in self.categories}
        left = home - sum(spent.values())
        widest = max([1, home, sum(spent.values()), *(low + value for _, low, value in bars)])

        def bar(low, value):
            low, high = max(0, low), max(0, low + value)
            return {"left": percent(low, widest), "width": percent(high - low, widest)}

        level, steps = home, []
        for c in self.categories:
            level -= spent[c.id]
            steps.append({"category": c, "value": spent[c.id], "bar": bar(level, spent[c.id])})
        return {
            "pay": [{"item": i, "value": v, "bar": bar(low, v)} for i, low, v in bars],
            "home": home,
            "home_bar": bar(0, home),
            "steps": steps,
            "left": left,
            "left_bar": bar(0, abs(left)),
        }

    def split(self, year):
        """Needs, wants, saving and what's left, as shares of take-home."""
        by_kind = dict.fromkeys(KINDS, 0)
        for item in self.items:
            if item.category_id:
                by_kind[item.kind] += self.yearly(item, year)
        home, out = self.take_home(year), sum(by_kind.values())
        whole = max(home, out)
        rows = [(KINDS[k], k, v) for k, v in by_kind.items()]
        rows.append(("Unallocated", "left", max(0, home - out)))
        return whole and [
            {"name": n, "kind": k, "percent": percent(v, whole)} for n, k, v in rows
        ]  # fmt: skip

    # ── Bills with a date ────────────────────────────────────────────────

    def built_up(self, items, day):
        """What a pot should hold on a day for its dated yearly bills: each one
        builds up evenly over the year before it is due."""
        total = 0
        for item in items:
            if not (item.yearly and item.due):
                continue
            year = money.year_start(money.this_month(day))
            following = next(
                (y, d) for y in (year, year + 1) if (d := self.due(item, y)) and d > day
            )
            price = self.cost(item, following[0])
            wait = (following[1] - day).days
            total += price * max(0, 365 - wait) / 365
        return round(total)

    def renewals(self, year):
        rows = [(self.due(i, year), i) for i in self.items]
        rows = [(d, i) for d, i in rows if d and not (i.yearly and self.covered(i, d))]
        return sorted(rows, key=lambda r: r[0])

    def in_year(self, item, year):
        """What there is to do, or was done, about one item in a financial year. A
        contract can have more than one, and one that isn't due then has none."""
        extra = item.bill and item.bill.extra
        done = [self._row(item, year, r) for r in self.records[item.id] if r.year == year]
        if done and (item.yearly or extra):
            return done
        day = self.due(item, year)
        if self.awaiting(item) or (day and item.yearly and self.covered(item, day)):
            return done
        if not day and not extra:
            return done
        # An earlier year is only asked about if there was a price for it.
        if year < self.now and self.price(item, year) is None:
            return done
        return [*done, self._row(item, year, None, day)]

    def _row(self, item, year, record, day=None):
        costs = price_year(item, day) if day else year
        row = {"item": item, "year": year, "record": record, "due": day, "costs": costs}
        if record:
            skipped = self.prices[item.id].get(year) == 0 and (item.yearly or record.payment)
            waiting = self.awaiting(item) and record == self.records[item.id][-1]
            return row | {"group": "Done", "due": record.due, "days": None, "missed": False,
                          "skipped": bool(skipped), "waiting": waiting}  # fmt: skip
        days = day and (day - self.today).days
        missed = bool(day and days < 0 and item.due and day < item.due)
        if missed and year < self.now:
            group = "Unrecorded"
        elif day:
            group = "Overdue" if days < 0 else "Soon" if days <= SOON else "Later"
        else:
            group = "Undated"
        return row | {"group": group, "days": days, "missed": missed}

    def year_rows(self, items, year):
        """A year's rows, with anything still waiting from the years before it."""
        rows = [r for i in items for r in self.in_year(i, year)]
        if year == self.now:
            for i in items:
                if i.due and i.due < money.year_begins(year) and not self.awaiting(i):
                    rows += [r for r in self.in_year(i, year_of(i.due)) if not r["record"]]
        return sorted(rows, key=lambda r: (not r["due"], r["due"] or self.today))

    def to_renew(self, year=None):
        """A year's dated bills and contracts, by what there is to do about them."""
        groups = {k: [] for k in ("Overdue", "Soon", "Later", "Unrecorded", "Done")}
        for row in self.year_rows([i for i in self.items if i.category_id], year or self.now):
            if row["due"]:
                groups[row["group"]].append(row)
        groups["Done"].reverse()
        return groups

    def history(self, item, year):
        """The year after, this one, and those before with a price or a payment."""
        year = max(year, self.now)
        years = {year + 1, year, *self.prices[item.id], *(r.year for r in self.records[item.id])}
        return [
            {"year": y, "price": self.price(item, y), "known": y in self.prices[item.id],
             "rows": self.in_year(item, y) if item.category_id else []}
            for y in sorted(years, reverse=True) if y <= year + 1
        ]  # fmt: skip

    def coming_up(self, days=300, most=8):
        """Bills and contracts that are overdue or renew in the months ahead."""
        out = []
        for i in sorted((i for i in self.items if i.due), key=lambda i: i.due):
            if (i.due - self.today).days <= days and not self.awaiting(i):
                year = year_of(i.due)
                out.append({"day": i.due, "item": i, "price": self.price(i, year)})
        return out[:most]

    # ── Pots ─────────────────────────────────────────────────────────────

    def bills_chart(self, items, year):
        """What is still to pay of the year's dated bills: a flat line that drops
        as each one is paid."""
        begins, ends = money.year_begins(year), money.year_begins(year + 1)
        across = lambda d: percent((d - begins).days, (ends - begins).days)  # noqa: E731
        bills = [
            (d, i, self.cost(i, year))
            for d, i in self.renewals(year)
            if i.yearly and i in items and self.cost(i, year)
        ]
        if not bills:
            return None
        whole = left = sum(p for *_, p in bills)
        down = lambda v: round(95 - 62 * v / whole, 2)  # noqa: E731
        line, drops, levels = f"M0 {down(left)}", [], [(0, down(left))]
        for d, item, price in bills:
            x, before = across(d), down(left)
            left -= price
            line += f" L{x} {before} L{x} {down(left)}"
            levels.append((x, down(left)))
            drops.append({"day": d, "item": item, "price": price, "x": x,
                          "known": self.known(item, year), "label": None})  # fmt: skip
        _label(drops, levels)
        line += f" L100 {down(left)}"
        return {
            "line": line,
            "area": f"{line} L100 100 L0 100 Z",
            "drops": drops,
            "whole": whole,
            "left": sum(p for d, _, p in bills if d > self.today),
            "today": across(self.today) if begins <= self.today < ends else None,
        }

    def contents(self, pot, year, book):
        """What the money in a pot is for, at the last finished check-in of the
        year. None if there isn't one, or no account is linked."""
        account, latest = pot.account, book.latest
        if not account or not latest or latest < f"{year}-04":
            return None
        month = min(latest, f"{year + 1}-03")
        if not any(book.held(h, month) for h in account.holdings):
            return None
        items = self.in_pot(pot)
        balance = book.account_value(account, month)
        for_bills = self.built_up(items, money.month_end(month))
        spare = balance - for_bills

        opening = f"{year}-03"
        known = any(book.held(h, opening) for h in account.holdings)
        carried = 0
        if known:
            carried = max(
                0,
                book.account_value(account, opening)
                - self.built_up(items, money.month_end(opening)),
            )
        moves = [
            m for m in self.moves.get(pot.id, []) if f"{year}-04" <= m.month <= f"{year + 1}-03"
        ]
        carried -= sum(m.amount for m in moves if m.month <= month)
        carried = max(0, min(carried, spare))
        waiting = [m for m in moves if m.month > month]

        undated = self.total([i for i in items if i.yearly and not i.due], year)
        so_far = round(undated * (money.year_months(year).index(month) + 1) / 12)
        return {
            "month": month,
            "over": month == f"{year + 1}-03",
            "balance": balance,
            "bills": max(0, min(balance, for_bills)),
            "short": max(0, -spare),
            "spend": max(0, spare - carried),
            "saved": so_far if known and undated else None,
            "spent": max(0, so_far - max(0, spare - carried)),
            "carried": carried,
            "moved": waiting[0].month if waiting else None,
            "latest": month == latest,
        }


def _label(drops, levels):
    """Put a name by as many drops as there is room for, the biggest first. Each sits
    just above the line, or one row higher if another is in the way."""
    taken = []
    for d in sorted(drops, key=lambda d: -d["price"]):
        x, right = d["x"], d["x"] <= 74
        start, end = (x, x + LABEL[0]) if right else (x - LABEL[0], x)
        level = [y for at, y in levels if at <= start][-1] - 2
        for top in (level, level - LABEL[1]):
            if top >= LABEL[1] and not any(
                a < end and start < b and abs(t - top) < LABEL[1] for a, b, t in taken
            ):
                taken.append((start, end, top))
                at = x if right else round(100 - x, 2)
                d["label"] = {"right": right, "x": at, "top": round(top, 2)}
                break


def year_of(day):
    return money.year_start(money.this_month(day))


def price_year(item, due):
    """The financial year a renewal's new price counts in. A contract that ends in
    the second half of a year mostly costs its new price in the next one."""
    year = money.year_start(money.this_month(due))
    return year if item.yearly or 4 <= due.month <= 9 else year + 1


def next_after(due, today):
    """A yearly date that has gone by, moved on to when it next comes round."""
    if due >= today:
        return due
    return next(d for y in (today.year, today.year + 1) if (d := money.on_day(due, y)) >= today)


def percent(part, whole):
    return round(100 * part / whole, 2)
