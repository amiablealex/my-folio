"""Backups: a zip holding one person's vault.json and folio.db, both as they
are on disk, and the shared bills if they are in a household. The databases
inside stay encrypted, so a copy can be kept anywhere, and it opens with the
password in use when it was made.
"""

import hashlib
import io
import os
import re
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from . import db as database
from .vault import VaultError, parse_vault, write_private

KEEP_NEWEST = 30  # and the last one of every month before that
NAME = re.compile(r"^\d{8}-\d{6}(?:-\d)?_(auto|manual|update|restore)\.zip$")
REASONS = {
    "auto": "Automatic",
    "manual": "Made by you",
    "update": "Before an update",
    "restore": "Before a restore",
}


class Backup:
    def __init__(self, path):
        self.path = Path(path)
        self.id = self.path.name
        self.when = datetime.strptime(self.id[:15], "%Y%m%d-%H%M%S")
        self.reason = REASONS[NAME.match(self.id)[1]]
        self.size = self.path.stat().st_size


def folder(root, person):
    return Path(root) / person.id


def listing(root, person):
    """Newest first."""
    here = folder(root, person)
    if not here.is_dir():
        return []
    names = [p.name for p in here.iterdir() if NAME.match(p.name)]
    # The second one made in the same second has -2 after the time.
    names.sort(key=lambda n: n.replace("_", "-1_", 1) if n[15] == "_" else n, reverse=True)
    return [Backup(here / n) for n in names]


def find(root, person, backup_id):
    return next((b for b in listing(root, person) if b.id == backup_id), None)


def _fingerprint(person, home):
    h = hashlib.sha256(person.vault_path.read_bytes())
    h.update(person.db_path.read_bytes())
    if home and home.path.exists():
        h.update(home.path.read_bytes())
    return h.hexdigest().encode()


def changed(root, person, home=None):
    """True if anything was saved since the newest backup."""
    newest = next(iter(listing(root, person)), None)
    if newest is None:
        return True
    try:
        with zipfile.ZipFile(newest.path) as z:
            return z.comment != _fingerprint(person, home)
    except (OSError, zipfile.BadZipFile):
        return True


def mark_copied(person):
    """Note that a backup was downloaded, so the page can say when. Kept beside
    the database, so it doesn't count as a change that needs a backup."""
    (person.folder / "copied").touch()


def last_copied(person):
    try:
        return datetime.fromtimestamp((person.folder / "copied").stat().st_mtime)
    except OSError:
        return None


def _copy(path, key, to):
    with closing(database.connect(path, key)) as src:
        with closing(database.connect(to, key)) as dst:
            src.backup(dst)
    if not database.opens(to, key):
        raise OSError("The backup could not be read back.")


def make(root, person, key, reason, home=None):
    """Copy, check the copy really opens, then keep it."""
    here = folder(root, person)
    here.mkdir(parents=True, exist_ok=True, mode=0o700)
    fingerprint = _fingerprint(person, home)
    with tempfile.TemporaryDirectory(dir=here) as tmp:
        copy, shared = Path(tmp) / "folio.db", Path(tmp) / "shared.db"
        _copy(person.db_path, key, copy)
        if home and home.opens():  # if not, my own figures still get their backup
            _copy(home.path, home.key, shared)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            z.write(person.vault_path, "vault.json")
            z.write(copy, "folio.db")
            if shared.exists():
                z.write(shared, "shared.db")
            z.comment = fingerprint
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = here / f"{stamp}_{reason}.zip"
    extra = 1
    while path.exists():
        extra += 1
        path = here / f"{stamp}-{extra}_{reason}.zip"
    write_private(path, buf.getvalue())
    _tidy(root, person)
    return Backup(path)


def _tidy(root, person):
    months = set()
    for i, backup in enumerate(listing(root, person)):
        month = backup.when.strftime("%Y%m")
        if i >= KEEP_NEWEST and month in months:
            os.unlink(backup.path)
        months.add(month)


class Contents(NamedTuple):
    info: dict
    db: bytes
    shared: bytes | None  # the shared bills


def read(source, limit=32 * 1024 * 1024):
    """What is in a backup file."""
    try:
        with zipfile.ZipFile(source) as z:
            parts = []
            for name in ("vault.json", "folio.db", "shared.db"):
                if name == "shared.db" and name not in z.namelist():
                    parts.append(None)
                    continue
                if z.getinfo(name).file_size > limit:
                    raise VaultError("That file is too large to be a backup.")
                parts.append(z.read(name))
    except (OSError, KeyError, RuntimeError, NotImplementedError, zipfile.BadZipFile) as exc:
        raise VaultError("That isn't a my-folio backup.") from exc
    return Contents(parse_vault(parts[0]), *parts[1:])


def check(db_bytes, key):
    """True if this database opens with this key."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "folio.db"
        write_private(path, db_bytes)
        return database.opens(path, key)
