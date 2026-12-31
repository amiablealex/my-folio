from datetime import date

import pytest
from conftest import TODAY
from sqlalchemy import select

from my_folio import money
from my_folio.budget.sums import LABEL, Budget, next_after, price_year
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
        self.pages.save("/budget/item", name=name, kind=kind, amount=amount, year=year,
                        often="year" if yearly else "month",
                        category=self.category(category))  # fmt: skip
        item = self.newest(BudgetItem)
        if due:
            self.pages.save(f"/budget/item/{item}/due", due)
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
    assert "can&#39;t be changed" in budget.price(item, "5", 2029, ok=False).text.replace(
        "'", "&#39;"
    )
    budget.price(item, "5", 2028)  # next year's page has the year after it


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
    pages.save("/budget/item", name="New income", kind="in", amount="0")
    pages.save("/budget/item", name="New deduction", kind="out", amount="0")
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
    nexts = [i.due.isoformat() for i in (yearly, winter, contract)]
    assert nexts == ["2027-08-14", "2027-02-11", "2027-03-02"]
    assert [(c["item"].name, c["day"].isoformat()) for c in b.coming_up()] == [
        ("Winter", "2027-02-11"),
        ("Contract", "2027-03-02"),
        ("Yearly", "2027-08-14"),
    ]


def test_a_leap_day_bill():
    assert money.on_day(date(2024, 2, 29), 2027) == date(2027, 2, 28)
    assert money.on_day(date(2024, 2, 29), 2028) == date(2028, 2, 29)
    assert next_after(date(2024, 2, 29), TODAY) == date(2027, 2, 28)


def groups(budget):
    """The names in each part of the renewals list, and the rows by name."""
    found = budget.now.to_renew()
    rows = {r["item"].name: r for rows in found.values() for r in rows}
    return {name: [r["item"].name for r in rows] for name, rows in found.items() if rows}, rows


def passes(pages, item, due):
    """Its date has gone by without a tick."""
    with pages.db() as s:
        s.get(BudgetItem, item).due = date.fromisoformat(due)
        s.commit()


def test_renewals_are_listed_by_what_there_is_to_do(pages, budget):
    late = budget.item("Tech", "Late", "10", yearly=True, due="2027-12-20")
    budget.item("Tech", "Later", "10", yearly=True, due="2025-08-14")
    budget.item("Tech", "Sixty", "10", yearly=True, due="2027-02-27")
    budget.item("Tech", "Sixty-one", "10", due="2027-02-28")
    budget.item("Tech", "Today", "10", yearly=True, due="2026-12-29")
    budget.item("Tech", "Ended", "10", due="2026-12-28")
    passes(pages, late, "2026-12-20")
    names, rows = groups(budget)
    assert names == {
        "Overdue": ["Later", "Late", "Ended"],  # nothing says August's was paid
        "Soon": ["Today", "Sixty"],
        "Later": ["Sixty-one"],
    }
    assert rows["Late"]["days"] == -9
    page = pages.get("/budget/renewals").text
    assert "9 days late" in page and "1 day late" in page and ">today<" in page
    coming = [c["item"].name for c in budget.now.coming_up()]
    assert coming == ["Late", "Ended", "Today", "Sixty", "Sixty-one", "Later"]


def test_paying_a_yearly_bill_and_changing_your_mind(pages, budget):
    item = budget.item("Tech", "Cover", "89", year=2025, yearly=True, due="2027-01-20")
    page = pages.get(f"/budget/renewals?bill={item}&pay=2026").text
    assert 'value="2028-01-20"' in page and 'value="89"' in page  # what is likely is filled in
    assert groups(budget)[0] == {"Soon": ["Cover"]}  # and nothing happens until it's saved
    pages.pay(item, "95.50")
    names, rows = groups(budget)
    assert names == {"Done": ["Cover"]} and rows["Cover"]["record"].paid == TODAY
    b = budget.now
    line = b.line("Cover")
    assert line.due == date(2028, 1, 20)
    assert [b.price(line, y) for y in (2025, 2026, 2027)] == [8900, 9550, 9550]
    assert "✓ 29 Dec" in pages.get("/budget/renewals").text

    pages.save(f"/budget/item/{item}/unpaid/2026")
    assert groups(budget)[0] == {"Soon": ["Cover"]}
    b = budget.now
    assert b.line("Cover").due == date(2027, 1, 20) and b.price(b.line("Cover"), 2026) == 9550
    pages.save(f"/budget/item/{item}/unpaid/2026", ok=False)  # nothing left to change


