"""The Shared page: bills two people split, seen the same way by both."""

from flask import g, request
from sqlalchemy import select

from .. import money
from ..db import db
from ..household import METHODS, house
from ..models import BudgetItem
from ..problem import Problem
from ..web import back, get, save, share, text, undoable
from .routes import _page, _year, bp, mine, one_of_us, writable


def _house():
    found = house()
    if not found:
        raise Problem("Add the person you share bills with in Setup first.")
    return found


@bp.get("/shared")
def shared():
    budget, found = mine(), house()
    year = _year(budget)
    if not found:
        return _page("shared_none.html", budget, year, broken=bool(g.vault.home))
    regulars, extras = [], []
    for i in budget.items:
        if i.bill:
            (extras if i.bill.extra else regulars).append(i)
    state = {}  # what there is to do about each regular comes before what was done
    for r in reversed(budget.year_rows(regulars, year)):
        if not r["record"] or r["item"].id not in state:
            state[r["item"].id] = r
    needs = lambda i: i.id in state and state[i.id]["group"] in ("Overdue", "Soon")  # noqa: E731
    regulars.sort(key=lambda i: (not needs(i), -found.yearly(i.bill, year)))
    whole = request.args.get("log") == "all"
    log = found.activity(500 if whole else 9)
    return _page(
        "shared.html",
        budget,
        year,
        sums=found.summary(year),
        methods=METHODS,
        regulars=regulars,
        dearest=max((found.yearly(i.bill, year) for i in regulars), default=0),
        state=state,
        activity=log if whole else log[:8],
        more=not whole and len(log) > 8,
        private=[i for i in budget.items if i.category_id and not i.shared_id],
        **_extras(budget, found, extras, year),
    )


def _extras(budget, found, lines, year):
    """A year's extras by what there is to do: pay them, pay them back, or nothing.
    What is owed from any other year is on the list too."""
    to_pay, owed, settled = [], [], []
    for r in budget.year_rows(lines, year):
        if not r["record"]:
            to_pay.append(r)
            continue
        payment = r["record"].payment
        who, pence = found.owes(r["item"].bill, payment)
        row = {"item": r["item"], "payment": payment, "who": who, "pence": pence,
               "skipped": r["skipped"]}  # fmt: skip
        (owed if pence and not payment.settled else settled).append(row)
    balance = found.balance()
    line = {i.bill.id: i for i in lines}
    for r in balance["rows"]:
        if r["payment"].year != year:
            owed.append({**r, "item": line[r["bill"].id]})
    owed.sort(key=lambda r: r["payment"].paid, reverse=True)
    settled.sort(key=lambda r: r["payment"].paid, reverse=True)
    return {"to_pay": to_pay, "owed": owed, "settled": settled, "balance": balance,
            "extras_paid": found.extras_paid(year)}  # fmt: skip


@bp.post("/shared/add")
def add_shared():
    """A new bill, or one that is already in my own budget."""
    found, value = _house(), request.form.get("value", "")
    extra = request.args.get("to") == "extras"
    if value == "new":
        bill = found.add("New bill", extra)
    else:
        item = get(BudgetItem, value)
        if item.shared_id or item.category_id is None:
            raise Problem("That can't be shared.")
        bill = found.share(db(), item, extra)
    save()
    found.reload()
    found.line_up(db())
    line = db().scalar(select(BudgetItem.id).where(BudgetItem.shared_id == bill.id))
    return back(bill=line, pay=None, at="name" if value == "new" else None)


@bp.post("/shared/<bill_id>/<any(paid_by,care,provider,notes,share):field>")
def edit_shared(bill_id, field):
    found, value = _house(), request.form.get("value", "").strip()
    bill = _bill(found, bill_id)
    if field in ("paid_by", "care"):
        value = one_of_us(value) if value or field == "paid_by" else None
    elif field == "share":
        field, value = "share_bp", _share_of_second(found) if value else None
    else:
        value = text(500, needed=False)
    found.edit(bill, field, value)
    if field == "share_bp":
        found.share_again(money.year_start(money.this_month()))
    save()
    return back()


def _bill(found, bill_id):
    bill = found.bills.get(bill_id)
    if not bill:
        raise Problem("That's no longer here. Refresh the page.")
    return bill


def _share_of_second(found):
    """Typed as my own share. None and all of it are allowed."""
    mine = 0 if request.form.get("value", "").strip(" %") == "0" else share()
    return mine if found.me == 2 else 10000 - mine


# ── Extras ───────────────────────────────────────────────────────────────


@bp.post("/shared/payment/<int:payment_id>/<any(who,settled):field>")
def edit_payment(payment_id, field):
    found, value = _house(), request.form.get("value", "")
    bill, payment = next(
        ((b, p) for b in found.extras for p in found.payments[b.id] if p.id == payment_id),
        (None, None),
    )
    if not payment:
        raise Problem("That's no longer here. Refresh the page.")
    if field == "who":
        found.change_payer(bill, payment, one_of_us(value))
    else:
        found.settle(bill, payment, value == "1", money.today())
    save()
    return back()


@bp.post("/shared/settled")
def settle_all():
    """One transfer for the difference pays back everything on the list."""
    found = _house()
    rows = found.balance()["rows"]
    if not rows:
        raise Problem("There's nothing to pay back.")
    with undoable("Everything is marked as paid back"):
        for row in rows:
            found.settle(row["bill"], row["payment"], True, money.today())
    return back()


@bp.post("/shared/terms/<int:year>/<any(method,flat,usual):field>")
def terms(year, field):
    found, value = _house(), request.form.get("value", "")
    writable(year)
    if not found.manages:
        raise Problem(f"Only {found.members[1].name} can change this.")
    if field == "method":
        if value not in METHODS:
            raise Problem("Choose one of the two.")
    elif field == "flat":
        value = money.parse(value or "0")
        if value < 0:
            raise Problem("Enter an amount above zero.")
    else:
        field, value = "usual_bp", _share_of_second(found)
    found.set_terms(year, **{field: value})
    if field == "usual_bp":
        found.share_again(max(year, money.year_start(money.this_month())))
    save()
    return back()
