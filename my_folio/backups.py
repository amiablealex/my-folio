"""Backups: a zip holding one person's vault.json and folio.db, both as they
are on disk. The database inside stays encrypted, so a copy can be kept
anywhere, and it opens with the password in use when it was made.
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
    names = sorted((p.name for p in here.iterdir() if NAME.match(p.name)), reverse=True)
    return [Backup(here / n) for n in names]


def find(root, person, backup_id):
    return next((b for b in listing(root, person) if b.id == backup_id), None)


def _fingerprint(person):
    h = hashlib.sha256(person.vault_path.read_bytes())
    h.update(person.db_path.read_bytes())
    return h.hexdigest().encode()


def changed(root, person):
    """True if anything was saved since the newest backup."""
    newest = next(iter(listing(root, person)), None)
    if newest is None:
        return True
    try:
        with zipfile.ZipFile(newest.path) as z:
            return z.comment != _fingerprint(person)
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


def make(root, person, key, reason):
    """Copy, check the copy really opens, then keep it."""
    here = folder(root, person)
    here.mkdir(parents=True, exist_ok=True, mode=0o700)
    fingerprint = _fingerprint(person)
    with tempfile.TemporaryDirectory(dir=here) as tmp:
        copy = Path(tmp) / "folio.db"
        with closing(database.connect(person.db_path, key)) as src:
            with closing(database.connect(copy, key)) as dst:
                src.backup(dst)
        if not database.opens(copy, key):
            raise OSError("The backup could not be read back.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            z.write(person.vault_path, "vault.json")
            z.write(copy, "folio.db")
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


def read(source, limit=32 * 1024 * 1024):
    """Return (vault info, database bytes) from a backup file."""
    try:
        with zipfile.ZipFile(source) as z:
            parts = []
            for name in ("vault.json", "folio.db"):
                if z.getinfo(name).file_size > limit:
                    raise VaultError("That file is too large to be a backup.")
                parts.append(z.read(name))
    except (OSError, KeyError, RuntimeError, NotImplementedError, zipfile.BadZipFile) as exc:
        raise VaultError("That isn't a my-folio backup.") from exc
    return parse_vault(parts[0]), parts[1]


def check(db_bytes, key):
    """True if this database opens with this key."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "folio.db"
        write_private(path, db_bytes)
        return database.opens(path, key)
