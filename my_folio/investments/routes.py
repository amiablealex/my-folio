from flask import Blueprint, render_template, request
from sqlalchemy import select

from .. import money
from ..book import Book, Plan, shows_holdings, title
from ..db import db
from ..defaults import SPLITS
from ..models import (
    Account,
    Holding,
    HoldingRegion,
    InvestmentCategory,
    IsaPaid,
    Region,
    Setting,
)
from ..problem import Problem
from ..web import back, get, last_place, undoable
from .fees import Fees
from .sums import FULL, KINDS, MOST_MONTHS, UNSET, Isa, Mix, countries, current, total_by

bp = Blueprint("investments", __name__, url_prefix="/investments")

NONE = "-"  # stands for "Not set" in the address


def _provider(h):
    return h.account.provider.name if h.account.provider else "No provider"


GROUPINGS = {
    "provider": ("Provider", _provider),
    "type": ("Type", lambda h: h.account.type.name),
    "account": ("Account", lambda h: h.account.name),
    "holding": ("Holding", title),
    "kind": ("Kind", lambda h: h.kind or UNSET),
    "category": ("Category", lambda h: h.category.name if h.category else UNSET),
    "strategy": ("Strategy", None),
}

# What the filters go by: a short id for the address, and its name.
FILTERS = {
    "type": ("Type", lambda h: str(h.account.type_id), GROUPINGS["type"][1]),
    "provider": ("Provider", lambda h: str(h.account.provider_id or NONE), _provider),
    "kind": ("Kind", lambda h: h.kind or NONE, GROUPINGS["kind"][1]),
}


def _filters(held):
    """The choices that would make a difference, and the holdings they leave."""
    chosen = {k: set(filter(None, request.args.get(k, "").split(","))) for k in FILTERS}
    groups, shown = [], held
    for key, (name, id_of, name_of) in FILTERS.items():
        found = dict(sorted({id_of(h): name_of(h) for h in held}.items(), key=lambda o: o[1]))
        chosen[key] &= set(found)
        if chosen[key]:
            shown = [h for h in shown if id_of(h) in chosen[key]]
        if len(found) > 1:
            groups.append((key, name, found))
    query = {k: ",".join(sorted(v)) for k, v in chosen.items() if v}
    chips = []
    for key, name, found in groups:
        row = []
        for one, label in found.items():
            after = ",".join(sorted(chosen[key] ^ {one}))
            row.append({"name": label, "on": one in chosen[key],
                        "query": {**query, key: after or None}})  # fmt: skip
        chips.append({"name": name, "chips": row})
    return shown, {"groups": chips, "query": query, "count": sum(map(len, chosen.values()))}


@bp.get("")
def page():
    book = Book(db())
    month, held = current(book)
    held = [h for h in held if book.held(h, month)]
    shown, filters = _filters(held)
    rows = [(h, book.value(h, month)) for h in shown]
    by = request.args.get("by") if request.args.get("by") in GROUPINGS else "provider"
    name_of = GROUPINGS[by][1]
    if by == "strategy":
        plan = Plan(db())

        def name_of(h):
            label = plan.label(h)
            return label.name if label else "Unassigned"

    mix = Mix(db(), book)
    return render_template(
        "investments.html",
        month=month,
        total=sum(v for _, v in rows),
        whole=sum(book.value(h, month) for h in held),
        filters=filters,
        by=by,
        groupings={k: name for k, (name, _) in GROUPINGS.items()},
        bars=total_by(rows, name_of),
        mix=mix.by_category(),
        has_isa=any(h in mix.holdings for h in shown),
        regions=countries(rows, {r.id: r.name for r in _regions()}),
        fees=Fees(book, month, held, shown).summary(),
    )


def _regions():
    return db().scalars(select(Region).order_by(Region.position, Region.id)).all()


@bp.get("/holdings")
def holdings():
    book = Book(db())
    month, held = current(book)
    shown, filters = _filters(held)
    wanted = request.args.get("holding", type=int)
    card = next((h for h in shown if h.id == wanted), None)
    regions = {r.id: r.name for r in _regions()}
    rows = [
        {"h": h, "value": book.value(h, month) if book.held(h, month) else None,
         "single": not shows_holdings(h.account), "split": _biggest(h, regions)}
        for h in shown
    ]  # fmt: skip
    return render_template(
        "holdings.html",
        month=month,
        total=sum(r["value"] or 0 for r in rows),
        whole=sum(book.value(h, month) for h in held),
        monthly=sum(h.monthly or 0 for h in shown),
        filters=filters,
        rows=rows,
        kinds=KINDS,
        regions=regions,
        card=card,
        at=request.args.get("at"),
        shows_holdings=shows_holdings,
        shares={r.region_id: r.bp for r in card.regions} if card else {},
        splits=list(SPLITS),
        filled=[h for h in held if h.regions],
        categories=db().scalars(
            select(InvestmentCategory).order_by(InvestmentCategory.position, InvestmentCategory.id)
        ).all(),
        into=[a for a in book.accounts if a.type.has_holdings and not _closed(a)],
        title=title,
    )  # fmt: skip


def _biggest(h, names):
    """The largest part of a holding's split, for its row."""
    top = max(h.regions, key=lambda r: r.bp, default=None)
    return f"{names[top.region_id]} {money.box(top.bp)}%" if top and top.bp else None


def _closed(account):
    return bool(account.holdings) and all(h.sold_month for h in account.holdings)