def test_the_same_price_is_not_saved_again(pages, budget):
    item = budget.item("Tech", "Cover", "89", yearly=True, due="2027-01-20")
    pages.pay(item, "89", next="2028-02-03")
    with pages.db() as s:
        assert [p.year for p in s.scalars(select(ItemPrice))] == [2026]
    assert budget.now.line("Cover").due == date(2028, 2, 3)
    pages.save("/undo")
    assert groups(budget)[0] == {"Soon": ["Cover"]}


def test_a_year_it_is_not_due(pages, budget):
    item = budget.item("Tech", "Cover", "89", yearly=True, due="2027-01-20")
    pages.pay(item, "", skip="1")
    b = budget.now
    line = b.line("Cover")
    assert (b.price(line, 2026), b.price(line, 2027)) == (0, 8900)
    assert line.due == date(2028, 1, 20) and groups(budget)[0] == {"Done": ["Cover"]}
    pages.save(f"/budget/item/{item}/unpaid/2026")
    b = budget.now
    assert b.price(b.line("Cover"), 2026) in (None, 8900)


def test_what_paying_refuses(pages, budget):
    item = budget.item("Tech", "Cover", "89", yearly=True, due="2027-01-20")
    undated = budget.item("Tech", "Other", "10", yearly=True)
    for amount, more in (("", {}), ("-5", {}), ("abc", {}), ("89", {"next": "2027-01-20"})):
        pages.save(f"/budget/item/{item}/pay", ok=False, amount=amount, **more)
    pages.save(f"/budget/item/{undated}/pay", ok=False, amount="10")
    assert groups(budget)[0] == {"Soon": ["Cover"]}


def test_a_yearly_date_never_jumps_over_an_unpaid_year(pages, budget):
    """Typed as a year too late, or saved like that by an earlier version."""
    item = budget.item("Tech", "Cover", "89", yearly=True, due="2027-12-31")
    pages.get("/budget/renewals")
    assert budget.now.line("Cover").due == date(2026, 12, 31)
    assert groups(budget)[0] == {"Soon": ["Cover"]}
    passed = budget.item("Tech", "Past", "10", yearly=True, due="2027-12-20")
    pages.get("/budget/renewals")
    assert budget.now.line("Past").due == date(2027, 12, 20)  # this year's has gone by
    pages.pay(item, "89", next="2027-12-31")
    pages.get("/budget/renewals")
    assert budget.now.line("Cover").due == date(2027, 12, 31)
    assert passed


def test_changing_the_day_or_month_of_a_yearly_bill(pages, budget):
    item = budget.item("Tech", "Cover", "89", yearly=True, due="2027-01-31")
    pages.save(f"/budget/item/{item}/month", "2")
    assert budget.now.line("Cover").due == date(2027, 2, 28)
    pages.save(f"/budget/item/{item}/day", "10")
    pages.save(f"/budget/item/{item}/month", "11")
    assert budget.now.line("Cover").due == date(2027, 11, 10)
    for field, value in (("day", "32"), ("day", ""), ("month", "13")):
        pages.save(f"/budget/item/{item}/{field}", value, ok=False)


def test_every_line_opens_the_same_card(pages, budget):
    dated = budget.item("Tech", "Cover", "89", yearly=True, due="2027-01-20")
    salary = budget.pay("Salary", "2000")
    tech = budget.category("Tech")
    page = pages.get(f"/budget?open={tech}").text
    assert f'href="/budget?open={tech}&amp;bill={dated}"' in page and "data-save" not in page
    for path in (f"/budget?open={tech}&bill={dated}", f"/budget/renewals?bill={dated}"):
        card = pages.get(path).text.split("<dialog")[1]
        assert f'id="price-2026-{dated}"' in card and f'id="price-2027-{dated}"' in card
        assert f'id="kind-{dated}"' in card and "20 Jan 2027" in card
    card = pages.get(f"/budget?bill={salary}").text.split("<dialog")[1]
    assert f'id="price-2027-{salary}"' in card and "Shared with" not in card
    assert "<dialog" not in pages.get("/budget?bill=999").text
    # From next year's page, the prices go one year further.
    assert f'id="price-2028-{dated}"' in pages.get(f"/budget?year=2027&bill={dated}").text


