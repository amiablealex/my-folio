from datetime import date

import pytest
from conftest import TODAY
from sqlalchemy import select

from my_folio.budget.sums import Budget, on_day
from my_folio.models import BudgetItem, Category, ItemPrice, Pot, PotMove, Setting


@pytest.fixture
def budget(pages):
    return Lines(pages)


class Lines:
    """Shortcuts for filling in a budget through its pages."""

    def __init__(self, pages):
        self.pages = pages

    def newest(self, model):
        with self.pages.db() as s:
            return s.scalar(select(model.id).order_by(model.id.desc()).limit(1))

    def category(self, name):
        with self.pages.db() as s:
            return s.scalar(select(Category.id).where(Category.name == name))

    def pay(self, name, amount, year=2026):
        with self.pages.db() as s:
            item = s.scalar(select(BudgetItem.id).where(BudgetItem.name == name))
        self.price(item, amount, year)
        return item

    def item(self, category, name, amount, year=2026, yearly=False, due=None, kind="need"):
        self.pages.save(f"/budget/category/{self.category(category)}/item")
        item = self.newest(BudgetItem)
        self.pages.save(f"/budget/item/{item}/name", name)
        self.pages.save(f"/budget/item/{item}/kind", kind)
        if yearly:
            self.pages.save(f"/budget/item/{item}/often", "year")
        if due:
            self.pages.save(f"/budget/item/{item}/due", due)
        self.price(item, amount, year)
        return item

    def price(self, item, amount, year=2026, **kw):
        return self.pages.save(f"/budget/item/{item}/price/{year}", amount, **kw)

    def pot(self, *categories, account=None):
        self.pages.save("/budget/pot")
        pot = self.newest(Pot)
        for name in categories:
            self.pages.save(f"/budget/pot/{pot}/category", str(self.category(name)))
        if account:
            self.pages.save(f"/budget/pot/{pot}/account", str(account))
        return pot

    @property
    def now(self):
        self.session = self.pages.db()  # kept, so the rows can still be read
        b = Budget(self.session, TODAY)
        b.line = lambda name: next(i for i in b.items if i.name == name)
        return b

    def holds(self, year=2026):
        b = self.now
        return b.contents(b.pots[0], year, self.pages.book())


# ── The year's figures ───────────────────────────────────────────────────


def test_a_new_login_starts_with_empty_lines(pages, budget):
    b = budget.now
    assert [i.name for i in b.pay] == ["Salary", "Pension", "Income tax", "National Insurance"]
    assert len(b.categories) == 9 and b.take_home(2026) == 0 and not b.split(2026)
    for page in ("", "/pots", "/renewals"):
        assert pages.get(f"/budget{page}").status_code == 200


def test_the_waterfall_adds_up(budget):
    budget.pay("Salary", "3,900")
    budget.pay("Income tax", "531.50")
    budget.pay("Pension", "195")
    budget.item("Mortgage", "Mortgage", "540")
    budget.item("Subscriptions", "Cloud", "24.99", yearly=True, kind="want")
    budget.item("Long-term saving", "ISA", "600", kind="saving")
    b = budget.now
    fall = b.waterfall(2026)
    home = 12 * (390000 - 53150 - 19500)
    assert fall["home"] == home == b.take_home(2026)
    assert fall["left"] == home - 12 * 54000 - 2499 - 12 * 60000
    # Pay fills the width, take-home is where the first category starts from.
    assert fall["pay"][0]["bar"] == {"left": 0, "width": 100}
    first = fall["steps"][0]["bar"]
    assert first["left"] + first["width"] == pytest.approx(fall["home_bar"]["width"], abs=0.02)
    last = fall["steps"][-1]["bar"]
    assert last["left"] == pytest.approx(fall["left_bar"]["width"], abs=0.02)
    split = {s["kind"]: s["percent"] for s in b.split(2026)}
    assert sum(split.values()) == pytest.approx(100, abs=0.05)
    assert split["saving"] == pytest.approx(100 * 60000 * 12 / home, abs=0.01)


