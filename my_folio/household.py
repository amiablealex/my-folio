"""Bills shared by two people, kept apart from both of their own databases.

    households/<id>/shared.db   SQLCipher, with a random key of its own

Each person's own database holds a copy of that key, so either can open the
shared bills and neither can open anything else of the other's. The first
person set it up; the second joins with a one-time code. A budget line that is
shared keeps only its place in the budget: name, price and dates are here.
"""

import json
import logging
import os
import secrets
import shutil
import threading
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import sqlcipher3.dbapi2 as sqlcipher
from flask import flash, g
from sqlalchemy import ForeignKey, func, select
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.schema import CreateTable

from . import db as database
from . import money
from .models import BudgetItem, Category, ItemPrice, Renewal, Setting
from .problem import Problem
from .vault import WrongSecret, _lock_key, _unlock_key, check_name, swap_in, write_private

log = logging.getLogger(__name__)

SCHEMA = 3
FLAT = "flat"  # the line in each budget for a flat amount paid across
METHODS = {"flat": "Flat amount", "split": "Share per bill"}
# Taken after a person's own lock, never before it.
LOCK = threading.RLock()


# ── Tables ───────────────────────────────────────────────────────────────


class Base(DeclarativeBase):
    pass


class Member(Base):
    __tablename__ = "members"
    id: Mapped[int] = mapped_column(primary_key=True)  # 1 set it up, 2 was added
    name: Mapped[str]
    person_id: Mapped[str | None]  # their login, once they have joined


class Bill(Base):
    __tablename__ = "bills"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    yearly: Mapped[bool] = mapped_column(default=False)
    due: Mapped[date | None]
    paid_by: Mapped[int]
    care: Mapped[int | None]  # who is looking after it
    provider: Mapped[str] = mapped_column(default="")
    notes: Mapped[str] = mapped_column(default="")
    share_bp: Mapped[int | None]  # the second person's, if not the usual one
    unshared: Mapped[bool] = mapped_column(default=False)  # waiting to go back to its payer
    extra: Mapped[bool] = mapped_column(default=False)  # paid by whoever gets there first
    position: Mapped[int] = mapped_column(default=0)


class BillPrice(Base):
    __tablename__ = "bill_prices"
    bill_id: Mapped[str] = mapped_column(
        ForeignKey("bills.id", ondelete="CASCADE"), primary_key=True
    )
    year: Mapped[int] = mapped_column(primary_key=True)
    pence: Mapped[int]


class BillRenewal(Base):
    __tablename__ = "bill_renewals"
    bill_id: Mapped[str] = mapped_column(
        ForeignKey("bills.id", ondelete="CASCADE"), primary_key=True
    )
    due: Mapped[date] = mapped_column(primary_key=True)
    ticked: Mapped[date]
    who: Mapped[int]


class Payment(Base):
    """An extra bill, paid once. Who paid, how it was split, and whether the
    other person has paid back their part."""

    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[str] = mapped_column(ForeignKey("bills.id", ondelete="CASCADE"))
    year: Mapped[int]  # the financial year it counts in, which gives its price
    due: Mapped[date | None]  # the renewal it ticked off, if it had a date
    paid: Mapped[date]
    who: Mapped[int]
    share_bp: Mapped[int]  # the second person's
    settled: Mapped[date | None]


class Terms(Base):
    """How bills are split from one financial year on, until a later year differs."""

    __tablename__ = "terms"
    year: Mapped[int] = mapped_column(primary_key=True)
    method: Mapped[str]
    flat: Mapped[int]  # pence a month from the second person to the first
    usual_bp: Mapped[int]  # the second person's usual share


class Entry(Base):
    """One line of the activity list."""

    __tablename__ = "activity"
    id: Mapped[int] = mapped_column(primary_key=True)
    made: Mapped[datetime]
    who: Mapped[int]
    kind: Mapped[str]
    bill_id: Mapped[str | None]
    name: Mapped[str] = mapped_column(default="")
    year: Mapped[int | None]
    old: Mapped[str] = mapped_column(default="")
    new: Mapped[str] = mapped_column(default="")


# ── The file, and who holds its key ──────────────────────────────────────


