import re
from datetime import date

from flask import Blueprint, render_template, request
from sqlalchemy import select

from .. import money
from ..book import Book, shows_holdings
from ..db import db
from ..defaults import COLOURS
from ..models import Account, BudgetItem, Category, ItemPrice, Pot, PotMove
from ..problem import Problem
from ..web import back, get, last_place, move_up, text, undoable
from .sums import KINDS, Budget

bp = Blueprint("budget", __name__, url_prefix="/budget")


def _year(budget):
    """The financial year asked for, if there is a page for it."""
    year = request.args.get("year", type=int)
    return year if year in budget.years else budget.now


def _page(template, budget, year, **more):
    return render_template(
        template,
        budget=budget,
        year=year,
        before=year - 1 if year - 1 in budget.years else None,
        after=year + 1 if year + 1 in budget.years else None,
        twelfth=money.twelfth,
        pots={p.id: p for p in budget.pots},
        **more,
    )


@bp.get("")
def page():
    budget = Budget(db())
    year = _year(budget)
    return _page(
        "budget.html",
        budget,
        year,
        fall=budget.waterfall(year),
        split=budget.split(year),
        opened=request.args.get("open", type=int),
        editing=request.args.get("edit") == "pay",
        kinds=("need", "want", "saving"),
    )


@bp.get("/pots")
def pots():
    budget, book = Budget(db()), Book(db())
    year = _year(budget)
    rows = []
    for pot in budget.pots:
        items = budget.in_pot(pot)
        rows.append({
            "pot": pot,
            "monthly": money.twelfth(budget.total(items, year)),
            "categories": [
                (c, money.twelfth(budget.total(budget.of(c), year)))
                for c in budget.categories if c.pot_id == pot.id
            ],
            "chart": budget.bills_chart(items, year),
            "holds": budget.contents(pot, year, book),
            "accounts": _can_hold(book, budget, pot),
        })  # fmt: skip
    return _page(
        "pots.html",
        budget,
        year,
        rows=rows,
        loose=[
            (c, money.twelfth(budget.total(budget.of(c), year)))
            for c in budget.categories
            if not c.pot_id
        ],
        months=[
            (round(100 * i / 12, 2), money.short_month(m)[:3])
            for i, m in enumerate(money.year_months(year))
        ],
    )


def _can_hold(book, budget, pot):
    """Accounts a pot could be: one balance, not a debt, and not another pot."""
    taken = {p.account_id for p in budget.pots if p is not pot}
    return [
        a
        for a in book.accounts
        if a.id == pot.account_id
        or not (shows_holdings(a) or a.type.owed or a.id in taken or a.holdings[0].sold_month)
    ]


@bp.get("/renewals")
def renewals():
    budget = Budget(db())
    year = _year(budget)
    categories = {c.id: c for c in budget.categories}
    rows = []
    for day, item in budget.renewals(year):
        price, last = budget.price(item, year), budget.price(item, year - 1)
        known = budget.known(item, year)
        rows.append({
            "day": day, "item": item, "category": categories[item.category_id],
            "price": price, "last": last, "known": known,
            "change": price - last if known and last is not None else None,
        })  # fmt: skip
    undated = [i for i in budget.items if i.category_id and not i.due]
    return _page("renewals.html", budget, year, rows=rows, undated=undated)


# ── Categories ───────────────────────────────────────────────────────────


@bp.post("/category")
def add_category():
    place = last_place(Category)
    count = len(db().scalars(select(Category.id)).all())
    category = Category(
        name="New category", colour=COLOURS[count % len(COLOURS)], position=place
    )  # fmt: skip
    db().add(category)
    db().commit()
    return back(open=category.id)


@bp.post("/category/<int:category_id>/<any(name,colour,pot):field>")
def edit_category(category_id, field):
    category = get(Category, category_id)
    value = request.form.get("value", "")
    if field == "name":
        category.name = text(60)
    elif field == "colour":
        if not re.fullmatch(r"#[0-9a-f]{6}", value.lower()):
            raise Problem("Choose a colour.")
        category.colour = value.lower()
    else:
        category.pot_id = get(Pot, value).id if value else None
    db().commit()
    return back()


@bp.post("/category/<int:category_id>/up")
def move_category(category_id):
    rows = db().scalars(select(Category).order_by(Category.position, Category.id)).all()
    move_up(rows, get(Category, category_id))
    db().commit()
    return back()


@bp.post("/category/<int:category_id>/delete")
def delete_category(category_id):
    category = get(Category, category_id)
    with undoable(f"{category.name} deleted"):
        db().delete(category)
    return back()


# ── Items ────────────────────────────────────────────────────────────────


