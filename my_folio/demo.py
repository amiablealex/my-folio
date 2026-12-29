"""A made-up person for trying the app. None of these figures are real."""

import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db as database
from .models import Account, AccountType, Balance, Checkin, Provider
from .money import add_months, this_month

NAME, PASSWORD = "Demo", "demo-demo-demo"

TYPES = [
    ("Current account", "Taxable"),
    ("Savings account", "Taxable"),
    ("Cash ISA", "Tax free"),
    ("Stocks & Shares ISA", "Tax free"),
    ("Pension", "Taxed when drawn"),
    ("Property", "Not taxed"),
    ("Mortgage", "Not taxed"),
]

# name, provider, type, my share %, start £, added a month £, growth a month
ACCOUNTS = [
    ("Everyday", "Oakbank", "Current account", 100, 2100, 0, 0),
    ("Bills", "Oakbank", "Current account", 100, 1450, 15, 0),
    ("Rainy day", "Harbour Savings", "Savings account", 100, 9000, 200, 0.0035),
    ("Fixed to 2027", "Mill Street", "Cash ISA", 100, 12000, 0, 0.0036),
    ("Shares ISA", "Larch Invest", "Stocks & Shares ISA", 100, 24000, 450, 0.005),
    ("Old shares ISA", "Fernhill", "Stocks & Shares ISA", 100, 8600, 0, 0.0045),
    ("Workplace pension", "Tern Pensions", "Pension", 100, 41000, 520, 0.005),
    ("Flat", "Home", "Property", 50, 265000, 0, 0.0015),
    ("Flat mortgage", "Mill Street", "Mortgage", 50, -181000, 610, 0),
]


def _balance(i, n, start, added, growth):
    value = start * (1 + growth) ** n + added * n
    if growth >= 0.0045:  # markets wobble
        value *= 1 + 0.028 * math.sin(n * 0.9 + i) + 0.012 * math.sin(n * 2.3)
    elif start in (2100, 1450):
        value += 340 * math.sin(n * 1.7 + i)
    return round(value * 100)


def fill(session, today=None):
    """Balances from April 2025 to last month."""
    providers = {n: Provider(name=n) for n in dict.fromkeys(a[1] for a in ACCOUNTS)}
    types = {n: AccountType(name=n, tax=tax, position=i) for i, (n, tax) in enumerate(TYPES)}
    accounts = [
        Account(
            name=a[0], provider=providers[a[1]], type=types[a[2]], share_bp=a[3] * 100, position=i
        )
        for i, a in enumerate(ACCOUNTS)
    ]
    session.add_all([*providers.values(), *types.values(), *accounts])
    session.flush()
    month, n = "2025-04", 0
    while month < this_month(today):
        session.add(Checkin(month=month, finished=True))
        session.flush()
        for i, (acc, a) in enumerate(zip(accounts, ACCOUNTS, strict=True)):
            session.add(Balance(month=month, account_id=acc.id, pence=_balance(i, n, *a[4:])))
        month, n = add_months(month, 1), n + 1
    session.commit()


def ensure(people):
    """Make the demo person if needed. Returns them and their key."""
    person = people.by_name(NAME)
    if person:
        return person, person.unlock(PASSWORD)
    person, key = people.create(NAME, PASSWORD)
    person.mark_recovery_saved()
    engine = database.make_engine(person.db_path, key)
    database.upgrade(engine, person.db_path)
    with Session(engine) as s:
        if s.scalar(select(Account).limit(1)) is None:
            fill(s)
    return person, key
