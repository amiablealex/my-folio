import pytest
from sqlalchemy import select

from my_folio.models import (
    Account,
    AccountType,
    AssetClass,
    Holding,
    HoldingLabel,
    Label,
    Provider,
    Setting,
    Strategy,
    TaxStatus,
    Unit,
)


def one(pages, model, name):
    with pages.db() as s:
        return s.scalars(select(model).where(model.name == name)).first()


def names(pages, model):
    with pages.db() as s:
        return [r.name for r in s.scalars(select(model).order_by(model.id))]


def test_providers_are_added_as_they_are_typed(pages):
    a, _ = pages.account("Everyday", provider="Oakbank")
    pages.account("Bills", provider="oakbank")
    pages.save(f"/setup/account/{a}/provider", "Harbour")
    assert names(pages, Provider) == ["Oakbank", "Harbour"]
    row = one(pages, Provider, "Oakbank")
    assert "in use" in pages.save(f"/setup/list/provider/{row.id}/delete", ok=False).text


@pytest.mark.parametrize(
    "share,ok", [("50", True), ("33.33%", True), ("0", False), ("101", False), ("half", False)]
)
def test_my_share(pages, share, ok):
    a, _ = pages.account("Flat", "Property")
    pages.save(f"/setup/account/{a}/share", share, ok=ok)


def test_closing_keeps_history_and_deleting_does_not(pages):
    a, h = pages.account("Old saver")
    for month in ("2026-11", "2026-12"):
        pages.balance(month, h, "100")
    pages.finish("2026-11")
    pages.save(f"/setup/account/{a}/close")
    book = pages.book()
    assert (book.total("2026-11"), book.total("2026-12")) == (10000, 0)
    assert "Reopen" in pages.get("/setup").text
    pages.save(f"/setup/account/{a}/reopen")
    assert pages.book().total("2026-12") == 10000
    pages.save(f"/setup/account/{a}/delete")
    assert pages.book().total("2026-11") == 0
    pages.save("/undo")
    assert pages.book().total("2026-11") == 10000


def test_closing_after_the_month_is_finished_starts_next_month(pages):
    a, h = pages.account("Old saver")
    pages.balance("2026-12", h, "100")
    pages.finish("2026-12")
    pages.save(f"/setup/account/{a}/close")
    assert pages.book().total("2026-12") == 10000


def test_type_settings_apply_to_every_account(pages):
    _, h = pages.account("Loan")
    pages.balance("2026-11", h, "100")
    t = one(pages, AccountType, "Current account")
    pages.save(f"/setup/list/type/{t.id}/owed", "1")
    assert pages.book().total("2026-11") == -10000
    pages.save(f"/setup/list/type/{t.id}/holdings", "1")
    assert "Edit" in pages.get("/check-in/2026-11").text
    assert pages.book().total("2026-11") == -10000


def test_an_account_always_has_somewhere_for_its_balance(pages):
    a, h = pages.account("Shares ISA", "S&S ISA")
    assert h is None
    t = one(pages, AccountType, "Cash ISA")
    pages.save(f"/setup/account/{a}/type", str(t.id))
    with pages.db() as s:
        assert [x.name for x in s.get(Account, a).holdings] == ["Shares ISA"]


def test_lists(pages):
    pages.save("/setup/list/class", name="Gold")
    assert "already there" in pages.save("/setup/list/class", ok=False, name="Gold").text
    gold = one(pages, AssetClass, "Gold")
    pages.save(f"/setup/list/class/{gold.id}/name", "Precious metals")
    pages.save(f"/setup/list/class/{gold.id}/delete")
    assert "Precious metals" not in names(pages, AssetClass)
    pages.save("/setup/list/type", name="Junior ISA")
    assert one(pages, AccountType, "Junior ISA").class_id
    cash = one(pages, AssetClass, "Cash")
    assert "in use" in pages.save(f"/setup/list/class/{cash.id}/delete", ok=False).text
    assert (
        "in use"
        in pages.save(
            f"/setup/list/tax/{one(pages, TaxStatus, 'Taxable').id}/delete", ok=False
        ).text
    )


