"""payments count for the financial year they were made in"""

from datetime import date

import sqlalchemy as sa
from alembic import op

from my_folio import money

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    c = op.get_bind()
    rows = c.exec_driver_sql(
        "SELECT r.item_id, r.due, r.ticked FROM renewals r JOIN budget_items i ON i.id = r.item_id"
        " LEFT JOIN item_prices p ON p.item_id = i.id AND p.pence = 0 AND p.year ="
        " CAST(strftime('%Y', r.due, '-3 months') AS INTEGER)"
        " WHERE i.yearly AND p.pence IS NULL"
    ).all()
    move = sa.text("UPDATE renewals SET due = :new WHERE item_id = :item AND due = :old")
    dated = [(item, *map(date.fromisoformat, days)) for item, *days in rows]
    for item, old, new in money.paid_a_year_early(dated):
        c.execute(move, {"item": item, "old": old.isoformat(), "new": new.isoformat()})


def downgrade():
    raise NotImplementedError("Restore the backup taken before the update instead.")
