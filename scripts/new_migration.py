"""Write a migration for changes made to models.py.

    python scripts/new_migration.py 0002 "add holdings"

Works on an empty throwaway database, so no real data is involved.
"""

import sys

from alembic import command
from sqlalchemy import create_engine

from my_folio.db import _alembic

rev, message = sys.argv[1:3]
with create_engine("sqlite://").connect() as conn:
    cfg = _alembic(conn)
    command.upgrade(cfg, "head")
    command.revision(cfg, message, autogenerate=True, rev_id=rev)
