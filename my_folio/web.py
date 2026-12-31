"""Helpers shared by the pages that change things."""

import hashlib
from contextlib import contextmanager
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit

from flask import flash, g, redirect, request, url_for
from sqlalchemy import func, select

from . import household, money
from .db import db
from .problem import Problem
from .vault import write_private

MAX_TEXT = 200


def back(fallback="main.home", **changes):
    """Return to the page the change was made on, with any changes to its address.
    One that is None is taken out of it."""
    came_from = urlsplit(request.referrer or "")
    here = request.script_root  # only inside Home Assistant, which can change the host
    ours = came_from.path.startswith(f"{here}/") if here else came_from.netloc == request.host
    if ours and came_from.path.startswith("/"):
        query = dict(parse_qsl(came_from.query)) | changes
        query = urlencode({k: v for k, v in query.items() if v is not None})
        return redirect(came_from.path + (f"?{query}" if query else ""), 303)
    return redirect(url_for(fallback), 303)


def here(**changes):
    """The address of the page being shown, with any changes to it. This is how a
    card opens over a page, and closes again."""
    query = request.args.to_dict() | changes
    query = urlencode({k: v for k, v in query.items() if v is not None})
    return request.script_root + request.path + (f"?{query}" if query else "")


def text(limit=MAX_TEXT, needed=True, name="value"):
    value = " ".join(request.form.get(name, "").split())
    if needed and not value:
        raise Problem("Enter a name.")
    if len(value) > limit:
        raise Problem(f"Use at most {limit} characters.")
    return value


def share():
    bp = money.parse(request.form.get("value", "").replace("%", ""))
    if not 1 <= bp <= 10000:
        raise Problem("Enter a share between 0.01 and 100.")
    return bp


def day(typed):
    """A date from a date box."""
    try:
        found = date.fromisoformat(typed)
    except ValueError:
        found = None
    if not found or not 2000 <= found.year <= 2100:
        raise Problem("Enter a date.")
    return found


def get(model, key):
    """A row by its id, or a message if it has gone."""
    try:
        row = db().get(model, int(key))
    except (TypeError, ValueError):
        row = None
    if row is None:
        raise Problem("That's no longer here. Refresh the page.")
    return row


def last_place(model, *where):
    return (db().scalar(select(func.max(model.position)).where(*where)) or 0) + 1


def move_up(rows, row):
    """Swap a row with the one above it, tidying the order as it goes."""
    rows = list(rows)
    i = rows.index(row)
    if i:
        rows[i - 1], rows[i] = rows[i], rows[i - 1]
    for n, r in enumerate(rows):
        r.position = n


# ── Undo ─────────────────────────────────────────────────────────────────


def _files():
    """What a change can touch: my own database, and the shared bills if any."""
    home = g.vault.home
    return [g.person.db_path, *([home.path] if home and home.path.exists() else [])]


def _print_of(raw):
    return hashlib.sha256(raw).digest()


def save():
    """Keep changes to my own database and to the shared bills."""
    db().commit()
    if "shared" in g:
        g.shared.commit()


@contextmanager
def undoable(message):
    """Save the change, and keep the database as it was so it can be undone.

    The copy is the encrypted file itself, held in memory until the next one.
    """
    save()
    before = [(f, f.read_bytes()) for f in _files()]
    yield
    save()
    g.vault.undo = [(f, _print_of(f.read_bytes()), raw) for f, raw in before]
    flash(message, "undo")


def undo():
    kept, g.vault.undo = g.vault.undo or [], None
    # The shared bills only have to match if this change touched them.
    kept = [k for k in kept if k[1] != _print_of(k[2])]
    if not kept or any(not f.exists() or _print_of(f.read_bytes()) != now for f, now, _ in kept):
        raise Problem("Something else has changed since, so that can't be undone.")
    db().close()
    household.close()
    for f, _, raw in kept:
        write_private(f, raw)