def test_spending_more_than_comes_in(pages, budget):
    budget.pay("Salary", "1000")
    budget.item("Mortgage", "Mortgage", "1500")
    b = budget.now
    fall, split = b.waterfall(2026), {s["kind"]: s["percent"] for s in b.split(2026)}
    assert fall["left"] == -600000 and split["left"] == 0 and split["need"] == 100
    bars = [s["bar"] for s in fall["steps"]] + [fall["left_bar"], fall["home_bar"]]
    assert all(b["left"] >= 0 and b["left"] + b["width"] <= 100.02 for b in bars)
    assert "Over budget" in pages.get("/budget").text


def test_deductions_without_any_income(pages, budget):
    budget.pay("Income tax", "100")
    fall = budget.now.waterfall(2026)
    assert fall["home"] == -120000
    assert all(0 <= p["bar"]["width"] <= 100 for p in fall["pay"])
    assert pages.get("/budget").status_code == 200


def test_a_price_carries_on_until_a_later_year_changes_it(budget):
    item = budget.item("Tech", "Phone", "20", year=2025)
    b = budget.now
    assert [b.price(b.line("Phone"), y) for y in (2024, 2025, 2026, 2027)] == [
        None,
        2000,
        2000,
        2000,
    ]
    budget.price(item, "25", 2026)
    b = budget.now
    assert [b.price(b.line("Phone"), y) for y in (2025, 2026, 2027)] == [2000, 2500, 2500]
    budget.price(item, "", 2026)
    b = budget.now
    assert b.price(b.line("Phone"), 2026) == 2000 and not b.known(b.line("Phone"), 2026)


def test_years_that_can_be_opened(pages, budget):
    assert list(budget.now.years) == [2026, 2027]
    item = budget.item("Tech", "Phone", "20", year=2024)
    assert list(budget.now.years) == [2024, 2025, 2026, 2027]
    assert "2024/25" in pages.get("/budget?year=2024").text
    assert "2026/27" in pages.get("/budget?year=1990").text
    assert "can&#39;t be changed" in budget.price(item, "5", 2028, ok=False).text.replace(
        "'", "&#39;"
    )


@pytest.mark.parametrize("typed", ["-5", "abc", "1e5"])
def test_amounts_that_are_refused(budget, typed):
    item = budget.pay("Salary", "1000")
    budget.price(item, typed, ok=False)
    assert budget.now.take_home(2026) == 1200000


def test_changing_lines(pages, budget):
    item = budget.item("Tech", "Phone", "120")
    pages.save(f"/budget/item/{item}/often", "year")
    b = budget.now
    assert b.yearly(b.line("Phone"), 2026) == 12000
    pages.save(f"/budget/item/{item}/kind", "in")  # not one of the choices
    assert budget.now.line("Phone").kind == "need"
    pay = budget.pay("Salary", "1")
    pages.save(f"/budget/item/{pay}/due", "2026-08-01", ok=False)
    for bad in ("0002-08-14", "soon", "2026-02-30"):
        pages.save(f"/budget/item/{item}/due", bad, ok=False)
    pages.save("/budget/pay/in")
    pages.save("/budget/pay/out")
    assert [i.kind for i in budget.now.pay] == ["in", "in", "out", "out", "out", "out"]
    pages.save(f"/budget/item/{item}/delete")
    assert "Phone deleted" in pages.get("/budget").text
    pages.save("/undo")
    assert budget.now.line("Phone")


def test_categories(pages, budget):
    pages.save("/budget/category")
    c = budget.newest(Category)
    pages.save(f"/budget/category/{c}/name", "Pets")
    pages.save(f"/budget/category/{c}/colour", "#AA00FF")
    pages.save(f"/budget/category/{c}/colour", "red;x:y", ok=False)
    pages.save(f"/budget/category/{c}/up")
    assert [x.name for x in budget.now.categories][-2:] == ["Pets", "Strategic spending"]
    budget.item("Pets", "Vet", "10")
    pages.save(f"/budget/category/{c}/delete")
    with pages.db() as s:
        assert not s.scalars(select(BudgetItem).where(BudgetItem.name == "Vet")).all()
        assert not s.scalars(select(ItemPrice)).all()


