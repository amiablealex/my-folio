"""The Fees page. Part of the investments blueprint, kept apart for its size."""

from flask import render_template, request
from sqlalchemy import select

from .. import money
from ..book import Book, title
from ..db import db
from ..models import Account, FeeBand, FeePlan, Holding
from ..problem import Problem
from ..web import back, get, text, undoable
from .fees import PRESETS, WHOLE, Fees, from_preset
from .routes import _amount, _filters, bp
from .sums import current


@bp.get("/fees")
def fees():
    book = Book(db())
    by = "fund" if request.args.get("by") == "fund" else None
    month, held = current(book)
    held = [h for h in held if book.held(h, month)]
    shown, filters = _filters(held)
    worked_out = Fees(book, month, held, shown)
    plans = db().scalars(select(FeePlan).order_by(FeePlan.id)).all()
    names = {p.name for p in plans}
    return render_template(
        "fees.html",
        month=month,
        whole=sum(book.value(h, month) for h in held),
        value=sum(book.value(h, month) for h in shown),
        filters=filters,
        fees=worked_out.summary(),
        by=by,
        parts=worked_out.dearest() if by else None,
        plans=plans,
        presets={k: p[0] for k, p in PRESETS.items() if p[0] not in names or k == "own"},
        used={a.fee_plan_id for a in book.accounts},
        title=title,
    )


def _optional():
    """An amount in pence, or None when the box is empty."""
    value = request.form.get("value", "").strip()
    return _amount(value) if value else None


def _rate():
    rate = money.parse(request.form.get("value", "").replace("%", "").strip() or "0", 3)
    if not 0 <= rate <= WHOLE:
        raise Problem("Enter a rate between 0 and 100.")
    return rate


@bp.post("/holding/<int:holding_id>/fee")
def holding_fee(holding_id):
    get(Holding, holding_id).fee = _rate() if request.form.get("value", "").strip() else None
    db().commit()
    return back()


@bp.post("/account/<int:account_id>/<any(plan,dealing):field>")
def account_fee(account_id, field):
    account = get(Account, account_id)
    value = request.form.get("value", "")
    if field == "dealing":
        account.dealing = _optional()
    elif value in PRESETS:  # not in the list yet, so add it as well
        account.fee_plan = from_preset(value)
        if value == "own" and account.provider:
            account.fee_plan.name = account.provider.name
    else:
        account.fee_plan = get(FeePlan, value) if value else None
    db().commit()
    return back()


# ── Charging plans ───────────────────────────────────────────────────────


@bp.post("/plan")
def add_plan():
    key = request.form.get("value")
    if key not in PRESETS:
        raise Problem("Choose a plan.")
    db().add(from_preset(key))
    db().commit()
    return back()


@bp.post("/plan/<int:plan_id>/<any(name,share_rate,share_cap,flat,lowest,highest,whole):field>")
def edit_plan(plan_id, field):
    plan = get(FeePlan, plan_id)
    if field == "name":
        plan.name = text(60)
    elif field == "whole":
        plan.whole = request.form.get("value") == "1"
    else:
        setattr(plan, field, _rate() if field == "share_rate" else _optional())
    db().commit()
    return back()


@bp.post("/plan/<int:plan_id>/delete")
def delete_plan(plan_id):
    plan = get(FeePlan, plan_id)
    if db().scalar(select(Account.id).where(Account.fee_plan_id == plan.id).limit(1)):
        raise Problem(f"{plan.name} is in use.")
    with undoable(f"{plan.name} deleted"):
        db().delete(plan)
    return back()


@bp.post("/plan/<int:plan_id>/band")
def add_band(plan_id):
    """Another band below the last one, which has no upper limit."""
    plan = get(FeePlan, plan_id)
    ends = [b.up_to for b in plan.bands if b.up_to is not None]
    plan.bands.append(FeeBand(up_to=max(ends, default=0) + 100_000_00, rate=plan.bands[-1].rate))
    db().commit()
    return back()


@bp.post("/band/<int:band_id>/<any(rate,up_to):field>")
def edit_band(band_id, field):
    band = get(FeeBand, band_id)
    if field == "rate":
        band.rate = _rate()
    else:
        ends = _optional()
        if band.up_to is None or not ends:
            raise Problem("Enter an amount.")
        band.up_to = ends
    db().commit()
    return back()


@bp.post("/band/<int:band_id>/delete")
def delete_band(band_id):
    band = get(FeeBand, band_id)
    if band.up_to is None:
        raise Problem("Keep the last band.")
    db().delete(band)
    db().commit()
    return back()
