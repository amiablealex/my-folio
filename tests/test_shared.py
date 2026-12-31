import io
import re
from datetime import date

import pytest
from conftest import PASSWORD, Pages, code_in, invited
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from my_folio import backups, household, money
from my_folio import db as database
from my_folio.budget.sums import Budget
from my_folio.models import BudgetItem, Category, ItemPrice, Renewal, Setting


class Someone(Pages):
    """A browser signed in as one of the two."""

    who = "Sam"

    @property
    def person(self):
        return self.app.people.by_name(self.who)

    def db(self):
        s = Session(database.make_engine(self.person.db_path, self.person.unlock(PASSWORD)))
        self.looking.append(s)
        return s

    def house(self):
        own = self.db()
        home = household.load(self.person, own)
        s = home.session()
        self.looking.append(s)
        house = household.House(s, home, self.person.id)
        house.line_up(own)
        return own, house

    def budget(self):
        self.kept = own, house = self.house()
        return Budget(own, date(2026, 12, 29), house)

    def line(self, name):
        with self.db() as s:
            shared = {b.name: b.id for b in self.house()[1].bills.values()} if self.home() else {}
            by = BudgetItem.shared_id == shared.get(name, "")
            return s.scalar(select(BudgetItem.id).where((BudgetItem.name == name) | by))

    def home(self):
        with self.db() as s:
            return s.get(Setting, "household")

    def add(self, name, amount, yearly=False, due=None, year=2026):
        with self.db() as s:
            category = s.scalar(select(Category.id).where(Category.name == "Essential bills"))
        often = "year" if yearly else "month"
        self.save("/budget/item", name=name, amount=amount, year=year, often=often,
                  category=category)  # fmt: skip
        with self.db() as s:
            item = s.scalar(select(BudgetItem.id).order_by(BudgetItem.id.desc()))
        if due:
            self.save(f"/budget/item/{item}/due", due)
        return item

    def share(self, *items):
        for item in items:
            self.save(f"/budget/item/{item}/share", "1")

    def bill(self, name):
        return next(b.id for b in self.house()[1].bills.values() if b.name == name)

    def terms(self, field, value, year=2026, **kw):
        return self.save(f"/budget/shared/terms/{year}/{field}", value, **kw)

    def monthly(self):
        """Take-home, each category that costs anything, and what is left, in £."""
        fall = self.budget().waterfall(2026)
        steps = {s["category"].name: s["value"] / 1200 for s in fall["steps"] if s["value"]}
        return fall["home"] / 1200, steps, fall["left"] / 1200

    def shared_page(self, **query):
        return self.c.get("/budget/shared", query_string=query).text


@pytest.fixture
def sam(app, pages):
    pages.__class__ = Someone
    pages.save("/setup/household", name="Jo")
    with pages.db() as s:
        pay = s.scalar(select(BudgetItem.id).where(BudgetItem.name == "Salary"))
    pages.save(f"/budget/item/{pay}/price/2026", "2000")
    return pages


@pytest.fixture
def jo(app, sam):
    code = code_in(sam.post("/setup/household/invite"))
    jo = Someone(app)
    jo.who = "Jo"
    jo.create("Jo", invite=code)
    yield jo
    for s in jo.looking:
        s.close()


@pytest.fixture
def bills(sam):
    """Made-up bills: £280 a month of regulars, and one extra that Jo pays."""
    items = sam.add("Energy", "70"), sam.add("Council tax", "200"), sam.add("Cover", "120", True)
    sam.share(*items)
    sam.save("/budget/item", name="TV", amount="20", share="extra")
    _pay(sam, "TV", 2)
    return sam


# ── Without a household nothing changes ──────────────────────────────────


def test_nothing_to_share_until_someone_is_added(pages):
    assert "Share bills with someone" in pages.get("/budget/shared").text
    pages.__class__ = Someone
    item = pages.add("Energy", "70")
    page = pages.get("/budget?open=2").text
    assert "Energy" in page and 'class="sh"' not in page
    pages.save(f"/budget/item/{item}/share", "1", ok=False)
    pages.save("/budget/shared/add", "new", ok=False)


def test_adding_someone_changes_no_figures(sam):
    item = sam.add("Energy", "70")
    assert sam.monthly() == (2000, {"Essential bills": 70}, 1930)
    sam.share(item)
    assert sam.monthly() == (2000, {"Essential bills": 70}, 1930)
    assert 'title="Shared"' in sam.get("/budget?open=2").text
    sam.save("/setup/household", name="Al", ok=False)  # one is the most


# ── The sums ─────────────────────────────────────────────────────────────


def test_a_flat_amount(bills, jo):
    bills.terms("flat", "100")
    sums = bills.budget().house.summary(2026)
    # Jo pays £100 across, of £280. The extra has nothing to do with it.
    assert (sums["total"], sums["parts"]) == (28000, {1: 18000, 2: 10000})
    # Sam gets £100 in, pays £280 of bills in full, and owes Jo half of the TV.
    assert bills.monthly() == (2100, {"Essential bills": 290}, 1810)
    assert jo.monthly() == (0, {"Essential bills": 110}, -110)
    mine, theirs = bills.get("/budget?open=2").text, jo.get("/budget?open=2").text
    assert "From Jo" in mine and "£10 " in _text(mine) and ">TV</a>" in mine
    assert "To Sam" in theirs and ">TV</a>" in theirs and "Energy" not in theirs
    assert "I pay Sam" in jo.shared_page() and "Jo pays me" in bills.shared_page()


