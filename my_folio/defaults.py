"""What a new login starts with. All of it can be changed or removed."""

from sqlalchemy import select

from .models import (
    AccountType,
    AssetClass,
    BudgetItem,
    Category,
    Holding,
    InvestmentCategory,
    Label,
    Region,
    Setting,
    Strategy,
    TaxStatus,
    Unit,
)

CLASSES = ["Cash", "Stocks and funds", "Company shares", "Crypto", "Property", "0% cards"]
TAX = ["Taxable", "Tax-free", "Pension", "Property"]

UNITS = ["BTC", "ETH", "EUR", "USD"]

# name, asset class, tax status, has holdings, money owed
TYPES = [
    ("Current account", "Cash", "Taxable", False, False),
    ("Easy-access savings", "Cash", "Taxable", False, False),
    ("Fixed savings", "Cash", "Taxable", False, False),
    ("Premium Bonds", "Cash", "Tax-free", False, False),
    ("Cash ISA", "Cash", "Tax-free", False, False),
    ("S&S ISA", "Stocks and funds", "Tax-free", True, False),
    ("Fund and share account", "Stocks and funds", "Taxable", True, False),
    ("SIPP", "Stocks and funds", "Pension", True, False),
    ("Workplace pension", "Stocks and funds", "Pension", False, False),
    ("Share scheme", "Company shares", "Taxable", True, False),
    ("Crypto wallet", "Crypto", "Taxable", False, False),
    ("Crypto exchange", "Crypto", "Taxable", True, False),
    ("Property", "Property", "Property", False, False),
    ("Mortgage", "Property", "Property", False, True),
    ("0% card", "0% cards", "Taxable", False, True),
]

# name, description, timeframe, rule
STRATEGIES = {
    "Security to freedom": [
        ("Operational", "Runs the month", "Days to weeks",
         "Spend any time. Move the extra on if it goes over target."),
        ("1. Security", "Stops a bad month becoming debt", "Reach it within a day",
         "Only for something urgent, necessary and unexpected."),
        ("2. Living", "The home, less the mortgage", "Decades", "Not spendable."),
        ("3. Goals", "Things with a date and a price", "One to five years",
         "Spend when the goal arrives. Avoid shares under five years."),
        ("4. Opportunity", "Money I can afford to be wrong about", "Open-ended",
         "Sell down if it passes the target."),
        ("5. Freedom", "Buys the choice to work less", "Fifteen years or more",
         "Leave alone until retirement planning says so."),
    ],
    "Now, soon, later": [
        ("Now", "Spend this year", "Under a year", "Keep in cash."),
        ("Soon", "Needed in one to five years", "One to five years", "Cash or fixed savings."),
        ("Later", "Not needed for five years or more", "Five years or more", "Invest it."),
    ],
}  # fmt: skip


PAY = [("Salary", "in"), ("Pension", "out"), ("Income tax", "out"), ("National Insurance", "out")]
COLOURS = [
    "#2a6fb0", "#e07a2c", "#149080", "#d99e16", "#c4528c", "#4b8f2f", "#8a5fd0", "#d14b45",
    "#3fa0c8", "#5b7f95", "#b0803a", "#6d8b3f", "#a0527a",
]  # fmt: skip
CATEGORIES = [
    "Mortgage", "Essential bills", "Monthly spending", "Infrequent spends", "Subscriptions",
    "Tech", "Charity", "Long-term saving", "Strategic spending",
]  # fmt: skip


INVESTED = ["Stocks and funds", "Company shares", "Crypto"]
INVESTMENTS = [
    "Global", "UK", "US", "Europe", "Emerging markets", "Value", "Themes", "Bonds",
    "Company shares", "Crypto",
]  # fmt: skip

REGIONS = ["United States", "United Kingdom", "Europe", "Japan", "Emerging markets", "Other"]
# Whole percentages, in the order above. Global is the FTSE All-World index at
# the end of October 2026: https://research.ftserussell.com
SPLITS = {
    "Global tracker": [63, 3, 10, 6, 10, 8],
    "US tracker": [100, 0, 0, 0, 0, 0],
    "UK tracker": [0, 100, 0, 0, 0, 0],
    "Europe tracker, no UK": [0, 0, 100, 0, 0, 0],
    "Japan tracker": [0, 0, 0, 100, 0, 0],
    "Emerging markets tracker": [0, 0, 0, 0, 100, 0],
}


def ensure(session):
    _lists(session)
    _budget(session)
    _investments(session)
    _savings(session)
    _regions(session)


def _investments(session):
    """Also runs once for a login made before investments were added, so it goes
    by what is there rather than by the lists above."""
    if session.get(Setting, "investments"):
        return
    types = session.scalars(select(AccountType)).all()
    for t in types:
        t.isa = "ISA" in t.name
    used = {t.class_id for t in types if t.has_holdings}
    for c in session.scalars(select(AssetClass)):
        c.invested = c.name in INVESTED or c.id in used
    for i, name in enumerate(INVESTMENTS):
        session.add(InvestmentCategory(name=name, position=i))
    for h in session.scalars(select(Holding)):
        if (h.own_class or h.account.type.asset_class).name == "Crypto":
            h.kind = "Crypto"
    session.add(Setting(key="investments", value="1"))
    session.commit()


def _savings(session):
    """Which account types show on the savings and 0% cards pages, worked out
    once from the types that are there."""
    if session.get(Setting, "savings"):
        return
    for t in session.scalars(select(AccountType)):
        cash = t.asset_class.name == "Cash" and not (t.owed or t.has_holdings)
        if t.owed and t.asset_class.name == "0% cards":
            t.page = "cards"
        elif cash and t.name != "Current account":
            t.page = "savings"
    session.add(Setting(key="savings", value="1"))
    session.commit()


def _regions(session):
    if session.get(Setting, "regions"):
        return
    for i, name in enumerate(REGIONS):
        session.add(Region(name=name, position=i, ready_made=i))
    session.add(Setting(key="regions", value="1"))
    session.commit()


def _budget(session):
    if session.get(Setting, "budget"):
        return
    for i, (name, kind) in enumerate(PAY):
        session.add(BudgetItem(name=name, kind=kind, position=i))
    for i, name in enumerate(CATEGORIES):
        session.add(Category(name=name, colour=COLOURS[i], position=i))
    session.add(Setting(key="budget", value="1"))
    session.commit()


def _lists(session):
    """Add the starting lists once. Later changes to them are left alone."""
    if session.get(Setting, "defaults"):
        return
    classes = {n: AssetClass(name=n, position=i) for i, n in enumerate(CLASSES)}
    tax = {n: TaxStatus(name=n, position=i) for i, n in enumerate(TAX)}
    session.add_all([*classes.values(), *tax.values(), *(Unit(name=n) for n in UNITS)])
    for i, (name, cls, status, holdings, owed) in enumerate(TYPES):
        session.add(
            AccountType(
                name=name,
                asset_class=classes[cls],
                tax=tax[status],
                has_holdings=holdings,
                owed=owed,
                position=i,
            )  # fmt: skip
        )
    for name, labels in STRATEGIES.items():
        strategy = Strategy(name=name)
        for i, (label, description, timeframe, rule) in enumerate(labels):
            strategy.labels.append(
                Label(
                    name=label, description=description, timeframe=timeframe, rule=rule, position=i
                )
            )
        session.add(strategy)
        session.flush()  # keeps them in this order
    session.add(Setting(key="defaults", value="1"))
    session.commit()
