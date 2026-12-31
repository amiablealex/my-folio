import re

from flask import Blueprint, g, render_template, request
from sqlalchemy import select

from .. import money
from ..book import Book, shows_holdings
from ..db import db
from ..defaults import COLOURS
from ..household import house, usual_category
from ..models import Account, BudgetItem, Category, ItemPrice, Pot, PotMove, Renewal
from ..problem import Problem
from ..web import back, day, get, last_place, move_up, save, text, undoable
from .sums import KINDS, Budget, next_after, price_year, year_of

bp = Blueprint("budget", __name__, url_prefix="/budget")


def mine():
    """My budget, with my part of any shared bills."""
    shared = house()
    budget, moved = Budget(db(), house=shared), False
    for line in budget.items:
        if (due := budget.coming(line)) != line.due:
            (line.bill or line).due = due
            moved = True
    if moved:
        save()
        budget = Budget(db(), house=shared)
    return budget


def bill_of(item):
    """The shared bill a line stands for, or None."""
    shared = house()
    return shared and shared.bills.get(item.shared_id)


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
        adding=_adding(budget),
        **_card(budget, year),
        **more,
    )


def _adding(budget):
    """What the form for a new line starts with, if it is open: which list it is
    for, or the category."""
    to = request.args.get("add")
    if not to or not (house() or to not in ("regular", "extra")):
        return None
    ids = {str(c.id): c.id for c in budget.categories}
    usual = usual_category(db()).id if ids else None
    return {"to": "" if to in ids else to, "category": ids.get(to, usual)}


def _asked(name, rows):
    """The one whose card is open, if there is one."""
    wanted = request.args.get(name, type=int)
    return next((r for r in rows if r.id == wanted), None)


@bp.get("")
def page():
    budget = mine()
    year = _year(budget)
    return _page(
        "budget.html",
        budget,
        year,
        fall=budget.waterfall(year),
        split=budget.split(year),
        opened=request.args.get("open", type=int),
        group=_asked("category", budget.categories),
    )


