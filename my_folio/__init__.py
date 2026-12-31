import atexit
import secrets
import time

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from flask.sessions import SecureCookieSessionInterface
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import select
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.routing import BaseConverter

from . import household, money
from .config import Config
from .db import db as current  # not as db: that name is the module's
from .home_assistant import Ingress
from .models import Checkin, Holding
from .problem import Problem
from .sessions import Attempts, Invites, SignIns
from .vault import People
from .version import VERSION
from .web import here

csrf = CSRFProtect()


class CookieSessions(SecureCookieSessionInterface):
    """Mark the cookie Secure whenever the page came over HTTPS, and keep it to
    my-folio's own part of the address."""

    def get_cookie_secure(self, app):
        return request.is_secure

    def get_cookie_path(self, app):
        return request.script_root or "/"


class Month(BaseConverter):
    regex = r"\d{4}-(?:0[1-9]|1[0-2])"


def create_app(**overrides):
    app = Flask(__name__)
    app.config.from_object(Config)
    app.config.update(
        # New at every start. Sign-ins live in memory and end with the app,
        # so there is no secret to store or lose.
        SECRET_KEY=secrets.token_hex(32),
        # Browsers share cookies between ports, so the demo needs its own name.
        SESSION_COOKIE_NAME="folio_demo" if app.config["DEMO"] else "folio",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        WTF_CSRF_TIME_LIMIT=None,  # ends with the sign-in instead
        # The demo copy shows edits to templates, CSS and scripts on refresh.
        TEMPLATES_AUTO_RELOAD=app.config["DEMO"],
        SEND_FILE_MAX_AGE_DEFAULT=0 if app.config["DEMO"] else 30 * 24 * 60 * 60,
        # Must stay well above the 64 KB pieces uploads are read in, or a backup
        # larger than that is refused.
        MAX_FORM_MEMORY_SIZE=1024 * 1024,
    )
    app.config.update(overrides)
    app.session_interface = CookieSessions()
    # Tailscale Serve sits in front and passes on the real address and HTTPS.
    if not app.config["DESKTOP"]:
        # Home Assistant is two steps, and each adds the address before it.
        steps = 2 if app.config["HOME_ASSISTANT"] else 1
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=steps, x_proto=1, x_host=1)
    if app.config["HOME_ASSISTANT"]:
        app.wsgi_app = Ingress(app.wsgi_app)
        # The address in the browser may not be the one that reaches here. Forms
        # still need their one-off token, and the cookie is SameSite=Strict.
        app.config["WTF_CSRF_SSL_STRICT"] = False
    csrf.init_app(app)

    clock = app.config.get("CLOCK", time.monotonic)
    app.people = People(app.config["DATA_DIR"], app.config["SCRYPT_N"])
    app.sign_ins = SignIns(app.config["BACKUP_DIR"], app.config["SESSION_MAX"], clock)
    app.attempts = Attempts(clock)
    app.invites = Invites(clock)
    if app.config["HOUSEKEEPING"]:
        atexit.register(app.sign_ins.close_all)

    from .auth.routes import bp as auth_bp
    from .budget import shared_routes  # noqa: F401  adds the Shared page to the blueprint
    from .budget.routes import bp as budget_bp
    from .checkin.routes import bp as checkin_bp
    from .cli import register_cli
    from .desktop.routes import bp as desktop_bp
    from .investments import fee_routes  # noqa: F401  adds the Fees page to the blueprint
    from .investments.routes import bp as investments_bp
    from .main.routes import bp as main_bp
    from .main.routes import guide_bp
    from .savings.routes import bp as savings_bp
    from .savings.routes import cards_bp
    from .settings.routes import bp as settings_bp
    from .setup import household_routes  # noqa: F401  adds the Household card
    from .setup.routes import bp as setup_bp
    from .strategy.routes import bp as strategy_bp

    app.url_map.converters["month"] = Month
    for blueprint in (
        auth_bp,
        main_bp,
        guide_bp,
        checkin_bp,
        budget_bp,
        investments_bp,
        savings_bp,
        cards_bp,
        strategy_bp,
        setup_bp,
        settings_bp,
    ):
        app.register_blueprint(blueprint)
    if app.config["DESKTOP"]:
        app.register_blueprint(desktop_bp)
    register_cli(app)

    app.jinja_env.filters.update(
        pounds=money.pounds,
        short_month=money.short_month,
        long_month=money.long_month,
        box=money.box,
        short_day=money.short_day,
        year_name=money.year_name,
        pc=lambda share: f"{round(share, 1):g}%",
        prev_month=lambda m: money.add_months(m, -1),
    )
    app.jinja_env.globals.update(
        here=here,
        version=VERSION,
        demo=app.config["DEMO"],
        desktop=app.config["DESKTOP"],
        place="this laptop"
        if app.config["DESKTOP"]
        else "Home Assistant"
        if app.config["HOME_ASSISTANT"]
        else "the Pi",
    )

    @app.context_processor
    def nav():
        """The month to show beside Check-in while it still needs doing."""
        if not g.get("sign_in"):
            return {}
        month = money.this_month()
        checkin = current().get(Checkin, month)
        waiting = not (checkin and checkin.finished) and current().scalar(
            select(Holding.id).limit(1)
        )
        return {"due": money.short_month(month)[:3] if waiting else None}

    _guard(app)
    _errors(app)
    return app


