import pytest

from my_folio.models import Correction, Holding, Price, Unit


def test_opens_on_this_month_or_one_left_half_done(pages):
    _, h = pages.account("Everyday")
    assert pages.c.get("/check-in").location == "/check-in/2026-12"
    pages.balance("2026-10", h, "5")
    assert pages.c.get("/check-in").location == "/check-in/2026-10"
    pages.finish("2026-10")
    assert pages.c.get("/check-in").location == "/check-in/2026-12"


def test_half_a_check_in_is_kept(pages):
    _, one = pages.account("Everyday")
    pages.account("Saver")
    pages.balance("2026-12", one, "1200+350")
    pages.post("/sign-out")
    pages.sign_in()
    page = pages.get("/check-in").text
    assert 'value="1,550"' in page
    assert "1/2" in page
    assert pages.get("/").text.count("Enter today&#39;s balances") == 1


def test_blanks_carry_forward_and_are_filled_in_on_finishing(pages):
    _, one = pages.account("Everyday")
    _, two = pages.account("Saver")
    _, never = pages.account("Empty")
    pages.balance("2026-11", one, "100")
    pages.balance("2026-11", two, "200")
    pages.finish("2026-11")
    pages.balance("2026-12", one, "150")
    assert pages.book().total("2026-12") == 35000
    pages.finish("2026-12")
    assert pages.amounts(two) == {"2026-11": 20000, "2026-12": 20000}
    assert pages.amounts(never) == {}
    # A later change to November leaves December as it was.
    pages.balance("2026-11", two, "999")
    assert pages.amounts(two)["2026-12"] == 20000


def test_nothing_to_finish(pages):
    pages.account("Everyday")
    r = pages.save("/check-in/2026-12/finish", ok=False)
    assert r.status_code == 422 and "at least one" in r.text


def test_clearing_a_box(pages):
    _, h = pages.account("Everyday")
    pages.balance("2026-11", h, "100")
    pages.balance("2026-11", h, "")
    assert pages.amounts(h) == {}
    pages.balance("2026-11", h, "100")
    pages.finish("2026-11")
    pages.balance("2026-11", h, "")  # a finished month stays complete
    assert pages.amounts(h) == {"2026-11": 10000}


def test_bad_figures_are_refused_and_change_nothing(pages):
    _, h = pages.account("Everyday")
    pages.balance("2026-11", h, "100")
    r = pages.balance("2026-11", h, "ten", ok=False)
    assert (r.status_code, r.text) == (422, "Enter a number.")
    assert pages.amounts(h) == {"2026-11": 10000}


def test_same_as_last_month(pages):
    _, h = pages.account("Everyday")
    pages.balance("2026-11", h, "123.45")
    pages.save(f"/check-in/2026-12/same/{h}")
    assert pages.amounts(h)["2026-12"] == 12345


def test_corrections_are_logged_and_can_repeat(pages):
    _, h = pages.account("Saver")
    for month in ("2026-09", "2026-10", "2026-11"):
        pages.balance(month, h, "9420")
        pages.finish(month)
    pages.balance("2026-09", h, "9240")
    page = pages.get("/check-in/2026-09").text
    assert "Saver was also" in page and "October 2026" in page
    pages.save("/check-in/repeat", "yes")
    assert "Saver was also" in pages.get("/check-in/2026-09").text  # now asks about November
    pages.save("/check-in/repeat", "no")
    assert pages.amounts(h) == {"2026-09": 924000, "2026-10": 924000, "2026-11": 942000}
    with pages.db() as s:
        log = [(c.what, c.month, c.old, c.new) for c in s.query(Correction)]
    assert log == [
        ("Saver", "2026-09", "£9,420", "£9,240"),
        ("Saver", "2026-10", "£9,420", "£9,240"),
    ]
    assert "Saver was also" not in pages.get("/check-in/2026-09").text


def test_saving_the_same_figure_is_not_a_correction(pages):
    _, h = pages.account("Saver")
    pages.balance("2026-11", h, "50")
    pages.finish("2026-11")
    pages.balance("2026-11", h, "50.00")
    with pages.db() as s:
        assert s.query(Correction).count() == 0


@pytest.fixture
def isa(pages):
    """An investment account with two funds and two finished months."""
    account, _ = pages.account("Shares ISA", "S&S ISA")
    for _ in range(2):
        pages.save(f"/check-in/holding/{account}")
    with pages.db() as s:
        ids = [h.id for h in s.query(Holding).order_by(Holding.id)]
    for h, name, value in zip(ids, ("Old fund", "Kept fund"), ("1000", "500"), strict=True):
        pages.save(f"/setup/holding/{h}/name", name)
        for month in ("2026-10", "2026-11"):
            pages.balance(month, h, value)
    pages.finish("2026-10", "2026-11")
    return account, *ids


