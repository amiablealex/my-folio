"""Looking for a newer release on GitHub, and fetching its installer.

This is the only part of my-folio that uses the internet. It asks for the
latest release, sends nothing about the person or their data, and can be
turned off in Settings.
"""

import hashlib
import json
import logging
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path

from ..vault import write_private
from ..version import VERSION

log = logging.getLogger(__name__)

REPO = "amiablealex/my-folio"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
INSTALLER = "my-folio-setup.exe"
MOST = 300 * 1024 * 1024


class CannotUpdate(Exception):
    pass


def number(version):
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version or "")
    return tuple(map(int, found.groups())) if found else None


def fetch(url):
    """Open an https address, and make sure it stayed https on the way."""
    asked = urllib.request.Request(url, headers={"User-Agent": "my-folio"})  # noqa: S310
    answer = urllib.request.urlopen(asked, timeout=15)  # noqa: S310
    if not (url.startswith("https://") and answer.url.startswith("https://")):
        answer.close()
        raise CannotUpdate("Not a secure address")
    return answer


def newer(release, now=VERSION):
    """What to offer from GitHub's answer, or None if there's nothing newer."""
    version = number(release.get("tag_name"))
    if not version or version <= number(now):
        return None
    for asset in release.get("assets", []):
        kind, _, digest = (asset.get("digest") or "").partition(":")
        url = asset.get("browser_download_url", "")
        if (
            asset.get("name") == INSTALLER
            and url.startswith(f"https://github.com/{REPO}/releases/download/")
            and kind == "sha256"
            and re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            return {"version": ".".join(map(str, version)), "url": url, "sha256": digest}
    return None


class Updates:
    def __init__(self, folder, fetch=fetch):
        self.folder = Path(folder)
        self.fetch = fetch
        self.found = None  # see newer()
        self.percent = None  # while downloading
        self.failed = False
        self.install = None  # called with the installer once it's here and checked
        self._lock = threading.Lock()

    # ── Whether to look when the app opens ──────────────────────────────

    @property
    def _choice(self):
        return self.folder / "settings.json"

    @property
    def automatic(self):
        try:
            return json.loads(self._choice.read_text("utf-8")).get("updates") is not False
        except (OSError, ValueError, AttributeError):
            return True

    @automatic.setter
    def automatic(self, on):
        write_private(self._choice, json.dumps({"updates": bool(on)}).encode())

    # ── Looking and fetching ────────────────────────────────────────────

    def check(self):
        """Ask GitHub. False if it can't be reached, which is normal offline."""
        try:
            with self.fetch(LATEST) as answer:
                self.found = newer(json.loads(answer.read(5_000_000)))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # nothing is marked as the latest release yet
                return True
            log.info("GitHub answered %s", exc.code)
            return False
        except Exception as exc:
            log.info("Couldn't look for updates: %s", type(exc).__name__)
            return False
        return True

    def start(self):
        """Fetch the installer in the background, then hand it over."""
        with self._lock:
            if not self.found or self.percent is not None:
                return
            self.percent, self.failed = 0, False
        threading.Thread(target=self._run, daemon=True, name="update").start()

    def _run(self):
        try:
            path = self.download()
            if self.install:
                self.install(path)
        except Exception:
            log.exception("The update failed")
            self.failed, self.percent = True, None

    def download(self):
        """The installer, kept only if it is exactly the file GitHub listed."""
        path = self.folder / INSTALLER
        seen, size = hashlib.sha256(), 0
        try:
            with self.fetch(self.found["url"]) as answer, open(path, "wb") as out:
                whole = int(answer.headers.get("Content-Length") or 0)
                while piece := answer.read(256 * 1024):
                    size += len(piece)
                    if size > MOST:
                        raise CannotUpdate("Too large")
                    seen.update(piece)
                    out.write(piece)
                    self.percent = min(99, size * 100 // whole) if whole else 0
            if seen.hexdigest() != self.found["sha256"]:
                raise CannotUpdate("Not the file GitHub listed")
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        self.percent = 100
        return path

    def tidy(self):
        """Remove the installer the last update left."""
        try:
            (self.folder / INSTALLER).unlink(missing_ok=True)
        except OSError:
            log.info("The last installer is still in use")