@bp.get("/rebalance")
def rebalance():
    mix = Mix(db(), Book(db()))
    return render_template("rebalance.html", mix=mix, full=FULL, title=title)


# ── Holdings ─────────────────────────────────────────────────────────────


@bp.post("/holding")
def add_holding():
    account = get(Account, request.form.get("value"))
    h = Holding(
        account_id=account.id,
        name="New holding",
        position=last_place(Holding, Holding.account_id == account.id),
    )
    db().add(h)
    db().commit()
    return back(holding=h.id, at="name")


@bp.post("/holding/<int:holding_id>/<any(kind,category,monthly,target):field>")
def edit(holding_id, field):
    h = get(Holding, holding_id)
    value = request.form.get("value", "").strip()
    if field == "kind":
        if value and value not in KINDS:
            raise Problem("Choose a kind.")
        h.kind = value or None
    elif field == "category":
        h.category_id = get(InvestmentCategory, value).id if value else None
    elif field == "monthly":
        pence = _amount(value)
        _settle([h])
        h.monthly = pence or None
    else:
        target = money.parse(value.replace("%", "")) if value else 0
        if not 0 <= target <= FULL:
            raise Problem("Enter a target between 0 and 100.")
        h.target_bp = target
    db().commit()
    return back()


@bp.post("/holding/<int:holding_id>/region/<int:region_id>")
def region(holding_id, region_id):
    h, where = get(Holding, holding_id), get(Region, region_id)
    typed = request.form.get("value", "").replace("%", "").strip()
    share = money.parse(typed) if typed else 0
    if not 0 <= share <= FULL:
        raise Problem("Enter a share between 0 and 100.")
    saved = db().get(HoldingRegion, (h.id, where.id))
    if share:
        db().merge(HoldingRegion(holding_id=h.id, region_id=where.id, bp=share))
    elif saved:
        db().delete(saved)
    db().commit()
    return back()


@bp.post("/holding/<int:holding_id>/split")
def split(holding_id):
    """Fill in the whole split from a kind of tracker or another holding."""
    h, value = get(Holding, holding_id), request.form.get("value", "")
    if value in SPLITS:
        first = {r.ready_made: r.id for r in _regions()}
        new = {first[i]: p * 100 for i, p in enumerate(SPLITS[value]) if p and i in first}
    else:
        new = {r.region_id: r.bp for r in get(Holding, value).regions}
    if value != str(h.id):
        with undoable(f"{title(h)} countries filled in"):
            h.regions.clear()
            db().flush()
            h.regions.extend(HoldingRegion(region_id=k, bp=bp) for k, bp in new.items())
    return back()


def _amount(value):
    pence = money.parse(value) if value else 0
    if pence < 0:
        raise Problem("Enter an amount above zero.")
    return pence


def _settle(holdings):
    book = Book(db())
    isa = Isa(db(), book, money.year_start(book.now))
    for account in {h.account for h in holdings}:
        isa.settle(account)


# ── The ISA mix ──────────────────────────────────────────────────────────


@bp.post("/mix")
def join():
    h = get(Holding, request.form.get("value"))
    if h.target_bp is None:
        h.target_bp = 0
        db().commit()
    return back()


@bp.post("/mix/<int:holding_id>/leave")
def leave(holding_id):
    h = get(Holding, holding_id)
    with undoable(f"{title(h)} taken out of the mix"):
        h.target_bp = None
    return back()


@bp.post("/rebalance/<any(monthly,months):field>")
def plan(field):
    value = request.form.get("value", "").strip()
    key = f"rebalance_{field}"
    if value:
        number = _amount(value)
        if field == "months":
            number = round(number / 100)
            if not 1 <= number <= MOST_MONTHS:
                raise Problem(f"Enter 1 to {MOST_MONTHS} months.")
        db().merge(Setting(key=key, value=str(number)))
    elif saved := db().get(Setting, key):
        db().delete(saved)
    db().commit()
    return back()


@bp.post("/rebalance/save")
def use_new():
    """Make the suggested payments the ones being paid."""
    mix = Mix(db(), Book(db()))
    if not mix.funds or not sum(mix.new):
        raise Problem("Enter targets and a monthly amount first.")
    with undoable("New amounts saved"):
        _settle(mix.funds)
        for h, new in zip(mix.funds, mix.new, strict=True):
            h.monthly = new or None
        if typed := db().get(Setting, "rebalance_monthly"):
            db().delete(typed)
    return back()


# ── The ISA allowance ────────────────────────────────────────────────────


@bp.post("/isa/<int:year>/paid/<int:account_id>")
def isa_paid(year, account_id):
    """What has gone in so far. Emptying the box goes back to the estimate."""
    account, isa = get(Account, account_id), _isa(year)
    value = request.form.get("value", "").strip()
    saved = db().get(IsaPaid, (account.id, isa.at))
    if value:
        db().merge(IsaPaid(account_id=account.id, month=isa.at, pence=_amount(value)))
    elif saved:
        db().delete(saved)
    db().commit()
    return back()


@bp.post("/isa/<int:year>/allowance")
def isa_allowance(year):
    _isa(year)
    value = request.form.get("value", "").strip()
    key = f"isa-{year}"
    if value:
        db().merge(Setting(key=key, value=str(_amount(value))))
    elif saved := db().get(Setting, key):
        db().delete(saved)
    db().commit()
    return back()


def _isa(year):
    book = Book(db())
    if not 2000 <= year <= money.year_start(book.now):
        raise Problem("That year can't be changed.")
    return Isa(db(), book, year)
