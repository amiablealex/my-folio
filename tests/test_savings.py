from datetime import date

import pytest
from sqlalchemy import select
from test_investments import at

from my_folio.demo import fill
from my_folio.models import Account, AccountType, Rate, Setting
from my_folio.savings.sums import Cards, Savings, running, time_left

SAVER = "Easy-access savings"


class Saver:
    """Shortcuts for savings and cards. Today is 29 December 2026."""

    def __init__(self, pages):
        self.pages = pages

    def account(self, name, worth, kind=SAVER, rate=None, month="2026-04", **more):
        a, h = self.pages.account(name, kind)
        self.pages.balance(month, h, worth)
        if rate is not None:
            self.rate(a, rate)
        for field, value in more.items():
            self.set(a, field, value)
        return a

    def rate(self, a, value, year=2026, **kw):
        return self.pages.save(f"/savings/{a}/rate/{year}", str(value), **kw)

    def set(self, a, field, value, **kw):
        return self.pages.save(f"/savings/{a}/{field}", str(value), **kw)

    @property
    def now(self):
        return Savings(self.pages.db(), self.pages.book())

    def interest(self, name, year=2026):
        rows = self.now.year(year)["rows"]
        return next(r["interest"] for r in rows if r["account"].name == name)

    @property
    def cards(self):
        return Cards(self.now)


@pytest.fixture
def saver(pages):
    return Saver(pages)


# ── Interest ─────────────────────────────────────────────────────────────


def test_a_year_of_interest(pages, saver):
    saver.account("Pot", "10000", rate="4.8")
    year = saver.now.year(2026)
    assert year["total"] == 48000 and year["rows"][0]["interest"] == 48000
    # Eight whole months, and 29 of December's 31 days.
    assert year["so_far"] == round(8 * 4000 + 4000 * 29 / 31)
    assert year["chart"]["months"][-1]["total"] == 48000


def test_interest_follows_the_balance(pages, saver):
    a = saver.account("Pot", "1200", rate="10")
    with pages.db() as s:
        h = s.get(Account, a).holdings[0].id
    pages.balance("2026-10", h, "2400")
    assert saver.interest("Pot") == 6 * 1000 + 6 * 2000  # £10 a month, then £20


def test_only_my_share_counts(pages, saver):
    a = saver.account("Joint", "10000", rate="4.8")
    pages.save(f"/setup/account/{a}/share", "50")
    assert saver.interest("Joint") == 24000


def test_a_new_rate_leaves_earlier_months_alone(pages, saver, monkeypatch):
    a = saver.account("Pot", "12000", rate="5")
    at(monkeypatch, 2027, 2)
    saver.rate(a, "2")
    # April to January at 5%, February and March at 2%.
    assert saver.interest("Pot") == 10 * 5000 + 2 * 2000
    now = saver.now
    assert [now.rate(now.accounts[0], m) for m in ("2026-04", "2027-01", "2027-02")] == [
        500, 500, 200,
    ]  # fmt: skip
    saver.rate(a, "3")  # the same month, so it replaces the last one
    assert saver.interest("Pot") == 10 * 5000 + 2 * 3000


def test_a_fixed_rate_stops_when_it_matures(pages, saver):
    a = saver.account("Fix", "12000", "Fixed savings", rate="5", ends="2027-01-16")
    january = round(5000 * 15 / 31)
    assert saver.interest("Fix") == 9 * 5000 + january
    saver.set(a, "after", "1")
    assert saver.interest("Fix") == round(9 * 5000 + 5000 * 15 / 31 + 1000 * 16 / 31 + 2 * 1000)
    now = saver.now
    fix = now.accounts[0]
    assert now.rate_on(fix, date(2027, 1, 15)) == 500 and now.rate_on(fix, fix.ends) == 100
    assert saver.interest("Fix", 2027) == 12000
    saver.set(a, "ends", "")
    assert saver.interest("Fix") == 60000


def test_the_years_run_to_next_year(pages, saver):
    saver.account("Pot", "100", month="2025-05", rate="1")
    assert list(saver.now.years) == [2025, 2026, 2027]
    last = saver.now.year(2025)
    assert last["so_far"] is None and last["rows"][0]["interest"] == round(11 * 100 / 12)
    page = pages.get("/savings?year=2025").text
    assert "Total" in page and "So far" not in page
    assert "By end of March" in pages.get("/savings?year=1999").text


def test_a_closed_account_only_counts_until_then(pages, saver):
    a = saver.account("Pot", "12000", rate="5")
    pages.finish("2026-04")
    with pages.db() as s:
        h = s.get(Account, a).holdings[0].id
    pages.save(f"/check-in/2026-10/sold/{h}")
    assert saver.interest("Pot") == 6 * 5000
    assert saver.now.year(2027)["rows"] == []


def test_which_accounts_show(pages, saver):
    saver.account("Saver", "100")
    current = saver.account("Everyday", "100", "Current account")
    saver.account("Bonds", "100", "Premium Bonds")
    saver.account("House", "100", "Property")
    now = saver.now
    assert [a.name for a in now.accounts] == ["Saver", "Bonds"]
    assert [a.name for a in now.others] == ["Everyday"]
    pages.save("/savings/add", str(current))
    saver.rate(current, "2")
    pages.save("/savings/add", str(current))  # already there, so the rate stays
    assert saver.now.year(2026)["rows"][-1]["rate"] == 200
    pages.save(f"/savings/{current}/remove")
    assert [a.name for a in saver.now.accounts] == ["Saver", "Bonds"]
    pages.save("/undo")
    assert len(saver.now.accounts) == 3


