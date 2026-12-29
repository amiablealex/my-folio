from datetime import date

import pytest

from my_folio import money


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


def test_net_worth_adds_shares_and_takes_off_debts():
    rows = [("2026-05", 100000, 10000), ("2026-04", 200000, 5000), ("2026-04", -30000, 5000)]
    assert money.net_worth(rows) == {"2026-04": 85000, "2026-05": 100000}
    assert list(money.net_worth(rows)) == ["2026-04", "2026-05"]


def test_groups_match_the_total():
    rows = [("ISA", 101, 5000), ("ISA", 101, 5000), ("Loan", -300, 10000), ("Cash", 50, 10000)]
    totals = money.group(rows)
    assert totals == [("ISA", 102), ("Cash", 50), ("Loan", -300)]
    assert (
        sum(v for _, v in totals)
        == money.net_worth([("2026-04", p, b) for _, p, b in rows])["2026-04"]
    )
    assert money.shares(totals) == [67, 33, -197]


def test_shares_when_nothing_is_owned():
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
