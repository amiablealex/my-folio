"""Who is signed in. Kept in memory only, so a restart signs everyone out.

While someone is signed in their data key is held here. When their last
sign-in ends, a backup is made if anything changed and the key is dropped.
"""

import logging
import secrets
import threading
import time

from sqlalchemy.orm import Session

from . import backups, defaults, household
from . import db as database
from .models import Setting

log = logging.getLogger(__name__)

LOCK_CHOICES = (5, 15, 30, 60)  # minutes
LOCK_DEFAULT = 15


class Vault:
    """An unlocked person: their key and an open database."""

    def __init__(self, person, key):
        self.person = person
        self.key = key
        self.engine = database.make_engine(person.db_path, key)
        # One request at a time per person, so nothing is written half way
        # through a backup or restore.
        self.lock = threading.RLock()
        self.lock_minutes = LOCK_DEFAULT
        self.home = None  # the household, if they are in one
        self.undo = None  # see web.undoable
        self.repeat = None  # a correction that may apply to the next month too

    def load_settings(self):
        with Session(self.engine) as s:
            defaults.ensure(s)
            row = s.get(Setting, "lock_minutes")
            self.lock_minutes = int(row.value) if row else LOCK_DEFAULT

    def load_home(self):
        with Session(self.engine) as s:
            self.home = household.load(self.person, s)


class SignIn:
    def __init__(self, vault, now):
        self.vault = vault
        self.started = self.used = now
        self.recovery_code = None  # shown until the person says it's saved


class SignIns:
    def __init__(self, backup_dir, max_age, clock=time.monotonic):
        self.backup_dir = backup_dir
        self.max_age = max_age
        self.clock = clock
        self._lock = threading.RLock()
        self._open = {}  # token -> SignIn
        self._thread = None

    def start(self, person, key):
        """Open the database, updating it first if needed. Returns a token."""
        with self._lock:
            vault = next(
                (s.vault for s in self._open.values() if s.vault.person.id == person.id), None
            )
            if vault is None:
                vault = Vault(person, key)
                self._prepare(vault)
            token = secrets.token_urlsafe(32)
            self._open[token] = SignIn(vault, self.clock())
            return token

    def _prepare(self, vault):
        person = vault.person
        fresh = not person.db_path.exists()
        if not fresh:
            vault.load_home()
        shared = vault.home and household.behind(vault.home)
        if (pending := database.pending(vault.engine)) or shared:
            if not fresh:
                backups.make(self.backup_dir, person, vault.key, "update", vault.home)
            if pending:
                database.upgrade(vault.engine, person.db_path)
            if shared:
                household.update(vault.home)
        vault.load_settings()

    def get(self, token):
        with self._lock:
            s = self._open.get(token)
            if s is None:
                return None
            if not self._expired(s):
                s.used = self.clock()
                return s
        self.end(token)
        return None

    def _expired(self, s):
        now = self.clock()
        return now - s.used > s.vault.lock_minutes * 60 or now - s.started > self.max_age

    def end(self, token):
        with self._lock:
            s = self._open.pop(token, None)
            last = s and not any(o.vault is s.vault for o in self._open.values())
        if last:
            self._close(s.vault)

    def end_others(self, person, keep=None):
        """Sign a person out everywhere, except in the browser they are using."""
        with self._lock:
            tokens = [
                t for t, s in self._open.items() if s.vault.person.id == person.id and t != keep
            ]
        for token in tokens:
            self.end(token)

    def _close(self, vault):
        with vault.lock, household.LOCK:
            try:
                if vault.person.vault_path.exists() and backups.changed(
                    self.backup_dir, vault.person, vault.home
                ):
                    backups.make(self.backup_dir, vault.person, vault.key, "auto", vault.home)
            except Exception:
                # Never stop someone signing out, but do leave a trace.
                log.exception("Automatic backup failed")
            vault.key = vault.engine = vault.home = vault.undo = vault.repeat = None

    def sweep(self):
        with self._lock:
            stale = [t for t, s in self._open.items() if self._expired(s)]
        for token in stale:
            self.end(token)

    def close_all(self):
        with self._lock:
            tokens = list(self._open)
        for token in tokens:
            self.end(token)

    def keep_house(self):
        """Lock idle sign-ins even if no request arrives. Started on first use."""
        with self._lock:
            if self._thread:
                return
            self._thread = threading.Thread(target=self._loop, daemon=True, name="housekeeping")
            self._thread.start()

    def _loop(self):
        while True:
            time.sleep(20)
            try:
                self.sweep()
            except Exception:
                log.exception("Housekeeping failed")


class Attempts:
    """Slows down password guessing: five tries, then a wait that doubles."""

    FREE = 5
    FIRST_WAIT = 30
    LONGEST = 15 * 60
    FORGET = 60 * 60

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._seen = {}
        self._lock = threading.Lock()

    def wait(self, who):
        """Seconds until the next try is allowed."""
        with self._lock:
            count, last = self._seen.get(who, (0, 0))
            if count < self.FREE:
                return 0
            pause = min(self.FIRST_WAIT * 2 ** (count - self.FREE), self.LONGEST)
            return max(0, int(last + pause - self.clock() + 0.999))

    def failed(self, who):
        with self._lock:
            now = self.clock()
            self._seen = {k: v for k, v in self._seen.items() if now - v[1] < self.FORGET}
            count, _ = self._seen.get(who, (0, 0))
            self._seen[who] = (count + 1, now)

    def passed(self, who):
        with self._lock:
            self._seen.pop(who, None)


class Invites:
    """One-time codes that let a new person make their own login."""

    LIFE = 24 * 60 * 60

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._codes = {}
        self._lock = threading.Lock()

    def make(self, code, gift):
        """gift is the household's key, locked with the code itself."""
        with self._lock:
            self._codes = {code: (self.clock(), gift)}  # the one before stops working

    def gift(self, code):
        """What the code is for, or None if it's wrong or has expired."""
        with self._lock:
            made, gift = self._codes.get(code, (None, None))
            return gift if made is not None and self.clock() - made < self.LIFE else None

    def use(self, code):
        with self._lock:
            self._codes.pop(code, None)

    def clear(self):
        with self._lock:
            self._codes = {}
