"""One encrypted folder per person.

    people/<id>/vault.json   name, and the data key locked twice
    people/<id>/folio.db     SQLCipher database, encrypted with the data key

The data key is random and never changes. It is stored only in locked form:
once under the password, once under the recovery code. So the app cannot open
anyone's data by itself, and neither can the other people who use it.
"""

import base64
import hashlib
import json
import logging
import os
import secrets
import shutil
import threading
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .problem import Problem

log = logging.getLogger(__name__)

FORMAT = 1
MIN_PASSWORD = 12
MAX_PASSWORD = 200
MAX_NAME = 30

# No I, L, O or U, so a code copied by hand is hard to misread.
CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

# Each guess uses 64 MB, so run one at a time: the Pi has 1 GB in total.
_kdf_lock = threading.Lock()


class WrongSecret(Exception):
    """The password or recovery code does not open this vault."""


class VaultError(Problem):
    pass


def _b64(raw):
    return base64.b64encode(raw).decode()


def _unb64(text):
    return base64.b64decode(text, validate=True)


def new_code(groups=5):
    """A random code of 5-letter groups (25 bits each)."""
    return "-".join("".join(secrets.choice(CODE_ALPHABET) for _ in range(5)) for _ in range(groups))


def tidy_code(text):
    """Accept lower case, missing dashes and the usual misreadings."""
    text = "".join(c for c in (text or "").upper() if c.isalnum())
    return text.replace("O", "0").replace("I", "1").replace("L", "1")


def _prepare(kind, secret):
    if kind == "recovery":
        return tidy_code(secret).encode()
    # The same password typed on a Mac and on Windows can differ in bytes.
    return unicodedata.normalize("NFKC", secret or "").encode()


def _derive(kind, secret, salt, n):
    with _kdf_lock:
        return hashlib.scrypt(
            _prepare(kind, secret),
            salt=salt,
            n=n,
            r=8,
            p=1,
            dklen=32,
            maxmem=256 * n * 8,
        )


def _lock_key(kind, secret, data_key, person_id, n):
    salt, nonce = os.urandom(16), os.urandom(12)
    sealed = AESGCM(_derive(kind, secret, salt, n)).encrypt(
        nonce, data_key, f"{person_id}:{kind}".encode()
    )
    return {"n": n, "salt": _b64(salt), "nonce": _b64(nonce), "key": _b64(sealed)}


def _unlock_key(kind, secret, info):
    try:
        slot = info["locks"][kind]
        n = slot["n"]
        # A tampered file must not be able to ask for all the memory.
        if n not in (2**12, 2**14, 2**15, 2**16, 2**17):
            raise WrongSecret
        return AESGCM(_derive(kind, secret, _unb64(slot["salt"]), n)).decrypt(
            _unb64(slot["nonce"]), _unb64(slot["key"]), f"{info['id']}:{kind}".encode()
        )
    except (InvalidTag, KeyError, TypeError, ValueError) as exc:
        raise WrongSecret from exc


def check_password(password):
    if len(password or "") < MIN_PASSWORD:
        raise VaultError(f"Use at least {MIN_PASSWORD} characters. A few random words works well.")
    if len(password) > MAX_PASSWORD:
        raise VaultError(f"Use at most {MAX_PASSWORD} characters.")


def check_name(name):
    name = " ".join((name or "").split())
    if not name or len(name) > MAX_NAME or not all(c.isalnum() or c in " -'." for c in name):
        raise VaultError(f"Use letters and numbers, up to {MAX_NAME} characters.")
    return name


def swap_in(new, path):
    """Put a finished file in place of the old one. On Windows a virus scanner
    can hold a file for a moment, so wait for it."""
    for tries_left in reversed(range(40)):
        try:
            return os.replace(new, path)
        except PermissionError:
            if os.name != "nt" or not tries_left:
                raise
            time.sleep(0.05)


