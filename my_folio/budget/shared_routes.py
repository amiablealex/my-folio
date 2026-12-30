"""The Shared page: bills two people split, seen the same way by both."""

from flask import g, request

from .. import money
from ..db import db
from ..household import METHODS, house
from ..models import BudgetItem
from ..problem import Problem
from ..web import back, get, save, share, text, undoable
from .routes import _page, _year, bp, mine, writable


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
    lines = sorted(
        (i for i in budget.items if i.bill),
        key=lambda i: (not i.due, i.due or budget.today, i.bill.position),
    )
    paid = {i.bill.id: found.payment(i.bill, year) for i in lines if i.bill.extra}
    extras = [i for i in lines if i.bill.extra]
    extras.sort(key=lambda i: bool(paid[i.bill.id]))  # still to pay comes first
    balance = found.balance()
    state = {r["item"].id: r for rows in budget.to_renew().values() for r in rows}
    whole = request.args.get("log") == "all"
    log = found.activity(500 if whole else 9)
    return _page(
        "shared.html",
        budget,
        year,
        house=found,
        mine_of=lambda bp: bp if found.me == 2 else 10000 - bp,
        mine_box=lambda bp: "" if bp is None else money.box(bp if found.me == 2 else 10000 - bp),
        sums=found.summary(year),
        methods=METHODS,
        regulars=[i for i in lines if not i.bill.extra],
        extras=extras,
        paid=paid,
        balance=balance,
        before_this=[r for r in balance["rows"] if r["payment"] is not paid[r["bill"].id]],
        extras_paid=found.extras_paid(year),
        state=state,
        opened=request.args.get("bill"),
        log=log if whole else log[:8],
        more=not whole and len(log) > 8,
        private=[i for i in budget.items if i.category_id and not i.shared_id],
    )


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
    return back(bill=bill.id)


@bp.post("/shared/<bill_id>/<any(paid_by,care,provider,notes,share,extra):field>")
def edit_shared(bill_id, field):
    found, value = _house(), request.form.get("value", "").strip()
    bill = _bill(found, bill_id)
    if field == "extra":
        found.set_extra(bill, value == "1")
        save()
        return back()
    if field in ("paid_by", "care"):
        value = _one_of_us(value) if value or field == "paid_by" else None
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


def _one_of_us(value):
    if value not in ("1", "2"):
        raise Problem("Choose one of you.")
    return int(value)


def _share_of_second(found):
    """Typed as my own share. None and all of it are allowed."""
    mine = 0 if request.form.get("value", "").strip(" %") == "0" else share()
    return mine if found.me == 2 else 10000 - mine


# ── Extras ───────────────────────────────────────────────────────────────


@bp.post("/shared/<bill_id>/paid/<int:year>")
def paid(bill_id, year):
    """Press a name to say who paid this time, and again to take it back."""
    found = _house()
    bill, who = _bill(found, bill_id), _one_of_us(request.form.get("value", ""))
    writable(year)
    if not bill.extra:
        raise Problem("Only an extra bill has a payment of its own.")
    now = found.payment(bill, year)
    if now and now.who == who:
        found.unpay(bill, now)
    else:
        found.pay(bill, year, who, money.today())
    save()
    return back()


@bp.post("/shared/<bill_id>/earlier")
def add_earlier(bill_id):
    found = _house()
    found.add_earlier(_bill(found, bill_id), money.today())
    save()
    return back()


@bp.post("/shared/payment/<int:payment_id>/<any(who,settled,delete):field>")
def edit_payment(payment_id, field):
    found, value = _house(), request.form.get("value", "")
    bill, payment = next(
        ((b, p) for b in found.extras for p in found.payments[b.id] if p.id == payment_id),
        (None, None),
    )
    if not payment:
        raise Problem("That's no longer here. Refresh the page.")
    if field == "delete":
        with undoable("Payment deleted"):
            found.unpay(bill, payment)
        return back()
    if field == "who":
        payment.who = _one_of_us(value)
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
