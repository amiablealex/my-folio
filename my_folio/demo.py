"""A made-up person for trying the app. None of these figures are real."""

import math
import threading

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db as database
from . import defaults
from .models import (
    Account,
    AccountLabel,
    AccountType,
    AssetClass,
    Balance,
    Checkin,
    Holding,
    HoldingLabel,
    Label,
    Price,
    Provider,
)
from .money import add_months, this_month

NAME, PASSWORD = "Demo", "demo-demo-demo"

FIRST = "2025-04"

_making = threading.Lock()  # two browsers may open the demo at once

# name, provider, type, my share %, label
ACCOUNTS = [
    ("Everyday", "Oakbank", "Current account", 100, "Operational"),
    ("Bills", "Oakbank", "Current account", 100, "Operational"),
    ("Rainy day", "Harbour Savings", "Easy-access savings", 100, "1. Security"),
    ("Fixed to 2027", "Mill Street", "Cash ISA", 100, "3. Goals"),
    ("Shares ISA", "Larch Invest", "S&S ISA", 100, "5. Freedom"),
    ("Old shares ISA", "Fernhill", "S&S ISA", 100, "5. Freedom"),
    ("SIPP", "Tern Pensions", "SIPP", 100, "5. Freedom"),
    ("Wallet", "Pine Exchange", "Crypto", 100, "4. Opportunity"),
    ("Flat", "Home", "Property", 50, "2. Living"),
    ("Flat mortgage", "Mill Street", "Mortgage", 50, "2. Living"),
    ("Balance transfer", "Card Co", "0% card", 100, None),
]

# account, holding, start £, added a month £, growth a month, from, sold (months in)
HOLDINGS = [
    ("Everyday", None, 2100, 0, 0, 0, None),
    ("Bills", None, 1450, 15, 0, 0, None),
    ("Rainy day", None, 9000, 200, 0.0035, 0, None),
    ("Fixed to 2027", None, 12000, 0, 0.0036, 0, None),
    ("Shares ISA", "Global all-cap ETF", 18000, 350, 0.005, 0, None),
    ("Shares ISA", "UK all-share fund", 3600, 60, 0.0045, 0, None),
    ("Shares ISA", "Clean energy ETF", 2400, 0, 0.0045, 0, 13),
    ("Shares ISA", "Chip makers ETF", 2650, 80, 0.007, 13, None),
    ("Old shares ISA", "House deposit fund", 8600, 0, 0.0045, 0, None),
    ("SIPP", "Global all-cap ETF", 41000, 520, 0.005, 0, None),
    ("Flat", None, 265000, 0, 0.0015, 0, None),
    ("Flat mortgage", None, 181000, -610, 0, 0, None),
    ("Balance transfer", None, 4200, -150, 0, 6, None),
]
TARGETS = {"Operational": 4000, "1. Security": 18000, "3. Goals": 30000, "5. Freedom": 400000}


def _balance(i, n, start, added, growth):
    value = start * (1 + growth) ** n + added * n
    if growth >= 0.0045:  # markets wobble
        value *= 1 + 0.028 * math.sin(n * 0.9 + i) + 0.012 * math.sin(n * 2.3)
    elif start in (2100, 1450):
        value += 340 * math.sin(n * 1.7 + i)
    return round(value) * 100


def fill(session, today=None):
    """Finished months from April 2025, with this month half entered."""
    named = lambda model: {r.name: r for r in session.scalars(select(model))}  # noqa: E731
    types, classes, labels = named(AccountType), named(AssetClass), {}
    for label in session.scalars(select(Label).order_by(Label.id)):
        labels.setdefault(label.name, label)
    for name, target in TARGETS.items():
        labels[name].target = target * 100
    providers = {n: Provider(name=n) for n in dict.fromkeys(a[1] for a in ACCOUNTS)}
    accounts = {
        name: Account(
            name=name, provider=providers[p], type=types[t], share_bp=share * 100, position=i
        )
        for i, (name, p, t, share, _) in enumerate(ACCOUNTS)
    }
    holdings = []
    for i, (account, name, *_, sold) in enumerate(HOLDINGS):
        holdings.append(
            Holding(
                account=accounts[account],
                name=name or account,
                position=i,
                sold_month=add_months(FIRST, sold) if sold else None,
            )  # fmt: skip
        )
    coin = Holding(account=accounts["Wallet"], name="Ethereum", unit="ETH")
    session.add_all([*accounts.values(), *holdings, coin])
    session.flush()
    for name, *_, label in ACCOUNTS:
        if label:
            strategy = labels[label].strategy_id
            session.add(
                AccountLabel(
                    strategy_id=strategy, account_id=accounts[name].id, label_id=labels[label].id
                )
            )
    goal = next(h for h in holdings if h.name == "House deposit fund")
    session.add(
        HoldingLabel(
            strategy_id=labels["3. Goals"].strategy_id,
            holding_id=goal.id,
            label_id=labels["3. Goals"].id,
        )  # fmt: skip
    )
    chips = next(h for h in holdings if h.name == "Chip makers ETF")
    chips.own_class = classes["Stocks and funds"]

    month, n, now = FIRST, 0, this_month(today)
    while month <= now:
        session.add(Checkin(month=month, finished=month < now))
        session.flush()
        for i, (h, (_, _, *shape, begins, sold)) in enumerate(zip(holdings, HOLDINGS, strict=True)):
            if n < begins or (sold and n >= sold) or (month == now and i > 2):
                continue
            session.add(
                Balance(month=month, holding_id=h.id, amount=_balance(i, n - begins, *shape))
            )
        if month < now:
            session.add(Balance(month=month, holding_id=coin.id, amount=42_000_000 + n * 1_000_000))
            price = round(1900 + 380 * math.sin(n * 0.55))
            session.add(Price(month=month, unit="ETH", pence=price * 100))
        month, n = add_months(month, 1), n + 1
    session.commit()


def ensure(people):
    """Make the demo person if needed. Returns them and their key."""
    with _making:
        return _ensure(people)


def _ensure(people):
    person = people.by_name(NAME)
    if person:
        return person, person.unlock(PASSWORD)
    person, key = people.create(NAME, PASSWORD)
    person.mark_recovery_saved()
    engine = database.make_engine(person.db_path, key)
    database.upgrade(engine, person.db_path)
    with Session(engine) as s:
        defaults.ensure(s)
        fill(s)
    return person, key