def test_a_share_of_each_bill(bills, jo):
    bills.terms("flat", "100")
    bills.terms("method", "split")
    bills.terms("usual", "60")
    bills.save(f"/budget/shared/{bills.bill('Cover')}/share", "50")
    bills.save(f"/budget/shared/{bills.bill('Energy')}/paid_by", "2")
    # Jo: 40% of 70 + 200, and half of 10.
    sums = bills.budget().house.summary(2026)
    assert sums["parts"] == {1: 16700, 2: 11300}
    # Less the £70 Jo pays direct.
    assert (sums["owed"], sums["owes"]) == (4300, 2)
    # Both have their part of the TV too.
    assert bills.monthly() == (2000, {"Essential bills": 179}, 1821)
    assert jo.monthly() == (0, {"Essential bills": 121}, -121)
    page = bills.get("/budget?open=2").text
    assert "From Jo" not in page and "60%" in _text(page) and "50%" in _text(page)
    assert "40%" in _text(jo.get("/budget?open=2").text)
    assert "Jo owes me" in bills.shared_page() and "I owe Sam" in jo.shared_page()


def test_the_two_ways_agree(bills, jo):
    """When the flat amount is exactly what is owed, both leave the same."""
    bills.terms("usual", "60")
    bills.terms("flat", "112")
    flat = bills.monthly()[2], jo.monthly()[2]
    bills.terms("method", "split")
    assert (bills.monthly()[2], jo.monthly()[2]) == flat


def test_paying_more_than_the_bills(bills):
    bills.terms("flat", "300")
    sums = bills.budget().house.summary(2026)
    assert sums["parts"] == {1: 0, 2: 28000} and sums["over"] == 2000
    assert "more than the bills" in bills.shared_page()


def test_who_owes_whom_can_go_the_other_way(bills, jo):
    bills.terms("method", "split")
    bills.terms("usual", "95")
    bills.save(f"/budget/shared/{bills.bill('Energy')}/paid_by", "2")
    sums = bills.budget().house.summary(2026)
    assert (sums["owed"], sums["owes"]) == (5600, 1)
    assert "I owe Jo" in bills.shared_page() and "Sam owes me" in jo.shared_page()


def test_parts_always_add_up(bills):
    bills.terms("method", "split")
    bills.terms("usual", "66.67")
    house = bills.budget().house
    for bill in house.bills.values():
        for pence in (1, 99, 1001, 7277):
            assert house.part(pence, bill, 2026, 1) + house.part(pence, bill, 2026, 2) == pence


def test_each_year_keeps_its_own_way_and_carries_on(bills):
    bills.terms("flat", "100")
    bills.terms("method", "split", year=2027)
    bills.terms("usual", "60", year=2027)
    house = bills.budget().house
    assert [house.terms(y).method for y in (2025, 2026, 2027, 2028)] == [
        "flat", "flat", "split", "split"]  # fmt: skip
    assert [house.flat(y) for y in (2025, 2026, 2027)] == [0, 10000, 0]
    bills.terms("flat", "100", year=2040, ok=False)


def test_pots_and_charts_use_my_part(bills):
    bills.terms("method", "split")
    bills.terms("usual", "60")
    bills.save(f"/budget/item/{bills.line('Cover')}/due", "2027-02-01")
    budget = bills.budget()
    chart = budget.bills_chart(budget.items, 2026)
    assert chart["whole"] == 7200  # 60% of £120
    assert budget.coming_up()[0]["price"] == 12000  # what the bill itself will be


# ── One bill, seen by both ───────────────────────────────────────────────


def test_either_can_change_a_bill(bills, jo):
    item = jo.line("Energy")
    jo.save(f"/budget/item/{item}/price/2026", "75")
    jo.save(f"/budget/item/{item}/due", "2027-03-02")
    jo.save(f"/budget/shared/{jo.bill('Energy')}/provider", "Volt")
    jo.save(f"/budget/shared/{jo.bill('Energy')}/care", "2")
    budget = bills.budget()
    energy = next(i for i in budget.items if i.name == "Energy")
    assert budget.price(energy, 2026) == 7500 and energy.due == date(2027, 3, 2)
    page = bills.shared_page(bill=energy.id, log="all")
    assert 'value="Volt"' in page
    log = re.sub(r"<[^>]+>|\s+", " ", page.split('id="log"')[1])
    log = " ".join(log.split())
    assert "Jo changed Energy for 2026/27 from £70 to £75" in log
    assert "Jo took on looking after Energy" in log
    assert "Jo changed the date of Energy to 2 Mar 2027" in log
    assert "Jo joined" in log and "I shared Energy" in log


def test_only_the_first_person_sets_the_terms(bills, jo):
    for field, value in (("flat", "1"), ("method", "split"), ("usual", "1")):
        jo.terms(field, value, ok=False)
    for path in ("invite", "stop", "remove", "name"):
        jo.save(f"/setup/household/{path}", "X", ok=False)
    assert "Sharing bills with" in jo.get("/setup").text


