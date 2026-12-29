from datetime import date

import pytest
from conftest import PASSWORD
from sqlalchemy.orm import Session

from my_folio import db as database
from my_folio.demo import fill
from my_folio.main.routes import chart
from my_folio.models import Account, AccountType, Balance, Checkin, Provider
from my_folio.money import net_worth, pounds


@pytest.fixture
def session(sam, app):
    person = app.people.all()[0]
    with Session(database.make_engine(person.db_path, person.unlock(PASSWORD))) as s:
        yield s


def test_unfinished_months_stay_off_the_page(sam, session):
    session.add(
        Account(
            name="Everyday",
            provider=Provider(name="Oakbank"),
            share_bp=5000,
            type=AccountType(name="Current"),
        )
    )
    session.add_all([Checkin(month="2026-04", finished=True), Checkin(month="2026-05")])
    session.flush()
    session.add_all(
        [
            Balance(month="2026-04", account_id=1, pence=200000),
            Balance(month="2026-05", account_id=1, pence=888800),
        ]
    )
    session.commit()
    page = sam.get("/").text
    assert "April 2026" in page and "£1,000" in page
    assert "£4,444" not in page and "May 2026" not in page


def test_page_total_matches_the_accounts(sam, session):
    fill(session, date(2026, 12, 29))
    page = sam.get("/?month=2026-06").text
    rows = [
        (b.month, b.pence, session.get(Account, b.account_id).share_bp)
        for b in session.query(Balance).filter_by(month="2026-06")
    ]
    assert len(rows) == 9
    assert 'Net worth, <span id="nw-month">June 2026' in page
    assert pounds(net_worth(rows)["2026-06"]) in page
    assert "since May 2026" in page


def test_chart_years_and_gaps():
    totals = {"2024-05": 100, "2024-08": 300, "2026-04": 200}
    c = chart(totals, None, None)
    assert (c["name"], c["before"], c["after"]) == ("2026/27", 2024, None)
    c = chart(totals, "2024-08", None)
    assert (c["name"], c["before"], c["after"]) == ("2024/25", None, 2026)
    assert [round(p["x"], 1) for p in c["points"]] == [9.1, 36.4]
    assert c["points"][1]["change"] is None  # nothing recorded the month before
    c = chart(totals, None, "all")
    assert [p["x"] for p in c["points"]] == [0, 50, 100]
    assert [m["text"] for m in c["labels"]] == ["May 2024", "Aug 2024", "Apr 2026"]


def test_one_month_only():
    c = chart({"2026-04": 0}, None, "all")
    assert c["points"][0]["x"] == 0 and c["before"] is None


def test_someone_new_sees_an_empty_page(sam):
    assert "No accounts yet" in sam.get("/").text
