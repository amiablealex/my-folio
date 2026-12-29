from flask import Blueprint, render_template, request
from sqlalchemy import select

from .. import money
from ..book import Book, Plan, shows_holdings, title
from ..db import db
from ..models import Account, AccountLabel, Holding, HoldingLabel, Label, Setting, Strategy
from ..problem import Problem
from ..web import back, get, last_place, move_up, text, undoable

bp = Blueprint("strategy", __name__, url_prefix="/strategy")


@bp.get("")
def page():
    book, plan = Book(db()), Plan(db())
    month = book.latest or book.now
    now = [h for h in book.holdings if not h.sold_month]
    rows = []
    for label in plan.labels:
        mine = [h for h in now if plan.label(h) is label]
        names = [title(h) if h.id in plan.by_holding else h.account.name for h in mine]
        value = sum(book.value(h, month) for h in mine)
        full = round(100 * value / label.target) if label.target else 0
        rows.append({
            "label": label, "value": value, "names": ", ".join(dict.fromkeys(names)),
            "width": min(100, max(0, full)),
        })  # fmt: skip
    return render_template(
        "strategy.html",
        plan=plan,
        rows=rows,
        accounts=[a for a in book.accounts if not a.holdings or any(h in now for h in a.holdings)],
        shows_holdings=shows_holdings,
        unassigned=sum(plan.label(h) is None for h in now),
        renaming=request.args.get("rename") == "1",
        box=money.box,
    )


def _use(strategy):
    db().merge(Setting(key="strategy", value=str(strategy.id)))


@bp.post("/use")
def use():
    _use(get(Strategy, request.form.get("value")))
    db().commit()
    return back()


@bp.post("/new")
def new():
    strategy = Strategy(name="New strategy", labels=[Label(name="New label")])
    db().add(strategy)
    db().flush()
    _use(strategy)
    db().commit()
    return back()


@bp.post("/<int:strategy_id>/copy")
def copy(strategy_id):
    old = get(Strategy, strategy_id)
    strategy = Strategy(name=f"{old.name} copy"[:60])
    twin = {}
    for label in old.labels:
        twin[label.id] = Label(
            name=label.name, description=label.description, timeframe=label.timeframe,
            rule=label.rule, target=label.target, position=label.position,
        )  # fmt: skip
        strategy.labels.append(twin[label.id])
    db().add(strategy)
    db().flush()
    for model, column in ((AccountLabel, "account_id"), (HoldingLabel, "holding_id")):
        for r in db().scalars(select(model).where(model.strategy_id == old.id)).all():
            place = {column: getattr(r, column)}
            db().add(model(strategy_id=strategy.id, label_id=twin[r.label_id].id, **place))
    _use(strategy)
    db().commit()
    return back()


@bp.post("/<int:strategy_id>/name")
def rename(strategy_id):
    get(Strategy, strategy_id).name = text(60)
    db().commit()
    return back()


@bp.post("/<int:strategy_id>/delete")
def delete(strategy_id):
    strategy = get(Strategy, strategy_id)
    others = db().scalars(select(Strategy).where(Strategy.id != strategy.id)).all()
    if not others:
        raise Problem("Keep at least one strategy.")
    with undoable(f"{strategy.name} deleted"):
        _use(others[0])
        db().delete(strategy)
    return back()


@bp.post("/<int:strategy_id>/label")
def add_label(strategy_id):
    strategy = get(Strategy, strategy_id)
    position = last_place(Label, Label.strategy_id == strategy.id)
    strategy.labels.append(Label(name="New label", position=position))
    db().commit()
    return back()


@bp.post("/label/<int:label_id>/<any(name,description,timeframe,rule,target):field>")
def edit_label(label_id, field):
    label = get(Label, label_id)
    if field == "target":
        typed = request.form.get("value", "").strip()
        target = money.parse(typed) if typed else None
        if target is not None and target < 0:
            raise Problem("A target can't be below zero.")
        label.target = target or None
    elif field == "name":
        label.name = text(60)
    else:
        setattr(label, field, text(needed=False))
    db().commit()
    return back()


@bp.post("/label/<int:label_id>/up")
def move_label(label_id):
    label = get(Label, label_id)
    move_up(get(Strategy, label.strategy_id).labels, label)
    db().commit()
    return back()


@bp.post("/label/<int:label_id>/delete")
def delete_label(label_id):
    label = get(Label, label_id)
    with undoable(f"{label.name} deleted"):
        db().delete(label)
    return back()


@bp.post("/<int:strategy_id>/place/<any(account,holding):kind>/<int:row_id>")
def place(strategy_id, kind, row_id):
    """Put an account under a label, or one holding under a different one."""
    get(Strategy, strategy_id)
    get(Account if kind == "account" else Holding, row_id)
    model = AccountLabel if kind == "account" else HoldingLabel
    now = db().get(model, (strategy_id, row_id))
    chosen = request.form.get("value")
    if not chosen:
        if now:
            db().delete(now)
    else:
        label = get(Label, chosen)
        if label.strategy_id != strategy_id:
            raise Problem("That label belongs to another strategy.")
        if now:
            now.label_id = label.id
        else:
            db().add(model(strategy_id=strategy_id, label_id=label.id, **{f"{kind}_id": row_id}))
    db().commit()
    return back()