def test_accounts_can_be_reordered(pages):
    pages.account("A")
    b, _ = pages.account("B")
    pages.save(f"/setup/account/{b}/up")
    assert [a.name for a in pages.book().accounts] == ["B", "A"]


def test_missing_rows_get_a_message(pages):
    for url in (
        "/setup/account/99/close",
        "/setup/holding/99/delete",
        "/strategy/label/99/up",
        "/check-in/2026-11/amount/99",
        "/strategy/99/copy",
    ):
        assert "no longer here" in pages.save(url, "1", ok=False).text


def test_names_are_shown_as_text(pages):
    pages.account("<b>Bold</b>")
    for url in ("/setup", "/check-in", "/strategy"):
        page = pages.get(url).text
        assert "<b>Bold" not in page and "&lt;b&gt;Bold" in page


# ── Strategy ─────────────────────────────────────────────────────────────


def test_both_starting_strategies_are_there_once(pages):
    pages.post("/sign-out")
    pages.sign_in()
    assert names(pages, Strategy) == ["Security to freedom", "Now, soon, later"]
    assert names(pages, Label)[0] == "Operational"


def test_a_holding_can_differ_from_its_account(pages):
    a, _ = pages.account("Shares ISA", "S&S ISA")
    for _ in range(2):
        pages.save(f"/check-in/holding/{a}")
    with pages.db() as s:
        x, y = [h.id for h in s.query(Holding).order_by(Holding.id)]
    pages.balance("2026-11", x, "100")
    pages.balance("2026-11", y, "40")
    pages.finish("2026-11")
    goals, free = one(pages, Label, "3. Goals"), one(pages, Label, "5. Freedom")
    sid = goals.strategy_id
    pages.save(f"/strategy/{sid}/place/account/{a}", str(free.id))
    pages.save(f"/strategy/{sid}/place/holding/{y}", str(goals.id))
    page = pages.get("/strategy").text
    assert f'id="value-{free.id}" data-part><span class="n amt mid"><span class="v">£100<' in page
    assert f'id="value-{goals.id}" data-part><span class="n amt mid"><span class="v">£40<' in page
    pages.save(f"/strategy/{sid}/place/holding/{y}", "")
    assert f'id="value-{free.id}" data-part><span class="n amt mid"><span class="v">£140<' in (
        pages.get("/strategy").text
    )


def test_copy_brings_labels_and_places(pages):
    a, _ = pages.account("Everyday")
    label = one(pages, Label, "Operational")
    pages.save(f"/strategy/{label.strategy_id}/place/account/{a}", str(label.id))
    pages.save(f"/strategy/label/{label.id}/target", "3,500")
    pages.save(f"/strategy/{label.strategy_id}/copy")
    page = pages.get("/strategy").text
    assert "Security to freedom copy" in page and 'value="3,500"' in page
    assert "1 unassigned" not in page
    copy = one(pages, Strategy, "Security to freedom copy")
    r = pages.save(f"/strategy/{copy.id}/place/account/{a}", str(label.id), ok=False)
    assert "another strategy" in r.text


def test_deleting_a_label_unassigns_and_undo_brings_it_back(pages):
    a, _ = pages.account("Everyday")
    label = one(pages, Label, "Operational")
    pages.save(f"/strategy/{label.strategy_id}/place/account/{a}", str(label.id))
    pages.save(f"/strategy/label/{label.id}/delete")
    assert "1 unassigned" in pages.get("/strategy").text
    pages.save("/undo")
    page = pages.get("/strategy").text
    assert "1 unassigned" not in page


def test_switching_and_deleting_strategies(pages):
    first, second = (one(pages, Strategy, n) for n in ("Security to freedom", "Now, soon, later"))
    pages.save("/strategy/use", str(second.id))
    assert "Keep in cash." in pages.get("/strategy").text
    pages.save(f"/strategy/{second.id}/delete")
    assert "Not spendable." in pages.get("/strategy").text
    assert "at least one" in pages.save(f"/strategy/{first.id}/delete", ok=False).text
    with pages.db() as s:
        assert s.get(Setting, "strategy").value == str(first.id)
        assert s.query(Label).filter_by(strategy_id=second.id).count() == 0