def test_typing_a_price_ticks_nothing(pages, budget):
    item = budget.item("Tech", "Cover", "89", year=2025, yearly=True, due="2027-01-20")
    budget.price(item, "95.50")
    assert groups(budget)[0] == {"Soon": ["Cover"]}
    assert "Mark as paid" in pages.get("/budget/renewals").text


def test_a_done_bill_comes_back_when_it_is_nearly_due_again(pages, budget):
    item = budget.item("Tech", "Cover", "89", yearly=True, due="2027-01-20")
    pages.pay(item, "89")
    s = pages.db()
    at = lambda *day: [n for n, r in Budget(s, date(*day)).to_renew().items() if r]  # noqa: E731
    assert at(2027, 3, 31) == ["Done"]
    assert at(2027, 4, 1) == ["Later"]  # a new financial year starts it again
    assert at(2027, 11, 20) == ["Later"]
    assert at(2027, 11, 21) == ["Soon"]
    assert at(2028, 1, 21) == ["Overdue"]
    assert at(2028, 4, 2) == ["Overdue", "Later"]  # last year's is still to be paid


def test_a_renewed_contract_asks_for_its_new_end_date(pages, budget):
    item = budget.item("Tech", "Broadband", "31", due="2027-01-28")
    pages.pay(item, "34")
    pages.save(f"/budget/item/{item}/pay", ok=False, amount="34")  # once is enough
    names, rows = groups(budget)
    assert names == {"Done": ["Broadband"]} and rows["Broadband"]["waiting"]
    assert "no new end date" in pages.get("/budget/renewals").text
    assert not budget.now.coming_up()
    pages.save(f"/budget/item/{item}/due", "2028-07-28")
    names, rows = groups(budget)
    assert names == {"Done": ["Broadband"]} and not rows["Broadband"]["waiting"]
    b = budget.now
    line = b.line("Broadband")
    assert (b.price(line, 2026), b.price(line, 2027)) == (3100, 3400)
    pages.save(f"/budget/item/{item}/unpaid/2026")
    assert groups(budget)[0] == {"Soon": ["Broadband"]}
    assert budget.now.line("Broadband").due == date(2027, 1, 28)
    pages.pay(item, "34", next="2028-07-28")
    assert budget.now.line("Broadband").due == date(2028, 7, 28)


def test_the_year_a_new_price_counts_in(pages, budget):
    yearly = BudgetItem(yearly=True)
    contract = BudgetItem(yearly=False)
    assert price_year(yearly, date(2027, 1, 20)) == 2026
    assert price_year(contract, date(2027, 1, 28)) == 2027
    assert [price_year(contract, date(2027, m, 1)) for m in (4, 9, 10)] == [2027, 2027, 2028]
    # A price typed on the list is the one Monthly uses for that year.
    item = budget.item("Tech", "Broadband", "31", due="2027-01-28")
    budget.price(item, "34", groups(budget)[1]["Broadband"]["costs"])
    b = budget.now
    line = b.line("Broadband")
    assert (b.price(line, 2026), b.price(line, 2027)) == (3100, 3400)


def test_adding_and_removing_a_renewal_date(pages, budget):
    item = budget.item("Tech", "Cover", "89", yearly=True)
    pages.save("/budget/renewal", str(item))
    assert budget.now.line("Cover").due is None  # not until one is chosen
    pages.save(f"/budget/item/{item}/day", "5", ok=False)
    pages.save(f"/budget/item/{item}/month", "2")
    pages.save(f"/budget/item/{item}/day", "31")
    assert budget.now.line("Cover").due == date(2027, 2, 28)
    pages.save(f"/budget/item/{item}/month", "")
    assert budget.now.line("Cover").due is None and groups(budget)[0] == {}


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


def test_a_bill_already_dated_for_next_year(pages, budget):
    """Paid this October and dated next October, with nothing recorded for this year."""
    item = budget.item("Tech", "MOT", "55", yearly=True, due="2027-10-27")
    names, rows = groups(budget)
    assert names == {"Overdue": ["MOT"]} and rows["MOT"]["due"] == date(2026, 10, 27)
    card = pages.get(f"/budget/renewals?bill={item}&pay=2026").text
    assert 'name="paid" value="2026-10-27"' in card and 'name="next" value="2027-10-27"' in card
    pages.pay(item, "55", year=2026, paid="2026-10-20", next="2027-10-27")
    names, rows = groups(budget)
    assert names == {"Done": ["MOT"]} and rows["MOT"]["record"].paid == date(2026, 10, 20)
    page = pages.get("/budget/renewals").text
    assert "✓ 20 Oct" in page and "1 of 1 done" in page
    # Next year it is waiting again.
    later = budget.now.to_renew(2027)
    assert [r["due"] for r in later["Later"]] == [date(2027, 10, 27)] and not later["Done"]
    assert "0 of 1 done" in pages.get("/budget/renewals?year=2027").text


