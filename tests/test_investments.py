import re

import pytest
from sqlalchemy import select

from my_folio.demo import fill
from my_folio.investments import sums
from my_folio.investments.sums import Isa, Mix, rebalance, split_payment
from my_folio.models import AccountType, AssetClass, Holding, InvestmentCategory, IsaPaid, Setting

ISA = "S&S ISA"


class Invest:
    """Shortcuts for setting up investments through the pages."""

    def __init__(self, pages):
        self.pages = pages

    def holding(self, account, name, worth=None, target=None, monthly=None, month="2026-11"):
        self.pages.save("/investments/holding", str(account))
        with self.pages.db() as s:
            h = s.scalar(select(Holding.id).order_by(Holding.id.desc()).limit(1))
        self.pages.save(f"/setup/holding/{h}/name", name)
        if worth:
            self.pages.balance(month, h, worth)
        if target is not None:
            self.set(h, "target", target)
        if monthly:
            self.set(h, "monthly", monthly)
        return h

    def set(self, h, field, value, **kw):
        return self.pages.save(f"/investments/holding/{h}/{field}", str(value), **kw)

    def get(self, h):
        with self.pages.db() as s:
            return s.get(Holding, h)

    @property
    def mix(self):
        s = self.pages.db()
        return Mix(s, self.pages.book())

    def isa(self, year=2026):
        return Isa(self.pages.db(), self.pages.book(), year).summary()

    def paid(self, account, amount, year=2026, **kw):
        return self.pages.save(f"/investments/isa/{year}/paid/{account}", str(amount), **kw)


@pytest.fixture
def invest(pages):
    return Invest(pages)


def at(monkeypatch, year, month, day=10):
    """Move today on."""
    from my_folio import money

    class Later(money.date):
        @classmethod
        def today(cls):
            return cls(year, month, day)

    monkeypatch.setattr("my_folio.money.date", Later)
    monkeypatch.setattr("conftest.TODAY", Later(year, month, day))


# ── Rebalancing ──────────────────────────────────────────────────────────


def test_payments_always_add_up_and_are_never_negative():
    for needs in ([1, 1, 1], [5, 0, 95], [333, 333, 334, 1, 1, 1], [1, 10**9]):
        for monthly in (0, 1, 499, 500, 1500, 60000, 60001, 12345):
            paid = split_payment(needs, monthly)
            assert sum(paid) == monthly and min(paid) >= 0
    assert split_payment([0, 0], 60000) == [0, 0] and split_payment([], 100) == []


def test_payments_come_in_steps_of_five_pounds():
    assert split_payment([1, 1, 1], 60000) == [20000] * 3
    assert split_payment([1, 1, 1], 50000) == [17000, 16500, 16500]
    assert split_payment([2, 1], 10001) == [6501, 3500]


def test_rebalancing_reaches_the_targets_when_there_is_time():
    # £10,000 and £600 a month: after 20 months £22,000, so 50/50 is £11,000 each.
    new, after = rebalance([800000, 200000], [5000, 5000], 60000, 20)
    assert new == [15000, 45000] and after == [1100000, 1100000]
    # In one month it can only pay the one that's short.
    new, after = rebalance([800000, 200000], [5000, 5000], 60000, 1)
    assert new == [0, 60000] and after == [800000, 260000]


def test_rebalancing_with_targets_that_do_not_add_up():
    assert rebalance([0, 0], [3000, 3000], 10000, 5)[0] == [5000, 5000]
    assert rebalance([100, 100], [0, 0], 10000, 5) == ([0, 0], [100, 100])
    assert rebalance([], [], 10000, 5) == ([], [])


def test_the_mix_spans_providers_and_leaves_the_rest_out(pages, invest):
    a, _ = pages.account("One", ISA)
    b, _ = pages.account("Two", ISA, provider="Fernhill")
    c, _ = pages.account("Pension", "SIPP")
    one = invest.holding(a, "World", "6000", 50, 100)
    two = invest.holding(b, "UK", "2000", 50, 200)
    goals = invest.holding(b, "House fund", "5000")
    pension = invest.holding(c, "World", "9000")
    pages.finish("2026-11")
    mix = invest.mix
    assert [h.id for h in mix.funds] == [one, two] and [h.id for h in mix.others] == [goals]
    assert mix.now == [75, 25] and mix.gap(mix.now) == 25 and mix.monthly == 30000
    assert pension not in {h.id for h in mix.holdings}
    page = pages.get("/investments/rebalance").text
    assert "£8,000" in page and "25.0%" in page


