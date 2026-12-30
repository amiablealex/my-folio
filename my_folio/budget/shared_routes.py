"""The Shared page: bills two people split, seen the same way by both."""

from flask import g, request

from .. import money
from ..db import db
from ..household import METHODS, house
from ..models import BudgetItem
from ..problem import Problem
from ..web import back, get, save, share, text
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
    lines = [i for i in budget.items if i.bill]
    state = {r["item"].id: r for rows in budget.to_renew().values() for r in rows}
    whole = request.args.get("log") == "all"
    log = found.activity(500 if whole else 9)
    return _page(
        "shared.html",
        budget,
        year,
        house=found,
        sums=found.summary(year),
        methods=METHODS,
        lines=sorted(lines, key=lambda i: (not i.due, i.due or budget.today, i.bill.position)),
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
    if value == "new":
        bill = found.add("New bill")
    else:
        item = get(BudgetItem, value)
        if item.shared_id or item.category_id is None:
            raise Problem("That can't be shared.")
        bill = found.share(db(), item)
    save()
    return back(bill=bill.id)


@bp.post("/shared/<bill_id>/<any(paid_by,care,provider,notes,share_bp):field>")
def edit_shared(bill_id, field):
    found, value = _house(), request.form.get("value", "").strip()
    bill = found.bills.get(bill_id)
    if not bill:
        raise Problem("That's no longer here. Refresh the page.")
    if field in ("paid_by", "care"):
        if value not in ("1", "2") and (value or field == "paid_by"):
            raise Problem("Choose one of you.")
        value = int(value) if value else None
    elif field == "share_bp":
        value = _share_of_second(found) if value else None
    else:
        value = text(500, needed=False)
    found.edit(bill, field, value)
    save()
    return back()


def _share_of_second(found):
    """Typed as the second person's share. None and all of it are allowed."""
    return 0 if request.form.get("value", "").strip(" %") == "0" else share()


@bp.post("/shared/terms/<int:year>/<any(method,flat,usual_bp):field>")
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
        value = _share_of_second(found)
    found.set_terms(year, **{field: value})
    save()
    return back()
