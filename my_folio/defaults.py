"""What a new login starts with. All of it can be changed or removed."""

from .models import AccountType, AssetClass, Label, Setting, Strategy, TaxStatus

CLASSES = ["Cash", "Stocks and funds", "Company shares", "Crypto", "Property", "0% cards"]
TAX = ["Taxable", "Tax-free", "Pension", "Property"]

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
    ("Crypto", "Crypto", "Taxable", True, False),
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


def ensure(session):
    """Add the starting lists once. Later changes to them are left alone."""
    if session.get(Setting, "defaults"):
        return
    classes = {n: AssetClass(name=n, position=i) for i, n in enumerate(CLASSES)}
    tax = {n: TaxStatus(name=n, position=i) for i, n in enumerate(TAX)}
    session.add_all([*classes.values(), *tax.values()])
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