class Home:
    """Where a household's file is, the key to it, and which of the two I am."""

    def __init__(self, root, home_id, key, me, old=None):
        self.id, self.key, self.me, self.old = home_id, key, me, old
        self.path = Path(root) / "households" / home_id / "shared.db"
        self.engine = database.make_engine(self.path, key)

    def note(self):
        """What a person's own database keeps about it."""
        old = self.old and self.old.hex()
        return json.dumps({"id": self.id, "key": self.key.hex(), "me": self.me, "old": old})

    def opens(self):
        return self.path.exists() and _reads(self.path, self.key)

    def session(self):
        return Session(self.engine, expire_on_commit=False)


def _root(person):
    return person.folder.parent.parent


def _reads(path, key):
    try:
        with closing(database.connect(path, key)) as c:
            c.execute("SELECT count(*) FROM members").fetchone()
        return True
    except sqlcipher.DatabaseError:
        return False


def from_note(root, note):
    if not note:
        return None
    d = json.loads(note)
    key, old = bytes.fromhex(d["key"]), d.get("old") and bytes.fromhex(d["old"])
    home = Home(root, d["id"], key, d["me"], old)
    # The power went between keeping a new key and locking the file with it.
    if old and home.path.exists() and not home.opens() and _reads(home.path, old):
        home = Home(root, d["id"], old, d["me"])
    return home


def load(person, session):
    """The household a person belongs to, or None. Refuses one from a later version."""
    row = session.get(Setting, "household")
    home = from_note(_root(person), row and row.value)
    if home and home.opens():
        with closing(database.connect(home.path, home.key)) as c:
            if c.execute("PRAGMA user_version").fetchone()[0] > SCHEMA:
                raise database.NewerData
    return home


def behind(home):
    """True if the shared bills were last used by an earlier version."""
    if not home.opens():
        return False
    with closing(database.connect(home.path, home.key)) as c:
        return c.execute("PRAGMA user_version").fetchone()[0] < SCHEMA


def update(home):
    """Bring the shared bills up to date: all of it, or none if a step fails."""
    with LOCK:
        if not behind(home):
            return
        with closing(database.connect(home.path, home.key)) as c:
            version = c.execute("PRAGMA user_version").fetchone()[0]
        if version < 2:
            _add_extras(home)
        _payments_by_year(home)


def _payments_by_year(home):
    """Extras had a year of their own already, so only regular bills are moved."""
    with closing(database.connect(home.path, home.key)) as c:
        c.isolation_level = None
        c.execute("BEGIN IMMEDIATE")
        rows = c.execute(
            "SELECT r.bill_id, r.due, r.ticked FROM bill_renewals r JOIN bills b"
            " ON b.id = r.bill_id LEFT JOIN bill_prices p ON p.bill_id = b.id AND p.pence = 0"
            " AND p.year = CAST(strftime('%Y', r.due, '-3 months') AS INTEGER)"
            " WHERE b.yearly AND NOT b.extra AND p.pence IS NULL"
        ).fetchall()
        dated = [(bill, *map(date.fromisoformat, days)) for bill, *days in rows]
        for bill, old, new in money.paid_a_year_early(dated):
            c.execute(
                "UPDATE bill_renewals SET due = ? WHERE bill_id = ? AND due = ?",
                (new.isoformat(), bill, old.isoformat()),
            )
        c.execute("PRAGMA user_version = 3")
        c.execute("COMMIT")


def _add_extras(home):
    with closing(database.connect(home.path, home.key)) as c:
        c.isolation_level = None
        c.execute("BEGIN IMMEDIATE")
        c.execute("ALTER TABLE bills ADD COLUMN extra BOOLEAN NOT NULL DEFAULT 0")
        c.execute(str(CreateTable(Payment.__table__).compile(home.engine)))
        c.execute("PRAGMA user_version = 2")
        c.execute("COMMIT")
    with home.session() as s:
        # With a flat amount, what the second person paid direct was an extra.
        newest = s.scalar(select(Terms).order_by(Terms.year.desc()))
        if newest and newest.method == "flat":
            for bill in s.scalars(select(Bill).where(Bill.paid_by == 2)):
                bill.extra = True
                _from_ticks(s, bill, newest.usual_bp, who=2)
        s.commit()


