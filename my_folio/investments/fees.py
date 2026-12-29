"""What investments cost a year: the platform, the funds themselves and dealing."""

from collections import defaultdict

from ..models import FeeBand, FeePlan

PERCENT = 1000  # rates are kept in thousandths of a percent
WHOLE = 100 * PERCENT

UNCHARGED = ("Cash", "Crypto")

# Checked in December 2026. Name, fund bands (up to £, %), then the rate and
# yearly cap for shares and ETFs, and anything else. £ a year.
PRESETS = {
    "hl": ("Hargreaves Lansdown", [(250_000, 0.35), (1_000_000, 0.25), (2_000_000, 0.1), (None, 0)],
           0.35, 150, {}),
    "aj-isa": ("AJ Bell ISA or dealing", [(250_000, 0.25), (500_000, 0.1), (None, 0)],
               0.25, 42, {}),
    "aj-sipp": ("AJ Bell SIPP", [(250_000, 0.25), (500_000, 0.1), (None, 0)], 0.25, 120, {}),
    "fidelity": ("Fidelity, under £250,000", [(None, 0.35)], 0.35, 90, {"whole": True}),
    "fidelity-more": ("Fidelity, £250,000 or more", [(None, 0.2)], 0.2, 90,
                      {"whole": True, "highest": 2000}),
    "halifax": ("Halifax ISA or dealing", [(None, 0)], 0, None, {"whole": True, "flat": 36}),
    "ii-core": ("interactive investor Core", [(None, 0)], 0, None, {"whole": True, "flat": 71.88}),
    "ii-plus": ("interactive investor Plus", [(None, 0)], 0, None, {"whole": True, "flat": 179.88}),
    "vanguard": ("Vanguard", [(None, 0.15)], 0.15, None,
                 {"whole": True, "lowest": 48, "highest": 375}),
    "free": ("No platform charge", [(None, 0)], 0, None, {}),
    "own": ("New plan", [(None, 0)], 0, None, {}),
}  # fmt: skip


def from_preset(key):
    name, bands, share_rate, share_cap, more = PRESETS[key]
    pence = lambda pounds: None if pounds is None else round(pounds * 100)  # noqa: E731
    return FeePlan(
        name=name,
        bands=[FeeBand(up_to=pence(up_to), rate=round(r * PERCENT)) for up_to, r in bands],
        share_rate=round(share_rate * PERCENT),
        share_cap=pence(share_cap),
        whole=more.get("whole", False),
        **{k: pence(more.get(k)) for k in ("flat", "lowest", "highest")},
    )


def is_fund(h):
    """Anything not marked is charged as a fund, which is the usual case."""
    return h.kind in (None, "Fund")


def fund_charge(bands, value):
    """Each band's rate applies only to the part of the value inside it."""
    total = below = 0
    for band in bands:
        top = value if band.up_to is None else min(value, band.up_to)
        total += max(0, top - below) * band.rate / WHOLE
        below = max(below, top)
    return total


def platform(plan, holdings):
    """A plan's yearly charge for (id, is a fund, pence) rows, shared between
    them. Also says whether a limit was reached. Not rounded."""
    funds = sum(v for _, fund, v in holdings if fund)
    shares = sum(v for _, fund, v in holdings if not fund)
    if funds + shares <= 0:
        return {}, False
    on_funds, on_shares = fund_charge(plan.bands, funds), shares * plan.share_rate / WHOLE
    limited = False
    if plan.share_cap is not None and on_shares > plan.share_cap:
        on_shares, limited = plan.share_cap, True
    worked_out = charge = on_funds + on_shares
    if plan.lowest is not None:
        charge = max(charge, plan.lowest)
    if plan.highest is not None and charge > plan.highest:
        charge, limited = plan.highest, True
    out = {}
    for key, fund, value in holdings:
        size = value / (funds + shares)
        own = value * (on_funds / funds if fund else on_shares / shares) if value else 0
        part = charge * own / worked_out if worked_out else charge * size
        out[key] = part + (plan.flat or 0) * size
    return out, limited


class Fees:
    """Worked out on everything held, then shown for the holdings asked for."""

    def __init__(self, book, month, held, shown):
        self.value = {h.id: max(0, book.value(h, month)) for h in held}
        groups = defaultdict(list)
        for h in held:
            plan = h.account.fee_plan
            if plan and h.kind not in UNCHARGED:
                groups[plan, None if plan.whole else h.account_id].append(h)
        self.platform, self.limited = defaultdict(int), set()
        for (plan, _), mine in groups.items():
            parts, limited = platform(plan, [(h.id, is_fund(h), self.value[h.id]) for h in mine])
            self.platform.update({k: round(v) for k, v in parts.items()})
            if limited:
                self.limited |= {h.account_id for h in mine}
        self.shown = shown

    def own(self, h):
        """The fund's own charge, which comes out of its price."""
        return round(self.value[h.id] * (h.fee or 0) / WHOLE)

    @property
    def rows(self):
        accounts = {}
        for h in self.shown:
            row = accounts.setdefault(
                h.account_id,
                {"account": h.account, "value": 0, "platform": 0, "funds": 0,
                 "dealing": h.account.dealing or 0, "limited": h.account_id in self.limited,
                 "parts": []},
            )  # fmt: skip
            if h.kind not in UNCHARGED:
                row["parts"].append(self.part(h))
            row["value"] += self.value[h.id]
            row["platform"] += self.platform[h.id]
            row["funds"] += self.own(h)
        for row in accounts.values():
            total = row["platform"] + row["funds"] + row["dealing"]
            row["total"], row["rate"] = total, rate(total, row["value"])
        return list(accounts.values())

    def summary(self):
        rows = self.rows
        out = {k: sum(r[k] for r in rows) for k in ("value", "platform", "funds", "dealing")}
        out["total"] = out["platform"] + out["funds"] + out["dealing"]
        return {**out, "rate": rate(out["total"], out["value"]), "rows": rows}

    def part(self, h):
        """What one holding costs: its own charge and its share of the platform's."""
        value, charge, own = self.value[h.id], self.platform[h.id], self.own(h)
        return {"h": h, "value": value, "platform": charge, "funds": own,
                "total": charge + own, "rate": rate(charge + own, value)}  # fmt: skip

    def dearest(self):
        """Every cost in one list, the biggest first. Adds up to the total."""
        parts = [p for row in self.rows for p in row["parts"]]
        dealing = [
            {"account": row["account"], "total": row["dealing"]}
            for row in self.rows
            if row["dealing"]
        ]
        return sorted(parts + dealing, key=lambda p: -p["total"])


def rate(cost, value):
    """A yearly cost as a percentage of the value."""
    return 100 * cost / value if value else 0
