import pytest
from sqlalchemy import select

from my_folio.demo import fill
from my_folio.investments.fees import PRESETS, Fees, from_preset, platform
from my_folio.investments.sums import current
from my_folio.models import Account, FeeBand, FeePlan, Holding, HoldingRegion, Region, Setting
from tests.test_investments import ISA, Invest, bars


@pytest.fixture
def invest(pages):
    return Invest(pages)


def charge(key, *holdings):
    """The yearly charge in pounds, for ("Fund" or "ETF", £) pairs."""
    rows = [(i, kind == "Fund", value * 100) for i, (kind, value) in enumerate(holdings)]
    parts, limited = platform(from_preset(key), rows)
    return round(sum(parts.values()) / 100, 2), limited


# ── Platform charges ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "key, holdings, pounds, limited",
    [
        ("hl", [("Fund", 100_000)], 350, False),
        ("hl", [("Fund", 300_000)], 875 + 125, False),  # 0.35% of 250k, 0.25% of 50k
        ("hl", [("Fund", 3_000_000)], 875 + 1875 + 1000, False),  # nothing above £2m
        ("hl", [("ETF", 20_000)], 70, False),
        ("hl", [("ETF", 100_000)], 150, True),
        ("hl", [("Fund", 10_000), ("ETF", 100_000)], 35 + 150, True),
        ("aj-isa", [("ETF", 50_000)], 42, True),
        ("aj-sipp", [("ETF", 40_000)], 100, False),
        ("vanguard", [("Fund", 10_000)], 48, False),
        ("vanguard", [("Fund", 100_000)], 150, False),
        ("vanguard", [("Fund", 900_000)], 375, True),
        ("ii-core", [("Fund", 30_000), ("ETF", 5_000)], 71.88, False),
        ("fidelity-more", [("Fund", 300_000)], 600, False),
        ("halifax", [("ETF", 5_000)], 36, False),
        ("free", [("ETF", 5_000)], 0, False),
        ("vanguard", [], 0, False),
        ("vanguard", [("Fund", 0)], 0, False),
    ],
)
def test_platform_charges(key, holdings, pounds, limited):
    assert charge(key, *holdings) == (pounds, limited)


def test_a_charge_is_shared_by_what_causes_it():
    parts, _ = platform(from_preset("hl"), [(1, True, 10_000_00), (2, False, 90_000_00)])
    assert parts == {1: pytest.approx(3500), 2: pytest.approx(15000)}
    # A flat charge goes by size, and a lowest charge stretches what was there.
    parts, _ = platform(from_preset("ii-core"), [(1, True, 100_00), (2, False, 300_00)])
    assert parts == {1: pytest.approx(1797), 2: pytest.approx(5391)}
    parts, _ = platform(from_preset("vanguard"), [(1, True, 100_00), (2, True, 300_00)])
    assert parts == {1: pytest.approx(1200), 2: pytest.approx(3600)}


@pytest.mark.parametrize("key", PRESETS)
def test_ready_made_plans_end_with_an_open_band(key):
    bands = from_preset(key).bands
    assert bands[-1].up_to is None and all(b.up_to for b in bands[:-1])


# ── The Fees page ────────────────────────────────────────────────────────


def fees(pages):
    book = pages.book()
    month, held = current(book)
    return Fees(book, month, held, held).summary()


def plan_on(pages, account, key):
    pages.save(f"/investments/account/{account}/plan", key)
    with pages.db() as s:
        return s.get(Account, account).fee_plan_id


def test_fees_for_each_account(pages, invest):
    a, _ = pages.account("One", ISA)
    b, _ = pages.account("Two", "SIPP")
    fund = invest.holding(a, "World fund", "10000")
    etf = invest.holding(b, "World ETF", "100000")
    invest.set(etf, "kind", "ETF")
    plan = plan_on(pages, a, "hl")
    pages.save(f"/investments/account/{b}/plan", str(plan))  # the same plan, not another
    invest.set(fund, "fee", "0.123%")
    pages.save(f"/investments/account/{b}/dealing", "24")
    out = fees(pages)
    one, two = out["rows"]
    assert [round(one[k]) for k in ("platform", "funds", "dealing", "total")] == [
        3500,
        1230,
        0,
        4730,
    ]
    assert [round(two[k]) for k in ("platform", "funds", "dealing", "total")] == [
        15000,
        0,
        2400,
        17400,
    ]
    assert (one["limited"], two["limited"]) == (False, True)
    assert round(out["total"]) == 22130 and round(out["rate"], 3) == 0.201
    page = pages.get("/investments/fees").text
    assert "£221<" in page and "0.20%" in page and ">cap<" in page
    assert page.count('value="hl"') == 0  # already in the list
    assert "£221" in pages.get("/investments").text


