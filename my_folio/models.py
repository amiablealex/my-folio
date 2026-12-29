"""Tables in each person's own database. Money is whole pence, never floats.

Months are text such as "2026-11", which sorts in date order.
"""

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


class AccountType(Base):
    """For example Stocks & Shares ISA. Tax treatment is set once, here."""

    __tablename__ = "account_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    tax: Mapped[str] = mapped_column(default="Taxable")
    position: Mapped[int] = mapped_column(default=0)


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (CheckConstraint("share_bp BETWEEN 1 AND 10000", name="share"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"))
    type_id: Mapped[int] = mapped_column(ForeignKey("account_types.id"))
    share_bp: Mapped[int] = mapped_column(default=10000)  # my share: 5000 = 50%
    position: Mapped[int] = mapped_column(default=0)

    provider: Mapped[Provider] = relationship()
    type: Mapped[AccountType] = relationship()


class Checkin(Base):
    """One month of balances. Charts use finished months only."""

    __tablename__ = "checkins"
    __table_args__ = (CheckConstraint(f"month {MONTH}", name="month"),)
    month: Mapped[str] = mapped_column(primary_key=True)
    finished: Mapped[bool] = mapped_column(default=False)


class Balance(Base):
    """The full balance as the provider shows it, before my share is taken."""

    __tablename__ = "balances"
    month: Mapped[str] = mapped_column(ForeignKey("checkins.month"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    pence: Mapped[int]