def test_the_day_it_was_paid(pages, budget):
    item = budget.item("Tech", "Cover", "89", yearly=True, due="2026-12-20")
    pages.pay(item, "89", year=2026, paid="2026-12-30", ok=False)  # tomorrow
    pages.pay(item, "89", year=2026, next="2027-03-31", ok=False)  # still this financial year
    pages.pay(item, "89", year=2026, paid="2026-12-18")
    paid = lambda: groups(budget)[1]["Cover"]["record"].paid  # noqa: E731
    assert paid() == date(2026, 12, 18)
    pages.pay(item, "89", year=2026, ok=False)  # once is enough
    pages.save(f"/budget/item/{item}/paid/2026", "2026-12-15")
    assert paid() == date(2026, 12, 15)
    pages.save(f"/budget/item/{item}/paid/2026", "2027-01-15", ok=False)
    # An earlier year is added without moving its date.
    pages.pay(item, "80", year=2025, paid="2025-12-19")
    b = budget.now
    assert b.line("Cover").due == date(2027, 12, 20)
    assert [b.price(b.line("Cover"), y) for y in (2025, 2026)] == [8000, 8900]
    assert [r.year for r in b.records[item]] == [2025, 2026]
    pages.save(f"/budget/item/{item}/unpaid/2025")
    assert budget.now.line("Cover").due == date(2027, 12, 20)


def test_all_the_past_ones_at_once(pages, budget):
    for n in range(3):
        budget.item("Tech", f"Past {n}", "10", yearly=True, due=f"2027-0{n + 5}-10")
    budget.item("Tech", "Soon", "10", yearly=True, due="2027-01-10")
    assert "Mark 3 overdue as paid" in pages.get("/budget/renewals").text
    pages.save("/budget/renewals/missed")
    names, rows = groups(budget)
    assert names == {"Soon": ["Soon"], "Done": ["Past 2", "Past 1", "Past 0"]}
    assert rows["Past 0"]["record"].paid == date(2026, 5, 10)
    assert budget.now.line("Past 0").due == date(2027, 5, 10)
    pages.save("/budget/renewals/missed", ok=False)
    pages.save("/undo")
    assert len(groups(budget)[0]["Overdue"]) == 3


def test_a_renewal_that_moves_across_the_year_end(pages, budget):
    item = budget.item("Tech", "Cover", "89", yearly=True, due="2027-03-28")
    pages.pay(item, "89", next="2028-04-03")
    b = budget.now
    assert b.line("Cover").due == date(2028, 4, 3)
    # The one in April 2027 would be days after the last, so that year has none.
    assert not any(b.to_renew(2027).values()) and not b.renewals(2027)
    assert not any(Budget(pages.db(), date(2027, 5, 1)).to_renew().values())


def test_past_years_only_show_what_is_known(pages, budget):
    budget.item("Tech", "Cover", "89", year=2025, yearly=True, due="2027-01-20")
    b = budget.now
    assert [r["item"].name for r in b.to_renew(2025)["Unrecorded"]] == ["Cover"]
    assert not any(b.to_renew(2024).values())
    assert "not recorded" in pages.get("/budget/renewals?year=2025").text


def test_cards_for_a_category_and_a_pot(pages, budget):
    tech, pot = budget.category("Tech"), budget.pot("Tech")
    card = pages.get(f"/budget?category={tech}").text.split("<dialog")[1]
    assert f'id="colour-{tech}"' in card and "Move up" in card
    card = pages.get(f"/budget/pots?pot={pot}").text.split("<dialog")[1]
    assert f'id="account-{pot}"' in card and ">Tech<" in card
    # The way back keeps the rest of the address, and nothing else gets into it.
    card = pages.get(f"/budget?category={tech}&open={tech}&_scheme=x&endpoint=y").text
    assert f'data-shut href="/budget?open={tech}&amp;_scheme=x&amp;endpoint=y"' in card