def write_private(path, data):
    """Write a whole file or nothing, readable only by the app's user."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    swap_in(tmp, path)


class Person:
    """A vault on disk, still locked."""

    def __init__(self, folder, info):
        self.folder = Path(folder) if folder else None
        self.info = info

    id = property(lambda self: self.info["id"])
    name = property(lambda self: self.info["name"])
    db_path = property(lambda self: self.folder / "folio.db")
    vault_path = property(lambda self: self.folder / "vault.json")
    recovery_saved = property(lambda self: bool(self.info.get("recovery_saved")))

    def save(self):
        write_private(self.vault_path, json.dumps(self.info, indent=1).encode())

    def unlock(self, password):
        return _unlock_key("password", password, self.info)

    def unlock_with_code(self, code):
        return _unlock_key("recovery", code, self.info)

    def _refresh(self):
        """Another browser may have changed the file since this was loaded."""
        self.info = parse_vault(self.vault_path.read_bytes())

    def set_password(self, data_key, password, n):
        check_password(password)
        self._refresh()
        self.info["locks"]["password"] = _lock_key("password", password, data_key, self.id, n)
        self.save()

    def new_recovery_code(self, data_key, n):
        """Replace the recovery code. The old one stops working at once."""
        code = new_code()
        self._refresh()
        self.info["locks"]["recovery"] = _lock_key("recovery", code, data_key, self.id, n)
        self.info["recovery_saved"] = False
        self.save()
        return code

    def mark_recovery_saved(self):
        self._refresh()
        self.info["recovery_saved"] = True
        self.save()


class People:
    """Everyone with a login on this server."""

    def __init__(self, data_dir, scrypt_n=2**16):
        self.root = Path(data_dir) / "people"
        self.n = scrypt_n
        self._lock = threading.Lock()

    def all(self):
        found = []
        for path in sorted(self.root.glob("*/vault.json")):
            try:
                info = parse_vault(path.read_bytes())
            except VaultError:
                log.error("Skipping a damaged login: %s", path)
                continue
            if info["id"] == path.parent.name:
                found.append(Person(path.parent, info))
        return found

    def any(self):
        return next(self.root.glob("*/vault.json"), None) is not None

    def by_name(self, name):
        wanted = " ".join((name or "").split()).casefold()
        return next((p for p in self.all() if p.name.casefold() == wanted), None)

    def create(self, name, password):
        """Returns the new person and their data key."""
        name = check_name(name)
        check_password(password)
        person_id, data_key = secrets.token_hex(6), os.urandom(32)
        info = {
            "format": FORMAT,
            "id": person_id,
            "name": name,
            "created": datetime.now(UTC).isoformat(timespec="seconds"),
            "recovery_saved": False,
            "locks": {"password": _lock_key("password", password, data_key, person_id, self.n)},
        }
        return self._add(info), data_key

    def add_restored(self, info, db_bytes):
        """Put back a login from a backup, with the password it had then."""
        return self._add(info, db_bytes)

    def _add(self, info, db_bytes=None):
        with self._lock:
            if self.by_name(info["name"]) or (self.root / info["id"]).exists():
                raise VaultError("That name is already in use here.")
            folder = self.root / info["id"]
            folder.mkdir(parents=True, mode=0o700)
            person = Person(folder, info)
            if db_bytes is not None:
                write_private(person.db_path, db_bytes)
            person.save()  # last: a folder without vault.json is not a login
            return person

    def delete(self, person):
        # The locked key goes first: without it the rest cannot be opened.
        person.vault_path.unlink()
        shutil.rmtree(person.folder)

    def waste_time(self, password):
        """Spend as long on an unknown name as on a real one."""
        _derive("password", password, b"\0" * 16, self.n)


def parse_vault(raw):
    """Read vault.json, from disk or from a backup someone uploaded."""
    try:
        info = json.loads(raw)
        ok = (
            info["format"] == FORMAT
            and len(info["id"]) == 12
            and all(c in "0123456789abcdef" for c in info["id"])
            and check_name(info["name"]) == info["name"]
            and "password" in info["locks"]
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise VaultError("That vault file is damaged.") from exc
    if not ok:
        raise VaultError("That vault file is damaged or from a newer version.")
    return info
