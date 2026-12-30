from datetime import date, timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from my_folio import db as database
from my_folio.book import Book
from my_folio.models import (
    AccountLabel,
    AccountType,
    Base,
    BudgetItem,
    HoldingLabel,
    ItemPrice,
    Renewal,
    Unit,
)

KEY = b"k" * 32


@pytest.fixture
def engine(tmp_path):
    e = database.make_engine(tmp_path / "folio.db", KEY)
    database.upgrade(e, tmp_path / "folio.db")
    return e


def test_migrations_match_the_models(engine):
    assert not database.pending(engine)
    with engine.connect() as c:
        ctx = MigrationContext.configure(c, opts={"compare_type": True})
        assert compare_metadata(ctx, Base.metadata) == []


def test_links_and_limits_are_enforced(engine):
    for sql in (
        "INSERT INTO balances VALUES ('2026-04', 1, 5)",
        "INSERT INTO checkins VALUES ('April', 0)",
    ):
        with pytest.raises(IntegrityError), engine.begin() as c:
            c.exec_driver_sql(sql)


def test_a_failed_update_changes_nothing(engine, tmp_path, monkeypatch):
    path = tmp_path / "folio.db"
    before = path.read_bytes()

    def broken(cfg, _rev):
        cfg.attributes["connection"].exec_driver_sql("DROP TABLE balances")
        raise RuntimeError("no")

    monkeypatch.setattr(database.command, "upgrade", broken)
    with pytest.raises(RuntimeError):
        database.upgrade(engine, path)
    assert path.read_bytes() == before
    assert [f.name for f in tmp_path.iterdir()] == ["folio.db"]


def test_an_interrupted_update_starts_again(engine, tmp_path):
    path = tmp_path / "folio.db"
    good = path.read_bytes()
    (tmp_path / "folio.db.before-update").write_bytes(good)
    path.write_bytes(b"half written")
    database.upgrade(engine, path)
    assert database.opens(path, KEY)


def test_newer_data_is_refused(engine):
    with engine.begin() as c:
        c.exec_driver_sql("UPDATE alembic_version SET version_num = '9999'")
    with pytest.raises(database.NewerData):
        database.pending(engine)


def test_0_9_yearly_bills_move_on_to_their_next_date(tmp_path):
    path, today = tmp_path / "old.db", date.today()
    e = database.make_engine(path, KEY)
    ago = today - timedelta(days=400)
    with e.connect() as c, c.begin():
        database.command.upgrade(database._alembic(c), "0007")
        c.exec_driver_sql("INSERT INTO categories VALUES (1, 'Bills', '#000000', NULL, 0)")
        c.exec_driver_sql(
            "INSERT INTO budget_items (id, category_id, name, kind, yearly, due, position) VALUES"
            f" (1, 1, 'Past', 'need', 1, '{ago}', 0), (2, 1, 'Leap', 'need', 1, '2024-02-29', 1),"
            f" (3, 1, 'Today', 'need', 1, '{today}', 2), (4, 1, 'Ended', 'need', 0, '{ago}', 3),"
            " (5, 1, 'No date', 'need', 1, NULL, 4)"
        )
        c.exec_driver_sql("INSERT INTO item_prices VALUES (1, 2026, 8900)")
    database.upgrade(e, path)
    with Session(e) as s:
        due = [i.due for i in s.query(BudgetItem).order_by(BudgetItem.id)]
        assert s.query(ItemPrice).one().pence == 8900 and not s.query(Renewal).all()
    assert today <= due[0] < today + timedelta(days=366) and due[0].day in (ago.day, 28)
    assert due[1] >= today and due[1].month == 2
    assert due[2:] == [today, ago, None]


def test_0_2_units_become_a_list(tmp_path):
    """Pounds entered as GBP, a euro fund, a one-coin wallet and an exchange."""
    path = tmp_path / "old.db"
    e = database.make_engine(path, KEY)
    with e.connect() as c, c.begin():
        database.command.upgrade(database._alembic(c), "0002")
        for sql in (
            "INSERT INTO settings VALUES ('defaults', '1')",
            "INSERT INTO asset_classes VALUES (1, 'Funds', 0), (2, 'Crypto', 1)",
            "INSERT INTO tax_statuses VALUES (1, 'Taxable', 0)",
            "INSERT INTO account_types VALUES (1, 'ISA', 1, 1, 1, 0, 0),"
            " (2, 'Crypto', 2, 1, 1, 0, 1), (3, 'Property', 1, 1, 0, 0, 2)",
            "INSERT INTO providers VALUES (1, 'Broker')",
            "INSERT INTO accounts VALUES (1, 'ISA', 1, 1, 10000, 1, 0),"
            " (2, 'BTC Wallet', 1, 2, 10000, 1, 1), (3, 'Exchange', 1, 2, 10000, 1, 2)",
            "INSERT INTO holdings VALUES (1, 1, 'World', NULL, 'GBP', NULL, 0),"
            " (2, 1, 'Euro fund', NULL, 'EUR', NULL, 1), (3, 1, 'Plain', NULL, '', NULL, 2),"
            " (4, 2, 'BTC wallet', NULL, 'BTC', NULL, 0), (5, 3, 'BTC', NULL, 'BTC', NULL, 0)",
            "INSERT INTO checkins VALUES ('2026-11', 1), ('2026-12', 0)",
            "INSERT INTO balances VALUES ('2026-11', 1, 123450000000), ('2026-12', 1, 1234560000),"
            " ('2026-11', 2, 20000000000), ('2026-11', 3, 5000), ('2026-11', 4, 100000),"
            " ('2026-11', 5, 200000)",
            "INSERT INTO prices VALUES ('2026-11', 'GBP', 100), ('2026-11', 'EUR', 87),"
            " ('2026-11', 'BTC', 6800000)",
            "INSERT INTO strategies VALUES (1, 'S')",
            "INSERT INTO labels VALUES (1, 1, 'L', '', '', '', NULL, 0)",
            "INSERT INTO account_labels VALUES (1, 2, 1)",
            "INSERT INTO holding_labels VALUES (1, 2, 1)",
        ):
            c.exec_driver_sql(sql)
    database.upgrade(e, path)
    with Session(e) as s:
        book = Book(s)
        by_id = {h.id: h for h in book.holdings}
        worth = {i: book.pence(h, "2026-11") for i, h in by_id.items()}
        assert worth == {1: 123450, 2: 17400, 3: 5000, 4: 6800, 5: 13600}
        assert book.pence(by_id[1], "2026-12") == 1235
        assert [by_id[i].unit and by_id[i].unit.name for i in range(1, 6)] == [
            None, "EUR", None, "BTC", "BTC"
        ]  # fmt: skip
        assert [a.type.name for a in book.accounts] == ["ISA", "Crypto wallet", "Crypto exchange"]
        assert sorted(u.name for u in s.query(Unit)) == ["BTC", "ETH", "EUR", "USD"]
        assert s.query(AccountLabel).count() == s.query(HoldingLabel).count() == 1
        types = [t.name for t in s.query(AccountType).order_by(AccountType.position)]
        assert types == ["ISA", "Crypto wallet", "Crypto exchange", "Property"]