def test_a_tick_is_the_same_for_both(bills, jo):
    bills.save(f"/budget/item/{bills.line('Cover')}/due", "2027-01-14")
    jo.pay(jo.line("Cover"), "120")
    done = bills.budget().to_renew()["Done"]
    assert [r["item"].name for r in done] == ["Cover"]
    assert done[0]["item"].due == date(2028, 1, 14)
    assert "1 of 1 done" in bills.get("/budget/renewals").text
    bills.save(f"/budget/item/{bills.line('Cover')}/unpaid/2026")
    assert jo.budget().to_renew()["Soon"][0]["item"].due == date(2027, 1, 14)
    log = jo.shared_page(log="all").split('id="log"')[1]
    assert "Sam marked Cover as not paid" in log and "I marked Cover as paid" in log
    # A mistake put right by the same person leaves nothing behind.
    lines = log.count("Cover as")
    jo.pay(jo.line("Cover"), "120")
    jo.save(f"/budget/item/{jo.line('Cover')}/unpaid/2026")
    assert jo.shared_page(log="all").count("Cover as") == lines


def test_a_bill_added_by_one_appears_for_the_other(bills, jo):
    item = jo.add("Vet", "15")
    jo.share(item)
    assert "Vet" in bills.shared_page()
    budget = bills.budget()
    assert next(i for i in budget.items if i.name == "Vet").category_id
    # Deleting it takes it away from both.
    bills.save(f"/budget/item/{bills.line('Vet')}/delete")
    assert "Vet" not in [i.name for i in jo.budget().items]
    bills.save("/undo")
    assert "Vet" in [i.name for i in jo.budget().items]


def test_sharing_moves_everything_and_can_be_undone(sam):
    item = sam.add("Cover", "120", True, "2027-01-14", year=2025)
    sam.save(f"/budget/item/{item}/price/2026", "130")
    sam.pay(item, "130")
    sam.share(item)
    budget = sam.budget()
    line = next(i for i in budget.items if i.name == "Cover")
    assert line.id == item and line.yearly and line.due == date(2028, 1, 14)
    assert (budget.price(line, 2025), budget.price(line, 2026)) == (12000, 13000)
    assert budget.to_renew()["Done"]
    sam.save("/undo")
    with sam.db() as s:
        assert s.get(BudgetItem, item).name == "Cover" and not s.get(BudgetItem, item).shared_id
    assert not sam.house()[1].bills
    # And back again without undo.
    sam.share(item)
    sam.save(f"/budget/item/{item}/share", "0")
    with sam.db() as s:
        row = s.get(BudgetItem, item)
        assert (row.name, row.yearly, row.due, row.shared_id) == (
            "Cover", True, date(2028, 1, 14), None)  # fmt: skip
        assert s.query(ItemPrice).filter_by(item_id=item).count() == 2
        assert s.query(Renewal).filter_by(item_id=item).count() == 1


def test_a_bill_no_longer_shared_goes_to_whoever_pays_it(bills, jo):
    bills.save(f"/budget/item/{bills.line('TV')}/share", "0")
    assert "TV" not in [i.name for i in bills.budget().items]
    own = {i.name: i.shared_id for i in jo.budget().items}
    assert own["TV"] is None
    jo.save(f"/budget/item/{jo.line('Energy')}/share", "0")
    assert "Energy" not in [i.name for i in jo.budget().items]
    bills.get("/budget")
    with bills.db() as s:
        energy = s.scalar(select(BudgetItem).where(BudgetItem.name == "Energy"))
        assert energy.shared_id is None and s.get(ItemPrice, (energy.id, 2026)).pence == 7000


def test_deleting_a_category_keeps_the_bills(bills):
    with bills.db() as s:
        category = s.scalar(select(Category.id).where(Category.name == "Essential bills"))
    bills.save(f"/budget/category/{category}/delete")
    assert {"Energy", "Council tax", "Cover"} <= {i.name for i in bills.budget().items}


def test_undoing_something_private_leaves_later_shared_changes(bills, jo):
    item = bills.add("Gym", "30")
    bills.save(f"/budget/item/{item}/delete")
    jo.save(f"/budget/item/{jo.line('Energy')}/price/2026", "99")
    bills.save("/undo")
    budget = bills.budget()
    names = {i.name: i for i in budget.items}
    assert "Gym" in names and budget.price(names["Energy"], 2026) == 9900


def test_undoing_a_shared_change_after_theirs_is_refused(bills, jo):
    bills.save(f"/budget/item/{bills.line('Cover')}/delete")
    jo.save(f"/budget/item/{jo.line('Energy')}/price/2026", "99")
    bills.save("/undo", ok=False)
    assert jo.budget().price(next(i for i in jo.budget().items if i.name == "Energy"), 2026) == 9900


# ── Who can open what ────────────────────────────────────────────────────


def test_each_has_the_whole_app_and_sees_only_the_shared_bills(bills, jo):
    bills.add("Secret present", "40")
    bills.account("Hidden account")
    pages = "check-in budget budget/pots budget/renewals budget/shared investments savings cards"
    for path in ("", *pages.split(), "strategy", "setup", "settings"):
        page = jo.get("/" + path)
        assert page.status_code == 200, path
        assert "Secret present" not in page.text and "Hidden account" not in page.text
        assert "2,000" not in page.text  # Sam's salary


def test_the_shared_file_is_encrypted_with_its_own_key(bills):
    with bills.db() as s:
        home = household.load(bills.person, s)
    raw = home.path.read_bytes()
    assert not raw.startswith(b"SQLite") and b"Energy" not in raw
    assert not household._reads(home.path, bills.person.unlock(PASSWORD))
    assert home.path.stat().st_mode & 0o077 == 0 or __import__("os").name == "nt"


def test_an_invite_holds_the_key_only_in_locked_form(bills, app):
    code = code_in(bills.post("/setup/household/invite"))
    [(_, gift)] = app.invites._codes.values()
    with bills.db() as s:
        key = household.load(bills.person, s).key
    assert key.hex() not in str(gift) and code not in str(gift)


