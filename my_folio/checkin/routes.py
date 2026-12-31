from datetime import date
from urllib.parse import urlsplit

from flask import Blueprint, abort, g, redirect, render_template, request, url_for
from sqlalchemy import select

from .. import money
from ..book import Book, asset_class, shows_holdings, title
from ..db import db
from ..models import Account, Balance, Checkin, Correction, Holding, Price, Unit
from ..problem import Problem
from ..web import back, get, last_place, undoable

bp = Blueprint("checkin", __name__, url_prefix="/check-in")

EARLIEST = "2000-01"


def allowed(month):
    if not EARLIEST <= month <= money.this_month():
        abort(404)


def row(month):
    """The check-in for a month, made the first time something is saved."""
    return db().get(Checkin, month) or _new(month)


def _new(month):
    checkin = Checkin(month=month, finished=False)
    db().add(checkin)
    db().flush()
    return checkin


@bp.get("")
def latest():
    return redirect(url_for("checkin.page", month=Book(db()).open_month))


@bp.get("/<month:month>")
def page(month):
    allowed(month)
    book = Book(db())
    before = money.add_months(month, -1)
    finished = month in book.finished
    rows = {h.id: _row(book, h, month, before, finished) for h in book.holdings}
    groups = _groups(book, rows, month, request.args.get("edit", type=int))
    current = [r for r in rows.values() if not r["gone"]]
    has_past = any(m <= before for by in book.amounts.values() for m in by)
    return render_template(
        "checkin.html",
        month=month,
        before=before if month > EARLIEST else None,
        after=money.add_months(month, 1) if month < book.now else None,
        finished=finished,
        groups=groups,
        prices=_prices(book, month),
        done=sum(r["typed"] for r in current),
        count=len(current),
        total=book.total(month),
        change=book.total(month) - book.total(before) if has_past else None,
        repeat=_repeat_question(),
        corrections=corrections(),
    )


def _row(book, h, month, before, finished):
    typed = month in book.amounts[h.id]
    was = book.amount(h, before)
    places = money.UNIT_PLACES if h.unit else 2
    now = book.amount(h, month)
    difference = now - was if typed and was is not None else None
    return {
        "h": h,
        "name": title(h),
        "gone": bool(h.sold_month and month >= h.sold_month),
        "just_sold": h.sold_month == month,
        "was": was,
        "typed": typed,
        "text": money.box(book.amounts[h.id][month], places) if typed else "",
        "hint": money.box(was, places),
        "value": book.value(h, month),
        "worth": book.pence(h, month),
        "difference": difference,
        "difference_text": difference and money.box(abs(difference), places),
        "good": difference and (difference > 0) != h.account.type.owed,
        "odd": not finished and typed and was is not None and not h.unit
        and money.looks_wrong(now, was),
        "new": was is None,
        "part": h.account.share_bp != 10000,
    }  # fmt: skip


def _groups(book, rows, month, editing):
    """Plain accounts by asset class, then a card for each investment account."""
    plain, cards = {}, []
    for account in book.accounts:
        mine = [rows[h.id] for h in account.holdings]
        showing = [r for r in mine if not r["gone"] or r["just_sold"]]
        if shows_holdings(account):
            if showing or all(not r["gone"] for r in mine):
                cards.append(
                    {"name": account.name, "account": account, "rows": showing,
                     "edit": account.id == editing}
                )  # fmt: skip
        elif showing:
            cls = asset_class(account.holdings[0])
            plain.setdefault((cls.position, cls.name), []).extend(showing)
    groups = [
        {"name": name, "account": None, "rows": plain[pos, name], "edit": False}
        for pos, name in sorted(plain)
    ] + cards
    for group in groups:
        group["total"] = sum(r["value"] for r in group["rows"])
    return groups