def test_saving_the_new_amounts_can_be_undone(pages, invest):
    a, _ = pages.account("One", ISA)
    one = invest.holding(a, "World", "8000", 50, 500)
    two = invest.holding(a, "UK", "2000", 50, 100)
    pages.finish("2026-11")
    pages.save("/investments/rebalance/months", "20")
    pages.save("/investments/rebalance/monthly", "400+400")
    assert invest.mix.monthly == 80000 and invest.mix.months == 20
    # After 20 months there is £26,000: £13,000 each.
    assert invest.mix.new == [25000, 55000]
    pages.save("/investments/rebalance/save")
    assert (invest.get(one).monthly, invest.get(two).monthly) == (25000, 55000)
    assert invest.mix.monthly == 80000 and invest.mix.new == invest.mix.paying
    assert "Save new amounts" not in pages.get("/investments/rebalance").text
    pages.save("/undo")
    assert (invest.get(one).monthly, invest.get(two).monthly) == (50000, 10000)


def test_joining_and_leaving_the_mix(pages, invest):
    a, _ = pages.account("One", ISA)
    h = invest.holding(a, "World", "100")
    assert "Set targets" in finished(pages).get("/investments").text
    pages.save("/investments/mix", str(h))
    assert invest.get(h).target_bp == 0
    invest.set(h, "target", "12.5%")
    assert invest.get(h).target_bp == 1250
    pages.save("/investments/mix", str(h))  # already in it, so nothing changes
    assert invest.get(h).target_bp == 1250
    pages.save(f"/investments/mix/{h}/leave")
    assert invest.get(h).target_bp is None


def finished(pages, month="2026-11"):
    pages.finish(month)
    return pages


def test_a_sold_holding_leaves_the_mix(pages, invest):
    a, _ = pages.account("One", ISA)
    h = invest.holding(a, "World", "100", 100, 50)
    invest.holding(a, "UK", "100", 0)
    pages.finish("2026-11")
    pages.save(f"/check-in/2026-12/sold/{h}")
    assert [f.name for f in invest.mix.funds] == ["UK"]
    assert "£200" in pages.get("/investments").text  # still held in November


def test_wrong_figures_are_refused(pages, invest):
    a, _ = pages.account("One", ISA)
    h = invest.holding(a, "World", "100")
    for field, value in (
        ("target", "101"), ("target", "-1"), ("target", "lots"), ("monthly", "-5"),
        ("kind", "Horse"), ("category", "999"),
    ):  # fmt: skip
        invest.set(h, field, value, ok=False)
    for value in ("0", "121", "x"):
        pages.save("/investments/rebalance/months", value, ok=False)
    pages.save("/investments/rebalance/monthly", "-1", ok=False)
    pages.save("/investments/rebalance/save", ok=False)
    invest.paid(a, "5", year=2027, ok=False)
    invest.paid(a, "-5", ok=False)


# ── The page ─────────────────────────────────────────────────────────────


def bars(page, card="Breakdown"):
    """The names and amounts on one card's bars."""
    page = page.split(f"<h2>{card}</h2>")[1].split("</section>")[0]
    found = re.findall(r'class="bg"><span class="el" title="([^"]*)".*?class="v">([^<]*)<', page)
    return {name: value for name, value in found}


def test_which_accounts_are_investments(pages, invest):
    pages.balance("2026-11", pages.account("Everyday")[1], "1000")
    pages.balance("2026-11", pages.account("Work", "Workplace pension")[1], "2000")
    pages.balance("2026-11", pages.account("Home", "Property")[1], "3000")
    pages.balance("2026-11", pages.account("Card", "0% card")[1], "4000")
    invest.holding(pages.account("Trading", "Fund and share account")[0], "Shares", "500")
    pages.finish("2026-11")
    page = pages.get("/investments?by=account").text
    assert bars(page) == {"Work": "£2,000", "Trading": "£500"} and "£2,500" in page
    # The tick beside an asset class decides.
    with pages.db() as s:
        cash = s.scalar(select(AssetClass.id).where(AssetClass.name == "Cash"))
    pages.save(f"/setup/list/class/{cash}/invested", "1")
    assert "Everyday" in bars(pages.get("/investments?by=account").text)


