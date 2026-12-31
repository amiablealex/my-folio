import re
from pathlib import Path

import pytest
from sqlalchemy import select

from my_folio.demo import fill
from my_folio.main.routes import chart
from my_folio.models import Label
from my_folio.money import pounds


def test_someone_new_is_shown_where_to_start(pages):
    page = pages.get("/").text
    assert page.count('class="btn go"') == 1 and 'class="done"' not in page
    _, h = pages.account("Everyday")
    page = pages.get("/").text
    assert page.count('class="done"') == 1 and "today&#39;s balances" in page
    pages.balance("2026-12", h, "100")
    pages.finish("2026-12")
    assert "Getting started" not in pages.get("/").text
    page = pages.get("/guide").text
    assert page.count('class="done"') == 2 and "Keep a spare copy" in page


def test_unfinished_months_stay_off_the_page(pages):
    _, h = pages.account("Everyday", share="50")
    pages.balance("2026-04", h, "2000")
    pages.finish("2026-04")
    pages.balance("2026-05", h, "8888")
    page = pages.get("/").text
    assert "April 2026" in page and "£1,000" in page
    assert "£4,444" not in page and "May 2026" not in page


def test_debts_come_off_and_shares_are_halved(pages):
    _, home = pages.account("Flat", "Property", share="50")
    _, debt = pages.account("Flat mortgage", "Mortgage", share="50")
    pages.balance("2026-11", home, "300000")
    pages.balance("2026-11", debt, "180000.01")
    pages.finish("2026-11")
    assert pages.book().total("2026-11") == 15000000 - 9000001
    assert "£60,000" in pages.get("/").text


def test_every_split_adds_up_to_the_total(pages):
    with pages.db() as s:
        fill(s)
    book = pages.book()
    total = book.total("2026-06")
    for by in ("strategy", "class", "type", "provider", "tax"):
        page = pages.get(f"/?month=2026-06&by={by}").text
        assert f'data-tip="Jun 2026  {pounds(total)}"' in page
        card = page[page.index("Where it sits") : page.index("ISA allowance")]
        values = [
            int(v.replace("−", "-").replace("£", "").replace(",", ""))
            for v in re.findall(r'class="v">([^<]+)<', card)
        ]
        assert abs(sum(values) - total / 100) <= len(values), by


def test_unticked_accounts_leave_the_figures(pages):
    a, one = pages.account("Everyday")
    _, two = pages.account("Saver", "Easy-access savings")
    pages.balance("2026-11", one, "100")
    pages.balance("2026-11", two, "250")
    pages.finish("2026-11")
    pages.save("/count", "0", account=a)
    page = pages.get("/").text
    assert "1 of 2 accounts" in page
    assert 'data-tip="Nov 2026  £250"' in page
    pages.save("/count", "1", account=a)
    assert 'data-tip="Nov 2026  £350"' in pages.get("/").text


def test_strategy_keeps_its_own_order(pages):
    names = ["1. Security", "Operational"]
    for name, value in zip(names, ("900", "5"), strict=True):
        account, h = pages.account(name + " account")
        pages.balance("2026-11", h, value)
        with pages.db() as s:
            label = s.scalars(select(Label).where(Label.name == name)).first()
            pages.save(f"/strategy/{label.strategy_id}/place/account/{account}", str(label.id))
    pages.finish("2026-11")
    card = pages.get("/").text.split("Where it sits")[1]
    assert card.index("Operational") < card.index("1. Security")
    assert "Stops a bad month becoming debt" in card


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


@pytest.mark.parametrize("url", ["/check-in/2027-01", "/check-in/1999-12", "/check-in/2026-13"])
def test_months_that_cannot_be_opened(pages, url):
    assert pages.get(url).status_code == 404


def test_every_style_rule_is_whole():
    """A browser quietly drops a rule it can't read, and one held the phone layout."""
    path = Path(__file__).parent.parent / "my_folio" / "static" / "app.css"
    css = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
    assert css.count("{") == css.count("}")
    for selector in re.findall(r"([^{}]+)(?=[{}])", css):
        assert not selector.strip().endswith(","), selector[-80:]
    phone = css.partition("@media(max-width:980px){")[2][:200]
    assert ".hero>div,.g2," in phone and "{grid-template-columns:minmax(0,1fr)}" in phone