def test_reordering_and_adding_labels(pages):
    label = one(pages, Label, "1. Security")
    pages.save(f"/strategy/label/{label.id}/up")
    pages.save(f"/strategy/{label.strategy_id}/label")
    with pages.db() as s:
        rows = s.get(Strategy, label.strategy_id).labels
        assert [r.name for r in rows][:2] == ["1. Security", "Operational"]
        assert rows[-1].name == "New label"
        assert s.query(HoldingLabel).count() == 0


def test_a_new_holding_is_left_open_for_naming(pages):
    a, _ = pages.account("Shares ISA", "S&S ISA")
    assert "+ Holding" in pages.get("/check-in/2026-12").text

    def add(page):
        headers = {"X-Requested-With": "fetch", "Referer": f"http://localhost{page}"}
        return pages.c.post(f"/check-in/holding/{a}", headers=headers).location

    assert add("/check-in/2026-12") == f"/check-in/2026-12?edit={a}"
    assert add("/setup?account=99") == f"/setup?account={a}"
    assert 'value="New holding"' in pages.get(f"/check-in/2026-12?edit={a}").text


def unit_ids(pages):
    with pages.db() as s:
        return {u.name: u.id for u in s.query(Unit)}


def test_units_come_from_a_list(pages):
    a, h = pages.account("Euro savings", "Easy-access savings")
    pages.save("/setup/list/unit", name="chf")
    ids = unit_ids(pages)
    assert sorted(ids) == ["BTC", "CHF", "ETH", "EUR", "USD"]
    pages.save(f"/setup/holding/{h}/unit", str(ids["CHF"]))
    assert "CHF is in use" in pages.save(f"/setup/list/unit/{ids['CHF']}/delete", ok=False).text
    pages.save(f"/setup/holding/{h}/unit", "")
    pages.save(f"/setup/list/unit/{ids['CHF']}/delete")
    assert "CHF" not in unit_ids(pages)


@pytest.mark.parametrize(
    "typed,says",
    [
        ("5000", "Amounts go in Check-in"),
        ("£1,200.50", "Amounts go in Check-in"),
        ("gbp", "already there"),
        ("£", "already there"),
        ("btc", "already there"),
    ],
)
def test_an_amount_is_not_a_unit(pages, typed, says):
    assert says in pages.save("/setup/list/unit", name=typed, ok=False).text
    assert (
        says in pages.save(f"/setup/list/unit/{unit_ids(pages)['EUR']}/name", typed, ok=False).text
    )


def test_a_home_needs_no_provider(pages):
    a, h = pages.account("Home", "Property", provider="")
    pages.balance("2026-11", h, "300000")
    pages.finish("2026-11")
    assert "No provider" in pages.get("/?by=provider").text
    pages.save(f"/setup/account/{a}/provider", "Land Co")
    pages.save(f"/setup/account/{a}/provider", "")
    assert pages.book().accounts[0].provider is None
    pages.save(f"/setup/account/{a}/close")
    assert "Closed 1" in pages.get("/setup").text


def test_a_wallet_is_one_line_and_an_exchange_has_holdings(pages):
    a, h = pages.account("BTC wallet", "Crypto wallet", provider="")
    b, none = pages.account("Exchange", "Crypto exchange", provider="Oakbank")
    assert h and none is None
    assert "0 holdings" in pages.get("/setup").text
    assert f'id="unit-{h}"' in pages.get(f"/setup?account={a}").text
    assert "+ Holding" in pages.get(f"/setup?account={b}").text


def test_one_card_for_an_account_wherever_it_is_opened(pages):
    saver, _ = pages.account("Saver", "Easy-access savings")
    card, _ = pages.account("Card", "0% card")
    for path in (f"/setup?account={saver}", f"/savings?account={saver}"):
        shown = pages.get(path).text.split("<dialog")[1]
        assert f'id="rate-{saver}"' in shown and f'id="provider-{saver}"' in shown
    for path in (f"/setup?account={card}", f"/cards?account={card}"):
        shown = pages.get(path).text.split("<dialog")[1]
        assert (
            f'id="limit-{card}"' in shown
            and "0% ends" in shown
            and f'id="rate-{card}"' not in shown
        )
    for path in ("/setup", "/setup?account=999", "/savings", "/cards"):
        assert "<dialog" not in pages.get(path).text
