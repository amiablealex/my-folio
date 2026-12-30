import logging

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy.orm import Session

from .. import backups, demo, household
from ..db import NewerData, make_engine
from ..models import Setting
from ..problem import Problem
from ..vault import (
    MIN_PASSWORD,
    Person,
    VaultError,
    WrongSecret,
    check_password,
    tidy_code,
)

bp = Blueprint("auth", __name__)
log = logging.getLogger(__name__)


def public(view):
    """Reachable without signing in."""
    view.public = True
    return view


def always(view):
    """Reachable while a new recovery code is still waiting to be saved."""
    view.always = True
    return view


def begin(person, key, renew_code=False):
    """Sign in, with a fresh session so nothing carries over."""
    try:
        token = current_app.sign_ins.start(person, key)
    except NewerData:
        raise VaultError(
            "Your data was saved by a newer version of my-folio. Update the app, then sign in."
        ) from None
    if g.get("sign_in"):
        current_app.sign_ins.end(session.get("token", ""))
    session.clear()
    session["token"] = token
    if current_app.config["HOUSEKEEPING"]:
        current_app.sign_ins.keep_house()
    if renew_code or not person.recovery_saved:
        current_app.sign_ins.get(token).recovery_code = person.new_recovery_code(
            key, current_app.people.n
        )
        return redirect(url_for("auth.recovery_code"))
    return redirect(url_for("main.home"))


def too_many(who):
    wait = current_app.attempts.wait(who)
    if not wait:
        return False
    minutes = -(-wait // 60)
    flash(
        f"Too many tries. Wait {wait} seconds."
        if wait < 60
        else f"Too many tries. Wait {minutes} minute{'s' if minutes > 1 else ''}.",
        "error",
    )
    return True


@bp.get("/healthz")
@public
def healthz():
    return "ok"


@bp.route("/sign-in", methods=["GET", "POST"])
@public
def sign_in():
    if g.sign_in:
        return redirect(url_for("main.home"))
    if not current_app.people.any() and not current_app.config["DEMO"]:
        return redirect(url_for("auth.setup"))
    name = request.form.get("name", "")
    if request.method == "POST":
        password = request.form.get("password", "")[:1000]
        person = current_app.people.by_name(name)
        who = f"in:{person.id}" if person else "in:unknown"
        if not too_many(who):
            try:
                if person is None:
                    current_app.people.waste_time(password)
                    raise WrongSecret
                key = person.unlock(password)
            except WrongSecret:
                current_app.attempts.failed(who)
                log.warning("Failed sign-in from %s", request.remote_addr)
                flash("Name or password is wrong.", "error")
            else:
                current_app.attempts.passed(who)
                return begin(person, key)
    return render_template("sign_in.html", name=name)


@bp.post("/demo")
@public
def open_demo():
    if not current_app.config["DEMO"]:
        return redirect(url_for("auth.sign_in"))
    return begin(*demo.ensure(current_app.people))


@bp.post("/sign-out")
@public
@always
def sign_out():
    current_app.sign_ins.end(session.get("token", ""))
    session.clear()
    return redirect(url_for("auth.sign_in"))


@bp.post("/still-here")
@always
def still_here():
    """Sent while someone is reading or typing, so they aren't locked out."""
    return "", 204


def _allowed_in():
    """The first login needs nothing. After that, an invite code is needed."""
    if not current_app.people.any():
        return True
    return current_app.invites.gift(tidy_code(request.form.get("invite")))


@bp.route("/new-login", methods=["GET", "POST"])
@public
def setup():
    """Make a login, or bring one back from a backup."""
    if g.sign_in:
        return redirect(url_for("main.home"))
    first = not current_app.people.any()
    if request.method == "POST":
        try:
            if too_many("invite"):
                raise VaultError
            if not _allowed_in():
                current_app.attempts.failed("invite")
                raise VaultError("That invite code is wrong or has expired.")
            restoring = request.form.get("how") == "restore"
            person, key = _restore_login() if restoring else _new_login()
        except VaultError as exc:
            if str(exc):
                flash(str(exc), "error")
        else:
            page = begin(person, key)
            _join()
            return page
    return render_template("new_login.html", first=first, form=request.form, min=MIN_PASSWORD)


def _join():
    """The invite was to a household, so the new login shares its bills."""
    code = tidy_code(request.form.get("invite"))
    gift, vault = current_app.invites.gift(code), current_app.sign_ins.get(session["token"]).vault
    current_app.invites.use(code)
    if gift and not vault.home:
        try:
            with Session(vault.engine) as s:
                vault.home = household.join(vault.person, s, gift, code)
        except Problem as exc:  # they have their login all the same
            flash(str(exc), "error")


def _new_login():
    if request.form.get("password") != request.form.get("again"):
        raise VaultError("The two passwords are different.")
    return current_app.people.create(request.form.get("name"), request.form.get("password"))


def _restore_login():
    upload = request.files.get("file")
    if not upload or not upload.filename:
        raise VaultError("Choose a backup file.")
    info, db_bytes, shared = backups.read(upload.stream)
    person = Person(None, info)  # only in memory, to test the password
    try:
        key = person.unlock(request.form.get("password", "")[:1000])
    except WrongSecret:
        raise VaultError(
            "That password doesn't open this backup. Use the one you had when it was made."
        ) from None
    if not backups.check(db_bytes, key):
        raise VaultError("That backup is damaged.")
    person = current_app.people.add_restored(info, db_bytes)
    with Session(make_engine(person.db_path, key)) as s:
        row = s.get(Setting, "household")
        household.put_back(current_app.config["DATA_DIR"], row and row.value, shared)
    return person, key


@bp.route("/recovery-code", methods=["GET", "POST"])
@always
def recovery_code():
    """Shown once. The app keeps no readable copy."""
    if not g.sign_in.recovery_code:
        return redirect(url_for("main.home"))
    if request.method == "POST":
        if request.form.get("saved"):
            g.person.mark_recovery_saved()
            g.sign_in.recovery_code = None
            return redirect(url_for("main.home"))
        flash("Tick the box once you've saved the code.", "error")
    return render_template("recovery_code.html", code=g.sign_in.recovery_code)


@bp.route("/forgotten", methods=["GET", "POST"])
@public
def forgotten():
    if request.method == "POST":
        person = current_app.people.by_name(request.form.get("name"))
        who = f"code:{person.id}" if person else "code:unknown"
        password = request.form.get("password", "")
        if not too_many(who):
            try:
                check_password(password)
                if password != request.form.get("again"):
                    raise VaultError("The two passwords are different.")
                if person is None:
                    current_app.people.waste_time(password)
                    raise WrongSecret
                key = person.unlock_with_code(request.form.get("code", "")[:200])
            except VaultError as exc:
                flash(str(exc), "error")
            except WrongSecret:
                current_app.attempts.failed(who)
                flash("Name or recovery code is wrong.", "error")
            else:
                current_app.attempts.passed(who)
                current_app.attempts.passed(f"in:{person.id}")
                current_app.sign_ins.end_others(person)
                person.set_password(key, password, current_app.people.n)
                return begin(person, key, renew_code=True)  # the old one is used up
    return render_template("forgotten.html", form=request.form, min=MIN_PASSWORD)