def test_stopping_locks_them_out_for_good(bills, jo, app):
    with jo.db() as s:
        note = s.get(Setting, "household").value
    jo.add("Vet", "15")
    assert "Has a login" in bills.get("/setup").text
    bills.save("/setup/household/invite", ok=False)
    bills.save("/setup/household/stop")
    old = household.from_note(jo.person.folder.parent.parent, note)
    assert not old.opens()  # even with the key they kept
    page = jo.get("/budget?open=2").text
    assert "no longer shared with you" in page and "Energy" not in page and "Vet" in page
    assert jo.home() is None
    assert "Energy" in bills.shared_page()
    # They can come back with a new code, from their own Setup.
    code = code_in(bills.post("/setup/household/invite"))
    jo.save("/setup/household/join", code="WRONG", ok=False)
    jo.save("/setup/household/join", code=code.lower())
    assert "Energy" in jo.shared_page()
    jo.save("/setup/household/join", code=code, ok=False)


def test_a_new_code_replaces_the_one_before(sam, app):
    first = code_in(sam.post("/setup/household/invite"))
    second = code_in(sam.post("/setup/household/invite"))
    assert not app.invites.gift(first.replace("-", ""))
    assert app.invites.gift(second.replace("-", ""))


def test_removing_the_household_gives_the_bills_back(bills):
    folder = household.load(bills.person, bills.db()).path.parent
    bills.save("/setup/household/remove")
    assert not folder.exists() and bills.home() is None
    with bills.db() as s:
        lines = s.scalars(select(BudgetItem).where(BudgetItem.category_id.is_not(None))).all()
        assert {i.name for i in lines} == {"Energy", "Council tax", "Cover", "TV"}
        assert not any(i.shared_id for i in lines)
    assert "Share bills with someone" in bills.get("/budget/shared").text


def test_deleting_logins(bills, jo):
    folder = household.load(bills.person, bills.db()).path.parent
    jo.post("/settings/delete", {"current": PASSWORD})
    assert "Has a login" not in bills.get("/setup").text and "Energy" in bills.shared_page()
    bills.post("/settings/delete", {"current": PASSWORD})
    assert not folder.exists()


def test_a_later_version_of_the_shared_file_is_refused(bills):
    with bills.db() as s:
        home = household.load(bills.person, s)
    with home.engine.begin() as c:
        c.exec_driver_sql("PRAGMA user_version = 99")
    bills.post("/sign-out")
    assert "newer version" in bills.sign_in().text


# ── Backups ──────────────────────────────────────────────────────────────


def _latest(app, someone):
    return backups.listing(app.config["BACKUP_DIR"], someone.person)[0]


def test_restoring_leaves_the_shared_bills_unless_asked(bills, jo, app):
    bills.post("/settings/backup")
    old = _latest(app, bills).id
    energy = bills.line("Energy")
    jo.save(f"/budget/item/{energy and jo.line('Energy')}/price/2026", "99")
    bills.add("Gym", "30")
    price = lambda who: next(  # noqa: E731
        b.price(i, 2026) for b in [who.budget()] for i in b.items if i.name == "Energy"
    )
    bills.post("/settings/restore", {"backup": old})
    assert price(bills) == 9900 and "Gym" not in [i.name for i in bills.budget().items]
    bills.post("/settings/restore", {"backup": old, "shared": "1"})
    assert price(bills) == price(jo) == 7000
    # Jo's own backup can't put the shared bills back.
    jo.post("/settings/backup")
    bills.save(f"/budget/item/{bills.line('Energy')}/price/2026", "50")
    jo.post("/settings/restore", {"backup": _latest(app, jo).id, "shared": "1"})
    assert price(jo) == price(bills) == 5000


def test_a_backup_from_before_the_key_changed(bills, jo, app):
    bills.post("/settings/backup")
    old = _latest(app, bills).id
    bills.save("/setup/household/stop")
    bills.save(f"/budget/item/{bills.line('Energy')}/price/2026", "50")
    bills.post("/settings/restore", {"backup": old})
    assert "£50" in bills.shared_page()
    bills.post("/settings/restore", {"backup": old, "shared": "1"})
    assert "£70" in bills.shared_page()
    assert "Energy" not in jo.get("/budget?open=2").text  # still locked out


def test_moving_to_a_new_machine(bills, jo, app, make_app, tmp_path):
    copies = {}
    for who in (bills, jo):
        who.post("/settings/backup")
        copies[who.who] = _latest(app, who).path.read_bytes()
    new = make_app(DATA_DIR=tmp_path / "new", BACKUP_DIR=tmp_path / "new-backups")
    form = lambda who, **more: {  # noqa: E731
        "how": "restore", "password": PASSWORD, "file": (io.BytesIO(copies[who]), "b.zip"), **more
    }  # fmt: skip
    first = Someone(new)
    first.post("/new-login", form("Sam"))
    assert "Energy" in first.get("/budget/shared").text
    assert "Has a login" not in first.get("/setup").text
    code = code_in(first.post("/setup/household/invite"))
    second = Someone(new)
    second.who = "Jo"
    second.post("/new-login", form("Jo", invite=code))
    assert "Energy" in second.get("/budget/shared").text
    assert "Has a login" in first.get("/setup").text
    second.save(f"/budget/item/{second.line('Energy')}/price/2026", "71")
    assert "£71" in first.shared_page()


