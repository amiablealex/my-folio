"""Opening the encrypted database, and keeping its structure up to date."""

import os
from pathlib import Path

import sqlcipher3.dbapi2 as sqlcipher
from alembic import command
from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from flask import g
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from .vault import swap_in, write_private

MIGRATIONS = Path(__file__).parent / "migrations"


class NewerData(Exception):
    """The database was written by a later version of the app."""


def connect(path, key):
    """A raw SQLCipher connection. The key must be given before anything else."""
    conn = sqlcipher.connect(str(path), timeout=10, check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA temp_store = MEMORY")  # nothing unencrypted in /tmp
    conn.execute("PRAGMA trusted_schema = OFF")
    return conn


def opens(path, key):
    """True if the file is a whole database that this key can read."""
    conn = connect(path, key)
    try:
        if conn.execute("PRAGMA cipher_integrity_check").fetchall():
            return False
        return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlcipher.DatabaseError:
        return False
    finally:
        conn.close()


def make_engine(path, key):
    # No pool: a raw key makes opening cheap, and nothing keeps the file open
    # while a backup is being restored over it.
    return create_engine(
        "sqlite://",
        module=sqlcipher,
        creator=lambda: connect(path, key),
        poolclass=NullPool,
        hide_parameters=True,  # no names or amounts in the log if something fails
    )


def _alembic(connection=None):
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.attributes["connection"] = connection
    return cfg


def pending(engine):
    """True if the database is behind the code."""
    script = ScriptDirectory.from_config(_alembic())
    with engine.connect() as conn:
        now = MigrationContext.configure(conn).get_current_revision()
    if now is not None and now not in {r.revision for r in script.walk_revisions()}:
        raise NewerData
    return now != script.get_current_head()


def upgrade(engine, path):
    """Bring the structure up to date. If any step fails, nothing changes."""
    path = Path(path)
    safe = path.with_name(path.name + ".before-update")
    journal = path.with_name(path.name + "-journal")
    if safe.exists():  # the power went part way through the last update
        journal.unlink(missing_ok=True)
        swap_in(safe, path)
    existed = path.exists()
    if existed:
        write_private(safe, path.read_bytes())
    try:
        with engine.connect() as conn:
            # Changing a table can mean rebuilding it, which needs these off.
            conn.exec_driver_sql("PRAGMA foreign_keys = OFF")
            conn.commit()
            with conn.begin():
                command.upgrade(_alembic(conn), "head")
                if conn.exec_driver_sql("PRAGMA foreign_key_check").first():
                    raise RuntimeError("The update left broken links between tables.")
    except BaseException:
        journal.unlink(missing_ok=True)
        if existed:
            swap_in(safe, path)
        else:
            path.unlink(missing_ok=True)
        raise
    safe.unlink(missing_ok=True)
    os.chmod(path, 0o600)


def db():
    """The signed-in person's database, for the length of one request."""
    if "db" not in g:
        g.db = Session(g.vault.engine)
    return g.db
