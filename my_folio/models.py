"""Tables in each person's own database. Money is whole pence, never floats.

Months are text such as "2026-11", which sorts in date order.
"""

from datetime import date

from sqlalchemy import CheckConstraint, ForeignKey, MetaData
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

MONTH = "GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]'"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str]


class Provider(Base):
    __tablename__ = "providers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)


class Unit(Base):
    """Something counted in its own amounts, such as BTC or EUR, with a price in
    pounds each month. Pounds themselves are not in the list."""

    __tablename__ = "units"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)


class TaxStatus(Base):
    __tablename__ = "tax_statuses"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    position: Mapped[int] = mapped_column(default=0)


class AssetClass(Base):
    __tablename__ = "asset_classes"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    invested: Mapped[bool] = mapped_column(default=False, server_default="0")
    position: Mapped[int] = mapped_column(default=0)


class InvestmentCategory(Base):
    """What an investment is in, such as Global or Bonds."""

    __tablename__ = "investment_categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    position: Mapped[int] = mapped_column(default=0)


class AccountType(Base):
    """For example Stocks and shares ISA. What is true of every account of a
    type is set once, here."""

    __tablename__ = "account_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("asset_classes.id"))
    tax_id: Mapped[int] = mapped_column(ForeignKey("tax_statuses.id"))
    has_holdings: Mapped[bool] = mapped_column(default=False)
    owed: Mapped[bool] = mapped_column(default=False)  # a debt: taken off the total
    isa: Mapped[bool] = mapped_column(default=False, server_default="0")
    page: Mapped[str | None]  # the page it also shows on: savings or cards
    position: Mapped[int] = mapped_column(default=0)

    asset_class: Mapped[AssetClass] = relationship()
    tax: Mapped[TaxStatus] = relationship()


class Region(Base):
    """A country or group of countries, for what investments are really in."""

    __tablename__ = "regions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    position: Mapped[int] = mapped_column(default=0)
    ready_made: Mapped[int | None]  # which figure in defaults.SPLITS is for this one