def test_removing_then_restoring_brings_the_household_back(bills, app):
    bills.post("/settings/backup")
    old = _latest(app, bills).id
    bills.save("/setup/household/remove")
    bills.post("/settings/restore", {"backup": old})
    assert "Energy" in bills.shared_page()


def test_a_shared_file_that_is_damaged(bills, app):
    bills.post("/settings/backup")
    old = _latest(app, bills).id
    with bills.db() as s:
        path = household.load(bills.person, s).path
    path.write_bytes(b"x" * 4096)
    assert "can't be opened" in bills.shared_page() and bills.get("/budget").status_code == 200
    assert "can't be opened" in bills.get("/setup").text
    bills.post("/settings/restore", {"backup": old, "shared": "1"})
    assert "Energy" in bills.shared_page()


def test_signing_out_backs_up_what_the_other_changed(bills, jo, app):
    bills.post("/sign-out")
    count = lambda: len(backups.listing(app.config["BACKUP_DIR"], bills.person))  # noqa: E731
    before = count()
    jo.save(f"/budget/item/{jo.line('Energy')}/price/2026", "99")
    bills.sign_in()
    bills.post("/sign-out")
    assert count() == before + 1
    bills.sign_in()
    bills.post("/sign-out")
    assert count() == before + 1  # nothing changed this time


def test_names_are_checked(pages):
    pages.save("/setup/household", name="<b>", ok=False)
    pages.save("/setup/household", name="sam", ok=False)
    invited(pages, "Al")
    pages.save("/setup/household/name", "Alma")
    assert "Alma" in pages.get("/setup").text


def test_bad_values_are_refused(bills):
    bill = bills.bill("Energy")
    for field, value in (("paid_by", "3"), ("paid_by", ""), ("care", "9"), ("share", "101"),
                         ("notes", "x" * 501)):  # fmt: skip
        bills.save(f"/budget/shared/{bill}/{field}", value, ok=False)
    bills.save("/budget/shared/nothing/notes", "x", ok=False)
    bills.terms("method", "other", ok=False)
    bills.terms("flat", "-5", ok=False)
    bills.save(f"/budget/shared/{bill}/share", "0")
    bills.save(f"/budget/shared/{bill}/share", "")
    flat = bills.db().scalar(select(BudgetItem.id).where(BudgetItem.shared_id == "flat"))
    bills.save(f"/budget/item/{flat}/price/2026", "5", ok=False)
    bills.save(f"/budget/item/{flat}/delete", ok=False)


# ── Extras: who paid this time, and who owes whom ────────────────────────


def _extra(who, name, amount, due=None, share=None):
    """A yearly bill either might pay."""
    item = who.add(name, amount, True, due)
    who.save("/budget/shared/add?to=extras", str(item))
    if share:
        who.save(f"/budget/shared/{who.bill(name)}/share", share)
    return item


def _pay(by, name, who, year=2026, **more):
    """Mark it as paid, or say that it was the other one."""
    budget, bill = by.budget(), by.bill(name)
    done = budget.house.payment(budget.house.bills[bill], year)
    if done:
        return by.save(f"/budget/shared/payment/{done.id}/who", str(who))
    line = by.line(name)
    price = budget.price(next(i for i in budget.items if i.id == line), year)
    return by.pay(line, str(price / 100), who=str(who), year=year, **more)


def _owed(someone):
    found = someone.budget().house.balance()
    return (
        found["who"],
        found["net"],
        [(r["bill"].name, r["who"], r["pence"]) for r in found["rows"]],
    )


def _text(page):
    return " ".join(re.sub(r"<[^>]+>|\s+", " ", page).replace("•••", "").split())


def test_the_total_owed_is_the_bills_added_up(sam, jo):
    for name, amount in (("Car insurance", "200"), ("Car tax", "800"), ("Vet", "200")):
        _extra(sam, name, amount)
    _pay(sam, "Car insurance", 1)
    _pay(jo, "Car tax", 1)  # either can say who paid
    assert _owed(sam) == (2, 50000, [("Car tax", 2, 40000), ("Car insurance", 2, 10000)])
    _pay(jo, "Vet", 2)
    rows = [("Vet", 1, 10000), ("Car tax", 2, 40000), ("Car insurance", 2, 10000)]
    assert _owed(sam) == _owed(jo) == (2, 40000, rows)
    mine, theirs = _text(sam.shared_page()), _text(jo.shared_page())
    for line in ("Jo owes me £400", "£500 less £100", "Jo owes me £100", "I owe Jo £100"):
        assert line in mine, line
    for line in ("I owe Sam £400", "I owe Sam £100", "Sam owes me £100"):
        assert line in theirs, line


def test_a_split_for_each_bill(sam, jo):
    _extra(sam, "Car insurance", "450", share="60")
    _pay(sam, "Car insurance", 1)
    assert _owed(sam) == (2, 18000, [("Car insurance", 2, 18000)])
    _pay(sam, "Car insurance", 2)  # it was Jo who paid
    assert _owed(sam) == (1, 27000, [("Car insurance", 1, 27000)])
    # Each types their own share, and a change counts for this year's payment.
    jo.save(f"/budget/shared/{jo.bill('Car insurance')}/share", "100")
    assert _owed(sam) == (2, 0, [])
    jo.save(f"/budget/shared/{jo.bill('Car insurance')}/share", "")
    sam.terms("usual", "70")
    assert _owed(sam) == (1, 31500, [("Car insurance", 1, 31500)])
    # A new price does too.
    jo.save(f"/budget/item/{jo.line('Car insurance')}/price/2026", "100")
    assert _owed(sam)[1] == 7000