def test_filters_and_groups(pages, invest):
    a, _ = pages.account("One", ISA)
    b, _ = pages.account("Two", ISA, provider="Fernhill")
    c, _ = pages.account("Pension", "SIPP", provider=None)
    world = invest.holding(a, "World", "100")
    invest.holding(b, "World", "200")
    invest.holding(c, "World", "400")
    invest.set(world, "kind", "ETF")
    pages.finish("2026-11")
    show = lambda q: bars(pages.get(f"/investments?{q}").text)  # noqa: E731
    assert show("by=holding") == {"World": "£700"}
    assert show("by=type") == {"SIPP": "£400", "S&amp;S ISA": "£300"}
    assert show("by=provider") == {"No provider": "£400", "Fernhill": "£200", "Oakbank": "£100"}
    assert show("by=provider&provider=-") == {"No provider": "£400"}
    assert show("by=kind") == {"Not set": "£600", "ETF": "£100"}
    assert show("by=account&kind=ETF") == {"One": "£100"}
    with pages.db() as s:
        isa = s.scalar(select(AccountType.id).where(AccountType.name == ISA))
        sipp = s.scalar(select(AccountType.id).where(AccountType.name == "SIPP"))
    assert show(f"by=account&type={isa}") == {"Two": "£200", "One": "£100"}
    assert len(show(f"by=account&type={isa},{sipp}")) == 3
    assert show("by=account&type=999,zzz") == show("by=account")  # no such type
    page = pages.get(f"/investments/holdings?type={isa}").text
    assert "£300" in page and "of" in page and "£700" in page


def test_the_isa_mix_goes_when_no_isa_is_shown(pages, invest):
    a, _ = pages.account("One", ISA)
    c, _ = pages.account("Pension", "SIPP", provider="Fernhill")
    invest.set(invest.holding(a, "World", "100", target=100), "kind", "ETF")
    invest.set(invest.holding(c, "Bonds", "400"), "kind", "Fund")
    pages.finish("2026-11")
    with pages.db() as s:
        types = {t.name: t.id for t in s.scalars(select(AccountType))}
    shown = lambda q: "ISA mix against target" in pages.get(f"/investments?{q}").text  # noqa: E731
    assert shown("") and shown(f"type={types[ISA]}") and shown("kind=ETF")
    assert not shown(f"type={types['SIPP']}") and not shown("kind=Fund")


def test_every_split_adds_up(pages):
    with pages.db() as s:
        fill(s)
    book = pages.book()
    month, held = sums.current(book)
    total = sum(book.value(h, month) for h in held)
    for by in ("provider", "type", "account", "holding", "kind", "category", "strategy"):
        values = bars(pages.get(f"/investments?by={by}").text).values()
        shown = sum(int(v.replace("£", "").replace(",", "")) for v in values)
        assert abs(shown - total / 100) <= len(values), by


def test_kind_and_category(pages, invest):
    a, _ = pages.account("One", ISA)
    h = invest.holding(a, "World", "100")
    with pages.db() as s:
        bonds = s.scalar(select(InvestmentCategory.id).where(InvestmentCategory.name == "Bonds"))
    invest.set(h, "kind", "Fund")
    invest.set(h, "category", bonds)
    assert (invest.get(h).kind, invest.get(h).category_id) == ("Fund", bonds)
    pages.save(f"/setup/list/category/{bonds}/delete", ok=False)  # in use
    invest.set(h, "category", "")
    pages.save(f"/setup/list/category/{bonds}/delete")
    pages.save("/setup/list/category", name="Bonds")


# ── The ISA allowance ────────────────────────────────────────────────────


