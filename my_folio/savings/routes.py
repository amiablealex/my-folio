from flask import Blueprint, render_template, request
from sqlalchemy import select

from .. import money
from ..book import Book
from ..db import db
from ..models import Account, AccountType, Holding, Rate
from ..problem import Problem
from ..setup.routes import account_card
from ..web import back, day, get, last_place, undoable
from .sums import Cards, Savings

bp = Blueprint("savings", __name__, url_prefix="/savings")
cards_bp = Blueprint("cards", __name__, url_prefix="/cards")

MOST = 10000  # 100%


@bp.get("")
def page():
    savings = Savings(db(), Book(db()))
    asked = request.args.get("year", type=int)
    year = asked if asked in savings.years else savings.now
    context = {"now": savings.now, **account_card(savings.book, savings, year)}
    return render_template(
        "savings.html",
        year=year,
        before=year - 1 if year - 1 in savings.years else None,
        after=year + 1 if year + 1 in savings.years else None,
        month=savings.book.latest or savings.book.now,
        others=savings.others,
        **context,
        **savings.year(year),
    )


@bp.post("/<int:account_id>/rate/<int:year>")
def rate(account_id, year):
    """The rate from now on, or from the end of an earlier year."""
    account, savings = get(Account, account_id), Savings(db(), Book(db()))
    if year not in savings.years:
        raise Problem("That year can't be changed.")
    month = savings.month_for(year)
    db().merge(Rate(account_id=account.id, month=month, bp=_percent()))
    db().commit()
    return back()


@bp.post("/<int:account_id>/<any(ends,after,matched):field>")
def edit(account_id, field):
    account = get(Account, account_id)
    value = request.form.get("value", "").strip()
    if field == "ends":
        account.ends = day(value) if value else None
    elif field == "after":
        account.after_bp = _percent() if value else None
    else:
        account.matched = value == "1"
    db().commit()
    return back()


def _percent():
    bp = money.parse(request.form.get("value", "").replace("%", "") or "0")
    if not 0 <= bp <= MOST:
        raise Problem("Enter a rate between 0 and 100.")
    return bp


@bp.post("/add")
def add():
    """Another cash account that pays interest, such as a current account."""
    account = get(Account, request.form.get("value"))
    month = money.this_month()
    if not db().get(Rate, (account.id, month)):
        db().add(Rate(account_id=account.id, month=month, bp=0))
        db().commit()
    return back(account=account.id)


@bp.post("/<int:account_id>/remove")
def remove(account_id):
    account = get(Account, account_id)
    with undoable(f"{account.name} removed from Savings"):
        for r in db().scalars(select(Rate).where(Rate.account_id == account.id)):
            db().delete(r)
        account.matched = False
    return back(account=None, at=None)


# ── 0% cards ─────────────────────────────────────────────────────────────


@cards_bp.get("")
def page():  # noqa: F811
    savings = Savings(db(), Book(db()))
    context = account_card(savings.book, savings)
    return render_template("cards.html", cards=Cards(savings), **context)


@cards_bp.post("/card")
def add_card():
    kind = db().scalar(
        select(AccountType).where(AccountType.page == "cards").order_by(AccountType.position)
    )
    if not kind:
        raise Problem("Choose which account type is a 0% card in Setup first.")
    name = "New card"
    account = Account(name=name, type=kind, position=last_place(Account))
    account.holdings.append(Holding(name=name))
    db().add(account)
    db().commit()
    return back(account=account.id, at="name")


@cards_bp.post("/<int:account_id>/limit")
def limit(account_id):
    account = get(Account, account_id)
    value = request.form.get("value", "").strip()
    pence = money.parse(value) if value else None
    if pence is not None and pence < 0:
        raise Problem("Enter an amount above zero.")
    account.card_limit = pence
    db().commit()
    return back()
