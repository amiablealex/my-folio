"""accounts, holdings, check-ins and strategy

0.1 had these tables but no page that could put anything in them, so the ones
that change shape are made again rather than altered.
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

OLD = ("balances", "accounts", "account_types", "checkins", "providers")


def upgrade():
    conn = op.get_bind()
    for table in OLD:
        if conn.exec_driver_sql(f"SELECT 1 FROM {table} LIMIT 1").first():  # noqa: S608
            raise RuntimeError(f"Unexpected data in {table}")
        op.drop_table(table)
    op.create_table('asset_classes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_asset_classes')),
    sa.UniqueConstraint('name', name=op.f('uq_asset_classes_name'))
    )
    op.create_table('checkins',
    sa.Column('month', sa.String(), nullable=False),
    sa.Column('finished', sa.Boolean(), nullable=False),
    sa.CheckConstraint("month GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]'", name=op.f('ck_checkins_month')),
    sa.PrimaryKeyConstraint('month', name=op.f('pk_checkins'))
    )
    op.create_table('corrections',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('made', sa.String(), nullable=False),
    sa.Column('what', sa.String(), nullable=False),
    sa.Column('month', sa.String(), nullable=False),
    sa.Column('old', sa.String(), nullable=False),
    sa.Column('new', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_corrections'))
    )
    op.create_table('providers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_providers')),
    sa.UniqueConstraint('name', name=op.f('uq_providers_name'))
    )
    op.create_table('strategies',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_strategies'))
    )
    op.create_table('tax_statuses',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tax_statuses')),
    sa.UniqueConstraint('name', name=op.f('uq_tax_statuses_name'))
    )
    op.create_table('account_types',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('class_id', sa.Integer(), nullable=False),
    sa.Column('tax_id', sa.Integer(), nullable=False),
    sa.Column('has_holdings', sa.Boolean(), nullable=False),
    sa.Column('owed', sa.Boolean(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['class_id'], ['asset_classes.id'], name=op.f('fk_account_types_class_id')),
    sa.ForeignKeyConstraint(['tax_id'], ['tax_statuses.id'], name=op.f('fk_account_types_tax_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_account_types')),
    sa.UniqueConstraint('name', name=op.f('uq_account_types_name'))
    )
    op.create_table('labels',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('strategy_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('description', sa.String(), nullable=False),
    sa.Column('timeframe', sa.String(), nullable=False),
    sa.Column('rule', sa.String(), nullable=False),
    sa.Column('target', sa.Integer(), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['strategy_id'], ['strategies.id'], name=op.f('fk_labels_strategy_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_labels'))
    )
    op.create_table('prices',
    sa.Column('month', sa.String(), nullable=False),
    sa.Column('unit', sa.String(), nullable=False),
    sa.Column('pence', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['month'], ['checkins.month'], name=op.f('fk_prices_month')),
    sa.PrimaryKeyConstraint('month', 'unit', name=op.f('pk_prices'))
    )
    op.create_table('accounts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('provider_id', sa.Integer(), nullable=False),
    sa.Column('type_id', sa.Integer(), nullable=False),
    sa.Column('share_bp', sa.Integer(), nullable=False),
    sa.Column('counted', sa.Boolean(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.CheckConstraint('share_bp BETWEEN 1 AND 10000', name=op.f('ck_accounts_share')),
    sa.ForeignKeyConstraint(['provider_id'], ['providers.id'], name=op.f('fk_accounts_provider_id')),
    sa.ForeignKeyConstraint(['type_id'], ['account_types.id'], name=op.f('fk_accounts_type_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_accounts'))
    )
    op.create_table('account_labels',
    sa.Column('strategy_id', sa.Integer(), nullable=False),
    sa.Column('account_id', sa.Integer(), nullable=False),
    sa.Column('label_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['account_id'], ['accounts.id'], name=op.f('fk_account_labels_account_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['label_id'], ['labels.id'], name=op.f('fk_account_labels_label_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['strategy_id'], ['strategies.id'], name=op.f('fk_account_labels_strategy_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('strategy_id', 'account_id', name=op.f('pk_account_labels'))
    )
    op.create_table('holdings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('account_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('class_id', sa.Integer(), nullable=True),
    sa.Column('unit', sa.String(), nullable=False),
    sa.Column('sold_month', sa.String(), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.CheckConstraint("sold_month IS NULL OR sold_month GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]'", name=op.f('ck_holdings_sold_month')),
    sa.ForeignKeyConstraint(['account_id'], ['accounts.id'], name=op.f('fk_holdings_account_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['class_id'], ['asset_classes.id'], name=op.f('fk_holdings_class_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_holdings'))
    )
    op.create_table('balances',
    sa.Column('month', sa.String(), nullable=False),
    sa.Column('holding_id', sa.Integer(), nullable=False),
    sa.Column('amount', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['holding_id'], ['holdings.id'], name=op.f('fk_balances_holding_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['month'], ['checkins.month'], name=op.f('fk_balances_month')),
    sa.PrimaryKeyConstraint('month', 'holding_id', name=op.f('pk_balances'))
    )
    op.create_table('holding_labels',
    sa.Column('strategy_id', sa.Integer(), nullable=False),
    sa.Column('holding_id', sa.Integer(), nullable=False),
    sa.Column('label_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['holding_id'], ['holdings.id'], name=op.f('fk_holding_labels_holding_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['label_id'], ['labels.id'], name=op.f('fk_holding_labels_label_id'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['strategy_id'], ['strategies.id'], name=op.f('fk_holding_labels_strategy_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('strategy_id', 'holding_id', name=op.f('pk_holding_labels'))
    )


def downgrade():
    raise NotImplementedError("Restore the backup taken before the update instead.")
