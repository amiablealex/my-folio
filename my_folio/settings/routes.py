from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from sqlalchemy.orm import Session

from .. import backups, household
from .. import db as database
from ..db import db
from ..models import Setting
from ..sessions import LOCK_CHOICES
from ..vault import MIN_PASSWORD, VaultError, WrongSecret, check_password, write_private

bp = Blueprint("settings", __name__, url_prefix="/settings")


def back():
    return redirect(url_for("settings.page"), 303)


def confirm_password():
    """Ask again before anything that could lock the person out."""
    who = f"in:{g.person.id}"
    wait = current_app.attempts.wait(who)
    if wait:
        raise VaultError(f"Too many tries. Wait {wait} seconds.")
    try:
        g.person.unlock(request.form.get("current", "")[:1000])
    except WrongSecret:
        current_app.attempts.failed(who)
        raise VaultError("Current password is wrong.") from None
    current_app.attempts.passed(who)


@bp.get("")
def page():
    return render_template(
        "settings.html",
        copied=backups.last_copied(g.person),
        backups=backups.listing(current_app.config["BACKUP_DIR"], g.person),
        lock_choices=LOCK_CHOICES,
        min=MIN_PASSWORD,
    )


@bp.post("/lock")
def lock():
    minutes = request.form.get("minutes", type=int)
    if minutes in LOCK_CHOICES:
        db().merge(Setting(key="lock_minutes", value=str(minutes)))
        db().commit()
        g.vault.lock_minutes = minutes
        flash(f"Locks after {minutes} minutes.")
    return back()


@bp.post("/password")
def password():
    confirm_password()
    new = request.form.get("password", "")
    check_password(new)
    if new != request.form.get("again"):
        raise VaultError("The two new passwords are different.")
    g.person.set_password(g.vault.key, new, current_app.people.n)
    current_app.sign_ins.end_others(g.person, keep=session["token"])
    flash("Password changed. Other devices are signed out.")
    return back()


@bp.post("/recovery-code")
def recovery_code():
    confirm_password()
    g.sign_in.recovery_code = g.person.new_recovery_code(g.vault.key, current_app.people.n)
    return redirect(url_for("auth.recovery_code"))


@bp.post("/backup")
def back_up():
    backups.make(current_app.config["BACKUP_DIR"], g.person, g.vault.key, "manual", g.vault.home)
    flash("Backup made.")
    return back()


@bp.get("/backup/<backup_id>")
def download(backup_id):
    found = backups.find(current_app.config["BACKUP_DIR"], g.person, backup_id)
    if not found:
        raise VaultError("That backup is no longer here.")
    backups.mark_copied(g.person)
    return send_file(
        found.path, as_attachment=True, download_name=f"my-folio-{found.id}", max_age=0
    )


@bp.post("/restore")
def restore():
    upload = request.files.get("file")
    if upload and upload.filename:
        copy = backups.read(upload.stream)
    else:
        found = backups.find(
            current_app.config["BACKUP_DIR"], g.person, request.form.get("backup", "")
        )
        if not found:
            raise VaultError("Choose a backup file.")
        copy = backups.read(found.path)
    if not backups.check(copy.db, g.vault.key):
        raise VaultError("That backup is damaged, or belongs to a different login.")
    # This request holds the vault's lock, so nothing else is using the file.
    home = g.vault.home
    before = backups.make(current_app.config["BACKUP_DIR"], g.person, g.vault.key, "restore", home)
    write_private(g.person.db_path, copy.db)
    try:
        if database.pending(g.vault.engine):
            database.upgrade(g.vault.engine, g.person.db_path)
    except Exception as exc:
        write_private(g.person.db_path, backups.read(before.path).db)
        raise VaultError("That backup couldn't be restored. Nothing has changed.") from exc
    g.vault.undo = g.vault.repeat = None
    g.vault.load_settings()
    with household.LOCK, Session(g.vault.engine) as s:
        household.after_restore(g.person, s, home, copy.shared, bool(request.form.get("shared")))
    g.vault.load_home()
    flash("Restored. What you had before is the newest backup.")
    return back()


@bp.post("/delete")
def delete():
    confirm_password()
    token, person, home = session["token"], g.person, g.vault.home
    current_app.sign_ins.end_others(person, keep=token)
    current_app.sign_ins.end(token)  # makes a last backup
    current_app.people.delete(person)
    if home:
        household.leave(home, person.id)
    session.clear()
    flash("Login deleted. Its backups are still in the backup folder.")
    return redirect(url_for("auth.sign_in"))
