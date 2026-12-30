"""The Household card in Setup: who the shared bills are shared with."""

from flask import current_app, flash, g, request, session

from .. import household, web
from ..db import db
from ..problem import Problem
from ..vault import check_name, new_code, tidy_code
from .routes import bp


def card():
    """What the card needs, or None for a household that can't be opened."""
    house = household.house()
    if not house:
        return {"broken": bool(g.vault.home)}
    other = house.members[house.other]
    here = {p.id for p in current_app.people.all()}
    return {
        "house": house,
        "other": other.name,
        "joined": other.person_id in here,
        "invite": session.pop("invite", None),
    }


def _mine():
    house = household.house()
    if not house or not house.manages:
        raise Problem("Only the person who set this up can change it.")
    return house


@bp.post("/household")
def add_member():
    if g.vault.home:
        raise Problem("You already share bills with someone.")
    g.vault.home = household.create(g.person, db(), request.form.get("name"))
    return web.back("setup.page")


@bp.post("/household/name")
def rename_member():
    house = _mine()
    house.members[house.other].name = check_name(request.form.get("value"))
    web.save()
    return web.back("setup.page")


@bp.post("/household/invite")
def invite():
    _mine()
    if card()["joined"]:
        raise Problem("They already have a login.")
    code = new_code(4)
    gift = household.wrap(g.vault.home, tidy_code(code), current_app.people.n)
    current_app.invites.make(tidy_code(code), gift)
    session["invite"] = code
    return web.back("setup.page")


@bp.post("/household/join")
def join():
    """For someone who already has a login here."""
    if g.vault.home:
        raise Problem("You already share bills with someone.")
    code = tidy_code(request.form.get("code"))
    wait = current_app.attempts.wait("invite")
    if wait:
        raise Problem(f"Too many tries. Wait {wait} seconds.")
    gift = current_app.invites.gift(code)
    if not gift:
        current_app.attempts.failed("invite")
        raise Problem("That code is wrong or has expired.")
    g.vault.home = household.join(g.person, db(), gift, code)
    current_app.invites.use(code)
    return web.back("setup.page")


@bp.post("/household/stop")
def stop():
    """Their login keeps its own figures but can't open the shared bills again."""
    name = _mine().members[2].name
    if g.vault.home.me != 1:
        raise Problem("Only the person who set this up can change it.")
    household.close()
    current_app.invites.clear()
    g.vault.home = household.shut_out(g.vault.home, db())
    g.vault.undo = None
    flash(f"{name} can't see the shared bills any more.")
    return web.back("setup.page")


@bp.post("/household/remove")
def remove():
    """Nobody else is in it, so every bill goes back to being an ordinary one."""
    house = _mine()
    if card()["joined"]:
        raise Problem("Stop sharing with them first.")
    house.end(db())
    home, g.vault.home, g.vault.undo = g.vault.home, None, None
    household.close()
    current_app.invites.clear()
    household.forget(home, db())
    flash("Your bills are your own again.")
    return web.back("setup.page")
