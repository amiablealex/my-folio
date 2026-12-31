"""A made-up person for trying the app. None of these figures are real."""

import math
import threading
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db as database
from . import defaults, household, money
from .budget.sums import Budget, next_after
from .investments.fees import PERCENT
from .models import (
    Account,
    AccountLabel,
    AccountType,
    AssetClass,
    Balance,
    BudgetItem,
    Category,
    Checkin,
    FeeBand,
    FeePlan,
    Holding,
    HoldingLabel,
    HoldingRegion,
    InvestmentCategory,
    IsaPaid,
    ItemPrice,
    Label,
    Pot,
    Price,
    Provider,
    Rate,
    Region,
    Renewal,
    Unit,
)
from .money import add_months, month_end, this_month, twelfth, year_start

NAME, PASSWORD = "Demo", "demo-demo-demo"

FIRST = "2025-04"

_making = threading.Lock()  # two browsers may open the demo at once

# name, provider, type, my share %, label
ACCOUNTS = [
    ("Everyday", "Oakbank", "Current account", 100, "Operational"),
    ("Bills", "Oakbank", "Current account", 100, "Operational"),
    ("Yearly costs", "Oakbank", "Current account", 100, "Operational"),
    ("Rainy day", "Harbour Savings", "Easy-access savings", 100, "1. Security"),
    ("Fixed to 2027", "Mill Street", "Cash ISA", 100, "3. Goals"),
    ("Shares ISA", "Larch Invest", "S&S ISA", 100, "5. Freedom"),
    ("Old shares ISA", "Fernhill", "S&S ISA", 100, "5. Freedom"),
    ("SIPP", "Tern Pensions", "SIPP", 100, "5. Freedom"),
    ("ETH wallet", None, "Crypto wallet", 100, "4. Opportunity"),
    ("Flat", None, "Property", 50, "2. Living"),
    ("Flat mortgage", "Mill Street", "Mortgage", 50, "2. Living"),
    ("Balance transfer", "Card Co", "0% card", 100, None),
    ("Purchase card", "Oakbank", "0% card", 100, None),
]

# account, holding, start £, added a month £, growth a month, from, sold (months in)
HOLDINGS = [
    ("Everyday", None, 2100, 0, 0, 0, None),
    ("Bills", None, 0, 0, 0, 0, None),
    ("Yearly costs", None, 0, 0, 0, 0, None),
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
    ("Old shares ISA", "Emerging markets fund", 1900, 40, 0.0055, 0, None),
    ("Purchase card", None, 900, 90, 0, 9, None),
]
# account: rate % from each month
RATES = {
    "Rainy day": {"2025-04": 4.5, "2026-02": 4.25, "2026-09": 4.1},
    "Fixed to 2027": {"2025-04": 4.35},
}
MATURES = ("Fixed to 2027", "2027-01-14", 1.5)
# card: 0% ends, limit
CARDS = {"Balance transfer": ("2027-11-30", 6500), "Purchase card": ("2027-02-28", 4000)}
# account, holding: kind, category, ISA target %, £ a month
INVESTMENTS = {
    ("Shares ISA", "Global all-cap ETF"): ("ETF", "Global", 65, 400),
    ("Shares ISA", "UK all-share fund"): ("Fund", "UK", 10, 80),
    ("Shares ISA", "Clean energy ETF"): ("ETF", "Themes", None, None),
    ("Shares ISA", "Chip makers ETF"): ("ETF", "Themes", 10, 80),
    ("Old shares ISA", "House deposit fund"): ("Fund", "Global", None, None),
    ("Old shares ISA", "Emerging markets fund"): ("Fund", "Emerging markets", 15, 40),
    ("SIPP", "Global all-cap ETF"): ("ETF", "Global", None, 520),
}
# holding: the fund's own charge %, and what it's in
FUNDS = {
    "Global all-cap ETF": (0.19, "Global tracker"),
    "UK all-share fund": (0.06, "UK tracker"),
    "Clean energy ETF": (0.65, None),
    "Chip makers ETF": (0.35, {"United States": 78, "Europe": 9, "Emerging markets": 13}),
    "House deposit fund": (0.22, "Global tracker"),
    "Emerging markets fund": (0.21, "Emerging markets tracker"),
}
# account: £ a year on dealing. The plan is made up too.
DEALING = {"Shares ISA": 24, "SIPP": 12}
PLANS = {
    "Larch Invest": ([(250_000, 0.35), (None, 0.2)], 0.35, 45),
    "Fernhill": ([(None, 0.25)], 0.25, None),
    "Tern Pensions": ([(None, 0.3)], 0.3, 120),
}
# account: £ paid in by March 2026, then by November 2026
ISA_PAID = {"Shares ISA": (5400, 3840), "Old shares ISA": (480, 320), "Fixed to 2027": (6000, 0)}
# name, kind, monthly £ from April 2025, then from April 2026
PAY = [("Salary", 3700, 3900), ("Pension", 185, 195), ("Income tax", 494, 531.50),
       ("National Insurance", 196.60, 212.60)]  # fmt: skip