def test_paid_in_grows_by_the_monthly_payments(pages, invest, monkeypatch):
    a, _ = pages.account("One", ISA)
    _, cash = pages.account("Cash", "Cash ISA")
    invest.holding(a, "World", "100", monthly=300)
    invest.holding(a, "UK", "100", monthly=100)
    invest.set(cash, "monthly", 50)
    isa = invest.isa()
    assert isa["paid"] == 0 and isa["planned"] == 3 * 45000  # January, February, March
    invest.paid(a, "3,600")
    isa = invest.isa()
    assert (isa["paid"], isa["left"]) == (360000, 2000000 - 360000 - 135000)
    at(monkeypatch, 2027, 2)
    isa = invest.isa()
    assert (isa["paid"], isa["planned"]) == (360000 + 80000, 45000)
    invest.paid(a, "5000")
    assert invest.isa()["paid"] == 500000
    invest.paid(a, "")  # back to the estimate
    assert invest.isa()["paid"] == 440000


def test_a_new_tax_year_starts_from_nothing(pages, invest, monkeypatch):
    a, _ = pages.account("One", ISA)
    invest.holding(a, "World", "100", monthly=300)
    invest.paid(a, "3600")
    at(monkeypatch, 2027, 5)
    isa = invest.isa(2027)
    assert (isa["paid"], isa["planned"]) == (60000, 10 * 30000)  # April and May
    last = invest.isa(2026)
    assert (last["paid"], last["planned"], last["current"]) == (360000 + 90000, 0, False)
    invest.paid(a, "4400", year=2026)
    assert invest.isa(2026)["left"] == 2000000 - 440000


def test_changing_a_payment_keeps_what_the_old_one_came_to(pages, invest, monkeypatch):
    a, _ = pages.account("One", ISA)
    h = invest.holding(a, "World", "100", monthly=300)
    invest.paid(a, "3600")
    at(monkeypatch, 2027, 2)
    invest.set(h, "monthly", 1000)
    isa = invest.isa()
    assert (isa["paid"], isa["planned"]) == (360000 + 60000, 100000)
    with pages.db() as s:
        assert {r.month: r.pence for r in s.scalars(select(IsaPaid))} == {
            "2026-12": 360000,
            "2027-02": 420000,
        }


def test_the_allowance_can_change_from_a_year_on(pages, invest):
    a, _ = pages.account("One", ISA)
    pages.save("/investments/isa/2025/allowance", "18000")
    pages.save("/investments/isa/2026/allowance", "15000")
    assert [invest.isa(y)["allowance"] for y in (2024, 2025, 2026)] == [2000000, 1800000, 1500000]
    invest.paid(a, "16000")
    assert invest.isa()["left"] == -100000
    pages.save("/investments/isa/2026/allowance", "")
    assert invest.isa()["allowance"] == 1800000


def test_the_isa_card(pages, invest):
    _, current = pages.account("Everyday")
    pages.balance("2026-11", current, "10")
    pages.finish("2026-11")
    assert "ISA allowance" not in pages.get("/").text
    pages.account("Cash", "Cash ISA")
    page = pages.get("/").text
    assert "ISA allowance 2026/27" in page and 'value="20,000"' in page
    # The tick beside an account type decides.
    with pages.db() as s:
        kind = s.scalar(select(AccountType.id).where(AccountType.name == "Cash ISA"))
    pages.save(f"/setup/list/type/{kind}/isa", "0")
    assert "ISA allowance" not in pages.get("/").text


# ── Logins from before 0.4 ───────────────────────────────────────────────


def test_an_older_login_is_given_the_new_lists(pages):
    pages.account("One", ISA)
    pages.account("Coins", "Crypto wallet")
    with pages.db() as s:  # as it was before
        s.delete(s.get(Setting, "investments"))
        for row in s.scalars(select(InvestmentCategory)):
            s.delete(row)
        for t in s.scalars(select(AccountType)):
            t.isa = False
        for c in s.scalars(select(AssetClass)):
            c.invested = False
        s.commit()
    pages.save("/sign-out")
    pages.sign_in()
    with pages.db() as s:
        isas = set(s.scalars(select(AccountType.name).where(AccountType.isa)))
        invested = set(s.scalars(select(AssetClass.name).where(AssetClass.invested)))
        assert isas == {"Cash ISA", "S&S ISA"}
        assert invested == {"Stocks and funds", "Company shares", "Crypto"}
        assert len(s.scalars(select(InvestmentCategory)).all()) == 10
        assert s.scalar(select(Holding.kind).where(Holding.name == "Coins")) == "Crypto"
