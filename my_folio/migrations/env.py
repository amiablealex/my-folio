"""Alembic runs inside the app, on a database that is already unlocked."""

from alembic import context

from my_folio.models import Base

context.configure(
    connection=context.config.attributes["connection"],
    target_metadata=Base.metadata,
    render_as_batch=True,
    compare_type=True,
)
with context.begin_transaction():
    context.run_migrations()