def test_fees_for_each_fund(pages, invest):
    a, _ = pages.account("One", ISA)
    small = invest.holding(a, "Small fund", "10000")
    big = invest.holding(a, "Big fund", "30000")
    cash = invest.holding(a, "Spare cash", "500")
    invest.set(cash, "kind", "Cash")
    invest.set(small, "fee", "1")
    invest.set(big, "fee", "0.1")
    plan_on(pages, a, "hl")
    pages.save(f"/investments/account/{a}/dealing", "60")
    book = pages.book()
    month, held = current(book)
    worked_out = Fees(book, month, held, held)
    row = worked_out.rows[0]
    assert [(p["h"].id, p["platform"], p["funds"], p["total"]) for p in row["parts"]] == [
        (small, 3500, 10000, 13500),
        (big, 10500, 3000, 13500),
    ]
    invest.set(big, "fee", "0.2")
    book = pages.book()
    out = Fees(book, month, held := current(book)[1], held)
    costs = out.dearest()
    assert [p["total"] for p in costs] == [16500, 13500, 6000]
    assert sum(p["total"] for p in costs) == out.summary()["total"]
    page = pages.get("/investments/fees").text
    assert page.index("Small fund") < page.index("Big fund") and "£165" in page
    page = pages.get("/investments/fees?by=fund").text
    assert page.index("Big fund") < page.index("Small fund") < page.index(">Dealing <")
    assert "Spare cash" not in page


def test_one_charge_across_accounts(pages, invest):
    a, _ = pages.account("One", ISA)
    b, _ = pages.account("Two", "SIPP")
    invest.holding(a, "World", "10000")
    invest.holding(b, "World", "10000")
    plan = plan_on(pages, a, "vanguard")
    pages.save(f"/investments/account/{b}/plan", str(plan))
    assert round(fees(pages)["platform"]) == 4800
    pages.save(f"/investments/plan/{plan}/whole", "")
    assert round(fees(pages)["platform"]) == 9600
    # Looking at one account shows its part of a shared charge, not all of it.
    pages.save(f"/investments/plan/{plan}/whole", "1")
    with pages.db() as s:
        sipp = s.get(Account, b).type_id
    page = pages.get(f"/investments/fees?type={sipp}").text
    assert "£24" in page and "£48" not in page


def test_cash_and_crypto_are_not_charged(pages, invest):
    a, _ = pages.account("One", ISA)
    invest.set(invest.holding(a, "Money market", "10000"), "kind", "Cash")
    plan_on(pages, a, "hl")
    assert fees(pages)["total"] == 0
    assert "Money market" not in pages.get("/investments/fees").text


def test_changing_a_plan(pages, invest):
    a, _ = pages.account("One", ISA)
    invest.holding(a, "World", "200000")
    plan = plan_on(pages, a, "own")
    url = f"/investments/plan/{plan}"
    pages.save(f"{url}/name", "My platform")
    pages.save(f"{url}/band")
    with pages.db() as s:
        first, last = s.get(FeePlan, plan).bands
        assert first.up_to == 100_000_00 and last.up_to is None
        first, last = first.id, last.id
    pages.save(f"/investments/band/{first}/rate", "0.5")
    pages.save(f"/investments/band/{last}/rate", "0.1")
    pages.save(f"/investments/band/{first}/up_to", "50,000")
    assert round(fees(pages)["platform"]) == 250_00 + 150_00
    limits = [
        ("flat", "20", 420),
        ("highest", "100", 120),
        ("highest", "", 420),
        ("lowest", "500", 520),
    ]
    for field, value, expected in limits:
        pages.save(f"{url}/{field}", value)
        assert round(fees(pages)["platform"]) == expected * 100
    pages.save(f"/investments/band/{last}/delete", ok=False)
    pages.save(f"/investments/band/{last}/up_to", "5", ok=False)
    pages.save(f"/investments/band/{first}/up_to", "", ok=False)
    pages.save(f"/investments/band/{first}/rate", "101", ok=False)
    pages.save(f"/investments/band/{first}/delete")
    pages.save(f"{url}/delete", ok=False)  # in use
    pages.save(f"/investments/account/{a}/plan", "")
    pages.save(f"{url}/delete")
    with pages.db() as s:
        assert not s.scalars(select(FeePlan)).all() and not s.scalars(select(FeeBand)).all()
    pages.save("/undo")
    with pages.db() as s:
        assert s.get(FeePlan, plan).name == "My platform" and s.scalars(select(FeeBand)).all()


def test_a_new_plan_is_named_after_the_provider(pages, invest):
    a, _ = pages.account("One", ISA, provider="Fernhill")
    b, _ = pages.account("Two", ISA, provider=None)
    invest.holding(a, "World", "100")
    invest.holding(b, "World", "100")
    names = []
    for account in (a, b):
        plan = plan_on(pages, account, "own")
        with pages.db() as s:
            names.append(s.get(FeePlan, plan).name)
    assert names == ["Fernhill", "New plan"]