@bp.post("/category/<int:category_id>/item")
def add_item(category_id):
    category = get(Category, category_id)
    db().add(
        BudgetItem(
            category_id=category.id,
            name="New item",
            kind="need",
            position=last_place(BudgetItem, BudgetItem.category_id == category.id),
        )
    )
    db().commit()
    return back(open=category.id)


@bp.post("/pay/<any(in,out):kind>")
def add_pay(kind):
    name = "New income" if kind == "in" else "New deduction"
    place = last_place(BudgetItem, BudgetItem.category_id.is_(None))
    db().add(BudgetItem(name=name, kind=kind, position=place))
    db().commit()
    return back()


@bp.post("/item/<int:item_id>/<any(name,kind,due,often):field>")
def edit_item(item_id, field):
    item = get(BudgetItem, item_id)
    value = request.form.get("value", "")
    if field == "name":
        item.name = text(60)
    elif field == "often":
        item.yearly = value == "year"
    elif item.category_id is None:
        raise Problem("Pay has no renewal date.")
    elif field == "due":
        item.due = _day(value) if value else None
    elif value in KINDS:
        item.kind = value
    db().commit()
    return back()


def _day(typed):
    try:
        day = date.fromisoformat(typed)
    except ValueError:
        day = None
    if not day or not 2000 <= day.year <= 2100:
        raise Problem("Enter a date.")
    return day


@bp.post("/item/<int:item_id>/price/<int:year>")
def price(item_id, year):
    """This year's price. Emptying the box goes back to the year before's."""
    item, budget = get(BudgetItem, item_id), Budget(db())
    _writable(budget, year)
    typed = request.form.get("value", "").strip()
    now = db().get(ItemPrice, (item.id, year))
    if typed:
        pence = money.parse(typed)
        if pence < 0:
            raise Problem("Enter an amount above zero.")
        db().merge(ItemPrice(item_id=item.id, year=year, pence=pence))
    elif now:
        db().delete(now)
    db().commit()
    return back()


@bp.post("/item/<int:item_id>/renewed/<int:year>")
def renewed(item_id, year):
    """It renewed at the price expected."""
    item, budget = get(BudgetItem, item_id), Budget(db())
    _writable(budget, year)
    if not budget.known(item, year):
        expected = budget.price(item, year) or 0
        db().add(ItemPrice(item_id=item.id, year=year, pence=expected))
        db().commit()
    return back()


def _writable(budget, year):
    if not 2000 <= year <= budget.now + 1:
        raise Problem("That year can't be changed.")


@bp.post("/item/<int:item_id>/delete")
def delete_item(item_id):
    item = get(BudgetItem, item_id)
    with undoable(f"{item.name} deleted"):
        db().delete(item)
    return back()


@bp.post("/renewal/<int:year>")
def add_renewal(year):
    """Give an item a date, today or the nearest day to it in the year shown."""
    budget = Budget(db())
    _writable(budget, year)
    item = get(BudgetItem, request.form.get("value"))
    first, last = money.year_begins(year), money.month_end(f"{year + 1}-03")
    item.due = min(max(budget.today, first), last)
    db().commit()
    return back()


# ── Pots ─────────────────────────────────────────────────────────────────


@bp.post("/pot")
def add_pot():
    db().add(Pot(name="New pot", position=last_place(Pot)))
    db().commit()
    return back()


@bp.post("/pot/<int:pot_id>/<any(name,account,category):field>")
def edit_pot(pot_id, field):
    pot = get(Pot, pot_id)
    value = request.form.get("value", "")
    if field == "name":
        pot.name = text(60)
    elif field == "account":
        pot.account_id = get(Account, value).id if value else None
    elif value:
        get(Category, value).pot_id = pot.id
    db().commit()
    return back()


@bp.post("/pot/<int:pot_id>/delete")
def delete_pot(pot_id):
    pot = get(Pot, pot_id)
    with undoable(f"{pot.name} deleted"):
        db().delete(pot)
    return back()


@bp.post("/pot/<int:pot_id>/moved")
def moved(pot_id):
    """Last year's left over money was taken out. The balance shows it from the
    next check-in, so it stops counting as left over then too."""
    pot, book = get(Pot, pot_id), Book(db())
    holds = Budget(db()).contents(pot, money.year_start(book.latest or book.now), book)
    if not holds or not holds["carried"] or holds["moved"]:
        raise Problem("There's nothing left over to move.")
    month = money.add_months(book.latest, 1)
    with undoable(f"Counts from {money.long_month(month)}'s check-in"):
        db().add(PotMove(pot_id=pot.id, month=month, amount=holds["carried"]))
    return back()