def _guard(app):
    @app.before_request
    def signed_in_only():
        """Every page needs a sign-in unless its view is marked @public."""
        g.sign_in = None
        if request.endpoint == "static":
            return None
        sign_in = app.sign_ins.get(session.get("token", ""))
        if sign_in:
            sign_in.vault.lock.acquire()
            g.locked = sign_in.vault.lock
            if sign_in.vault.key is not None:  # it may have closed while we waited
                g.sign_in, g.vault, g.person = sign_in, sign_in.vault, sign_in.vault.person
                if g.vault.home:  # nobody changes the shared bills while I'm using them
                    household.LOCK.acquire()
                    g.home_locked = True
        view = app.view_functions.get(request.endpoint)
        if g.sign_in or getattr(view, "public", False):
            if g.sign_in and g.sign_in.recovery_code and not getattr(view, "always", False):
                return redirect(url_for("auth.recovery_code"))
            return None
        if request.endpoint is None:
            abort(404)
        if request.headers.get("X-Requested-With"):
            return "", 401
        return redirect(url_for("auth.sign_in"))

    @app.teardown_request
    def finish(_exc):
        if "db" in g:
            g.pop("db").close()
        household.close()
        if g.pop("home_locked", False):
            household.LOCK.release()
        if "locked" in g:
            g.pop("locked").release()

    @app.after_request
    def headers(resp):
        h = resp.headers
        h["Content-Security-Policy"] = (
            "default-src 'self'; style-src-attr 'unsafe-inline'; object-src 'none'; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
        )
        h["X-Content-Type-Options"] = "nosniff"
        h["Referrer-Policy"] = "same-origin"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.endpoint != "static":
            h["Cache-Control"] = "no-store"
        # No HSTS on purpose: it would cover every port on the Pi's name and
        # break plain-HTTP pages there, such as Pi-hole's.
        return resp


def _errors(app):
    @app.errorhandler(CSRFError)
    def stale_form(_exc):
        if request.headers.get("X-Requested-With"):
            return "", 401
        flash("That page had expired. Please try again.")
        return redirect(url_for("main.home" if g.get("sign_in") else "auth.sign_in"))

    @app.errorhandler(Problem)
    def fixable(exc):
        if request.headers.get("X-Requested-With"):
            return str(exc), 422
        if request.method != "POST":
            return render_template("error.html", title=str(exc)), 400
        flash(str(exc), "error")
        return redirect(url_for("settings.page" if g.get("sign_in") else "auth.sign_in"))

    @app.errorhandler(404)
    def missing(_exc):
        return render_template("error.html", title="Page not found"), 404

    @app.errorhandler(413)
    def too_big(_exc):
        return render_template("error.html", title="That file is too large"), 413

    @app.errorhandler(500)
    def broken(_exc):
        return render_template("error.html", title="Something went wrong"), 500
