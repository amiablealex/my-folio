import re
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from my_folio import create_app
from my_folio import db as database
from my_folio.book import Book
from my_folio.models import Account, AccountType, Balance

TODAY = date(2026, 12, 29)

PASSWORD = "correct horse battery"


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def make_app(tmp_path, clock):
    def make(**extra):
        settings = {
            "TESTING": True,
            "DATA_DIR": tmp_path / "data",
            "BACKUP_DIR": tmp_path / "backups",
            "SCRYPT_N": 2**12,
            "HOUSEKEEPING": False,
            "WTF_CSRF_ENABLED": False,
            "CLOCK": clock,
        }
        return create_app(**settings | extra)

    return make


@pytest.fixture
def app(make_app):
    return make_app()


class Browser:
    """A small wrapper so tests read like someone using the app."""

    def __init__(self, app):
        self.app = app
        self.c = app.test_client()

    def get(self, url, **kw):
        return self.c.get(url, follow_redirects=True, **kw)

    def post(self, url, data=None, **kw):
        return self.c.post(url, data=data or {}, follow_redirects=True, **kw)

    def create(self, name="Sam", password=PASSWORD, **extra):
        page = self.post(
            "/new-login", {"name": name, "password": password, "again": password, **extra}
        )
        self.code = code_in(page)
        self.post("/recovery-code", {"saved": "1"})
        return self

    def sign_in(self, name="Sam", password=PASSWORD):
        return self.post("/sign-in", {"name": name, "password": password})

    def signed_in(self):
        return self.c.get("/").status_code == 200


def invited(browser, name="Jo"):
    """The page with a code for someone to make their own login."""
    browser.post("/setup/household", {"name": name})
    return browser.post("/setup/household/invite")


def code_in(page):
    found = re.search(r'class="code"[^>]*>([0-9A-Z-]+)<', page.text)
    return found and found[1]


@pytest.fixture
def browser(app):
    return Browser(app)


@pytest.fixture
def sam(browser):
    return browser.create()


class Pages(Browser):
    """Sam, with shortcuts for the pages that save as you type."""

    def __init__(self, app):
        super().__init__(app)
        self.looking = app.extensions.setdefault("looking", [])  # one list for everyone

    def let_go(self, url):
        """Windows won't replace or delete a file that a test still has open."""
        if url.endswith(("/undo", "/stop", "/remove", "/restore", "/delete")):
            for s in self.looking:
                s.close()

    def post(self, url, data=None, **kw):
        self.let_go(url)
        return super().post(url, data, **kw)

    def save(self, url, value="", ok=True, **more):
        self.let_go(url)
        r = self.c.post(url, data={"value": value, **more}, headers={"X-Requested-With": "fetch"})
        assert (r.status_code in (302, 303)) is ok, (r.status_code, r.text)
        return r

    def pay(self, item, amount, **more):
        """Mark a bill as paid, as its form does."""
        return self.save(f"/budget/item/{item}/pay", amount=amount, **more)

    def db(self):
        """A second connection to Sam's database, to look at what was saved."""
        person = self.app.people.all()[0]
        s = Session(database.make_engine(person.db_path, person.unlock(PASSWORD)))
        self.looking.append(s)
        return s

    def book(self):
        return Book(self.db(), TODAY)

    def account(self, name, kind="Current account", provider="Oakbank", share=None):
        """Add an account. Returns its id and its first holding's id."""
        with self.db() as s:
            type_id = s.scalar(select(AccountType.id).where(AccountType.name == kind))
        self.save("/setup/account", name=name, provider=provider, type=type_id)
        with self.db() as s:
            account = s.scalar(select(Account).where(Account.name == name))
            ids = account.id, account.holdings[0].id if account.holdings else None
        if share:
            self.save(f"/setup/account/{ids[0]}/share", share)
        return ids

    def balance(self, month, holding, value, **kw):
        return self.save(f"/check-in/{month}/amount/{holding}", value, **kw)

    def finish(self, *months):
        for month in months:
            self.save(f"/check-in/{month}/finish")

    def amounts(self, holding):
        with self.db() as s:
            rows = s.query(Balance).filter_by(holding_id=holding).order_by(Balance.month)
            return {b.month: b.amount for b in rows}


@pytest.fixture
def pages(app, monkeypatch):
    class Today(date):
        @classmethod
        def today(cls):
            return cls(TODAY.year, TODAY.month, TODAY.day)

    monkeypatch.setattr("my_folio.money.date", Today)
    monkeypatch.setattr("my_folio.checkin.routes.date", Today)
    monkeypatch.setattr("my_folio.budget.sums.date", Today)
    return Pages(app).create()