def _from_ticks(s, bill, share_bp, who=None):
    """Payments for the renewals already ticked off a bill that becomes an extra.
    Only this year's still has anything to pay back."""
    now = money.year_start(money.this_month())
    ticks = s.scalars(select(BillRenewal).where(BillRenewal.bill_id == bill.id)).all()
    kept = {}
    for p in s.scalars(select(Payment).where(Payment.bill_id == bill.id)):
        kept[p.due] = p
        if p.due and p.due not in [t.due for t in ticks]:
            s.delete(p)  # unticked while it was a regular bill
    for t in ticks if bill.yearly else ():
        if t.due not in kept:
            year = money.year_start(money.this_month(t.due))
            settled = None if year >= now else t.ticked
            s.add(Payment(bill_id=bill.id, year=year, due=t.due, paid=t.ticked, who=who or t.who,
                          share_bp=share_bp, settled=settled))  # fmt: skip


def _keep(session, home):
    if home:
        session.merge(Setting(key="household", value=home.note()))
    elif row := session.get(Setting, "household"):
        session.delete(row)
    session.commit()


def create(person, session, name):
    """Start a household with one other person in it, who has no login yet."""
    name = check_name(name)
    if name.casefold() == person.name.casefold():
        raise Problem("That's your own name.")
    home = Home(_root(person), secrets.token_hex(6), os.urandom(32), me=1)
    home.path.parent.mkdir(parents=True, mode=0o700)
    Base.metadata.create_all(home.engine)
    os.chmod(home.path, 0o600)
    with home.engine.begin() as c:
        c.exec_driver_sql(f"PRAGMA user_version = {SCHEMA}")
    with home.session() as s:
        now = money.year_start(money.this_month())
        s.add_all([
            Member(id=1, name=person.name, person_id=person.id),
            Member(id=2, name=name),
            Terms(year=now, method="flat", flat=0, usual_bp=5000),
        ])  # fmt: skip
        s.commit()
    _keep(session, home)
    return home


def wrap(home, code, n):
    """The key, locked with an invite code. Safe to hold after signing out."""
    return {"id": home.id, "locks": {"recovery": _lock_key("recovery", code, home.key, home.id, n)}}


def join(person, session, gift, code):
    """Become the second person, with the key that came with an invite."""
    try:
        home = Home(_root(person), gift["id"], _unlock_key("recovery", code, gift), me=2)
    except WrongSecret:
        raise Problem("That code is wrong or has expired.") from None
    with LOCK:
        if not home.opens():
            raise Problem("That code no longer works. Ask for a new one.")
        with home.session() as s:
            member = s.get(Member, 2)
            if member.person_id:
                raise Problem("That code has been used.")
            member.person_id = person.id
            s.add(Entry(made=datetime.now(), who=2, kind="joined"))
            s.commit()
    _keep(session, home)
    return home


def _locked_again(raw, old, new, folder):
    """The same file under a different key."""
    spare = folder / "shared.db.new"
    write_private(spare, raw)
    with closing(database.connect(spare, old)) as c:
        c.execute(f"PRAGMA rekey = \"x'{new.hex()}'\"")
    if not _reads(spare, new):
        spare.unlink()
        raise OSError("The shared bills could not be locked with a new key.")
    return spare


def shut_out(home, session):
    """Stop the second person's login opening it. Their copy of the key is no use
    once the file is locked with another."""
    with home.session() as s:
        s.get(Member, 2).person_id = None
        s.commit()
    fresh = Home(home.path.parents[2], home.id, os.urandom(32), home.me, old=home.key)
    spare = _locked_again(home.path.read_bytes(), home.key, fresh.key, home.path.parent)
    _keep(session, fresh)
    swap_in(spare, home.path)
    return fresh


def leave(home, person_id):
    """After a login is deleted. The file goes with the last one."""
    with LOCK:
        if not home.opens():
            return
        with home.session() as s:
            members = s.scalars(select(Member)).all()
            for m in members:
                if m.person_id == person_id:
                    m.person_id = None
            s.commit()
            alone = not any(m.person_id for m in members)
        if alone:
            shutil.rmtree(home.path.parent)


def forget(home, session):
    _keep(session, None)
    shutil.rmtree(home.path.parent)


# ── Backups ──────────────────────────────────────────────────────────────


def put_back(root, note, raw, restarted=False):
    """Bring the shared bills back from a backup if this machine doesn't have them."""
    home = from_note(root, note)
    if not (home and raw) or home.path.exists():
        return
    home.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_private(home.path, raw)
    if not home.opens():
        shutil.rmtree(home.path.parent)
        return
    update(home)
    if restarted:  # it had been ended here, so nobody else has it any more
        with home.session() as s:
            s.get(Member, 3 - home.me).person_id = None
            s.commit()


