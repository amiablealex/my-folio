"""a list of units, accounts without a provider, crypto wallets

0.2 let a holding's unit be typed freely, so pounds could be entered as "GBP"
with a price of 1. Those become ordinary balances in pounds.
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

MILLION = 1_000_000  # hundred-millionths of a pound in a penny


def upgrade():
    conn = op.get_bind()
    run = conn.exec_driver_sql
    op.create_table(
        "units",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_units")),
        sa.UniqueConstraint("name", name=op.f("uq_units_name")),
    )
    names = {u for (u,) in run("SELECT DISTINCT unit FROM holdings WHERE unit NOT IN ('', 'GBP')")}
    if run("SELECT 1 FROM settings WHERE key = 'defaults'").first():
        names |= {"BTC", "ETH", "EUR", "USD"}  # a new login is given these separately
    for name in sorted(names):
        run("INSERT INTO units (name) VALUES (?)", (name,))

    # Pounds entered as a unit: 1,234.50 GBP was kept as 123450000000.
    run(
        "UPDATE balances SET amount = CAST(round(amount / ?) AS INTEGER)"
        " WHERE holding_id IN (SELECT id FROM holdings WHERE unit = 'GBP')",
        (float(MILLION),),
    )

    with op.batch_alter_table("holdings") as table:
        table.add_column(sa.Column("unit_id", sa.Integer(), nullable=True))
        table.create_foreign_key(op.f("fk_holdings_unit_id"), "units", ["unit_id"], ["id"])
    run("UPDATE holdings SET unit_id = (SELECT id FROM units WHERE name = holdings.unit)")
    with op.batch_alter_table("holdings") as table:
        table.drop_column("unit")

    op.rename_table("prices", "old_prices")
    op.create_table(
        "prices",
        sa.Column("month", sa.String(), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["month"], ["checkins.month"], name=op.f("fk_prices_month")),
        sa.ForeignKeyConstraint(
            ["unit_id"], ["units.id"], name=op.f("fk_prices_unit_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("month", "unit_id", name=op.f("pk_prices")),
    )
    run(
        "INSERT INTO prices SELECT p.month, u.id, p.pence * ?"
        " FROM old_prices p JOIN units u ON u.name = p.unit",
        (MILLION,),
    )
    op.drop_table("old_prices")

    with op.batch_alter_table("accounts") as table:
        table.alter_column("provider_id", existing_type=sa.Integer(), nullable=True)

    split_crypto(run)


def split_crypto(run):
    """The starting type "Crypto" becomes two: a wallet for one coin, and an
    exchange with holdings. A wallet is one holding under the account's name."""
    old = run(
        "SELECT id, class_id, tax_id, position FROM account_types"
        " WHERE name = 'Crypto' AND has_holdings"
    ).first()
    if not old or run("SELECT 1 FROM account_types WHERE name LIKE 'Crypto _%'").first():
        return
    type_id, class_id, tax_id, position = old
    run("UPDATE account_types SET name = 'Crypto exchange' WHERE id = ?", (type_id,))
    run("UPDATE account_types SET position = position + 1 WHERE position >= ?", (position,))
    wallet = run(
        "INSERT INTO account_types (name, class_id, tax_id, has_holdings, owed, position)"
        " VALUES ('Crypto wallet', ?, ?, 0, 0, ?)",
        (class_id, tax_id, position),
    ).lastrowid
    run(
        "UPDATE accounts SET type_id = ? WHERE type_id = ?"
        " AND (SELECT count(*) FROM holdings WHERE account_id = accounts.id) = 1"
        " AND EXISTS (SELECT 1 FROM holdings WHERE account_id = accounts.id"
        " AND lower(trim(name)) = lower(trim(accounts.name)))",
        (wallet, type_id),
    )


def downgrade():
    raise NotImplementedError("Restore the backup taken before the update instead.")
