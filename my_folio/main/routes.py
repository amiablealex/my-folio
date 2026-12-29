from flask import Blueprint, render_template, request
from sqlalchemy import select

from .. import money
from ..db import db
from ..models import Account, AccountType, Balance, Checkin, Provider

bp = Blueprint("main", __name__)

BY = {
    "type": ("Account", AccountType.name),
    "provider": ("Provider", Provider.name),
    "tax": ("Tax", AccountType.tax),
}


@bp.get("/")
def home():
    rows = (
        db()
        .execute(
            select(Balance.month, Balance.pence, Account.share_bp)
            .join(Account, Account.id == Balance.account_id)
            .join(Checkin, Checkin.month == Balance.month)
            .where(Checkin.finished)
        )
        .all()
    )
    totals = money.net_worth(rows)
    if not totals:
        return render_template("home.html", month=None)
    month = request.args.get("month")
    picture = chart(totals, month, request.args.get("year"))
    month = month if month in totals else picture["points"][-1]["month"]
    by = request.args.get("by") if request.args.get("by") in BY else "type"
    return render_template(
        "home.html",
        month=month,
        chart=picture,
        point=next(p for p in picture["points"] if p["month"] == month),
        by=by,
        groupings=BY,
        sits=sits(month, BY[by][1]),
        accounts=accounts(month),
    )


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


def _balances(month, *columns):
    return (
        db()
        .execute(
            select(*columns, Balance.pence, Account.share_bp)
            .join(Account, Account.id == Balance.account_id)
            .join(AccountType, AccountType.id == Account.type_id)
            .join(Provider, Provider.id == Account.provider_id)
            .where(Balance.month == month)
            .order_by(AccountType.position, Account.position)
        )
        .all()
    )


def sits(month, column):
    totals = money.group(_balances(month, column))
    biggest = max((abs(v) for _, v in totals), default=0) or 1
    return [
        {
            "name": n,
            "value": v,
            "percent": p if v > 0 else None,
            "width": round(100 * abs(v) / biggest),
        }
        for (n, v), p in zip(totals, money.shares(totals), strict=True)
    ]


def accounts(month):
    """Accounts under their type, in the order set for them."""
    grouped = {}
    for type_name, name, provider, pence, share_bp in _balances(
        month, AccountType.name, Account.name, Provider.name
    ):
        mine = money.my_share(pence, share_bp)
        entry = grouped.setdefault(type_name, {"name": type_name, "value": 0, "rows": []})
        entry["value"] += mine
        entry["rows"].append({"name": name, "provider": provider, "value": mine})
    return list(grouped.values())
