import re

from flask import Blueprint, render_template, request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..book import Book, shows_holdings
from ..checkin.routes import reopen, sell
from ..db import db
from ..models import (
    Account,
    AccountType,
    AssetClass,
    Balance,
    Holding,
    HoldingRegion,
    InvestmentCategory,
    Provider,
    Region,
    TaxStatus,
    Unit,
)
from ..problem import Problem
from ..savings.sums import Savings
from ..web import back, get, last_place, move_up, share, text, undoable

bp = Blueprint("setup", __name__, url_prefix="/setup")

LISTS = {
    "provider": (Provider, "Providers"),
    "type": (AccountType, "Account types"),
    "class": (AssetClass, "Asset classes"),
    "tax": (TaxStatus, "Tax statuses"),
    "unit": (Unit, "Units"),
    "category": (InvestmentCategory, "Investment categories"),
    "region": (Region, "Countries and regions"),
}
BY_NAME = (Provider, Unit)  # the rest keep the order they were added in


def _in_order(model):
    order = (model.name,) if model in BY_NAME else (model.position, model.id)
    return db().scalars(select(model).order_by(*order)).all()


@bp.get("")
def page():
    from .household_routes import card  # which needs this blueprint first

    book = Book(db())
    closed = [a for a in book.accounts if a.holdings and all(h.sold_month for h in a.holdings)]
    context = {
        "providers": _in_order(Provider),
        "types": _in_order(AccountType),
        "classes": _in_order(AssetClass),
        "units": _in_order(Unit),
    } | account_card(book)
    return render_template(
        "setup.html",
        **context,
        accounts=[a for a in book.accounts if a not in closed],
        closed=closed,
        taxes=_in_order(TaxStatus),
        categories=_in_order(InvestmentCategory),
        regions=_in_order(Region),
        used=_used(),
        home=card(),
    )


def account_card(book, savings=None, year=None):
    """What the card that opens over the page needs, if one is open."""
    wanted = request.args.get("account", type=int)
    account = next((a for a in book.accounts if a.id == wanted), None)
    context = {"card": account, "shows_holdings": shows_holdings}
    if not account:
        return context
    savings = savings or Savings(db(), book)
    year = savings.now if year is None else year
    saver = account in savings.accounts
    return context | {
        "at": request.args.get("at"),
        "first": account is book.accounts[0],
        "recorded": {h.id for h in book.holdings if book.amounts[h.id]},
        "saver": saver,
        "added": saver and account.type.page != "savings",
        "owed": account.type.page == "cards",
        "rate": savings.rate(account, savings.month_for(year)),
        "rate_year": year,
        "now": savings.now,
        "providers": _in_order(Provider),
        "types": _in_order(AccountType),
        "classes": _in_order(AssetClass),
        "units": _in_order(Unit),
    }


def _used():
    """Which list entries can't be removed because something needs them."""
    ids = lambda column: set(db().scalars(select(column).distinct()))  # noqa: E731
    return {
        "provider": ids(Account.provider_id),
        "type": ids(Account.type_id),
        "class": ids(AccountType.class_id) | ids(Holding.class_id),
        "tax": ids(AccountType.tax_id),
        "unit": ids(Holding.unit_id),
        "category": ids(Holding.category_id),
        "region": ids(HoldingRegion.region_id),
    }


def provider(name):
    """The provider with this name, added if it's new. A home has none."""
    if not name:
        return None
    found = db().scalar(select(Provider).where(func.lower(Provider.name) == name.lower()))
    if not found:
        found = Provider(name=name)
        db().add(found)
        db().flush()
    return found


# ── Accounts ─────────────────────────────────────────────────────────────


@bp.post("/account")
def add_account():
    kind = get(AccountType, request.form.get("type"))
    account = Account(
        name=text(60, name="name"),
        provider=provider(text(60, needed=False, name="provider")),
        type=kind,
        position=last_place(Account),
    )
    if not kind.has_holdings:
        account.holdings.append(Holding(name=account.name))
    db().add(account)
    db().commit()
    return back(account=account.id) if kind.has_holdings else back()


@bp.post("/account/<int:account_id>/<any(name,provider,type,share):field>")
def edit_account(account_id, field):
    account = get(Account, account_id)
    if field == "name":
        old, account.name = account.name, text(60)
        if len(account.holdings) == 1 and account.holdings[0].name == old:
            account.holdings[0].name = account.name
    elif field == "provider":
        account.provider = provider(text(60, needed=False))
    elif field == "type":
        account.type = get(AccountType, request.form.get("value"))
        if not account.type.has_holdings and not account.holdings:
            account.holdings.append(Holding(name=account.name))
    else:
        account.share_bp = share()
    db().commit()
    return back(at=None)


