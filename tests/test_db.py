import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy.exc import IntegrityError

from my_folio import db as database
from my_folio.models import Base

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