def test_wrong_fees_are_refused(pages, invest):
    a, _ = pages.account("One", ISA)
    h = invest.holding(a, "World", "100")
    for value in ("abc", "-1", "101"):
        invest.set(h, "fee", value, ok=False)
    invest.set(h, "fee", "0.22")
    assert invest.get(h).fee == 220
    invest.set(h, "fee", "")
    assert invest.get(h).fee is None
    pages.save(f"/investments/account/{a}/dealing", "-5", ok=False)
    pages.save(f"/investments/account/{a}/plan", "999", ok=False)
    pages.save("/investments/plan", "nope", ok=False)


# ── Countries ────────────────────────────────────────────────────────────


def split(pages, h):
    with pages.db() as s:
        names = {r.id: r.name for r in s.scalars(select(Region))}
        rows = s.scalars(select(HoldingRegion).where(HoldingRegion.holding_id == h))
        return {names[r.region_id]: r.bp / 100 for r in rows}


def region(pages, name):
    with pages.db() as s:
        return s.scalar(select(Region.id).where(Region.name == name))


def test_countries_add_up(pages, invest):
    a, _ = pages.account("One", ISA)
    world, uk = invest.holding(a, "World", "1000"), invest.holding(a, "UK", "500")
    invest.holding(a, "Mystery", "300")
    coins = pages.account("Coins", "Crypto exchange")[0]
    invest.set(invest.holding(coins, "Tokens", "200"), "kind", "Crypto")
    invest.set(world, "split", "Global tracker")
    invest.set(uk, f"region/{region(pages, 'United Kingdom')}", "90%")
    page = pages.get("/investments").text
    assert bars(page, "Countries and regions") == {
        "United States": "£630", "United Kingdom": "£480", "Not set": "£350", "Crypto": "£200",
        "Europe": "£100", "Emerging markets": "£100", "Other": "£80", "Japan": "£60",
    }  # fmt: skip
    assert "United States 63%" in pages.get("/investments/holdings").text


def test_a_split_over_100_is_scaled_back(pages, invest):
    a, _ = pages.account("One", ISA)
    h = invest.holding(a, "World", "300")
    invest.set(h, f"region/{region(pages, 'Japan')}", "100")
    invest.set(h, f"region/{region(pages, 'Other')}", "50")
    assert bars(pages.get("/investments").text, "Countries and regions") == {
        "Japan": "£200",
        "Other": "£100",
    }


def test_editing_a_split(pages, invest):
    a, _ = pages.account("One", ISA)
    one, two = invest.holding(a, "One fund", "100"), invest.holding(a, "Two fund", "100")
    japan = region(pages, "Japan")
    invest.set(one, f"region/{japan}", "12.5")
    assert split(pages, one) == {"Japan": 12.5}
    invest.set(two, "split", one)
    assert split(pages, two) == {"Japan": 12.5}
    invest.set(two, "split", "US tracker")
    assert split(pages, two) == {"United States": 100}
    pages.save("/undo")
    assert split(pages, two) == {"Japan": 12.5}
    invest.set(two, f"region/{japan}", "")
    assert split(pages, two) == {}
    invest.set(one, f"region/{japan}", "101", ok=False)
    invest.set(one, "split", "Moon tracker", ok=False)
    page = pages.get(f"/investments/holdings?holding={one}").text
    assert "Fill in from" in page and 'value="12.50"' in page
    assert "Fill in from" not in pages.get("/investments/holdings").text


def test_the_list_of_regions(pages, invest):
    a, _ = pages.account("One", ISA)
    h = invest.holding(a, "World", "100")
    europe, other = region(pages, "Europe"), region(pages, "Other")
    pages.save(f"/setup/list/region/{europe}/name", "Europe, no UK")
    pages.save(f"/setup/list/region/{other}/delete")
    pages.save("/setup/list/region", name="Canada")
    invest.set(h, "split", "Global tracker")
    # A new region is never given a figure meant for another.
    assert split(pages, h) == {
        "United States": 63, "United Kingdom": 3, "Europe, no UK": 10, "Japan": 6,
        "Emerging markets": 10,
    }  # fmt: skip
    pages.save(f"/setup/list/region/{europe}/delete", ok=False)  # in use


def test_ready_made_splits_come_to_100():
    from my_folio.defaults import REGIONS, SPLITS

    assert all(sum(s) == 100 and len(s) == len(REGIONS) for s in SPLITS.values())


def test_the_demo_adds_up(pages):
    with pages.db() as s:
        fill(s)
    out = fees(pages)
    assert out["platform"] > 0 and out["funds"] > 0 and out["dealing"] == 3600
    for url in ("", "/fees", "/holdings"):
        assert pages.get(f"/investments{url}").status_code == 200


def test_an_older_login_is_given_the_regions(pages):
    with pages.db() as s:
        s.delete(s.get(Setting, "regions"))
        for row in s.scalars(select(Region)):
            s.delete(row)
        s.commit()
    pages.save("/sign-out")
    pages.sign_in()
    with pages.db() as s:
        assert len(s.scalars(select(Region)).all()) == 6
        assert s.scalar(select(Holding.fee)) is None
