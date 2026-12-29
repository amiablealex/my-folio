"""Starts my-folio on Windows and shows it in a window of its own.

Closing the window backs up, locks the data and stops the server.
"""

import argparse
import ctypes
import hmac
import logging
import logging.handlers
import os
import secrets
import subprocess  # noqa: S404
import sys
import threading
from http.cookies import CookieError, SimpleCookie
from pathlib import Path

from .updates import Updates

log = logging.getLogger("my_folio")

TITLE = "my-folio"
RUNNING = "my-folio-running"  # the installer waits for this too
# The window is Microsoft Edge's engine. Its only way out is a proxy that isn't
# there, which it never uses for addresses on this laptop.
ENGINE = (
    "--proxy-server=http://127.0.0.1:9 --disable-background-networking "
    "--disable-component-update --disable-domain-reliability --disable-sync --no-pings "
    "--no-first-run --disable-features=ElasticOverscroll,msSmartScreenProtection"
)


class OnlyThisWindow:
    """Turns away everything but the window: other programs, other people signed
    in to this laptop, and web pages open in a browser."""

    COOKIE = "folio_window"

    def __init__(self, app):
        self.app = app
        self.key = secrets.token_urlsafe(32)
        self.first = f"/open/{self.key}"

    def _same(self, given):
        return hmac.compare_digest(given.encode("utf-8", "replace"), self.key.encode())

    def __call__(self, environ, start):
        path = environ.get("PATH_INFO", "")
        if path.startswith("/open/") and self._same(path[6:]):
            cookie = f"{self.COOKIE}={self.key}; Path=/; HttpOnly; SameSite=Strict"
            start("303 See Other", [("Location", "/"), ("Set-Cookie", cookie)])
            return [b""]
        try:
            given = SimpleCookie(environ.get("HTTP_COOKIE", "")).get(self.COOKIE)
        except CookieError:
            given = None
        if given is None or not self._same(given.value):
            start("403 Forbidden", [("Content-Type", "text/plain; charset=utf-8")])
            return [b"Open my-folio from the Start menu."]
        return self.app(environ, start)


class Desktop:
    """The server behind the window."""

    def __init__(self, folder):
        from .. import create_app

        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.updates = Updates(self.folder)
        self.app = create_app(
            DATA_DIR=self.folder / "data",
            BACKUP_DIR=self.folder / "backups",
            DESKTOP=self.updates,
        )
        self.gate = OnlyThisWindow(self.app)
        self.server = None

    def start(self):
        """Serve this laptop only, on any free port. Returns the first address."""
        import waitress

        self.server = waitress.create_server(
            self.gate, host="127.0.0.1", port=0, threads=4, ident=None
        )
        threading.Thread(target=self.server.run, daemon=True, name="server").start()
        return f"http://127.0.0.1:{self.server.effective_port}{self.gate.first}"

    def stop(self):
        self.app.sign_ins.close_all()  # backs up what changed and forgets the keys
        if self.server:
            self.server.close()


def home():
    """Kept in the part of the profile that Windows and OneDrive don't sync."""
    return Path(os.environ["LOCALAPPDATA"]) / "my-folio"


def keep_log(folder):
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        folder / "my-folio.log", maxBytes=200_000, backupCount=1, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


def say(text):
    ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10)


def only_one():
    """Hold a marker while running. If another copy has it, show that instead."""
    kernel, user = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    marker = kernel.CreateMutexW(None, False, RUNNING)
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return lambda: kernel.CloseHandle(marker)
    kernel.CloseHandle(marker)
    user.FindWindowW.restype = ctypes.c_void_p
    window = ctypes.c_void_p(user.FindWindowW(None, TITLE))
    if window:
        user.ShowWindow(window, 9)  # SW_RESTORE
        user.SetForegroundWindow(window)
    return None


def show(address, ready=None):
    """Open the window and wait until it closes."""
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = ENGINE
    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True  # asks where to save each one
    webview.settings["ALLOW_FILE_URLS"] = False
    window = webview.create_window(
        TITLE, address, width=1280, height=860, min_size=(420, 600),
        background_color="#F2F3EE", text_select=True, zoomable=True,
    )  # fmt: skip
    # Private: nothing from the pages is kept on the disk.
    webview.start(ready, (window,) if ready else None, gui="edgechromium", private_mode=True)


def run():
    folder = home()
    keep_log(folder)
    release = only_one()
    if release is None:
        return
    desktop = Desktop(folder)
    updates = desktop.updates
    updates.tidy()
    if updates.automatic:
        threading.Thread(target=updates.check, daemon=True, name="look").start()
    installer = []

    def ready(window):
        def install(path):
            installer.append(path)
            window.destroy()

        updates.install = install

    try:
        show(desktop.start(), ready)
    finally:
        desktop.stop()
    release()
    if installer:
        subprocess.Popen(  # noqa: S603
            [str(installer[0]), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE"],
            close_fds=True,
        )


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--self-test", choices=["server", "window"])
    options.add_argument("--report", type=Path)
    chosen = options.parse_args()
    if chosen.self_test:
        from .selftest import run as test

        sys.exit(test(chosen.self_test, chosen.report))
    try:
        run()
    except Exception:
        log.exception("Stopped")
        say(
            "my-folio couldn't open. Your data is safe.\n\n"
            "Restart the laptop and try again. If that doesn't help, there are details in\n"
            f"{home() / 'my-folio.log'}"
        )
        sys.exit(1)
