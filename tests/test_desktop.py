"""The Windows program, apart from its window, which only Windows can open."""

import hashlib
import io
import json
from urllib.error import HTTPError

import pytest

from my_folio.desktop.launcher import OnlyThisWindow
from my_folio.desktop.updates import INSTALLER, LATEST, REPO, Updates, newer, number
from my_folio.version import VERSION
from tests.conftest import PASSWORD, Browser

FILE = b"an installer" * 1000


class Answer(io.BytesIO):
    def __init__(self, raw):
        super().__init__(raw)
        self.headers = {"Content-Length": str(len(raw))}


def release(tag="v99.0.0", digest=None, url=None, name=INSTALLER):
    digest = digest or "sha256:" + hashlib.sha256(FILE).hexdigest()
    url = url or f"https://github.com/{REPO}/releases/download/{tag}/{INSTALLER}"
    return {
        "tag_name": tag,
        "assets": [{"name": name, "digest": digest, "browser_download_url": url}],
    }


@pytest.fixture
def github():
    """What GitHub would answer, and what was asked of it."""

    class GitHub:
        latest, file, asked = release(), FILE, []

        def __call__(self, url):
            self.asked.append(url)
            if self.latest is None:
                raise OSError("offline")
            return Answer(json.dumps(self.latest).encode() if url == LATEST else self.file)

    found = GitHub()
    found.asked = []
    return found


@pytest.fixture
def updates(tmp_path, github):
    return Updates(tmp_path, fetch=github)


@pytest.fixture
def window(make_app, updates):
    return Browser(make_app(DESKTOP=updates))


# ── Finding a newer version ──────────────────────────────────────────────


def test_versions():
    assert number(VERSION) and number("v0.10.0") > number("0.9.12")
    assert number("latest") is None and number("v1.2") is None and number(None) is None


def test_only_a_newer_release_with_a_checkable_installer_is_offered():
    assert newer(release("v0.7.1"), "0.7.0")["version"] == "0.7.1"
    assert newer(release("v0.7.0"), "0.7.0") is None
    assert newer(release("v0.6.9"), "0.7.0") is None
    assert newer({}, "0.7.0") is None
    for wrong in (
        {"digest": "md5:abc"},
        {"digest": "sha256:short"},
        {"name": "other.exe"},
        {"url": "https://example.com/my-folio-setup.exe"},
        {"url": f"http://github.com/{REPO}/releases/download/v1.0.0/{INSTALLER}"},
    ):
        assert newer(release("v1.0.0", **wrong), "0.7.0") is None, wrong


def test_the_installer_is_kept_only_if_it_matches(updates, github):
    ran = []
    updates.install = ran.append
    assert updates.check()
    updates._run()
    assert ran == [updates.folder / INSTALLER] and ran[0].read_bytes() == FILE
    updates.tidy()
    assert not ran[0].exists()
    github.file = FILE + b"!"
    updates._run()
    assert updates.failed and len(ran) == 1 and not ran[0].exists()


def test_being_offline_is_fine(updates, github):
    github.latest = None
    assert not updates.check() and updates.found is None


def test_no_release_marked_as_latest_is_not_an_error(tmp_path):
    def missing(url):
        raise HTTPError(url, 404, "Not Found", {}, None)

    updates = Updates(tmp_path, fetch=missing)
    assert updates.check() and updates.found is None


def test_the_choice_is_remembered(updates, tmp_path):
    assert updates.automatic
    updates.automatic = False
    assert not Updates(tmp_path).automatic
    (tmp_path / "settings.json").write_text("nonsense")
    assert Updates(tmp_path).automatic


# ── On the pages ─────────────────────────────────────────────────────────


def test_the_update_prompt(window, updates, github):
    updates.check()
    data = {"name": "Sam", "password": PASSWORD, "again": PASSWORD}
    page = window.post("/new-login", data).text
    assert "Save your recovery code" in page and "is ready" not in page  # not until it's saved
    window.post("/recovery-code", {"saved": "1"})
    updates.found = None
    assert "is ready" not in window.get("/").text
    page = window.post("/update/check").text
    assert "99.0.0 is ready" in page
    window.post("/sign-out")
    assert "99.0.0 is ready" in window.get("/sign-in").text
    updates.percent = 40
    page = window.get("/update").text
    assert "Updating to 99.0.0" in page and 'http-equiv="refresh"' in page
    updates.percent, updates.failed = None, True
    page = window.get("/update").text
    assert "Nothing has changed" in page and "http-equiv" not in page


