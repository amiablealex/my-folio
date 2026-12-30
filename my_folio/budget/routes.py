import re

from flask import Blueprint, render_template, request
from sqlalchemy import select

from .. import money
from ..book import Book, shows_holdings
from ..db import db
from ..defaults import COLOURS
from ..models import Account, BudgetItem, Category, ItemPrice, Pot, PotMove, Renewal
from ..problem import Problem
from ..web import back, day, get, last_place, move_up, text, undoable
from .sums import KINDS, Budget, next_after, on_day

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
    undated = [i for i in budget.items if i.category_id and not i.due]
    return _page("renewals.html", budget, _year(budget), groups=budget.to_renew(), undated=undated)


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
        if item.yearly and item.due:
            item.due = next_after(item.due, money.today())
    elif item.category_id is None:
        raise Problem("Pay has no renewal date.")
    elif field == "due":
        item.due = day(value) if value else None
        if item.yearly and item.due:
            item.due = next_after(item.due, money.today())
    elif value in KINDS:
        item.kind = value
    db().commit()
    return back()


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


@bp.post("/item/<int:item_id>/renewed")
def renewed(item_id):
    """Tick a renewal off, which moves a yearly bill on to its next date, or untick
    the last one and put its date back. The price is left alone either way."""
    item, budget = get(BudgetItem, item_id), Budget(db())
    tick = budget.ticks.get(item.id)
    if request.form.get("value") == "1":
        if item.due and not budget.awaiting(item):
            db().merge(Renewal(item_id=item.id, due=item.due, ticked=budget.today))
            if item.yearly:
                item.due = on_day(item.due, item.due.year + 1)
    elif tick:
        item.due = tick.due
        db().delete(tick)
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


@bp.post("/renewal")
def add_renewal():
    """Give an item a date, to be corrected in its box."""
    get(BudgetItem, request.form.get("value")).due = money.today()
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