# ── Dates ────────────────────────────────────────────────────────────────


def test_when_things_renew(budget):
    budget.item("Tech", "Yearly", "120", yearly=True, due="2025-08-14")
    budget.item("Tech", "Winter", "120", yearly=True, due="2026-02-11")
    budget.item("Tech", "Contract", "15", due="2027-03-02")
    b = budget.now
    yearly, winter, contract = map(b.line, ("Yearly", "Winter", "Contract"))
    assert b.due(yearly, 2026) == date(2026, 8, 14) and b.due(winter, 2026) == date(2027, 2, 11)
    assert [b.due(contract, y) for y in (2025, 2026, 2027)] == [None, date(2027, 3, 2), None]
    # Today is 29 December 2026.
    nexts = [b.next_due(i).isoformat() for i in (yearly, winter, contract)]
    assert nexts == ["2027-08-14", "2027-02-11", "2027-03-02"]
    yearly.due = date(2028, 2, 29)
    assert b.next_due(yearly) == date(2028, 2, 29)
    yearly.due = date(2025, 8, 14)
    assert [(c["item"].name, c["day"].isoformat()) for c in b.coming_up()] == [
        ("Winter", "2027-02-11"),
        ("Contract", "2027-03-02"),
        ("Yearly", "2027-08-14"),
    ]


def test_a_leap_day_bill():
    assert on_day(date(2024, 2, 29), 2027) == date(2027, 2, 28)
    assert on_day(date(2024, 2, 29), 2028) == date(2028, 2, 29)


def test_renewed_at_the_expected_price(pages, budget):
    item = budget.item("Tech", "Cover", "89", year=2025, yearly=True, due="2026-01-20")
    page = pages.get("/budget/renewals").text
    assert 'title="Renewed at this price"' in page and "✓ Renewed" not in page
    pages.save(f"/budget/item/{item}/renewed/2026")
    page = pages.get("/budget/renewals").text
    assert "✓ Renewed" in page and "same" in page
    budget.price(item, "95.50")
    assert "+£6.50" in pages.get("/budget/renewals").text


def test_adding_a_renewal_date(pages, budget):
    item = budget.item("Tech", "Cover", "89", yearly=True)
    pages.save("/budget/renewal/2026", str(item))
    assert budget.now.line("Cover").due == TODAY
    pages.save(f"/budget/item/{item}/due", "")
    pages.save("/budget/renewal/2027", str(item))
    assert budget.now.line("Cover").due == date(2027, 4, 1)


# ── Pots ─────────────────────────────────────────────────────────────────


def test_a_bill_builds_up_over_the_year_before_it(budget):
    budget.item("Tech", "Cover", "365", yearly=True, due="2025-08-14")
    b = budget.now
    built = lambda *day: b.built_up(b.items, date(*day))  # noqa: E731
    assert built(2026, 8, 13) == 36400
    assert built(2026, 8, 14) == 0  # paid today
    assert built(2026, 8, 24) == 1000
    assert built(2027, 3, 31) == 36500 - 13600


def test_a_dearer_bill_next_year_builds_up_at_the_new_price(budget):
    item = budget.item("Tech", "Cover", "365", yearly=True, due="2026-04-11")
    budget.price(item, "730", 2027)
    b = budget.now
    assert b.built_up(b.items, date(2027, 4, 1)) == 71000


@pytest.fixture
def full_pot(pages, budget):
    """A pot with £320 left over from last year. £1,200 a year is undated."""
    account, h = pages.account("Yearly pot")
    budget.item("Infrequent spends", "Holidays", "1200", year=2025, yearly=True)
    budget.item("Infrequent spends", "Service", "365", year=2025, yearly=True, due="2025-09-22")
    pot = budget.pot("Infrequent spends", account=account)
    pages.balance("2026-03", h, "510")  # £190 of it is for the service
    pages.balance("2026-11", h, "889")  # £69 for the service
    pages.finish("2026-03", "2026-11")
    return pot, h