def test_checking_by_hand_and_turning_it_off(window, updates, github):
    window.create()
    github.latest = release("v" + VERSION)
    assert "You have the latest version." in window.post("/update/check").text
    github.latest = None
    assert "reach GitHub" in window.post("/update/check").text
    assert " checked" in window.get("/settings").text
    window.post("/update/automatic")
    assert not updates.automatic and " checked" not in window.get("/settings").text


def test_none_of_it_shows_on_a_server(sam):
    assert sam.c.post("/update").status_code == 404
    assert "Look for updates" not in sam.get("/settings").text


# ── Only the window gets in ──────────────────────────────────────────────


def test_only_the_window_gets_in(make_app, updates):
    app = make_app(DESKTOP=updates)
    gate = app.wsgi_app = OnlyThisWindow(app.wsgi_app)
    stranger = app.test_client()
    for path in ("/", "/sign-in", "/static/app.js", "/open/", "/open/guess", "/open/é"):
        assert stranger.get(path).status_code == 403, path
    assert stranger.get("/", headers={"Cookie": "folio_window=guess"}).status_code == 403
    window = app.test_client()
    r = window.get(gate.first)
    assert r.status_code == 303 and r.location == "/"
    assert "HttpOnly" in r.headers["Set-Cookie"] and "SameSite=Strict" in r.headers["Set-Cookie"]
    assert "New login" in window.get("/", follow_redirects=True).text


def test_the_server_from_start_to_stop(tmp_path):
    from my_folio.desktop import selftest

    assert selftest.run("server", tmp_path / "report.txt") == 0, (
        tmp_path / "report.txt"
    ).read_text()


@pytest.mark.parametrize("updating", [False, True])
def test_opening_closing_and_updating(tmp_path, monkeypatch, updating):
    """Everything around the window, with a stand-in for the window itself."""
    from my_folio.desktop import launcher

    done, started = [], []

    class Window:
        def destroy(self):
            done.append("closed")

    def show(address, ready):
        assert address.startswith("http://127.0.0.1:") and "/open/" in address
        ready(Window())
        if updating:
            launcher.last.updates.install(tmp_path / INSTALLER)

    class Desktop(launcher.Desktop):
        def __init__(self, folder):
            super().__init__(folder)
            self.updates.automatic = False
            launcher.last = self

        def stop(self):
            super().stop()
            done.append("stopped")

    monkeypatch.setattr(launcher, "last", None, raising=False)
    monkeypatch.setattr(launcher, "home", lambda: tmp_path)
    monkeypatch.setattr(launcher, "keep_log", lambda folder: None)
    monkeypatch.setattr(launcher, "only_one", lambda: lambda: done.append("released"))
    monkeypatch.setattr(launcher, "Desktop", Desktop)
    monkeypatch.setattr(launcher, "show", show)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda args, **kw: started.append(args))
    launcher.run()
    assert done == ["closed"] * updating + ["stopped", "released"]
    assert [a[0] for a in started] == [str(tmp_path / INSTALLER)] * updating


# ── Advice on passwords and copies ───────────────────────────────────────


@pytest.mark.parametrize("laptop", [True, False])
def test_what_to_do_with_passwords_and_codes_is_spelled_out(make_app, updates, laptop):
    browser = Browser(make_app(DESKTOP=updates) if laptop else make_app())
    place = "this laptop" if laptop else "the Pi"
    page = browser.get("/new-login").text
    assert "password manager" in page and "Nobody can reset it" in page
    page = browser.post("/new-login", {"name": "Kim", "password": PASSWORD, "again": PASSWORD}).text
    assert "Write it on paper" in page and f"only copy on {place}" in page
    browser.post("/recovery-code", {"saved": "1"})
    page = browser.get("/settings").text
    assert "Nobody can reset it" in page and f"kept on {place}" in page
    browser.post("/sign-out")
    assert "Without it, nobody can open your data" in browser.get("/forgotten").text


def test_when_a_backup_was_last_downloaded(sam):
    assert "Not downloaded yet" in sam.get("/settings").text
    page = sam.post("/settings/backup").text
    link = page.split("/settings/backup/")[1].split('"')[0]
    assert sam.get(f"/settings/backup/{link}").status_code == 200
    assert "Last downloaded" in sam.get("/settings").text
    before = page.count(">Download<")
    sam.post("/sign-out")
    sam.sign_in()
    assert sam.get("/settings").text.count(">Download<") == before  # not a change to back up