def _prices(book, month):
    held = {h.unit_id for h in book.holdings if not h.sold_month}
    before = money.add_months(month, -1)
    out = []
    for unit in book.units:
        if unit.id not in held:
            continue
        typed = book.prices[unit.id].get(month)
        was = book.price(unit.id, before)
        out.append(
            {"unit": unit, "text": money.price_box(typed), "typed": typed is not None,
             "hint": money.price_box(was), "missing": typed is None and was is None}
        )  # fmt: skip
    return out


def corrections():
    return db().scalars(select(Correction).order_by(Correction.id.desc()).limit(50)).all()


def _show(h, amount):
    """An amount as it should read in the list of corrections."""
    if amount is None:
        return "blank"
    if h.unit:
        return f"{money.box(amount, money.UNIT_PLACES)} {h.unit.name}"
    return f"£{money.box(amount)}"


def _correct(what, month, old, new):
    db().add(Correction(made=date.today().isoformat(), what=what, month=month, old=old, new=new))


@bp.post("/<month:month>/amount/<int:holding_id>")
def amount(month, holding_id):
    allowed(month)
    h = get(Holding, holding_id)
    if h.sold_month and month >= h.sold_month:
        raise Problem(f"{title(h)} was sold by then.")
    checkin = row(month)
    old = db().get(Balance, (month, h.id))
    typed = request.form.get("value", "").strip()
    g.vault.repeat = None
    if not typed:
        if old and not checkin.finished:
            db().delete(old)
        db().commit()
        return back()
    _set_amount(checkin, h, old, money.parse(typed, money.UNIT_PLACES if h.unit else 2))
    db().commit()
    return back()


def _set_amount(checkin, h, old, new):
    before = old.amount if old else None
    if before == new:
        return
    if old:
        old.amount = new
    else:
        db().add(Balance(month=checkin.month, holding_id=h.id, amount=new))
    if not checkin.finished:
        return
    _correct(title(h), checkin.month, _show(h, before), _show(h, new))
    after = money.add_months(checkin.month, 1)
    following = db().get(Balance, (after, h.id))
    if before is not None and following and following.amount == before:
        g.vault.repeat = {"holding": h.id, "month": after, "old": before, "new": new}


def _repeat_question():
    r = g.vault.repeat
    h = r and db().get(Holding, r["holding"])
    return h and {"name": title(h), "month": r["month"], "old": _show(h, r["old"])}


@bp.post("/repeat")
def repeat():
    """The same wrong figure was in the next month: change that one as well."""
    r, g.vault.repeat = g.vault.repeat, None
    if r and request.form.get("value") == "yes":
        h = get(Holding, r["holding"])
        balance = db().get(Balance, (r["month"], h.id))
        if balance and balance.amount == r["old"]:
            _set_amount(row(r["month"]), h, balance, r["new"])
            db().commit()
    return back()


@bp.post("/<month:month>/same/<int:holding_id>")
def same(month, holding_id):
    allowed(month)
    h = get(Holding, holding_id)
    was = Book(db()).amount(h, money.add_months(month, -1))
    if was is not None and not db().get(Balance, (month, h.id)):
        _set_amount(row(month), h, None, was)
        db().commit()
    return back()


@bp.post("/<month:month>/price/<int:unit_id>")
def price(month, unit_id):
    allowed(month)
    unit = get(Unit, unit_id)
    checkin = row(month)
    old = db().get(Price, (month, unit.id))
    typed = request.form.get("value", "").strip()
    if typed:
        new = money.parse(typed, money.UNIT_PLACES)
        if new < 0:
            raise Problem("A price can't be below zero.")
        if checkin.finished and (old is None or old.price != new):
            was = f"£{money.price_box(old.price)}" if old else "blank"
            _correct(f"{unit.name} price", month, was, f"£{money.price_box(new)}")
        db().merge(Price(month=month, unit_id=unit.id, price=new))
    elif old and not checkin.finished:
        db().delete(old)
    db().commit()
    return back()