def test_swapping_a_fund_keeps_its_history(pages, isa):
    account, old, _ = isa
    pages.balance("2026-12", old, "1010")
    pages.save(f"/check-in/2026-12/sold/{old}")
    pages.save(f"/check-in/holding/{account}")
    with pages.db() as s:
        new = s.query(Holding).order_by(Holding.id.desc()).first().id
    pages.balance("2026-12", new, "1005")
    pages.finish("2026-12")
    book = pages.book()
    assert [book.total(m) for m in ("2026-10", "2026-11", "2026-12")] == [150000, 150000, 150500]
    assert pages.amounts(old) == {"2026-10": 100000, "2026-11": 100000}
    assert "sold by then" in pages.balance("2026-12", old, "5", ok=False).text


def test_selling_can_be_undone_two_ways(pages, isa):
    _, old, _ = isa
    pages.balance("2026-12", old, "1010")
    pages.save(f"/check-in/2026-12/sold/{old}")
    assert "Old fund sold" in pages.get("/check-in/2026-12").text
    pages.save("/undo")
    assert pages.amounts(old)["2026-12"] == 101000
    pages.save(f"/check-in/2026-12/sold/{old}")
    pages.save(f"/check-in/not-sold/{old}")
    assert pages.book().total("2026-12") == 150000


def test_reopening_later_leaves_the_months_away_empty(pages, isa):
    _, old, _ = isa
    pages.save(f"/check-in/2026-11/sold/{old}")
    assert pages.book().total("2026-11") == 50000
    pages.save(f"/check-in/not-sold/{old}")
    assert pages.book().total("2026-11") == 50000
    pages.balance("2026-12", old, "70")
    assert pages.book().total("2026-12") == 57000


def test_quantities_use_that_months_price(pages):
    _, h = pages.account("My wallet", "Crypto wallet", provider="")
    with pages.db() as s:
        unit = {u.name: u.id for u in s.query(Unit)}
    eth = unit["ETH"]
    pages.save(f"/setup/holding/{h}/unit", str(eth))
    pages.balance("2026-11", h, "0.42")
    assert "Price needed" in pages.get("/check-in/2026-11").text
    pages.save(f"/check-in/2026-11/price/{eth}", "2,000")
    pages.finish("2026-11")
    pages.save(f"/check-in/2026-12/price/{eth}", "3000")
    book = pages.book()
    assert (book.total("2026-11"), book.total("2026-12")) == (84000, 126000)
    # Finishing December stores its quantity, and November's price stays put.
    pages.finish("2026-12")
    with pages.db() as s:
        assert [(p.month, p.price) for p in s.query(Price)] == [
            ("2026-11", 2000 * 10**8),
            ("2026-12", 3000 * 10**8),
        ]
    assert "already has balances" in pages.save(f"/setup/holding/{h}/unit", "", ok=False).text
    pages.save(f"/check-in/2026-11/price/{eth}", "2100")
    assert "ETH price" in pages.get("/check-in/2026-11").text
    assert "no longer here" in pages.save("/check-in/2026-11/price/999", "5", ok=False).text


def test_finishing_can_be_undone(pages):
    _, h = pages.account("Everyday")
    _, blank = pages.account("Saver")
    pages.balance("2026-10", blank, "5")
    pages.balance("2026-11", h, "100")
    pages.finish("2026-11")
    pages.save("/undo")
    book = pages.book()
    assert book.finished == [] and pages.amounts(blank) == {"2026-10": 500}


def test_undo_refuses_once_something_else_changed(pages):
    _, h = pages.account("Everyday")
    pages.balance("2026-11", h, "100")
    pages.finish("2026-11")
    pages.balance("2026-12", h, "200")
    assert "can&#39;t be undone" in pages.post("/undo").text
    assert pages.amounts(h)["2026-12"] == 20000


def test_all_months_grid(pages):
    _, h = pages.account("Everyday")
    pages.balance("2026-03", h, "100")
    pages.finish("2026-03")
    page = pages.get("/check-in/all").text
    assert "2026/27" in page and f'id="cell-{h}-2026-12"' in page
    assert 'placeholder="100"' in page
    page = pages.get("/check-in/all?year=2025").text
    assert 'value="100"' in page and page.count('class="cell"') == 12
    assert pages.get("/check-in/all?year=1850").status_code == 200


def test_typo_flag_only_while_the_month_is_open(pages):
    _, h = pages.account("Everyday")
    pages.balance("2026-11", h, "1000")
    pages.finish("2026-11")
    pages.balance("2026-12", h, "10000")
    assert "Typo?" in pages.get("/check-in/2026-12").text
    pages.finish("2026-12")
    assert "Typo?" not in pages.get("/check-in/2026-12").text