def test_what_a_pot_is_for(pages, budget, full_pot):
    old, now = budget.holds(2025), budget.holds()
    assert (old["month"], old["bills"], old["spend"], old["over"]) == (
        "2026-03",
        19000,
        32000,
        True,
    )
    assert old["saved"] is None  # nothing is known before the first check-in
    assert (now["month"], now["bills"], now["carried"]) == ("2026-11", 6900, 32000)
    assert now["spend"] == 88900 - 6900 - 32000
    assert (now["saved"], now["spent"]) == (80000, 30000)
    assert budget.holds(2027) is None
    page = pages.get("/budget/pots").text
    assert "Left over from 2025/26" in page and "To spend this year" in page


def test_moving_what_was_left_over(pages, budget, full_pot):
    pot, h = full_pot
    pages.save(f"/budget/pot/{pot}/moved")
    assert budget.holds()["carried"] == 32000 and budget.holds()["moved"] == "2026-12"
    pages.save(f"/budget/pot/{pot}/moved", ok=False)
    spend = budget.holds()["spend"]
    pages.balance("2026-12", h, "600.00")  # £320 less, £100 saved, £69 to £100 for the service
    pages.finish("2026-12")
    after = budget.holds()
    assert after["carried"] == 0 and after["moved"] is None
    assert after["spend"] == 60000 - after["bills"] and after["spend"] == spend
    pages.save(f"/budget/pot/{pot}/moved", ok=False)
    with pages.db() as s:
        assert [(m.month, m.amount) for m in s.scalars(select(PotMove))] == [("2026-12", 32000)]


def test_a_pot_that_is_short(pages, budget, full_pot):
    _, h = full_pot
    pages.balance("2026-11", h, "50")
    holds = budget.holds()
    assert (holds["bills"], holds["short"], holds["spend"], holds["carried"]) == (5000, 1900, 0, 0)
    assert "short for yearly bills" in pages.get("/budget/pots").text


def test_the_chart_of_bills_left_to_pay(budget):
    budget.item("Tech", "One", "300", yearly=True, due="2025-05-01")
    budget.item("Tech", "Two", "100", yearly=True, due="2026-02-01")
    budget.item("Tech", "Monthly", "10", due="2026-06-01")
    b = budget.now
    chart = b.bills_chart(b.items, 2026)
    assert (chart["whole"], chart["left"]) == (40000, 10000)
    assert [d["item"].name for d in chart["drops"]] == ["One", "Two"]
    assert chart["line"].startswith("M0 22.0 L") and chart["line"].endswith("L100 95.0")
    assert 74 < chart["today"] < 75
    assert b.bills_chart([], 2026) is None


def test_deleting_an_account_or_a_pot_keeps_the_budget(pages, budget, full_pot):
    pot, _ = full_pot
    with pages.db() as s:
        account = s.get(Pot, pot).account_id
    pages.save(f"/setup/account/{account}/delete")
    assert budget.now.pots[0].account_id is None
    assert "Link the account" in pages.get("/budget/pots").text
    pages.save(f"/budget/pot/{pot}/delete")
    b = budget.now
    assert not b.pots and all(c.pot_id is None for c in b.categories) and len(b.items) == 6


def test_a_pot_is_one_account_that_is_not_a_debt(pages, budget):
    pages.account("Loan", "Mortgage")
    pages.account("Shares ISA", "S&S ISA")
    account, _ = pages.account("Saver")
    budget.pot("Tech", account=account)
    budget.pot("Charity")
    page = pages.get("/budget/pots").text
    assert page.count(">Saver</option>") == 1
    assert ">Loan</option>" not in page and ">Shares ISA</option>" not in page


def test_existing_logins_get_the_starting_budget_once(pages, budget):
    from my_folio import defaults

    with pages.db() as s:
        s.query(BudgetItem).delete()
        s.query(Category).delete()
        s.delete(s.get(Setting, "budget"))
        s.commit()
        defaults.ensure(s)
        assert s.query(Category).count() == 9
        s.query(Category).delete()
        s.commit()
        defaults.ensure(s)
        assert s.query(Category).count() == 0