def after_restore(person, session, now, raw, shared_too):
    """A person's own database was just put back. Keep the household they are in
    now, and go back to the backup's shared bills only if asked."""
    row = session.get(Setting, "household")
    then = from_note(_root(person), row and row.value)
    if not now:
        put_back(_root(person), row and row.value, raw, restarted=True)
        return
    if shared_too and raw and then and then.id == now.id and now.me == 1:
        joined = None
        if now.opens():
            with now.session() as s:
                joined = s.get(Member, 2).person_id
        spare = _locked_again(raw, then.key, now.key, now.path.parent)
        swap_in(spare, now.path)
        update(now)
        with now.session() as s:
            s.get(Member, 2).person_id = joined
            s.commit()
    _keep(session, now)


# ── What is in it ────────────────────────────────────────────────────────


class Ended(Exception):
    """This person isn't in the household any more."""


class House:
    """The shared bills, as one of the two people sees them."""

    def __init__(self, session, home, person_id):
        self.s, self.me, self.other = session, home.me, 3 - home.me
        self.members = {m.id: m for m in session.scalars(select(Member))}
        mine = self.members[self.me]
        if mine.person_id is None:  # their login was deleted, then brought back
            mine.person_id = person_id
            session.commit()
        if mine.person_id != person_id:
            raise Ended
        self.reload()

    def reload(self):
        s = self.s
        every = s.scalars(select(Bill).order_by(Bill.position, Bill.name)).all()
        self.bills = {b.id: b for b in every if not b.unshared}
        self.unshared = {b.id: b for b in every if b.unshared}
        self.prices = {b.id: {} for b in every}
        for p in s.scalars(select(BillPrice).order_by(BillPrice.year)):
            self.prices[p.bill_id][p.year] = p.pence
        self.renewals = {b.id: [] for b in every}
        for r in s.scalars(select(BillRenewal).order_by(BillRenewal.due)):
            self.renewals[r.bill_id].append(r)
        self.payments = {b.id: [] for b in every}
        for p in s.scalars(select(Payment).order_by(Payment.year.desc(), Payment.id.desc())):
            self.payments[p.bill_id].append(p)
        self.all_terms = s.scalars(select(Terms).order_by(Terms.year)).all()
        self._rates = {}

    # ── People ───────────────────────────────────────────────────────────

    @property
    def manages(self):
        return self.me == 1 or self.members[1].person_id is None

    def name(self, who, me="Me"):
        return me if who == self.me else self.members[who].name

    def whose(self, who):
        return "My" if who == self.me else f"{self.members[who].name}'s"

    # ── Sums ─────────────────────────────────────────────────────────────

    def terms(self, year):
        before = [t for t in self.all_terms if t.year <= year]
        return before[-1] if before else self.all_terms[0]

    def flat(self, year):
        """Pence a month paid across, if that is how it's done."""
        terms = self.terms(year)
        return terms.flat if terms.method == "flat" and terms.year <= year else 0

    def flat_prices(self):
        return {t.year: self.flat(t.year) for t in self.all_terms}

    def price(self, bill, year):
        return next((p for y, p in reversed(self.prices[bill.id].items()) if y <= year), None)

    def yearly(self, bill, year):
        return (self.price(bill, year) or 0) * (1 if bill.yearly else 12)

    def rate(self, bill, year):
        """The second person's part of a bill, from 0 to 1."""
        if bill.extra and (payment := self.payment(bill, year)):
            return payment.share_bp / 10000
        if bill.extra or self.terms(year).method == "split":
            return self.agreed(bill, year) / 10000
        if year not in self._rates:
            total = sum(self.yearly(b, year) for b in self.regulars)
            self._rates[year] = min(1, 12 * self.flat(year) / total) if total else 0
        return self._rates[year]

    def agreed(self, bill, year):
        """The second person's share that was typed in, or else the usual one."""
        return self.terms(year).usual_bp if bill.share_bp is None else bill.share_bp

    @property
    def regulars(self):
        return [b for b in self.bills.values() if not b.extra]

    @property
    def extras(self):
        return [b for b in self.bills.values() if b.extra]

    def paid(self, who, year):
        return sum(self.yearly(b, year) for b in self.regulars if b.paid_by == who)

    def part(self, pence, bill, year, who):
        """One person's part of an amount. The two always add up to it."""
        second = round(pence * self.rate(bill, year))
        return second if who == 2 else pence - second

    def leaves(self, pence, bill, year):
        """What of an amount comes out of my own budget. With a flat amount the
        first person pays every regular bill in full; otherwise it is my share,
        whoever pays, as the rest is paid back."""
        if self.terms(year).method == "flat" and not bill.extra:
            return pence if self.me == 1 else 0
        return self.part(pence, bill, year, self.me)

    def in_budget(self, bill, year):
        return self.leaves(10000, bill, year) > 0

    def summary(self, year):
        """The year's regular bills by person, as pence a month."""
        terms, total, second = self.terms(year), 0, 0
        for b in self.regulars:
            cost = self.yearly(b, year)
            total += cost
            second += self.part(cost, b, year, 2)
        owed = second - self.paid(2, year)  # to the first person, or from them if below zero
        parts = {1: total - second, 2: second}
        return {
            "method": terms.method, "flat": terms.flat, "usual": terms.usual_bp,
            "total": money.twelfth(total),
            "parts": {w: money.twelfth(p) for w, p in parts.items()},
            "percent": {w: 100 * p / total if total else 0 for w, p in parts.items()},
            "over": money.twelfth(max(0, 12 * self.flat(year) - total)),
            "owed": money.twelfth(abs(owed)) if terms.method == "split" else 0,
            "owes": 2 if owed > 0 else 1,
        }  # fmt: skip

    # ── Extras: who paid, and who owes whom ──────────────────────────────

    def payment(self, bill, year):
        return next((p for p in self.payments[bill.id] if p.year == year), None)

    def owes(self, bill, payment):
        """Who has a part to pay back, and how much."""
        total, other = self.yearly(bill, payment.year), 3 - payment.who
        second = round(total * payment.share_bp / 10000)
        return other, second if other == 2 else total - second

    def owing(self):
        """Every part not paid back yet from any year, newest first."""
        rows = []
        for bill in self.extras:
            for p in self.payments[bill.id]:
                who, pence = self.owes(bill, p)
                if pence and not p.settled:
                    rows.append({"bill": bill, "payment": p, "who": who, "pence": pence})
        return sorted(rows, key=lambda r: (r["payment"].paid, r["payment"].id), reverse=True)

    def balance(self):
        """What it all comes to, once what each owes the other is taken off."""
        rows = self.owing()
        by = {w: sum(r["pence"] for r in rows if r["who"] == w) for w in (1, 2)}
        return {"rows": rows, "by": by, "who": 1 if by[1] > by[2] else 2,
                "net": abs(by[1] - by[2])}  # fmt: skip

    def extras_paid(self, year):
        """A year's extras: what each has paid, and what is still to pay."""
        by = {1: 0, 2: 0, None: 0}
        for bill in self.extras:
            payment = self.payment(bill, year)
            by[payment and payment.who] += self.yearly(bill, year)
        total = sum(by.values())
        return [(who, by[who], 100 * by[who] / total if total else 0)
                for who in (self.me, self.other, None)]  # fmt: skip

    def set_extra(self, bill, on):
        if on != bill.extra:
            bill.extra = on
            if on:
                year = money.year_start(money.this_month())
                _from_ticks(self.s, bill, self.agreed(bill, year))
            self.note("extra", bill, not on, on)

    def pay(self, bill, year, who, paid, due=None, skipped=False, settled=None):
        """Someone paid an extra. If it has a date, that is ticked off too."""
        if due:
            self._tick_off(bill, due, paid, who)
        self._fix_price(bill, year)
        self.s.add(Payment(bill_id=bill.id, year=year, due=due, paid=paid, who=who,
                           settled=settled, share_bp=self.agreed(bill, year)))  # fmt: skip
        bill.care = None  # that was for this time only
        if not skipped:  # the list has its price going to nothing
            self.note("paid", bill, "", who, year)

    def _tick_off(self, bill, due, paid, who):
        self.s.merge(BillRenewal(bill_id=bill.id, due=due, ticked=paid, who=who))
        if bill.yearly and bill.due <= due:
            bill.due = money.on_day(bill.due, due.year + 1)

    def _ticked(self, bill, due):
        return next((t for t in self.renewals[bill.id] if due and t.due == due), None)

    def change_payer(self, bill, payment, who):
        """It was the other one who paid. This year's then has to be paid back anew."""
        if who == payment.who:
            return
        self.note("paid", bill, payment.who, who, payment.year)
        payment.who = who
        if payment.year >= money.year_start(money.this_month()):
            payment.settled = None
        if tick := self._ticked(bill, payment.due):
            tick.who = who

    def change_day(self, bill, record, paid):
        """It was paid on another day."""
        if record.payment:
            record.payment.paid = paid
        if tick := self._ticked(bill, record.due):
            tick.ticked = paid

    def _fix_price(self, bill, year):
        """What was paid stays put if an earlier year's price is changed later."""
        if self.s.get(BillPrice, (bill.id, year)):
            return
        if (pence := self.price(bill, year)) is not None:
            self.s.add(BillPrice(bill_id=bill.id, year=year, pence=pence))

    def unpay(self, bill, payment):
        self._untick(bill, payment.due)
        self._forget_skip(bill, payment.year)
        self.s.delete(payment)
        self.note("paid", bill, payment.who, "", payment.year)

    def _untick(self, bill, due):
        """Its date goes back too, unless a later one has been dealt with since."""
        if tick := self._ticked(bill, due):
            if tick is self.renewals[bill.id][-1]:
                bill.due = due
            self.s.delete(tick)

    def _forget_skip(self, bill, year):
        """It is due that year after all, so it goes back to costing something."""
        prices = self.prices[bill.id]
        if prices.get(year) == 0:
            row = self.s.get(BillPrice, (bill.id, year))
            if year + 1 in prices:  # where its price was kept
                row.pence = prices[year + 1]
            else:
                self.s.delete(row)

    def settle(self, bill, payment, on, today):
        self.note("settled", bill, "" if on else 1, 1 if on else "", payment.year)
        payment.settled = today if on else None

    def share_again(self, year):
        """A split was changed: use it for what has been paid from this year on."""
        self.s.flush()
        for bill in self.extras:
            for p in self.payments[bill.id]:
                if p.year >= year:
                    p.share_bp = self.agreed(bill, p.year)

    # ── Changes ──────────────────────────────────────────────────────────

    def note(self, kind, bill=None, old="", new="", year=None):
        """Add to the activity list. Changing the same thing again soon after
        updates the line, and putting it back removes it."""
        s, now = self.s, datetime.now()
        old, new = ("" if v is None else str(v) for v in (old, new))
        if old == new and kind not in ("added", "shared", "unshared", "deleted"):
            return
        key = bill and bill.id
        last = s.scalar(select(Entry).where(Entry.bill_id == key).order_by(Entry.id.desc()))
        recent = last and last.who == self.me and now - last.made < timedelta(minutes=15)
        if recent and last.kind == "added" and kind == "renamed":
            last.name = new
        elif recent and (last.kind, last.year) == (kind, year) and last.new == old:
            last.new, last.made = new, now
            if last.old == last.new:
                s.delete(last)
        else:
            name = bill.name if bill else ""
            s.add(Entry(made=now, who=self.me, kind=kind, bill_id=key, name=name, year=year,
                        old=old, new=new))  # fmt: skip

    def edit(self, bill, field, value):
        kind = {"name": "renamed"}.get(field, field)
        old = getattr(bill, field)
        setattr(bill, field, value)
        self.note(kind, bill, old, value)

    def set_price(self, bill, year, pence):
        row = self.s.get(BillPrice, (bill.id, year))
        old = row and row.pence
        if pence is not None:
            self.s.merge(BillPrice(bill_id=bill.id, year=year, pence=pence))
        elif row:
            self.s.delete(row)
        self.note("price", bill, self.price(bill, year) if old is None else old, pence, year)

    def tick(self, bill, due, paid, skipped=False):
        """Paid or renewed, and the date moved on."""
        self._tick_off(bill, due, paid, self.me)
        if not skipped:
            self.note("renewed", bill, "", "paid" if bill.yearly else "1")

    def untick(self, bill, due):
        self._untick(bill, due)
        self._forget_skip(bill, money.year_start(money.this_month(due)))
        self.note("renewed", bill, "paid" if bill.yearly else "1", "")

    def set_terms(self, year, **changes):
        """From this year on, until a later year that has its own."""
        now = self.terms(year)
        flat = now.flat if now.year <= year else 0
        for field, value in changes.items():
            self.note(field, None, flat if field == "flat" else getattr(now, field), value, year)
        row = {"method": now.method, "flat": flat, "usual_bp": now.usual_bp} | changes
        self.s.merge(Terms(year=year, **row))
        self.s.flush()
        self.all_terms = self.s.scalars(select(Terms).order_by(Terms.year)).all()

    def add(self, name, extra=False):
        bill = Bill(id=secrets.token_hex(6), name=name, paid_by=self.me, position=self._last(),
                    extra=extra, yearly=extra)  # fmt: skip
        self.s.add(bill)
        self.s.flush()
        self.note("added", bill)
        return bill

    def _last(self):
        return (self.s.scalar(select(func.max(Bill.position))) or 0) + 1

    def share(self, own, item, extra=False):
        """Move a budget line's details here. The line keeps its place."""
        bill = Bill(id=secrets.token_hex(6), name=item.name, yearly=item.yearly, due=item.due,
                    paid_by=self.me, position=self._last())  # fmt: skip
        self.s.add(bill)
        self.s.flush()
        for p in own.scalars(select(ItemPrice).where(ItemPrice.item_id == item.id)):
            self.s.add(BillPrice(bill_id=bill.id, year=p.year, pence=p.pence))
            own.delete(p)
        for r in own.scalars(select(Renewal).where(Renewal.item_id == item.id)):
            self.s.add(BillRenewal(bill_id=bill.id, due=r.due, ticked=r.ticked, who=self.me))
            own.delete(r)
        self.note("shared", bill)
        if extra:
            self.s.flush()
            bill.extra = True
            year = money.year_start(money.this_month())
            _from_ticks(self.s, bill, self.agreed(bill, year))
        item.shared_id, item.due = bill.id, None
        return bill

    def goes_to(self, bill):
        """Whose own budget a bill goes back to: whoever pays it, if they're here."""
        last = self.payments[bill.id][:1] if bill.extra else ()
        who = last[0].who if last else bill.paid_by
        return who if self.members[who].person_id else 1

    def unshare(self, bill):
        bill.unshared = True
        self.note("unshared", bill)
        self.s.flush()
        self.reload()

    def _back(self, own, item, bill):
        """Make a budget line whole again from the bill it stood for."""
        item.shared_id, item.name = None, bill.name
        item.yearly, item.due = bill.yearly, bill.due
        for year, pence in self.prices[bill.id].items():
            own.merge(ItemPrice(item_id=item.id, year=year, pence=pence))
        for r in self.s.scalars(select(BillRenewal).where(BillRenewal.bill_id == bill.id)):
            own.merge(Renewal(item_id=item.id, due=r.due, ticked=r.ticked))

    def line_up(self, own):
        """Give every shared bill a line in my own budget, and take away the lines
        of bills that are gone. One that is no longer shared becomes an ordinary
        line for whoever pays it, and only then leaves the file."""
        shared = BudgetItem.shared_id.is_not(None)
        lines = {i.shared_id: i for i in own.scalars(select(BudgetItem).where(shared))}
        mine = [b for b in self.unshared.values() if self.goes_to(b) == self.me]
        wanted = [*self.bills, FLAT, *(b.id for b in mine)]
        gone = [i for key, i in lines.items() if key not in wanted]
        missing = [key for key in wanted if key not in lines]
        if not (gone or missing or mine):
            return
        for item in gone:
            own.delete(item)
        place = (own.scalar(select(func.max(BudgetItem.position))) or 0) + 1
        for n, key in enumerate(missing):
            pays_in = key == FLAT and self.me == 1
            lines[key] = BudgetItem(shared_id=key, name="", kind="in" if pays_in else "need",
                                    category_id=None if pays_in else _bills(own).id,
                                    position=place + n)  # fmt: skip
            own.add(lines[key])
        own.flush()
        for bill in mine:
            self._back(own, lines[bill.id], bill)
        own.commit()
        for bill in mine:
            self.s.delete(bill)
            del self.unshared[bill.id]
        self.s.commit()

    def end(self, own):
        """Give everything back to the first person, before the file is deleted."""
        for bill in list(self.bills.values()):
            bill.unshared = True
        self.reload()
        self.line_up(own)
        own.execute(BudgetItem.__table__.delete().where(BudgetItem.shared_id.is_not(None)))
        own.commit()

    # ── The activity list ────────────────────────────────────────────────

    def activity(self, most):
        return [
            {"day": e.made, "who": self.name(e.who, "I"), "what": self._what(e)}
            for e in self.s.scalars(select(Entry).order_by(Entry.id.desc()).limit(most))
        ]

    def _what(self, e):
        """The rest of the sentence, as text that can be hidden and text that can't."""
        year = e.year and money.year_name(e.year)
        cash = lambda text: "£" + money.box(int(text))  # noqa: E731
        whom = lambda text: self.name(int(text), "me")  # noqa: E731
        percent = lambda text: f"{int(text) / 100:g}%"  # noqa: E731
        seconds = self.whose(2).replace("My", "my")
        if e.kind == "price":
            if not e.new:
                return f"cleared the {year} price of {e.name}", ""
            if not e.old:
                return f"set {e.name} for {year} to", cash(e.new)
            return f"changed {e.name} for {year}", f"from {cash(e.old)} to {cash(e.new)}"
        if e.kind == "flat":
            who = "I pay" if self.me == 2 else f"{self.members[2].name} pays"
            return f"changed what {who} for {year} to", cash(e.new)
        if e.kind == "care":
            if not e.new:
                return f"cleared who looks after {e.name}", ""
            if int(e.new) == e.who:
                return f"took on looking after {e.name}", ""
            return f"asked {whom(e.new)} to look after {e.name}", ""
        return {
            "joined": lambda: "joined",
            "added": lambda: f"added {e.name}",
            "shared": lambda: f"shared {e.name}",
            "unshared": lambda: f"stopped sharing {e.name}",
            "deleted": lambda: f"deleted {e.name}",
            "renamed": lambda: f"renamed {e.old} to {e.new}",
            "yearly": lambda: f"made {e.name} {'yearly' if e.new == 'True' else 'monthly'}",
            "due": lambda: (
                f"changed the date of {e.name} to {_day(e.new)}"
                if e.new
                else f"cleared the date of {e.name}"
            ),
            "renewed": lambda: (
                f"marked {e.name} as {'' if e.new else 'not '}"
                + ("paid" if "paid" in (e.old, e.new) else "renewed")
            ),
            "paid": lambda: (
                f"marked {e.name} for {year} as paid by {whom(e.new)}"
                if e.new
                else f"marked {e.name} for {year} as not paid"
            ),
            "settled": lambda: f"marked {e.name} for {year} as {'' if e.new else 'not '}paid back",
            "extra": lambda: (
                f"moved {e.name} to {'Extras' if e.new == 'True' else 'Household regulars'}"
            ),
            "paid_by": lambda: f"set {e.name} to be paid by {whom(e.new)}",
            "share_bp": lambda: (
                f"changed {seconds} share of {e.name} to "
                + (percent(e.new) if e.new else "the usual")
            ),
            "provider": lambda: f"changed the provider of {e.name}",
            "notes": lambda: f"changed the notes on {e.name}",
            "method": lambda: f"changed {year} to {METHODS[e.new].lower()}",
            "usual_bp": lambda: f"changed {seconds} usual share for {year} to {percent(e.new)}",
        }[e.kind](), ""