def test_each_budget_has_its_own_part_whoever_pays(sam, jo):
    _extra(sam, "Car insurance", "1200", share="60")
    for who in (None, 1, 2):
        if who:
            _pay(sam, "Car insurance", who)
        assert sam.monthly()[1] == {"Essential bills": 60}
        assert jo.monthly()[1] == {"Essential bills": 40}


def test_extras_leave_the_flat_amount_alone(bills):
    bills.terms("flat", "100")
    before = bills.budget().house.summary(2026)
    _extra(bills, "Car insurance", "450")
    _pay(bills, "Car insurance", 2)
    assert bills.budget().house.summary(2026) == before


def test_paying_ticks_off_the_renewal(sam, jo):
    _extra(sam, "Car insurance", "450", "2027-01-30")
    sam.save(f"/budget/shared/{sam.bill('Car insurance')}/care", "2")
    assert "I'm on it" in jo.shared_page().replace("&#39;", "'")
    _pay(sam, "Car insurance", 2)
    [row] = sam.budget().to_renew()["Done"]
    assert row["item"].due == date(2028, 1, 30) and row["record"].who == 2
    assert row["item"].bill.care is None  # that was for this time
    _pay(sam, "Car insurance", 1)
    assert sam.budget().to_renew()["Done"][0]["record"].who == 1
    sam.save(f"/budget/item/{sam.line('Car insurance')}/unpaid/2026")  # not paid after all
    [row] = sam.budget().to_renew()["Soon"]
    assert row["item"].due == date(2027, 1, 30) and _owed(sam)[2] == []
    assert "Mark as paid" in jo.get("/budget/renewals").text


def test_regulars_are_all_a_month(bills):
    """What each adds to the total, whether it is paid monthly or yearly."""
    bills.terms("method", "split")
    page = _text(bills.shared_page())
    total = bills.budget().house.summary(2026)["total"]
    assert "£120 /y £10 £5" in page
    assert f"Total a month £{total // 100} " in page
    # Next year's page goes one year further, so it can be planned as well.
    card = bills.shared_page(year=2027, bill=bills.line("Cover")).split("<dialog")[1]
    assert "2027/28" in card and "2028/29" in card


def test_an_overdue_extra(sam, jo):
    item = _extra(sam, "Car tax", "195", "2027-11-29")  # this year's was never recorded
    page = _text(sam.shared_page())
    assert "29 Nov" in page and "days late" in page and "Not needed" in page
    sam.pay(item, "195", who="2", year=2026, paid="2026-11-28", next="2027-11-29")
    assert "✓ 28 Nov · Jo" in _text(sam.shared_page())
    jo.save(f"/budget/item/{jo.line('Car tax')}/paid/2026", "2026-11-27")
    assert "✓ 27 Nov · Jo" in _text(sam.shared_page())
    assert _owed(sam) == (1, 9750, [("Car tax", 1, 9750)])


def test_each_time_is_kept_apart(sam, jo, monkeypatch):
    _extra(sam, "Car insurance", "400", "2027-01-30")
    _pay(sam, "Car insurance", 1)
    _pay(sam, "Car insurance", 2, year=2027)
    sam.save(f"/budget/item/{sam.line('Car insurance')}/price/2027", "500")
    house = sam.budget().house
    [bill] = house.extras
    assert [(p.year, p.who, p.due) for p in house.payments[bill.id]] == [
        (2027, 2, date(2028, 1, 30)), (2026, 1, date(2027, 1, 30))]  # fmt: skip
    assert bill.due == date(2029, 1, 30)
    assert _owed(sam) == (1, 5000, [("Car insurance", 1, 25000), ("Car insurance", 2, 20000)])
    # What is owed from another year is still on the list.
    assert "2026/27" in _text(sam.shared_page(year=2027)).split("To pay back")[1]
    # A split changed next year leaves this year's as it was.
    monkeypatch.setattr("my_folio.money.this_month", lambda day=None: "2027-06")
    sam.save(f"/budget/shared/{bill.id}/share", "0")
    assert _owed(sam)[2] == [("Car insurance", 2, 20000)]


def test_paying_back(sam, jo):
    for name in ("Car insurance", "Car tax"):
        _extra(sam, name, "200")
        _pay(sam, name, 1)
    tax = next(r["payment"].id for r in sam.budget().house.owing() if r["bill"].name == "Car tax")
    jo.save(f"/budget/shared/payment/{tax}/settled", "1")
    assert _owed(sam) == (2, 10000, [("Car insurance", 2, 10000)])
    assert "Jo paid back £100" in _text(sam.shared_page())
    assert "I marked Car tax for 2026/27 as paid back" in _text(jo.shared_page())
    sam.save(f"/budget/shared/payment/{tax}/settled", "0")
    assert _owed(sam)[1] == 20000
    # One transfer for the lot, and a way back.
    sam.save("/budget/shared/settled")
    assert _owed(jo)[2] == [] and "Nothing owed" in sam.shared_page()
    sam.save("/budget/shared/settled", ok=False)
    sam.save("/undo")
    assert _owed(jo)[1] == 20000
    # If it turns out the other one paid, nothing has been paid back yet.
    jo.save(f"/budget/shared/payment/{tax}/settled", "1")
    _pay(sam, "Car tax", 2)
    assert _owed(sam) == (2, 0, [("Car tax", 1, 10000), ("Car insurance", 2, 10000)])
    assert "You're even" in sam.shared_page()


