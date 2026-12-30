"""Checks the finished Windows program, with a made-up login in a spare folder.
The build runs this before anything is released."""

import re
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

from . import launcher

NAME, PASSWORD = "Tester", "a made-up test password"


class Visitor:
    def __init__(self, address):
        self.base = address.split("/open/")[0]
        self.open = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(CookieJar())
        ).open

    def get(self, path):
        with self.open(self.base + path) as r:
            return r.read()

    def post(self, path, page, **data):
        token = re.search(rb'name="csrf-token" content="([^"]+)"', page)[1].decode()
        body = urllib.parse.urlencode({"csrf_token": token, **data}).encode()
        asked = urllib.request.Request(self.base + path, body)  # noqa: S310
        asked.add_header("Referer", self.base + "/")
        with self.open(asked) as r:
            return r.read()


def server(folder, note):
    desktop = launcher.Desktop(folder)
    address = desktop.start()
    try:
        Visitor(address).get("/")
    except urllib.error.HTTPError as exc:
        assert exc.code == 403  # noqa: S101
    else:
        raise AssertionError("Let in without the window's key")
    note("Others are turned away")
    me = Visitor(address)
    page = me.get("/open/" + address.split("/open/")[1])
    page = me.post("/new-login", page, name=NAME, password=PASSWORD, again=PASSWORD)
    assert b'id="code"' in page  # noqa: S101
    page = me.post("/recovery-code", page, saved="1")
    note("Made a login")
    for path in ("/", "/check-in", "/budget", "/budget/shared", "/investments", "/savings",
                 "/cards", "/strategy", "/setup", "/settings"):  # fmt: skip
        assert NAME.encode() in me.get(path), path  # noqa: S101
    page = me.post("/settings/backup", me.get("/settings"))
    assert b"Backup made" in page  # noqa: S101
    note("Opened every page and made a backup")
    desktop.stop()
    [person] = desktop.app.people.all()
    assert not person.db_path.read_bytes().startswith(b"SQLite")  # noqa: S101
    assert person.unlock(PASSWORD)  # noqa: S101
    note("Stopped, and the data is encrypted")


def window(folder, note):
    desktop = launcher.Desktop(folder)
    asked, seen = [], []
    inner = desktop.gate.app

    def watched(environ, start):
        asked.append(environ["PATH_INFO"])
        return inner(environ, start)

    desktop.gate.app = watched

    def look(w):
        try:
            for _ in range(60):
                time.sleep(1)
                if "/static/app.js" in asked:
                    break
            time.sleep(20)  # long enough to see whether it tries to reach anything
            # Not evaluate_js: that needs eval, which the pages don't allow.
            seen.append(w.run_js("document.body.innerText") or "nothing")
        except Exception:
            seen.append(traceback.format_exc())
        finally:
            w.destroy()

    launcher.show(desktop.start(), look)
    desktop.stop()
    note(f"The window asked for {', '.join(dict.fromkeys(asked)) or 'nothing'}")
    assert "/new-login" in asked and "/static/app.js" in asked  # noqa: S101
    assert "New login" in seen[0], seen[0]  # noqa: S101
    note("It showed the first page, then closed")


def run(kind, report):
    notes = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        try:
            {"server": server, "window": window}[kind](Path(folder), notes.append)
            notes.append("PASSED")
        except BaseException:
            notes.append(traceback.format_exc())
            notes.append("FAILED")
    if report:
        report.write_text("\n".join(notes), "utf-8")
    return 0 if notes[-1] == "PASSED" else 1
