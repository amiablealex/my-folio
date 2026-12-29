import re

import pytest
from conftest import PASSWORD, Browser, code_in


def test_first_visit_goes_to_setup(browser):
    assert "New login" in browser.get("/").text


def test_every_page_needs_a_sign_in(sam, app):
    stranger = app.test_client()
    open_pages = {
        "auth.sign_in",
        "auth.sign_out",
        "auth.setup",
        "auth.forgotten",
        "auth.healthz",
        "auth.open_demo",
        "static",
    }
    checked = 0
    for rule in app.url_map.iter_rules():
        if rule.endpoint in open_pages:
            continue
        url = re.sub(r"<any\((\w+)[^>]*>", r"\1", rule.rule)
        url = re.sub(r"<int:\w+>", "1", url)
        url = re.sub(r"<month:\w+>", "2026-01", url)
        url = re.sub(r"<\w+>", "x", url)
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            r = stranger.open(url, method=method)
            assert (r.status_code, r.location) == (302, "/sign-in"), (method, url)
            r = stranger.open(url, method=method, headers={"X-Requested-With": "fetch"})
            assert r.status_code == 401
            checked += 1
    assert checked >= 45
    assert stranger.get("/nowhere").status_code == 404


def test_recovery_code_must_be_saved_first(browser):
    browser.post("/new-login", {"name": "Sam", "password": PASSWORD, "again": PASSWORD})
    assert "Recovery code" in browser.get("/settings").text
    first = code_in(browser.get("/recovery-code"))
    # Closed before saving it: a new one is shown at the next sign-in.
    browser.post("/sign-out")
    second = code_in(browser.sign_in())
    assert second and second != first
    browser.post("/recovery-code", {"saved": "1"})
    assert browser.signed_in()
    assert code_in(browser.get("/recovery-code")) is None


def test_sign_out_and_in(sam):
    assert sam.signed_in()
    sam.post("/sign-out")
    assert not sam.signed_in()
    assert "wrong" in sam.sign_in(password="not the password").text
    assert "wrong" in sam.sign_in(name="Nobody").text
    sam.sign_in(name="  sam ")
    assert sam.signed_in()


def test_a_copied_cookie_is_useless_after_sign_out(sam, app):
    cookie = sam.c.get_cookie("folio").value
    thief = Browser(app)
    thief.c.set_cookie("folio", cookie)
    assert thief.signed_in()
    sam.post("/sign-out")
    assert not thief.signed_in()


def test_restart_signs_everyone_out(sam, make_app):
    cookie = sam.c.get_cookie("folio").value
    after = Browser(make_app())
    after.c.set_cookie("folio", cookie)
    assert not after.signed_in()
    after.sign_in()
    assert after.signed_in()


def test_locks_when_idle(sam, app, clock):
    clock.now += 14 * 60
    assert sam.signed_in()
    clock.now += 15 * 60 + 1
    app.sign_ins.sweep()
    assert not app.sign_ins._open
    assert not sam.signed_in()


def test_ends_after_twelve_hours_even_if_busy(sam, clock):
    for _ in range(12 * 6):
        clock.now += 599
        assert sam.signed_in()
    clock.now += 599
    assert not sam.signed_in()


def test_lock_time_is_remembered(sam, clock):
    sam.post("/settings/lock", {"minutes": "60"})
    sam.post("/settings/lock", {"minutes": "9999"})
    sam.post("/sign-out")
    sam.sign_in()
    clock.now += 59 * 60
    assert sam.signed_in()


def test_guessing_is_slowed_down(sam, clock):
    sam.post("/sign-out")
    for _ in range(5):
        sam.sign_in(password="wrong wrong wrong")
    assert "Too many tries" in sam.sign_in().text  # even the right password waits
    assert not sam.signed_in()
    clock.now += 31
    sam.sign_in(password="wrong wrong wrong")
    clock.now += 31
    assert "Too many tries" in sam.sign_in().text  # the wait has doubled
    clock.now += 30
    sam.sign_in()
    assert sam.signed_in()