@bp.post("/account/<int:account_id>/up")
def move_account(account_id):
    rows = db().scalars(select(Account).order_by(Account.position, Account.id)).all()
    move_up(rows, get(Account, account_id))
    db().commit()
    return back()


@bp.post("/account/<int:account_id>/close")
def close_account(account_id):
    """No longer held, but the months already recorded stay."""
    account = get(Account, account_id)
    month = Book(db()).closing_month
    with undoable(f"{account.name} closed"):
        for h in account.holdings:
            if not h.sold_month:
                sell(h, month)
    return back(account=None, at=None)


@bp.post("/account/<int:account_id>/reopen")
def reopen_account(account_id):
    account = get(Account, account_id)
    last = max((h.sold_month for h in account.holdings if h.sold_month), default=None)
    for h in account.holdings:
        if h.sold_month == last and last:
            reopen(h)
    db().commit()
    return back()


@bp.post("/account/<int:account_id>/delete")
def delete_account(account_id):
    account = get(Account, account_id)
    with undoable(f"{account.name} deleted"):
        db().delete(account)
    return back(account=None, at=None)


# ── Holdings ─────────────────────────────────────────────────────────────


@bp.post("/holding/<int:holding_id>/<any(name,class,unit):field>")
def edit_holding(holding_id, field):
    h = get(Holding, holding_id)
    if field == "name":
        h.name = text(60)
    elif field == "class":
        chosen = request.form.get("value")
        h.class_id = get(AssetClass, chosen).id if chosen else None
    else:
        chosen = request.form.get("value")
        unit_id = get(Unit, chosen).id if chosen else None
        if bool(unit_id) != bool(h.unit_id) and db().scalar(
            select(Balance.amount).where(Balance.holding_id == h.id).limit(1)
        ):
            raise Problem("This already has balances. Clear them, or add a new one instead.")
        h.unit_id = unit_id
    db().commit()
    return back()


@bp.post("/holding/<int:holding_id>/delete")
def delete_holding(holding_id):
    h = get(Holding, holding_id)
    with undoable(f"{h.name} deleted"):
        db().delete(h)
    return back()


# ── Lists ────────────────────────────────────────────────────────────────


@bp.post("/list/<any(provider,type,class,tax,unit,category,region):kind>")
def add_to_list(kind):
    model, _ = LISTS[kind]
    row = model(name=_list_name(kind, text(60, name="name")))
    if kind == "type":
        row.asset_class = _in_order(AssetClass)[0]
        row.tax = _in_order(TaxStatus)[0]
    if model not in BY_NAME:
        row.position = last_place(model)
    db().add(row)
    _save_unique(row.name)
    return back()


@bp.post("/list/<any(provider,type,class,tax,unit,category,region):kind>/<int:row_id>/name")
def rename(kind, row_id):
    row = get(LISTS[kind][0], row_id)
    row.name = _list_name(kind, text(60))
    _save_unique(row.name)
    return back()


@bp.post("/list/type/<int:row_id>/<any(class,tax,holdings,owed,isa,page):field>")
def edit_type(row_id, field):
    row = get(AccountType, row_id)
    value = request.form.get("value")
    if field == "class":
        row.asset_class = get(AssetClass, value)
    elif field == "tax":
        row.tax = get(TaxStatus, value)
    elif field == "holdings":
        row.has_holdings = value == "1"
        if not row.has_holdings:
            for account in db().scalars(select(Account).where(Account.type_id == row.id)):
                if not account.holdings:
                    account.holdings.append(Holding(name=account.name))
    elif field == "page":
        row.page = value if value in ("savings", "cards") else None
    elif field == "isa":
        row.isa = value == "1"
    else:
        row.owed = value == "1"
    db().commit()
    return back()


@bp.post("/list/class/<int:row_id>/invested")
def edit_class(row_id):
    get(AssetClass, row_id).invested = request.form.get("value") == "1"
    db().commit()
    return back()


@bp.post("/list/<any(provider,type,class,tax,unit,category,region):kind>/<int:row_id>/delete")
def remove_from_list(kind, row_id):
    row = get(LISTS[kind][0], row_id)
    if row.id in _used()[kind]:
        raise Problem(f"{row.name} is in use.")
    if type(row) not in BY_NAME and len(_in_order(type(row))) == 1:
        raise Problem("Keep at least one.")
    with undoable(f"{row.name} removed"):
        db().delete(row)
    return back()


def _list_name(kind, name):
    if kind != "unit":
        return name
    if re.fullmatch(r"[£\d.,\s]*\d[£\d.,\s]*", name):
        raise Problem("Enter a name such as BTC. Amounts go in Check-in.")
    if name.upper() in ("£", "GBP"):
        raise Problem("Pounds are already there.")
    return name.upper()


def _save_unique(name):
    try:
        db().commit()
    except IntegrityError:
        db().rollback()
        raise Problem(f"{name} is already there.") from None
