from flask import Blueprint, g, render_template, request, url_for

from .. import backups, money, web
from ..book import Book, Plan, asset_class
from ..budget.routes import mine
from ..db import db
from ..investments.sums import Isa
from ..models import Account
from ..savings.sums import ending

bp = Blueprint("main", __name__)
guide_bp = Blueprint("guide", __name__, url_prefix="/guide")

UNASSIGNED = "Unassigned"

GROUPINGS = {
    "strategy": "Strategy",
    "class": "Asset class",
    "type": "Type",
    "provider": "Provider",
    "tax": "Tax",
}


@bp.get("/")
def home():
    book = Book(db())
    if not book.finished:
        return render_template(
            "home.html", month=None, accounts=book.accounts, steps=_first_steps(book)
        )
    totals = {m: book.total(m, counted_only=True) for m in book.finished}
    month = request.args.get("month")
    picture = chart(totals, month, request.args.get("year"))
    month = month if month in totals else picture["points"][-1]["month"]
    by = request.args.get("by") if request.args.get("by") in GROUPINGS else "strategy"
    legend = accounts(book, month)
    listed = [r["account"] for group in legend for r in group["rows"]]
    return render_template(
        "home.html",
        month=month,
        chart=picture,
        point=next(p for p in picture["points"] if p["month"] == month),
        by=by,
        groupings=GROUPINGS,
        sits=sits(book, month, by),
        legend=legend,
        listed=len(listed),
        ticked=sum(a.counted for a in listed),
        coming=_coming(book),
        isa=_isa(book, picture),
    )


def _first_steps(book):
    """What a new person needs to do, and what they've done of it."""
    rows = [
        {"name": "Add what you own and owe", "go": "Setup", "url": url_for("setup.page"),
         "how": "Your bank accounts, savings, pensions, home and mortgage.",
         "done": bool(book.accounts)},
        {"name": "Enter today's balances", "go": "Check-in", "url": url_for("checkin.latest"),
         "how": "Type what each one is worth, then choose Finish.",
         "done": bool(book.finished)},
        {"name": "Keep a spare copy", "go": "Backups", "url": url_for("settings.page"),
         "how": "Back up, then download it to a USB stick or another device.",
         "done": bool(backups.last_copied(g.person))},
    ]  # fmt: skip
    following = next((r for r in rows if not r["done"]), None)
    return [{**r, "next": r is following} for r in rows]


@guide_bp.get("")
def page():
    return render_template("guide.html", steps=_first_steps(Book(db())))


def _coming(book, most=8):
    """Renewals, fixed rates maturing and 0% deals ending, soonest first."""
    today = money.today()
    what = lambda c: "is late" if c["day"] < today else "renews"  # noqa: E731
    rows = [
        {"day": c["day"], "text": f"{c['item'].name} {what(c)}", "price": c["price"],
         "monthly": not c["item"].yearly, "soon": c["day"] < today,
         "url": url_for("budget.renewals", bill=c["item"].id)}
        for c in mine().coming_up()
    ]  # fmt: skip
    for a in ending(book.accounts, today):
        card = a.type.page == "cards"
        rows.append(
            {"day": a.ends, "text": f"{a.name} {'0% ends' if card else 'matures'}",
             "price": abs(book.account_value(a, book.latest)), "monthly": False,
             "soon": card and (a.ends - today).days < 90,
             "url": url_for("cards.page" if card else "savings.page", account=a.id)}
        )  # fmt: skip
    return sorted(rows, key=lambda r: r["day"])[:most]


def _isa(book, picture):
    """The allowance for the year on the chart. The last year on it gives way to
    the current one, which may not have a finished month yet."""
    now = money.year_start(book.now)
    isa = Isa(db(), book, picture["year"] if picture["after"] else now)
    return isa.summary() if isa.rows else None


@bp.post("/count")
def count():
    """Tick accounts in or out of the figures on this page."""
    on = request.form.get("value") == "1"
    for account_id in request.form.getlist("account"):
        web.get(Account, account_id).counted = on
    db().commit()
    return web.back()


@bp.post("/undo")
def undo():
    web.undo()
    return web.back()


def chart(totals, month, wanted):
    """Points for one financial year, or for every month with year=all."""
    years = sorted({money.year_start(m) for m in totals})
    if wanted == "all":
        year, slots = None, list(totals)
    else:
        if month in totals:
            wanted = str(money.year_start(month))
        year = int(wanted) if wanted in map(str, years) else years[-1]
        slots = money.year_months(year)
    months = [m for m in slots if m in totals]
    values = [totals[m] for m in months]
    low, high = min(values), max(values)
    room = (high - low) or abs(high) or 1

    def x(m):
        return round(100 * slots.index(m) / max(len(slots) - 1, 1), 3)

    points = []
    for m in months:
        before = totals.get(money.add_months(m, -1))
        points.append(
            {
                "month": m,
                "value": totals[m],
                "change": None if before is None else totals[m] - before,
                "x": x(m),
                "y": round(88 - 76 * (totals[m] - low) / room, 3),
            }
        )
    line = " ".join(f"{'L' if i else 'M'}{p['x']} {p['y']}" for i, p in enumerate(points))
    if year is not None:
        marks = [(m, money.short_month(m)[:3]) for m in slots]
    else:
        count = min(5, len(slots))
        picked = {round(i * (len(slots) - 1) / max(count - 1, 1)) for i in range(count)}
        marks = [(slots[i], money.short_month(slots[i])) for i in sorted(picked)]
    labels = [{"text": text, "x": x(m)} for m, text in marks]
    return {
        "year": year,
        "name": "All" if year is None else money.year_name(year),
        "before": max((y for y in years if year and y < year), default=None),
        "after": min((y for y in years if year and y > year), default=None),
        "points": points,
        "width": round(100 / len(slots), 3),
        "line": line,
        "area": f"{line} L{points[-1]['x']} 100 L{points[0]['x']} 100 Z",
        "labels": labels,
    }


def sits(book, month, by):
    """Where the money is, split one way. Strategy keeps the order of its labels."""
    details = {}
    if by == "strategy":
        plan = Plan(db())
        details = {label.name: label.description for label in plan.labels}

        def name_of(h):
            label = plan.label(h)
            return label.name if label else UNASSIGNED
    else:
        name_of = {
            "class": lambda h: asset_class(h).name,
            "type": lambda h: h.account.type.name,
            "provider": lambda h: h.account.provider.name if h.account.provider else "No provider",
            "tax": lambda h: h.account.type.tax.name,
        }[by]
    totals = list(book.group(month, name_of).items())
    if by == "strategy":
        order = list(details)
        totals.sort(key=lambda t: order.index(t[0]) if t[0] in details else len(order))
    else:
        totals.sort(key=lambda t: (-t[1], t[0]))
    biggest = max((abs(v) for _, v in totals), default=0) or 1
    return [
        {
            "name": name,
            "detail": details.get(name, ""),
            "value": value,
            "percent": percent if value > 0 else None,
            "width": round(100 * abs(value) / biggest),
        }
        for (name, value), percent in zip(totals, money.shares(totals), strict=True)
    ]


def accounts(book, month):
    """Accounts held that month, under their asset class."""
    groups = {}
    for account in book.accounts:
        if not any(book.held(h, month) for h in account.holdings):
            continue
        cls = account.type.asset_class
        group = groups.setdefault(
            (cls.position, cls.id), {"name": cls.name, "value": 0, "rows": [], "on": False}
        )
        value = book.account_value(account, month)
        group["rows"].append({"account": account, "value": value})
        if account.counted:
            group["on"] = True
            group["value"] += value
    return [groups[key] for key in sorted(groups)]