def test_forgotten_password(sam, app):
    elsewhere = Browser(app)
    elsewhere.sign_in()
    sam.post("/sign-out")
    new = "a brand new password"
    form = {"name": "Sam", "code": "AAAAA-AAAAA", "password": new, "again": new}
    assert "wrong" in sam.post("/forgotten", form).text
    page = sam.post("/forgotten", form | {"code": sam.code.lower()})
    next_code = code_in(page)
    assert next_code and next_code != sam.code
    assert not elsewhere.signed_in()
    sam.post("/recovery-code", {"saved": "1"})
    sam.post("/sign-out")
    assert "wrong" in sam.sign_in().text
    assert "wrong" in sam.post("/forgotten", form | {"code": sam.code}).text
    sam.sign_in(password=new)
    assert sam.signed_in()


def test_change_password_signs_out_other_devices(sam, app):
    phone = Browser(app)
    phone.sign_in()
    new = "a brand new password"
    form = {"current": "nope", "password": new, "again": new}
    assert "Current password is wrong" in sam.post("/settings/password", form).text
    assert phone.signed_in()
    sam.post("/settings/password", form | {"current": PASSWORD})
    assert sam.signed_in()
    assert not phone.signed_in()
    phone.sign_in(password=new)
    assert phone.signed_in()


def test_second_person_needs_an_invite_and_sees_nothing_of_the_first(sam, app):
    jo = Browser(app)
    form = {"name": "Jo", "password": PASSWORD, "again": PASSWORD}
    assert "invite code is wrong" in jo.post("/new-login", form).text
    assert len(app.people.all()) == 1
    code = code_in(sam.post("/settings/invite"))
    jo.create("Jo", invite=code)
    assert jo.signed_in()
    page = jo.get("/settings").text
    assert "Sam" not in page
    assert (
        "invite code is wrong"
        in Browser(app).post("/new-login", form | {"name": "Al", "invite": code}).text
    )  # works once
    a, b = app.people.all()
    assert a.unlock(PASSWORD) != b.unlock(PASSWORD)


def test_invites_expire(sam, app, clock):
    code = code_in(sam.post("/settings/invite"))
    clock.now += 24 * 60 * 60
    form = {"name": "Jo", "password": PASSWORD, "again": PASSWORD, "invite": code}
    assert "invite code is wrong" in Browser(app).post("/new-login", form).text


def test_weak_or_mistyped_passwords(browser, app):
    form = {"name": "Sam", "password": "short", "again": "short"}
    assert "at least 12" in browser.post("/new-login", form).text
    form = {"name": "Sam", "password": PASSWORD, "again": PASSWORD + "x"}
    assert "different" in browser.post("/new-login", form).text
    assert not app.people.any()


def test_forms_need_a_token(make_app):
    app = make_app()
    app.config["WTF_CSRF_ENABLED"] = True
    r = app.test_client().post("/new-login", data={"name": "Sam"})
    assert r.status_code == 302 and not app.people.any()


def test_headers_and_cookie(sam):
    r = sam.c.post("/sign-in", base_url="https://pi.example/", data={})
    r = sam.c.get("/")
    assert "script-src" not in r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["Cache-Control"] == "no-store"
    fresh = Browser(sam.app)
    r = fresh.c.post(
        "/sign-in",
        data={"name": "Sam", "password": PASSWORD},
        headers={"X-Forwarded-Proto": "https"},
    )
    cookie = r.headers["Set-Cookie"]
    for part in ("Secure", "HttpOnly", "SameSite=Strict"):
        assert part in cookie


def test_no_inline_script_or_outside_files(sam):
    for url in ("/", "/settings", "/check-in", "/check-in/all", "/strategy", "/setup"):
        page = sam.get(url).text
        assert "<script>" not in page and "onclick" not in page
        assert "http://" not in page and "https://" not in page


def test_demo_is_off_unless_asked_for(sam, app, make_app):
    Browser(app).post("/demo")
    assert [p.name for p in app.people.all()] == ["Sam"]
    assert "Open the demo" not in Browser(app).get("/sign-in").text


@pytest.mark.parametrize(
    "query",
    [
        "",
        "?year=2025",
        "?year=all",
        "?year=junk",
        "?by=tax",
        "?by=x",
        "?month=2025-04",
        "?month=2025-06&year=all",
        "?month=1999-01",
    ],
)
def test_demo_net_worth_page(make_app, query):
    b = Browser(make_app(DEMO=True))
    b.post("/demo")
    page = b.get("/" + query)
    assert page.status_code == 200
    assert "Old shares ISA" in page.text
    assert 'data-figure title="Hide" hidden' in page.text