@bp.get("/pots")
def pots():
    budget, book = mine(), Book(db())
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
    wanted = _asked("pot", budget.pots)
    return _page(
        "pots.html",
        budget,
        year,
        rows=rows,
        open=next((r for r in rows if r["pot"] is wanted), None),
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
    budget = mine()
    year = _year(budget)
    groups = budget.to_renew(year)
    waiting = [r for k in ("Overdue", "Soon", "Later", "Unrecorded") for r in groups[k]]
    return _page(
        "renewals.html",
        budget,
        year,
        groups=groups,
        done=len(groups["Done"]),
        count=len(groups["Done"]) + len(waiting),
        missed=len(_missed(budget)) if year == budget.now else 0,
        undated=sorted(
            (i for i in budget.items if i.category_id and not i.due and i.shared_id != "flat"),
            key=lambda i: not i.yearly,
        ),
    )


def _missed(budget):
    """Bills whose date went by before anything was recorded here. An extra has to
    say who paid, so it isn't one of them."""
    rows = budget.to_renew()["Overdue"]
    return [r for r in rows if r["missed"] and not (r["item"].bill and r["item"].bill.extra)]


@bp.post("/renewals/missed")
def pay_missed():
    """All of them were paid, each on the day it was due."""
    budget = mine()
    rows = _missed(budget)
    if not rows:
        raise Problem("There's nothing left to mark.")
    with undoable(f"{len(rows)} bills marked as paid"):
        for r in rows:
            _tick(get(BudgetItem, r["item"].id), r["item"].bill, r["due"], r["due"])
    return back()


# ── The card for one bill ────────────────────────────────────────────────


def _card(budget, year):
    """What the card that opens over the page needs, if one is open."""
    found, line = house(), None
    if wanted := request.args.get("bill", type=int):
        line = next((i for i in budget.items if i.id == wanted), None)
    common = {
        "at": request.args.get("at"),
        "house": found,
        "mine_of": lambda bp: bp if found.me == 2 else 10000 - bp,
        "mine_box": lambda bp: "" if bp is None else money.box(bp if found.me == 2 else 10000 - bp),
    }
    if line is None or line.shared_id == "flat":
        return common | {"card": None}
    paying, log = request.args.get("pay", type=int), budget.history(line, year)
    return common | {
        "card": line,
        "log": log,
        "paying": paying and _paying(budget, line, paying, log),
        "next_date": _next_date,
        "kinds": KINDS,
        "months": [money.long_month(f"2000-{m:02}").split()[0] for m in range(1, 13)],
    }


def _paying(budget, line, year, log):
    """What the form for a payment starts with, or None if it has been paid."""
    rows = next((h["rows"] for h in log if h["year"] == year), None)
    row = rows[-1] if rows else None
    if row and row["record"] and (line.yearly or (line.bill and line.bill.extra)):
        return None
    if row:
        return row
    due = budget.due(line, year) if line.yearly and line.due else None
    return {
        "item": line,
        "year": year,
        "due": due,
        "costs": year,
        "record": None,
        "group": "Unrecorded",
    }


def _next_date(item, year):
    """What to suggest once a bill is paid for a year."""
    due = item.yearly and item.due
    if due and year_of(due) <= year:
        return money.on_day(due, due.year + 1 + year - year_of(due))
    return due or None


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
    return back(category=category.id, at="name")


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
    return back(at=None)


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
    return back(category=None, open=None, at=None)


# ── Items ────────────────────────────────────────────────────────────────


@bp.post("/item")
def add_item():
    """A new line, with everything it needs, so none is left half filled in."""
    form, budget = request.form, mine()
    year = form.get("year", budget.now, type=int)
    writable(year)
    kind, shared = form.get("kind", "need"), form.get("share", "0")
    name, pence = text(60, name="name"), _amount(form.get("amount", "").strip() or "x")
    pay, due = kind in ("in", "out"), day(form["due"]) if form.get("due") else None
    if not pay and kind not in KINDS:
        raise Problem("Choose what it counts as.")
    if shared != "0" and (pay or not house()):
        raise Problem("Add the person you share bills with in Setup first.")
    if pay:
        category = None
    else:
        typed = form.get("category")
        category = (get(Category, typed) if typed else usual_category(db())).id
    item = BudgetItem(category_id=category, name=name, kind=kind)
    item.yearly = form.get("often") == "year"
    item.due = None if pay else next_after(due, money.today()) if due and item.yearly else due
    item.position = last_place(BudgetItem, BudgetItem.category_id.is_(category))
    with undoable(f"{name} is added"):
        db().add(item)
        db().flush()
        db().add(ItemPrice(item_id=item.id, year=year, pence=pence))
        db().flush()
        if shared != "0":
            house().share(db(), item, shared == "extra", new=True)
    return back(add=None, **({"open": category} if form.get("open") else {}))


@bp.post("/item/<int:item_id>/<any(name,kind,category,due,often,day,month):field>")
def edit_item(item_id, field):
    item = get(BudgetItem, item_id)
    value = request.form.get("value", "")
    bill = _changeable(item, own=field in ("kind", "category"))
    if field == "name":
        _set(item, bill, "name", text(60))
    elif field == "often":
        line = bill or item
        _set(item, bill, "yearly", value == "year")
        if line.yearly and line.due:
            _set(item, bill, "due", next_after(line.due, money.today()))
    elif item.category_id is None:
        raise Problem("Pay has no renewal date.")
    elif field == "due":
        due = day(value) if value else None
        if due and (bill or item).yearly:
            due = next_after(due, money.today())
        _set(item, bill, "due", due)
    elif field in ("day", "month"):
        _set(item, bill, "due", _moved((bill or item).due, field, value))
    elif field == "category":
        item.category_id = get(Category, value).id
        same = BudgetItem.category_id == item.category_id
        item.position = last_place(BudgetItem, same, BudgetItem.id != item.id)
    elif value in KINDS:
        item.kind = value
    save()
    return back(at=None)


def _moved(due, field, value):
    """A yearly date with another day or month, when it next comes round. Without a
    date yet, choosing a month starts it on the 1st, and no month takes it away."""
    if field == "month" and not value:
        return None
    if field == "month" and not due:
        due = money.today().replace(day=1)
    if not due or not value.isdigit() or not 1 <= int(value) <= (31 if field == "day" else 12):
        raise Problem("Choose a day and a month.")
    number, month = int(value), due.month
    if field == "month":
        number, month = due.day, int(value)
    last = money.month_end(f"{due.year}-{month:02}").day
    return next_after(due.replace(month=month, day=min(number, last)), money.today())


def _changeable(item, own=False):
    """The bill behind a shared line, if there is one."""
    bill = bill_of(item)
    if item.shared_id and not bill and not own:
        raise Problem("Change this on the Shared page.")
    return bill


def _set(item, bill, field, value):
    if bill:
        house().edit(bill, field, value)
    else:
        setattr(item, field, value)


@bp.post("/item/<int:item_id>/price/<int:year>")
def price(item_id, year):
    """This year's price. Emptying the box goes back to the year before's."""
    item = get(BudgetItem, item_id)
    writable(year)
    bill, typed = _changeable(item), request.form.get("value", "").strip()
    _set_price(item, bill, year, _amount(typed) if typed else None)
    save()
    return back()


def _amount(typed):
    pence = money.parse(typed)
    if pence < 0:
        raise Problem("Enter an amount above zero.")
    return pence


def _set_price(item, bill, year, pence):
    if bill:
        house().set_price(bill, year, pence)
    elif pence is not None:
        db().merge(ItemPrice(item_id=item.id, year=year, pence=pence))
    elif now := db().get(ItemPrice, (item.id, year)):
        db().delete(now)


@bp.post("/item/<int:item_id>/pay")
def pay(item_id):
    """One step for everything about a payment: who, how much, when, and the next
    date. A bill is only ever paid or not, never part of the way."""
    item, budget, form = get(BudgetItem, item_id), mine(), request.form
    bill = _changeable(item)
    line = next(i for i in budget.items if i.id == item.id)
    extra, year = bill and bill.extra, form.get("year", type=int)
    if not extra and (not line.due or budget.awaiting(line)):
        raise Problem("Give it a renewal date first.")
    if extra or line.yearly:
        if year is None:
            year = year_of(line.due) if line.due else budget.now
        writable(year, ahead=1)
        if budget.record(line, year):
            raise Problem("That's already marked as paid.")
        due = budget.due(line, year) if line.yearly else None
    else:  # a contract has one end date at a time
        due, year = line.due, price_year(line, line.due)
    skipped = form.get("skip") == "1" and bool(line.yearly or extra)
    pence = 0 if skipped else _amount(form.get("amount", "").strip() or "x")
    who = house().me if extra and skipped else one_of_us(form.get("who")) if extra else None
    paid = _paid_on(form["paid"]) if form.get("paid") and not skipped else budget.today
    following = day(form["next"]) if form.get("next") and not skipped else None
    if following and line.yearly and year_of(following) <= year:
        after = money.year_name(year + 1)
        raise Problem(f"The next one has to be in {after} or later, from 1 April {year + 1}.")
    if following and not line.yearly and due and following <= due:
        raise Problem("The next date has to be after this one.")
    name = money.year_name(year)
    said = f"isn't needed in {name}" if skipped else "is paid" if line.yearly else "is renewed"
    with undoable(f"{line.name} {'is paid' if extra and not skipped else said}"):
        if pence != budget.price(line, year) or year not in budget.prices[line.id]:
            if skipped and year + 1 not in budget.prices[line.id]:  # it's back the year after
                _set_price(item, bill, year + 1, budget.price(line, year))
            _set_price(item, bill, year, pence)
        if extra:
            # One from before is taken as already paid back.
            past = year < budget.now and not (line.due and year_of(line.due) == year)
            house().pay(bill, year, who, paid, due, skipped, settled=paid if past else None)
        else:
            _tick(item, bill, due, paid, skipped)
        if following:
            (bill or item).due = following
    return back(pay=None, over=None, **({} if form.get("over") else {"bill": None}))


def _tick(item, bill, due, paid, skipped=False):
    if bill:
        house().tick(bill, due, paid, skipped)
        return
    db().merge(Renewal(item_id=item.id, due=due, ticked=paid))
    if item.yearly and item.due <= due:
        item.due = money.on_day(item.due, due.year + 1)


def _paid_on(typed):
    paid = day(typed)
    if paid > money.today():
        raise Problem("The payment date can't be in the future.")
    return paid


def one_of_us(value):
    if value not in ("1", "2"):
        raise Problem("Choose who paid.")
    return int(value)


@bp.post("/item/<int:item_id>/<any(paid,unpaid):what>/<int:year>")
def change_record(item_id, what, year):
    """The day it was paid, or that it wasn't after all."""
    item, budget = get(BudgetItem, item_id), mine()
    bill = _changeable(item)
    record = next((r for r in reversed(budget.records[item.id]) if r.year == year), None)
    if not record:
        raise Problem("That's no longer here. Refresh the page.")
    tick = None if bill else db().get(Renewal, (item.id, record.due))
    if what == "paid":
        paid = _paid_on(request.form.get("value", ""))
        if bill:
            house().change_day(bill, record, paid)
        else:
            tick.ticked = paid
        save()
        return back()
    with undoable("Marked as not " + ("paid" if record.payment or item.yearly else "renewed")):
        if record.payment:
            house().unpay(bill, record.payment)
        elif bill:
            house().untick(bill, record.due)
        else:
            if record is budget.records[item.id][-1]:
                item.due = record.due
            if budget.prices[item.id].get(year) == 0:  # it wasn't needed that year
                _set_price(item, None, year, budget.prices[item.id].get(year + 1))
            db().delete(tick)
    return back()


def writable(year, ahead=2):
    if not 2000 <= year <= money.year_start(money.this_month()) + ahead:
        raise Problem("That year can't be changed.")


@bp.post("/item/<int:item_id>/delete")
def delete_item(item_id):
    item = get(BudgetItem, item_id)
    bill = _changeable(item)
    with undoable(f"{(bill or item).name} deleted"):
        if bill:
            house().note("deleted", bill)
            g.shared.delete(bill)
        db().delete(item)
    return back(bill=None, pay=None, at=None)


@bp.post("/item/<int:item_id>/share")
def share(item_id):
    """The two-person button: share a line, or make it private again."""
    item, shared = get(BudgetItem, item_id), house()
    if not shared or item.category_id is None:
        raise Problem("Add the person you share bills with in Setup first.")
    bill, other = _changeable(item), shared.name(shared.other)
    value = request.form.get("value")
    if value in ("1", "extra") and not bill:
        with undoable(f"{item.name} is shared with {other}"):
            shared.share(db(), item, value == "extra")
    elif value in ("1", "extra"):
        shared.set_extra(bill, value == "extra")
        save()
    elif bill:
        whose = "yours again" if shared.goes_to(bill) == shared.me else f"now only {other}'s"
        with undoable(f"{bill.name} is {whose}"):
            shared.unshare(bill)
            shared.line_up(db())
    return back()


@bp.post("/renewal")
def add_renewal():
    """Open a bill's card at its date, or the form for a new one."""
    if request.form.get("value") == "new":
        return back(add="bill")
    item = get(BudgetItem, request.form.get("value"))
    return back(bill=item.id, pay=None, at="date")


# ── Pots ─────────────────────────────────────────────────────────────────


@bp.post("/pot")
def add_pot():
    pot = Pot(name="New pot", position=last_place(Pot))
    db().add(pot)
    db().commit()
    return back(pot=pot.id, at="name")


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
    return back(at=None)


@bp.post("/pot/<int:pot_id>/delete")
def delete_pot(pot_id):
    pot = get(Pot, pot_id)
    with undoable(f"{pot.name} deleted"):
        db().delete(pot)
    return back(pot=None, at=None)


@bp.post("/pot/<int:pot_id>/moved")
def moved(pot_id):
    """Last year's left over money was taken out. The balance shows it from the
    next check-in, so it stops counting as left over then too."""
    pot, book = get(Pot, pot_id), Book(db())
    holds = mine().contents(pot, money.year_start(book.latest or book.now), book)
    if not holds or not holds["carried"] or holds["moved"]:
        raise Problem("There's nothing left over to move.")
    month = money.add_months(book.latest, 1)
    with undoable(f"Counts from {money.long_month(month)}'s check-in"):
        db().add(PotMove(pot_id=pot.id, month=month, amount=holds["carried"]))
    return back()