class FeePlan(Base):
    """How a platform charges. Rates are in thousandths of a percent, so 0.35%
    is 350, and the rest are pence a year. Empty means there isn't one."""

    __tablename__ = "fee_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    share_rate: Mapped[int] = mapped_column(default=0)  # shares, ETFs and trusts
    share_cap: Mapped[int | None]
    flat: Mapped[int | None]
    lowest: Mapped[int | None]
    highest: Mapped[int | None]
    whole: Mapped[bool] = mapped_column(default=False)  # one charge across its accounts

    bands: Mapped[list["FeeBand"]] = relationship(
        order_by="FeeBand.up_to.is_(None), FeeBand.up_to, FeeBand.id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class FeeBand(Base):
    """The rate on the part of the funds up to an amount. The last has no end."""

    __tablename__ = "fee_bands"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("fee_plans.id", ondelete="CASCADE"))
    up_to: Mapped[int | None]  # pence
    rate: Mapped[int]


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (CheckConstraint("share_bp BETWEEN 1 AND 10000", name="share"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    provider_id: Mapped[int | None] = mapped_column(ForeignKey("providers.id"))
    type_id: Mapped[int] = mapped_column(ForeignKey("account_types.id"))
    share_bp: Mapped[int] = mapped_column(default=10000)  # my share: 5000 = 50%
    counted: Mapped[bool] = mapped_column(default=True)  # ticked on the net worth page
    ends: Mapped[date | None]  # when a fixed rate matures, or a card's 0% ends
    after_bp: Mapped[int | None]  # the rate once it has matured
    matched: Mapped[bool] = mapped_column(default=False, server_default="0")  # against 0% cards
    card_limit: Mapped[int | None]  # a card's credit limit, in pence
    fee_plan_id: Mapped[int | None] = mapped_column(ForeignKey("fee_plans.id", ondelete="SET NULL"))
    dealing: Mapped[int | None]  # roughly what buying and selling costs a year, in pence
    position: Mapped[int] = mapped_column(default=0)

    provider: Mapped[Provider | None] = relationship()
    fee_plan: Mapped[FeePlan | None] = relationship()
    type: Mapped[AccountType] = relationship()
    holdings: Mapped[list["Holding"]] = relationship(
        back_populates="account",
        order_by="Holding.position, Holding.id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Holding(Base):
    """What a balance is recorded against. A plain account has exactly one,
    kept under the account's name. An investment account has any number.

    From sold_month on it is gone, but the months before keep their figures.
    With a unit, such as BTC, its amount is a quantity rather than pounds.
    One with a target is part of the ISA mix, even if the target is 0%.
    """

    __tablename__ = "holdings"
    __table_args__ = (
        CheckConstraint(f"sold_month IS NULL OR sold_month {MONTH}", name="sold_month"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    name: Mapped[str]
    class_id: Mapped[int | None] = mapped_column(ForeignKey("asset_classes.id"))
    unit_id: Mapped[int | None] = mapped_column(ForeignKey("units.id"))
    sold_month: Mapped[str | None]
    kind: Mapped[str | None]  # Fund, ETF, Share...
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("investment_categories.id", ondelete="SET NULL")
    )
    target_bp: Mapped[int | None]  # its share of the ISA mix: 1250 = 12.5%
    monthly: Mapped[int | None]  # pence paid in each month
    fee: Mapped[int | None]  # the fund's own yearly charge, in thousandths of a percent
    position: Mapped[int] = mapped_column(default=0)

    account: Mapped[Account] = relationship(back_populates="holdings")
    own_class: Mapped[AssetClass | None] = relationship()
    category: Mapped[InvestmentCategory | None] = relationship()
    regions: Mapped[list["HoldingRegion"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", passive_deletes=True
    )
    unit: Mapped[Unit | None] = relationship()


class HoldingRegion(Base):
    """How much of a holding is in a region, in hundredths of a percent."""

    __tablename__ = "holding_regions"
    holding_id: Mapped[int] = mapped_column(
        ForeignKey("holdings.id", ondelete="CASCADE"), primary_key=True
    )
    region_id: Mapped[int] = mapped_column(
        ForeignKey("regions.id", ondelete="CASCADE"), primary_key=True
    )
    bp: Mapped[int]


class Checkin(Base):
    """One month of balances. Charts use finished months only."""

    __tablename__ = "checkins"
    __table_args__ = (CheckConstraint(f"month {MONTH}", name="month"),)
    month: Mapped[str] = mapped_column(primary_key=True)
    finished: Mapped[bool] = mapped_column(default=False)


class Balance(Base):
    """The full balance as the provider shows it, before my share is taken.

    Whole pence, or hundred-millionths of a unit for a holding with a unit.
    """

    __tablename__ = "balances"
    month: Mapped[str] = mapped_column(ForeignKey("checkins.month"), primary_key=True)
    holding_id: Mapped[int] = mapped_column(
        ForeignKey("holdings.id", ondelete="CASCADE"), primary_key=True
    )
    amount: Mapped[int]


class Price(Base):
    """What one unit was worth that month, in hundred-millionths of a pound, so
    that an exchange rate such as 0.8734 is kept in full."""

    __tablename__ = "prices"
    month: Mapped[str] = mapped_column(ForeignKey("checkins.month"), primary_key=True)
    unit_id: Mapped[int] = mapped_column(
        ForeignKey("units.id", ondelete="CASCADE"), primary_key=True
    )
    price: Mapped[int]


class Rate(Base):
    """A savings rate from one month on, in hundredths of a percent."""

    __tablename__ = "rates"
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True
    )
    month: Mapped[str] = mapped_column(primary_key=True)
    bp: Mapped[int]


class IsaPaid(Base):
    """Paid into an ISA from the start of the tax year to the end of a month, as
    typed. Later months add the monthly payments to the last one."""

    __tablename__ = "isa_paid"
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True
    )
    month: Mapped[str] = mapped_column(primary_key=True)
    pence: Mapped[int]


class Correction(Base):
    """A change made to a month that was already finished."""

    __tablename__ = "corrections"
    id: Mapped[int] = mapped_column(primary_key=True)
    made: Mapped[str]  # date, "2026-12-29"
    what: Mapped[str]
    month: Mapped[str]
    old: Mapped[str]
    new: Mapped[str]


class Strategy(Base):
    __tablename__ = "strategies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    labels: Mapped[list["Label"]] = relationship(
        order_by="Label.position, Label.id", cascade="all, delete-orphan", passive_deletes=True
    )


class Label(Base):
    """What a pot of money is for, such as Security or Freedom."""

    __tablename__ = "labels"
    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategies.id", ondelete="CASCADE"))
    name: Mapped[str]
    description: Mapped[str] = mapped_column(default="")
    timeframe: Mapped[str] = mapped_column(default="")
    rule: Mapped[str] = mapped_column(default="")
    target: Mapped[int | None]  # pence
    position: Mapped[int] = mapped_column(default=0)


class AccountLabel(Base):
    __tablename__ = "account_labels"
    strategy_id: Mapped[int] = mapped_column(
        ForeignKey("strategies.id", ondelete="CASCADE"), primary_key=True
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True
    )
    label_id: Mapped[int] = mapped_column(ForeignKey("labels.id", ondelete="CASCADE"))


class HoldingLabel(Base):
    """Only for a holding whose label differs from its account's."""

    __tablename__ = "holding_labels"
    strategy_id: Mapped[int] = mapped_column(
        ForeignKey("strategies.id", ondelete="CASCADE"), primary_key=True
    )
    holding_id: Mapped[int] = mapped_column(
        ForeignKey("holdings.id", ondelete="CASCADE"), primary_key=True
    )
    label_id: Mapped[int] = mapped_column(ForeignKey("labels.id", ondelete="CASCADE"))


class Pot(Base):
    """A real bank pot that pays for one or more budget categories."""

    __tablename__ = "pots"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
    position: Mapped[int] = mapped_column(default=0)

    account: Mapped[Account | None] = relationship()


class PotMove(Base):
    """Money left over from last year that was taken out of a pot, and the first
    check-in it is missing from."""

    __tablename__ = "pot_moves"
    pot_id: Mapped[int] = mapped_column(ForeignKey("pots.id", ondelete="CASCADE"), primary_key=True)
    month: Mapped[str] = mapped_column(primary_key=True)
    amount: Mapped[int]  # pence


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    colour: Mapped[str]
    pot_id: Mapped[int | None] = mapped_column(ForeignKey("pots.id", ondelete="SET NULL"))
    position: Mapped[int] = mapped_column(default=0)


class BudgetItem(Base):
    """A line of the budget. Without a category it is pay: money in, or something
    taken off before it arrives.

    due is when it next renews. A yearly item comes round on that day every year; a
    monthly one has a contract that ends on that date.

    With a shared_id only the place in the budget is kept here. The rest is with
    the shared bill (see household.py).
    """

    __tablename__ = "budget_items"
    __table_args__ = (
        CheckConstraint("kind IN ('in', 'out', 'need', 'want', 'saving')", name="kind"),
        CheckConstraint("(category_id IS NULL) = (kind IN ('in', 'out'))", name="pay"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    name: Mapped[str]
    kind: Mapped[str]
    yearly: Mapped[bool] = mapped_column(default=False)
    due: Mapped[date | None]
    position: Mapped[int] = mapped_column(default=0)
    shared_id: Mapped[str | None] = mapped_column(unique=True)
    bill = None  # the shared bill, once Budget has filled it in


class ItemPrice(Base):
    """What an item costs from one financial year on, until a later year differs.
    A row for a year also means that year's price is known rather than expected."""

    __tablename__ = "item_prices"
    item_id: Mapped[int] = mapped_column(
        ForeignKey("budget_items.id", ondelete="CASCADE"), primary_key=True
    )
    year: Mapped[int] = mapped_column(primary_key=True)  # 2026 is April 2026 to March 2027
    pence: Mapped[int]  # each month, or each year for a yearly item


class Renewal(Base):
    """A renewal that was ticked off. Unticking deletes it and puts its date back."""

    __tablename__ = "renewals"
    item_id: Mapped[int] = mapped_column(
        ForeignKey("budget_items.id", ondelete="CASCADE"), primary_key=True
    )
    due: Mapped[date] = mapped_column(primary_key=True)
    ticked: Mapped[date]
