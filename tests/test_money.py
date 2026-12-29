from datetime import date

import pytest

from my_folio import money
from my_folio.problem import Problem


@pytest.mark.parametrize(
    "pence,sign,text",
    [
        (0, False, "£0"),
        (123456, False, "£1,235"),
        (149, False, "£1"),
        (150, False, "£2"),
        (-123456, False, "−£1,235"),
        (-20, False, "£0"),
        (500, True, "+£5"),
        (-500, True, "−£5"),
        (0, True, "£0"),
        (123456789012, False, "£1,234,567,890"),
    ],
)
def test_pounds(pence, sign, text):
    assert money.pounds(pence, sign) == text


@pytest.mark.parametrize(
    "typed,pence",
    [
        ("1200", 120000),
        ("£1,200.50", 120050),
        (" 1200 + 350 ", 155000),
        ("1200+350-50.25", 149975),
        ("-50", -5000),
        ("−50", -5000),
        (".5", 50),
        ("5.", 500),
        ("0", 0),
        ("0.005", 1),
        ("1.004", 100),
    ],
)
def test_what_can_be_typed(typed, pence):
    assert money.parse(typed) == pence


@pytest.mark.parametrize(
    "typed",
    ["", None, "abc", "1.2.3", "1200*2", "1e9", "5+", "--5", "٣", "9" * 20, "1+" * 60 + "1"],
)
def test_what_cannot_be_typed(typed):
    with pytest.raises(Problem):
        money.parse(typed)


def test_quantities_keep_eight_places():
    q = money.parse("0.42000001", money.UNIT_PLACES)
    assert q == 42000001
    assert money.box(q, 8) == "0.42000001"
    assert money.box(150000000, 8) == "1.5"
    assert money.times(q, 2300 * 10**8) == 96600
    assert money.times(-150000000, 333000000) == -500  # 4.995 rounds up
    assert money.times(0, 333) == 0


def test_prices_keep_more_than_pence():
    euro = money.parse("0.8734", money.UNIT_PLACES)
    assert money.times(money.parse("10,000", money.UNIT_PLACES), euro) == 873400
    assert [money.price_box(p) for p in (euro, 150 * 10**6, 10**8, None)] == [
        "0.8734", "1.50", "1", ""
    ]  # fmt: skip


@pytest.mark.parametrize(
    "pence,text",
    [
        (None, ""),
        (0, "0"),
        (120000, "1,200"),
        (120050, "1,200.50"),
        (-5, "-0.05"),
    ],
)
def test_box_reads_back_the_same(pence, text):
    assert money.box(pence) == text
    if pence is not None:
        assert money.parse(text) == pence


@pytest.mark.parametrize(
    "new,before,odd",
    [
        (30001, 10001, False),
        (31000, 10001, True),
        (3333, 10001, True),
        (3334, 10001, False),
        (0, 50000, False),
        (90000, 9000, False),
    ],
)
def test_figures_that_look_wrong(new, before, odd):
    assert money.looks_wrong(new, before) is odd


@pytest.mark.parametrize(
    "pence,bp,mine",
    [
        (10000, 10000, 10000),
        (10001, 5000, 5001),
        (-10001, 5000, -5001),
        (100, 3333, 33),
        (0, 5000, 0),
    ],
)
def test_my_share(pence, bp, mine):
    assert money.my_share(pence, bp) == mine


def test_percentages_ignore_debts():
    assert money.shares([("ISA", 102), ("Cash", 50), ("Loan", -300)])[:2] == [67, 33]
    assert money.shares([("Loan", -5)]) == [0]


def test_months():
    assert money.add_months("2026-11", 2) == "2027-01"
    assert money.add_months("2026-01", -1) == "2025-12"
    assert money.this_month(date(2026, 3, 31)) == "2026-03"
    assert money.short_month("2026-09") == "Sep 2026"
    assert money.long_month("2026-09") == "September 2026"


def test_financial_year_runs_april_to_march():
    assert money.year_start("2026-03") == 2025
    assert money.year_start("2026-04") == 2026
    assert money.year_name(2026) == "2026/27"
    assert money.year_name(2099) == "2099/00"
    months = money.year_months(2026)
    assert (months[0], months[-1], len(months)) == ("2026-04", "2027-03", 12)