def test_names_on_the_chart_never_overlap(budget):
    for n in range(14):
        month = n % 12 + 1
        budget.item("Tech", f"Bill {n}", str(20 + 7 * n), yearly=True, due=f"2026-{month:02}-15")
    b = budget.now
    boxes = []
    for d in b.bills_chart(b.items, 2026)["drops"]:
        if label := d["label"]:
            left = label["x"] if label["right"] else 100 - label["x"] - LABEL[0]
            boxes.append((left, label["top"] - LABEL[1]))
    assert len(boxes) > 3 and all(x >= 0 and y >= 0 for x, y in boxes)
    for i, (x, y) in enumerate(boxes):
        for u, v in boxes[:i]:
            assert abs(x - u) >= LABEL[0] or abs(y - v) >= LABEL[1]


def test_the_chart_of_bills_left_to_pay(budget):
    budget.item("Tech", "One", "300", yearly=True, due="2025-05-01")
    budget.item("Tech", "Two", "100", yearly=True, due="2026-02-01")
    budget.item("Tech", "Monthly", "10", due="2026-06-01")
    b = budget.now
    chart = b.bills_chart(b.items, 2026)
    assert (chart["whole"], chart["left"]) == (40000, 10000)
    assert [d["item"].name for d in chart["drops"]] == ["One", "Two"]
    assert chart["line"].startswith("M0 33.0 L") and chart["line"].endswith("L100 95.0")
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
    other = budget.newest(Pot)
    assert ">Saver</option>" not in pages.get(f"/budget/pots?pot={other}").text  # it is taken
    page = pages.get(f"/budget/pots?pot={other - 1}").text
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


def test_adding_a_bill_in_one_go(pages, budget):
    """Everything is asked for before it is added, so none is left half filled in."""
    before = len(budget.now.items)
    form = pages.get("/budget/renewals?add=bill").text.split("<dialog")[1]
    assert "Add a bill" in form and "Shared with" not in form
    bad = (
        {"name": "", "amount": "9"},
        {"name": "Vet", "amount": ""},
        {"name": "Vet", "amount": "-9"},
        {"name": "Vet", "amount": "9", "due": "soon"},
        {"name": "Vet", "amount": "9", "kind": "treat"},
        {"name": "Vet", "amount": "9", "category": "99"},
        {"name": "Vet", "amount": "9", "share": "1"},
        {"name": "Vet", "amount": "9", "year": "2040"},
    )
    for form in bad:
        pages.save("/budget/item", ok=False, **form)
    assert len(budget.now.items) == before
    r = pages.c.post(
        "/budget/item",
        data={"name": "MOT", "amount": "54.85", "often": "year", "due": "2026-10-27"},
        headers={"Referer": "http://localhost/budget/renewals?add=bill&year=2026"},
    )
    assert r.location.endswith("/budget/renewals?year=2026")
    line = budget.now.line("MOT")
    assert (line.yearly, line.due, line.kind) == (True, date(2027, 10, 27), "need")
    # October has gone by without a payment, so it is waiting to be marked.
    assert [r["item"].name for r in budget.now.to_renew()["Overdue"]] == ["MOT"]
    pages.save("/undo")
    assert len(budget.now.items) == before


def test_paying_has_a_card_of_its_own(pages, budget):
    item = budget.item("Tech", "Cloud", "24.99", yearly=True, due="2027-02-11")
    page = pages.get(f"/budget/renewals?bill={item}&pay=2026").text
    assert page.count("<dialog") == 1 and "Mark Cloud as paid" in page
    assert 'name="amount"' in page and "Provider" not in page and "Category" not in page

    def after(address, **data):
        r = pages.c.post(
            f"/budget/item/{item}/pay",
            data={"year": 2026, "amount": "24.99", **data},
            headers={"Referer": f"http://localhost/budget/renewals{address}"},
        )
        return r.location.partition("/budget/renewals")[2]

    # From the list it shuts. From the bill's own card it goes back to that.
    assert after(f"?bill={item}&pay=2026") == ""
    pages.save(f"/budget/item/{item}/unpaid/2026")
    assert after(f"?bill={item}&pay=2026&over=1", over="1") == f"?bill={item}"
    # Once it is paid there is nothing to fill in, so the bill's card opens.
    page = pages.get(f"/budget/renewals?bill={item}&pay=2026").text
    assert "Mark Cloud as paid" not in page and 'id="pop-bill"' in page