# category, pot: name, kind, every, £ from April 2025, from April 2026, renews
LATE = "late"  # due 12 days ago, and nothing recorded for it
BUDGET = {
    ("Mortgage", None): [("My half of the mortgage", "need", "m", 540, None, "2027-09-30")],
    ("Essential bills", "Bills"): [
        ("Gas and electricity", "need", "m", 78, 72, None),
        ("Council tax", "need", "m", 84, 88, None),
        ("Broadband", "need", "m", 15, None, "2027-03-02"),
        ("Car insurance", "need", "y", 388, 420, "2025-08-14"),
        ("Home insurance", "need", "y", 112, 120, "2025-11-03"),
        ("Breakdown cover", "need", "y", 89, None, "2026-01-20"),
    ],
    ("Monthly spending", None): [
        ("Groceries", "need", "m", 270, 290, None), ("Travel", "need", "m", 95, None, None),
        ("Eating out", "want", "m", 80, None, None), ("Shopping", "want", "m", 60, None, None),
    ],
    ("Infrequent spends", "Yearly costs"): [
        ("Holidays", "want", "y", 800, None, None), ("Christmas", "want", "y", 300, None, None),
        ("Dentist", "need", "y", 100, None, None),
        ("Car service and MOT", "need", "y", 240, 260, "2025-09-22"),
        ("Car tax", "need", "y", 190, 195, LATE),
    ],
    ("Subscriptions", "Bills"): [
        ("Music", "want", "m", 11.99, None, None),
        ("Cloud storage", "want", "y", 24.99, None, "2026-02-11"),
    ],
    ("Tech", "Bills"): [("Phone replacement", "want", "y", 240, None, None)],
    ("Charity", "Bills"): [("Monthly gift", "want", "m", 25, None, None)],
    ("Long-term saving", None): [("Shares ISA", "saving", "m", 500, 600, None)],
    ("Strategic spending", None): [("Rainy day", "saving", "m", 200, None, None)],
}  # fmt: skip
# Pot, and what was taken from it in each calendar month besides the dated bills.
POTS = {"Bills": {12: 180}, "Yearly costs": {7: 450, 9: 130, 12: 300}}

SHARED = ("Gas and electricity", "Council tax", "Broadband", "Home insurance")
EXTRAS = ("Car insurance", "Car service and MOT", "Breakdown cover", "Car tax")

TARGETS = {"Operational": 4000, "1. Security": 18000, "3. Goals": 30000, "5. Freedom": 400000}


def _balance(i, n, start, added, growth):
    value = start * (1 + growth) ** n + added * n
    if growth >= 0.0045:  # markets wobble
        value *= 1 + 0.028 * math.sin(n * 0.9 + i) + 0.012 * math.sin(n * 2.3)
    elif start == 2100:
        value += 340 * math.sin(n * 1.7 + i)
    return round(value) * 100


def _budget(session, accounts, today):
    """The budget, and the two pots with the accounts that hold them. Every yearly
    bill was ticked off the last time it came round."""
    first = year_start(FIRST)

    def priced(item, *pounds):
        session.add(item)
        session.flush()
        for year, amount in enumerate(pounds, first):
            if amount is not None:
                session.add(ItemPrice(item_id=item.id, year=year, pence=round(amount * 100)))

    pay = {i.name: i for i in session.scalars(select(BudgetItem))}
    for name, *pounds in PAY:
        priced(pay[name], *pounds)
    pots = {n: Pot(name=n, account=accounts[n], position=i) for i, n in enumerate(POTS)}
    session.add_all(pots.values())
    session.flush()
    categories = {c.name: c for c in session.scalars(select(Category))}
    for (category, pot), items in BUDGET.items():
        if pot:
            categories[category].pot_id = pots[pot].id
        for i, (name, kind, every, *pounds, due) in enumerate(items):
            due = today - timedelta(days=12) if due == LATE else due and date.fromisoformat(due)
            item = BudgetItem(
                category_id=categories[category].id, name=name, kind=kind, yearly=every == "y",
                due=due, position=i,
            )  # fmt: skip
            priced(item, *pounds)
            if item.yearly and due and due < today and items[i][-1] != LATE:
                item.due = next_after(item.due, today)
                last = money.on_day(item.due, item.due.year - 1)
                session.add(Renewal(item_id=item.id, due=last, ticked=last))
    session.flush()


def _in_pot(budget, name, month):
    """What a pot holds: enough for its dated bills, and undated money saved so
    far less what has been spent."""
    items = budget.in_pot(next(p for p in budget.pots if p.name == name))
    undated = [i for i in items if not i.due and i.yearly]
    total, m = budget.built_up(items, month_end(month)), FIRST
    while m <= month:
        total += twelfth(budget.total(undated, year_start(m)))
        total -= POTS[name].get(int(m[5:]), 0) * 100
        m = add_months(m, 1)
    return total


