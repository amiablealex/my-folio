"""One person's figures, loaded once per page and worked out in plain Python.

A balance carries forward until the next one, so a month with a blank uses the
last figure before it. Nothing is guessed from later months.
"""

from bisect import bisect_right
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from . import money
from .models import (
    Account,
    AccountLabel,
    AccountType,
    Balance,
    Checkin,
    Holding,
    HoldingLabel,
    Price,
    Setting,
    Strategy,
)


class Book:
    def __init__(self, session, today=None):
        self.session = session
        self.now = money.this_month(today)
        self.accounts = session.scalars(
            select(Account)
            .options(
                joinedload(Account.provider),
                joinedload(Account.type).joinedload(AccountType.asset_class),
                joinedload(Account.type).joinedload(AccountType.tax),
                selectinload(Account.holdings).options(
                    joinedload(Holding.own_class), joinedload(Holding.unit)
                ),
            )
            .order_by(Account.position, Account.id)
        ).all()
        self.holdings = [h for a in self.accounts for h in a.holdings]
        self.finished = []
        self.started = []
        for c in session.scalars(select(Checkin).order_by(Checkin.month)):
            (self.finished if c.finished else self.started).append(c.month)
        self.amounts = defaultdict(dict)
        for month, holding_id, amount in session.execute(
            select(Balance.month, Balance.holding_id, Balance.amount).order_by(Balance.month)
        ):
            self.amounts[holding_id][month] = amount
        self.prices = defaultdict(dict)
        for month, unit_id, price in session.execute(
            select(Price.month, Price.unit_id, Price.price).order_by(Price.month)
        ):
            self.prices[unit_id][month] = price

    @property
    def units(self):
        """The units in use, by name."""
        return sorted({h.unit for h in self.holdings if h.unit}, key=lambda u: u.name)

    # ── One holding in one month ─────────────────────────────────────────

    @staticmethod
    def _carried(by_month, month):
        months = list(by_month)
        i = bisect_right(months, month)
        return by_month[months[i - 1]] if i else None

    def amount(self, h, month):
        """The figure in use that month, or None before the first one."""
        if h.sold_month and month >= h.sold_month:
            return None
        return self._carried(self.amounts[h.id], month)

    def price(self, unit_id, month):
        return self._carried(self.prices[unit_id], month)

    def pence(self, h, month):
        """Its full value in pounds and pence. A debt is still positive here."""
        amount = self.amount(h, month) or 0
        return money.times(amount, self.price(h.unit_id, month) or 0) if h.unit_id else amount

    def value(self, h, month):
        """What it adds to my net worth: my share, with debts taken off."""
        mine = money.my_share(self.pence(h, month), h.account.share_bp)
        return -mine if h.account.type.owed else mine

    def held(self, h, month):
        return self.amount(h, month) is not None

    # ── Totals ───────────────────────────────────────────────────────────

    def total(self, month, counted_only=False):
        return sum(
            self.value(h, month) for h in self.holdings if h.account.counted or not counted_only
        )

    def account_value(self, account, month):
        return sum(self.value(h, month) for h in account.holdings)

    def group(self, month, name_of):
        """Totals per name for the counted accounts held that month."""
        totals = defaultdict(int)
        for h in self.holdings:
            if h.account.counted and self.held(h, month):
                totals[name_of(h)] += self.value(h, month)
        return dict(totals)

    # ── Which month ──────────────────────────────────────────────────────

    @property
    def latest(self):
        return self.finished[-1] if self.finished else None

    @property
    def open_month(self):
        """The month a check-in should open on."""
        newer = [m for m in self.started if not self.latest or m > self.latest]
        if newer and newer[-1] < self.now:
            return newer[-1]
        return self.now

    @property
    def closing_month(self):
        """The first month something closed today would be missing from."""
        month = self.open_month
        return money.add_months(month, 1) if month in self.finished else month


def asset_class(h):
    return h.own_class or h.account.type.asset_class


def title(h):
    """What to call it. A plain account goes by the account's name."""
    return h.name if shows_holdings(h.account) else h.account.name


def shows_holdings(account):
    return account.type.has_holdings or len(account.holdings) != 1


class Plan:
    """The strategy in use, and which label each holding falls under."""

    def __init__(self, session):
        self.all = session.scalars(select(Strategy).order_by(Strategy.id)).all()
        chosen = session.get(Setting, "strategy")
        chosen = int(chosen.value) if chosen else None
        self.strategy = next((s for s in self.all if s.id == chosen), self.all[0])
        self.labels = self.strategy.labels
        by_id = {label.id: label for label in self.labels}
        self.by_account = {
            r.account_id: by_id[r.label_id]
            for r in session.scalars(
                select(AccountLabel).where(AccountLabel.strategy_id == self.strategy.id)
            )
        }
        self.by_holding = {
            r.holding_id: by_id[r.label_id]
            for r in session.scalars(
                select(HoldingLabel).where(HoldingLabel.strategy_id == self.strategy.id)
            )
        }

    def label(self, h):
        return self.by_holding.get(h.id) or self.by_account.get(h.account_id)
