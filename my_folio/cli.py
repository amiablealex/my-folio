"""Commands for the Pi. See DEPLOY.md, "Going back to an older version"."""

import shutil

import click
from flask import current_app

from . import backups
from .vault import VaultError, write_private


def register_cli(app):
    @app.cli.command("backups")
    def show():
        """List every login and its backups."""
        for person in current_app.people.all():
            click.echo(person.name)
            for b in backups.listing(current_app.config["BACKUP_DIR"], person):
                click.echo(f"  {b.id}  {b.reason}")

    @app.cli.command("restore")
    @click.argument("name")
    @click.argument("backup")
    def restore(name, backup):
        """Put a backup back without signing in. Stop the app first."""
        person = current_app.people.by_name(name)
        found = person and backups.find(current_app.config["BACKUP_DIR"], person, backup)
        if not found:
            raise click.ClickException("No such login or backup. Try: flask backups")
        try:
            db_bytes = backups.read(found.path).db
        except VaultError as exc:
            raise click.ClickException(str(exc)) from exc
        aside = person.db_path.with_name("folio.db.replaced")
        if person.db_path.exists():
            shutil.copy2(person.db_path, aside)
        write_private(person.db_path, db_bytes)
        click.echo(f"Restored {backup}. What was there before is in {aside}")