def test_payments_from_before(sam, jo):
    _extra(sam, "Car insurance", "420", "2027-01-30")
    bill, item = sam.bill("Car insurance"), sam.line("Car insurance")
    page = sam.shared_page(bill=item, pay=2025)
    assert "2025/26" in page and "Next one due" not in page.split("<dialog")[1]
    for year in (2025, 2024):
        sam.pay(item, "420", who="1", year=year, paid=f"{year + 1}-01-28")
    now, before = (p.id for p in sam.budget().house.payments[bill])
    sam.save(f"/budget/item/{sam.line('Car insurance')}/price/2025", "388")
    jo.save(f"/budget/shared/payment/{now}/who", "2")
    house = jo.budget().house
    [found, older] = house.payments[bill]
    assert (found.year, found.who, house.owes(house.bills[bill], found)) == (2025, 2, (1, 19400))
    assert older.year == 2024 and _owed(sam)[2] == []  # already paid back
    assert min(sam.budget().years) == 2026  # no empty budget page for each of them
    page = sam.shared_page(bill=sam.line("Car insurance"))
    assert "Payments" in page and 'value="388"' in page
    assert before
    jo.save(f"/budget/item/{jo.line('Car insurance')}/unpaid/2024")
    assert len(sam.budget().house.payments[bill]) == 1
    # Not paid back after all, so it's on the list.
    sam.save(f"/budget/shared/payment/{now}/settled", "0")
    assert _owed(sam) == (1, 19400, [("Car insurance", 1, 19400)])


def test_moving_between_the_two_lists(sam, jo):
    item = sam.add("Cover", "120", True, "2027-01-14")
    sam.share(item)
    jo.pay(jo.line("Cover"), "120")
    cover = f"/budget/item/{sam.line('Cover')}"
    sam.save(f"{cover}/share", "extra")
    assert _owed(sam) == (1, 6000, [("Cover", 1, 6000)])  # Jo ticked it off
    sam.save(f"{cover}/share", "1")
    assert _owed(sam)[2] == []
    sam.save(f"{cover}/unpaid/2026")
    sam.save(f"{cover}/share", "extra")
    assert _owed(sam)[2] == []
    assert "I moved Cover to Extras" in _text(sam.shared_page())


def test_the_shared_file_from_0_11(bills, jo, app):
    """Bills the other person paid direct, with a flat amount, become extras."""
    cover = bills.line("Cover")
    bills.save(f"/budget/item/{cover}/due", "2027-01-14")
    bills.save(f"/budget/item/{bills.line('TV')}/share", "1")
    bills.pay(cover, "120")
    for name in ("Cover", "TV"):
        bills.save(f"/budget/shared/{bills.bill(name)}/paid_by", "2")
    with bills.db() as s:
        home = household.load(bills.person, s)
    for who in (bills, jo):
        who.post("/sign-out")
    with home.engine.begin() as c:
        for line in ("DROP TABLE payments", "ALTER TABLE bills DROP COLUMN extra",
                     "PRAGMA user_version = 1"):  # fmt: skip
            c.exec_driver_sql(line)
    old = home.path.read_bytes()
    jo.sign_in("Jo")
    assert "_update" in _latest(app, jo).path.name
    bills.sign_in()
    page = bills.shared_page()
    assert {b.name for b in bills.budget().house.extras} == {"Cover", "TV"}
    assert _owed(bills) == (1, 6000, [("Cover", 1, 6000)]) and "I owe Jo" in page
    assert not household.behind(home) and home.path.read_bytes() != old
    # Restoring that older backup brings it up to date again.
    jo.post("/settings/restore", {"backup": _latest(app, jo).id})
    assert "Cover" in jo.shared_page()


def test_an_extra_no_longer_shared_goes_to_whoever_paid_last(sam, jo):
    _extra(sam, "Vet", "200")
    _pay(sam, "Vet", 2)
    sam.save(f"/budget/item/{sam.line('Vet')}/share", "0")
    assert "Vet" not in [i.name for i in sam.budget().items]
    assert next(i for i in jo.budget().items if i.name == "Vet").shared_id is None


def test_one_step_records_the_whole_payment(sam, jo):
    item = _extra(sam, "Car insurance", "420", "2026-12-31", share="60")
    page = sam.shared_page(bill=item, pay=2026)
    assert 'value="2027-12-31"' in page and "Save as paid" in page and "Who paid?" in page
    jo.pay(jo.line("Car insurance"), "460", who="1", year=2026, next="2028-01-05")
    assert _owed(sam) == (2, 18400, [("Car insurance", 2, 18400)])
    budget = sam.budget()
    line = next(i for i in budget.items if i.name == "Car insurance")
    assert line.due == date(2028, 1, 5) and budget.price(line, 2027) == 46000
    page = _text(sam.shared_page())
    assert "To pay back" in page and "To pay Car" not in page
    sam.save(f"/budget/shared/payment/{budget.house.payments[line.bill.id][0].id}/settled", "1")
    page = _text(sam.shared_page())
    assert "Jo paid back £184" in page.split("Settled")[1]


def test_an_extra_that_skips_a_year(sam, jo):
    item = _extra(sam, "Boiler check", "90", "2027-01-10")
    sam.pay(item, "", skip="1", year=2026)
    budget = jo.budget()
    line = next(i for i in budget.items if i.name == "Boiler check")
    assert (budget.price(line, 2026), budget.price(line, 2027)) == (0, 9000)
    assert _owed(sam)[2] == [] and "Not needed" in _text(sam.shared_page())
    sam.save(f"/budget/item/{item}/unpaid/2026")
    budget = sam.budget()
    line = next(i for i in budget.items if i.name == "Boiler check")
    assert line.due == date(2027, 1, 10) and budget.price(line, 2026) != 0