def fill(session, today=None):
    """Finished months from April 2025, with this month half entered."""
    named = lambda model: {r.name: r for r in session.scalars(select(model))}  # noqa: E731
    types, classes, labels = named(AccountType), named(AssetClass), {}
    for label in session.scalars(select(Label).order_by(Label.id)):
        labels.setdefault(label.name, label)
    for name, target in TARGETS.items():
        labels[name].target = target * 100
    providers = {n: Provider(name=n) for n in dict.fromkeys(a[1] for a in ACCOUNTS) if n}
    accounts = {
        name: Account(
            name=name, provider=providers.get(p), type=types[t], share_bp=share * 100, position=i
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
    eth = named(Unit)["ETH"]
    coin = Holding(account=accounts["ETH wallet"], name="ETH wallet", unit=eth)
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
    categories = named(InvestmentCategory)
    for h in holdings:
        if found := INVESTMENTS.get((h.account.name, h.name)):
            h.kind, category, target, monthly = found
            h.category = categories[category]
            h.target_bp = None if target is None else target * 100
            h.monthly = monthly and monthly * 100
    regions = session.scalars(select(Region).order_by(Region.position)).all()
    for h in holdings:
        if h.name in FUNDS:
            percent, split = FUNDS[h.name]
            h.fee = round(percent * PERCENT)
            if isinstance(split, str):
                split = {r.name: p for r, p in zip(regions, defaults.SPLITS[split], strict=True)}
            h.regions = [
                HoldingRegion(region_id=r.id, bp=split[r.name] * 100)
                for r in regions
                if (split or {}).get(r.name)
            ]
    for account in accounts.values():
        if account.provider and account.provider.name in PLANS:
            name = account.provider.name
            bands, shares, cap = PLANS[name]
            account.fee_plan = FeePlan(
                name=name,
                bands=[
                    FeeBand(up_to=end and end * 100, rate=round(p * PERCENT)) for end, p in bands
                ],
                share_rate=round(shares * PERCENT),
                share_cap=cap and cap * 100,
            )
        if account.name in DEALING:
            account.dealing = DEALING[account.name] * 100
    coin.kind, coin.category = "Crypto", categories["Crypto"]
    for name, amounts in ISA_PAID.items():
        for paid_by, amount in zip(("2026-03", "2026-11"), amounts, strict=True):
            if paid_by <= this_month(today):
                row = IsaPaid(account_id=accounts[name].id, month=paid_by, pence=amount * 100)
                session.add(row)
    for name, by_month in RATES.items():
        for start, percent in by_month.items():
            session.add(Rate(account_id=accounts[name].id, month=start, bp=round(percent * 100)))
    name, matures, after = MATURES
    accounts[name].ends, accounts[name].after_bp = date.fromisoformat(matures), round(after * 100)
    accounts["Rainy day"].matched = True
    for name, (ends, most) in CARDS.items():
        accounts[name].ends, accounts[name].card_limit = date.fromisoformat(ends), most * 100
    chips = next(h for h in holdings if h.name == "Chip makers ETF")
    chips.own_class = classes["Stocks and funds"]

    _budget(session, accounts, today or date.today())
    budget = Budget(session, today)
    month, n, now = FIRST, 0, this_month(today)
    while month <= now:
        session.add(Checkin(month=month, finished=month < now))
        session.flush()
        for i, (h, (_, _, *shape, begins, sold)) in enumerate(zip(holdings, HOLDINGS, strict=True)):
            if n < begins or (sold and n >= sold) or (month == now and i > 2):
                continue
            pot = h.name in POTS
            amount = _in_pot(budget, h.name, month) if pot else _balance(i, n - begins, *shape)
            session.add(Balance(month=month, holding_id=h.id, amount=amount))
        if month < now:
            session.add(Balance(month=month, holding_id=coin.id, amount=42_000_000 + n * 1_000_000))
            price = round(1900 + 380 * math.sin(n * 0.55))
            session.add(Price(month=month, unit_id=eth.id, price=price * 10**8))
        month, n = add_months(month, 1), n + 1
    session.commit()


def _share(session, person):
    """Regular bills split with someone who pays a flat amount towards them, and
    extras that either of the two might pay."""
    home = household.create(person, session, "Robin")
    with home.session() as s:
        house = household.House(s, home, person.id)
        for name in SHARED + EXTRAS:
            item = session.scalar(select(BudgetItem).where(BudgetItem.name == name))
            house.share(session, item, name in EXTRAS)
        house.reload()
        year = year_start(this_month())
        house.set_terms(year, flat=75_00)
        bills = {b.name: b for b in house.bills.values()}
        bills["Broadband"].care, bills["Broadband"].provider = 2, "Fernlink"
        bills["Breakdown cover"].care = 2
        car = bills["Car insurance"]
        car.share_bp = 40_00
        before = money.on_day(car.due, year - 1)
        house.pay(car, year - 1, 2, before, settled=before)
        s.commit()
        house.reload()
        house.share_again(year)
        if service := house.payment(bills["Car service and MOT"], year):
            house.change_payer(bills["Car service and MOT"], service, 2)
        s.commit()
        house.reload()
        house.line_up(session)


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
        _share(s, person)
    return person, key
