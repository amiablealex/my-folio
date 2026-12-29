from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from ..auth.routes import public

bp = Blueprint("desktop", __name__, url_prefix="/update")


def updates():
    return current_app.config["DESKTOP"]


@bp.route("", methods=["GET", "POST"])
@public
def update():
    if request.method == "POST":
        updates().start()
        return redirect(url_for("desktop.update"), 303)
    if updates().percent is None and not updates().failed:
        return redirect(url_for("main.home" if g.sign_in else "auth.sign_in"))
    return render_template("update.html")


@bp.post("/check")
def check():
    if not updates().check():
        flash("Couldn't reach GitHub. Check your internet connection.", "error")
    elif not updates().found:
        flash("You have the latest version.")
    return redirect(url_for("settings.page"), 303)


@bp.post("/automatic")
def automatic():
    updates().automatic = request.form.get("automatic") == "1"
    flash("Saved.")
    return redirect(url_for("settings.page"), 303)