def test_interest_by_tax(pages, saver):
    saver.account("Saver", "1200", rate="10")
    assert saver.now.year(2026)["tax"] == []  # only one kind, so nothing to split
    saver.account("ISA", "2400", "Cash ISA", rate="10")
    assert saver.now.year(2026)["tax"] == [("Tax-free", 24000), ("Taxable", 12000)]


def test_more_than_five_accounts_still_add_up(pages, saver):
    for i in range(7):
        saver.account(f"Pot {i}", "1200", rate="10")
    year = saver.now.year(2026)
    assert year["total"] == 7 * 12000 and len(year["chart"]["paths"]) == 6
    assert year["rows"][5]["colour"] == year["rows"][6]["colour"]
    assert running([1, 2, 3]) == [0, 1, 3, 6]


def test_wrong_figures_are_refused(pages, saver):
    a = saver.account("Pot", "100")
    for value in ("-1", "101", "lots"):
        saver.rate(a, value, ok=False)
    saver.rate(a, "3", year=2031, ok=False)
    for value in ("tomorrow", "1999-01-01"):
        saver.set(a, "ends", value, ok=False)
    saver.set(a, "after", "101", ok=False)
    pages.save(f"/cards/{a}/limit", "-1", ok=False)
    with pages.db() as s:
        assert not s.scalars(select(Rate)).all()


# ── 0% cards ─────────────────────────────────────────────────────────────


def test_debt_matched_by_savings(pages, saver):
    a = saver.account("Pot", "6000", rate="4")
    b = saver.account("Better", "2000", rate="6")
    saver.account("Card", "5000", "0% card", ends="2027-12-29")
    saver.account("Other card", "1000", "0% card")
    pages.finish("2026-04")
    cards = saver.cards
    assert (cards.debt, cards.saved, cards.spare, cards.earns) == (600000, 0, -600000, 0)
    assert "unmatched" in pages.get("/cards").text
    saver.set(a, "matched", 1)
    saver.set(b, "matched", 1)
    cards = saver.cards
    assert (cards.saved, cards.spare, cards.rate) == (800000, 200000, 450)
    assert cards.earns == 27000  # 4.5% on the £6,000 owed, not on all £8,000
    card, other = cards.rows
    assert card["earns"] == 22500 and card["left"] == "12 months"  # a year of its share
    assert other["earns"] == 0 and other["left"] == ""
    assert "✓" in pages.get("/cards").text


def test_only_matched_savings_up_to_the_debt_earn(pages, saver):
    saver.account("Pot", "1000", rate="5", matched=1)
    saver.account("Card", "4000", "0% card")
    pages.finish("2026-04")
    assert saver.cards.earns == 5000 and saver.cards.spare == -300000


def test_savings_tied_up_past_a_0_percent_end(pages, saver):
    saver.account("Fix", "1000", "Fixed savings", rate="5", ends="2027-06-01", matched=1)
    saver.account("Card", "500", "0% card", ends="2027-03-01")
    pages.finish("2026-04")
    cards = saver.cards
    assert cards.savings[0]["locked"] and cards.rows[0]["soon"]
    with pages.db() as s:
        a = s.scalar(select(Account.id).where(Account.name == "Fix"))
    saver.set(a, "ends", "2027-02-01")
    assert not saver.cards.savings[0]["locked"]


def test_a_card_whose_deal_has_ended(pages, saver):
    saver.account("Card", "500", "0% card", ends="2026-12-01")
    pages.finish("2026-04")
    row = saver.cards.rows[0]
    assert row["left"] == "Ended" and row["soon"] and row["earns"] == 0
    assert [time_left(d) for d in (1, 59, 61, 365)] == ["1 day", "59 days", "2 months", "12 months"]


def test_adding_a_card(pages, saver):
    pages.save("/cards/card")
    with pages.db() as s:
        card = s.scalar(select(Account).where(Account.name == "New card"))
        assert card.type.name == "0% card" and len(card.holdings) == 1
        a = card.id
    pages.save(f"/cards/{a}/limit", "4,000")
    assert 'value="4,000"' in pages.get(f"/cards?account={a}").text
    assert "£4,000" in pages.get("/cards").text
    pages.save(f"/cards/{a}/limit", "")
    with pages.db() as s:
        assert s.get(Account, a).card_limit is None
        for t in s.scalars(select(AccountType)):
            t.page = None
        s.commit()
    pages.save("/cards/card", ok=False)


# ── Elsewhere ────────────────────────────────────────────────────────────


def test_coming_up_on_net_worth(pages, saver):
    saver.account("Fix", "1000", "Fixed savings", ends="2027-06-01")
    saver.account("Card", "500", "0% card", ends="2027-03-01")
    saver.account("Later", "1000", "Fixed savings", ends="2028-06-01")
    pages.finish("2026-04")
    page = pages.get("/").text
    card, fix = page.index("Card 0% ends"), page.index("Fix matures")
    assert card < fix and "£500" in page[card:fix] and "Later matures" not in page


def test_the_demo_pages(pages):
    with pages.db() as s:
        fill(s)
    for year in (2025, 2026, 2027):
        assert "Rainy day" in pages.get(f"/savings?year={year}").text
    assert "Purchase card" in pages.get("/cards").text


def test_an_older_login_has_its_types_sorted(pages):
    with pages.db() as s:  # as it was before
        s.delete(s.get(Setting, "savings"))
        for t in s.scalars(select(AccountType)):
            t.page = None
        s.commit()
    pages.save("/sign-out")
    pages.sign_in()
    with pages.db() as s:
        found = {t.name: t.page for t in s.scalars(select(AccountType)) if t.page}
    assert found == {
        SAVER: "savings",
        "Fixed savings": "savings",
        "Premium Bonds": "savings",
        "Cash ISA": "savings",
        "0% card": "cards",
    }