def _day(text):
    day = date.fromisoformat(text)
    return f"{money.short_day(day)} {day.year}"


def _bills(own):
    """The category that shared bills start in."""
    rows = own.scalars(select(Category).order_by(Category.position, Category.id)).all()
    named = [c for c in rows if c.name.casefold() == "essential bills"]
    if named or rows:
        return (named or rows)[0]
    made = Category(name="Shared bills", colour="#e07b2e")
    own.add(made)
    own.flush()
    return made


# ── For the pages ────────────────────────────────────────────────────────


def house():
    """The signed-in person's household for this request, or None."""
    if "house" in g:
        return g.house
    g.house, home, own = None, g.vault.home, database.db()
    if not home:
        return None
    g.shared = home.session()
    try:
        g.house = House(g.shared, home, g.person.id)
    except (DatabaseError, Ended):
        g.pop("shared").close()
        if home.me == 2 and home.path.parent.exists():
            _ended(own)
        else:
            log.error("The shared bills could not be opened")
    else:
        g.house.line_up(own)
    return g.house


def _ended(own):
    own.execute(BudgetItem.__table__.delete().where(BudgetItem.shared_id.is_not(None)))
    _keep(own, None)
    g.vault.home = None
    flash("The shared bills are no longer shared with you.")


def close():
    """Let go of the file, before it is replaced or at the end of a request."""
    g.pop("house", None)
    if "shared" in g:
        g.pop("shared").close()
