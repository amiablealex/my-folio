import re

import pytest

from my_folio import create_app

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
        return create_app(
            TESTING=True,
            DATA_DIR=tmp_path / "data",
            BACKUP_DIR=tmp_path / "backups",
            SCRYPT_N=2**12,
            HOUSEKEEPING=False,
            WTF_CSRF_ENABLED=False,
            CLOCK=clock,
            **extra,
        )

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
        page = self.post("/setup", {"name": name, "password": password, "again": password, **extra})
        self.code = code_in(page)
        self.post("/recovery-code", {"saved": "1"})
        return self

    def sign_in(self, name="Sam", password=PASSWORD):
        return self.post("/sign-in", {"name": name, "password": password})

    def signed_in(self):
        return self.c.get("/").status_code == 200


def code_in(page):
    found = re.search(r'class="code"[^>]*>([0-9A-Z-]+)<', page.text)
    return found and found[1]


@pytest.fixture
def browser(app):
    return Browser(app)


@pytest.fixture
def sam(browser):
    return browser.create()