@bp.post("/<month:month>/finish")
def finish(month):
    """Blanks keep last month's figure, so the month is complete on its own."""
    allowed(month)
    book = Book(db())
    if not any(book.held(h, month) for h in book.holdings):
        raise Problem("Enter at least one balance first.")
    with undoable(f"{money.long_month(month)} finished"):
        row(month).finished = True
        for h in book.holdings:
            carried = book.amount(h, month)
            if carried is not None and month not in book.amounts[h.id]:
                db().add(Balance(month=month, holding_id=h.id, amount=carried))
        for unit in book.units:
            carried = book.price(unit.id, month)
            if carried is not None and month not in book.prices[unit.id]:
                db().add(Price(month=month, unit_id=unit.id, price=carried))
    return back()


def sell(h, month):
    """Gone from this month on. Figures already typed for later months go too."""
    h.sold_month = month
    for balance in db().scalars(
        select(Balance).where(Balance.holding_id == h.id, Balance.month >= month)
    ):
        db().delete(balance)


def reopen(h):
    """Back again, worth nothing in the finished months it was away for."""
    away = db().scalars(
        select(Checkin.month).where(Checkin.finished, Checkin.month >= h.sold_month)
    )
    for month in away.all():
        db().add(Balance(month=month, holding_id=h.id, amount=0))
    h.sold_month = None


@bp.post("/<month:month>/sold/<int:holding_id>")
def sold(month, holding_id):
    allowed(month)
    h = get(Holding, holding_id)
    with undoable(f"{title(h)} sold"):
        sell(h, month)
    return back()


@bp.post("/not-sold/<int:holding_id>")
def not_sold(holding_id):
    h = get(Holding, holding_id)
    if h.sold_month:
        reopen(h)
        db().commit()
    return back()


@bp.post("/holding/<int:account_id>")
def add_holding(account_id):
    account = get(Account, account_id)
    db().add(
        Holding(
            account_id=account.id,
            name="New holding",
            position=last_place(Holding, Holding.account_id == account.id),
        )
    )
    db().commit()
    # Leave the holding open for naming. In Setup the account's card already is.
    on_setup = urlsplit(request.referrer or "").path == url_for("setup.page")
    return back(**{"account" if on_setup else "edit": account.id})


@bp.get("/all")
def grid():
    book = Book(db())
    first = min([*book.finished, *book.started, book.now])
    years = range(money.year_start(first) - 1, money.year_start(book.now) + 1)
    year = request.args.get("year", type=int)
    year = year if year in years else years[-1]
    months = [m for m in reversed(money.year_months(year)) if m <= book.now]
    lines = []
    for h in book.holdings:
        if h.sold_month and h.sold_month <= months[-1]:
            continue
        places = money.UNIT_PLACES if h.unit else 2
        cells = [
            {"month": m, "off": bool(h.sold_month and m >= h.sold_month),
             "text": money.box(book.amounts[h.id].get(m), places),
             "hint": money.box(book.amount(h, m), places)}
            for m in months
        ]  # fmt: skip
        account = h.account.name if shows_holdings(h.account) else ""
        lines.append({"h": h, "name": title(h), "account": account, "cells": cells})
    prices = [
        {"unit": unit, "cells": [
            {"month": m, "text": money.price_box(book.prices[unit.id].get(m)),
             "hint": money.price_box(book.price(unit.id, m))}
            for m in months
        ]}
        for unit in book.units
    ]  # fmt: skip
    return render_template(
        "months.html",
        name=money.year_name(year),
        before=year - 1 if year - 1 in years else None,
        after=year + 1 if year + 1 in years else None,
        months=[
            {"month": m, "finished": m in book.finished, "started": m in book.started,
             "total": book.total(m)}
            for m in months
        ],
        lines=lines,
        prices=prices,
        repeat=_repeat_question(),
        corrections=corrections(),
    )  # fmt: skip