def test_an_unpaid_extra_shows_this_years_date(sam, jo):
    """Its next date was saved as 2027, with nothing paid for 2026/27."""
    item = _extra(sam, "Car insurance", "420", "2027-12-31")
    page = _text(sam.shared_page())
    assert "31 Dec in 2 days" in page
    sam.pay(item, "420", who="1", year=2026)
    assert sam.budget().to_renew()["Done"][0]["item"].due == date(2027, 12, 31)


def test_monthly_shows_the_full_price_and_my_part(sam, jo):
    _extra(sam, "Car insurance", "420", share="60")
    with sam.db() as s:
        category = s.scalar(select(Category.id).where(Category.name == "Essential bills"))
    page = _text(sam.get(f"/budget?open={category}").text)
    assert "Full price My part My budget /m Car insurance £420 /y 60%" in page
    assert "£21" in page


def test_what_extras_refuse(sam, jo):
    _extra(sam, "Vet", "200")
    pay = f"/budget/item/{sam.line('Vet')}/pay"
    for who, year, amount in (("3", 2026, "9"), ("", 2026, "9"), ("1", 2060, "9"), ("1", 2026, "")):
        sam.save(pay, ok=False, who=who, year=year, amount=amount)
    _pay(sam, "Vet", 2)
    sam.save(pay, ok=False, who="1", year=2026, amount="9")  # already paid
    sam.save("/budget/shared/payment/99/settled", "1", ok=False)
    sam.save("/budget/shared/nothing/earlier", ok=False)
    jo.terms("usual", "10", ok=False)


def test_payments_from_before_0_14_count_for_the_year_they_were_made(sam, jo):
    """0.13 kept them under the next date, though that was well into next year."""
    own, shared = sam.add("Boiler", "228", True, "2027-06-27"), sam.add("Alarm", "84", True)
    sam.save(f"/budget/item/{shared}/due", "2027-08-27")
    sam.share(shared)
    alarm, paid = sam.bill("Alarm"), date(2026, 12, 29)
    with sam.db() as s:
        home = household.load(sam.person, s)
        s.add(Renewal(item_id=own, due=date(2027, 6, 27), ticked=paid))
        s.get(BudgetItem, own).due = date(2028, 6, 27)
        s.execute(text("UPDATE alembic_version SET version_num = '0009'"))
        s.commit()
    with home.session() as s:
        s.add(household.BillRenewal(bill_id=alarm, due=date(2027, 8, 27), ticked=paid, who=1))
        s.get(household.Bill, alarm).due = date(2028, 8, 27)
        s.execute(text("PRAGMA user_version = 2"))
        s.commit()
    for who in (sam, jo):
        who.post("/sign-out")
    sam.sign_in()
    assert not household.behind(home)
    assert "2 of 2 done" in _text(sam.get("/budget/renewals").text)
    assert "0 of 2 done" in _text(sam.get("/budget/renewals?year=2027").text)
    due = {i.name: i.due for i in sam.budget().items if i.due}
    assert due == {"Boiler": date(2027, 6, 27), "Alarm": date(2027, 8, 27)}
    # From now on, a year paid ahead stays where it was put.
    sam.pay(own, "228", year=2027)
    sam.save(f"/budget/item/{own}/unpaid/2026")
    for who in (sam, jo):
        who.post("/sign-out")
    sam.sign_in()
    assert "1 of 2 done" in _text(sam.get("/budget/renewals?year=2027").text)


def test_which_payments_are_moved_back_a_year():
    """Only one made in the year before, months early, with nothing else for that year."""
    rows = [
        ("early", date(2027, 6, 27), date(2026, 12, 29)),
        ("just before", date(2027, 4, 10), date(2027, 3, 20)),
        ("same year", date(2027, 2, 1), date(2026, 5, 1)),
        ("both", date(2026, 8, 1), date(2026, 8, 1)),
        ("both", date(2027, 8, 1), date(2027, 3, 1)),
        ("leap", date(2028, 2, 29), date(2027, 1, 5)),
    ]
    moved = {bill: new for bill, _, new in money.paid_a_year_early(rows)}
    assert moved == {"early": date(2026, 6, 27), "leap": date(2027, 2, 28)}


def test_adding_a_shared_bill(sam, jo):
    for to, share in (("regular", "1"), ("extra", "extra")):
        page = sam.get(f"/budget/shared?add={to}").text
        assert f'name="share" value="{share}"' in page
    sam.save("/budget/item", name="Water", amount="38", share="1")
    sam.save("/budget/item", name="Vet", amount="90", often="year", share="extra")
    house = jo.budget().house
    assert {b.name: b.extra for b in house.bills.values()} == {"Water": False, "Vet": True}
    assert house.yearly(house.bills[sam.bill("Water")], 2026) == 45600
    assert "Sam added Vet" in _text(jo.shared_page())
    sam.save("/budget/item", name="Rent", amount="9", kind="in", share="1", ok=False)


def test_how_we_split_can_be_changed_on_a_phone(sam, jo):
    sam.terms("method", "flat")
    page = sam.get("/budget/shared?split=1").text
    assert 'id="flat-2"' in page and 'id="usual-2"' in page
    assert "<dialog" not in jo.get("/budget/shared?split=1").text
