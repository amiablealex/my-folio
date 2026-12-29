import io
import os
import re
import zipfile
from datetime import datetime, timedelta

import pytest
from conftest import PASSWORD, Browser, code_in
from sqlalchemy.orm import Session

from my_folio import backups
from my_folio import db as database
from my_folio.models import Provider


def files(app, person=None):
    return backups.listing(app.config["BACKUP_DIR"], person or app.people.all()[0])


def add_provider(app, name, password=PASSWORD):
    person = app.people.all()[0]
    with Session(database.make_engine(person.db_path, person.unlock(password))) as s:
        s.add(Provider(name=name))
        s.commit()


def providers(app, password=PASSWORD):
    person = app.people.all()[0]
    with Session(database.make_engine(person.db_path, person.unlock(password))) as s:
        return [p.name for p in s.query(Provider).order_by(Provider.id)]


def test_backed_up_on_sign_out_only_after_a_change(sam, app):
    sam.post("/sign-out")
    assert len(files(app)) == 1
    sam.sign_in()
    sam.post("/sign-out")
    assert len(files(app)) == 1
    add_provider(app, "Oakbank")
    sam.sign_in()
    sam.post("/sign-out")
    assert len(files(app)) == 2


def test_backed_up_when_locked_for_being_idle(sam, app, clock):
    clock.now += 16 * 60
    app.sign_ins.sweep()
    assert [b.reason for b in files(app)] == ["Automatic"]


def test_restore_from_the_list(sam, app):
    add_provider(app, "Kept")
    sam.post("/settings/backup")
    good = files(app)[0]
    add_provider(app, "Mistake")
    assert "Restored" in sam.post("/settings/restore", {"backup": good.id}).text
    assert providers(app) == ["Kept"]
    assert sam.signed_in()
    undo = next(b for b in files(app) if b.reason == "Before a restore")
    sam.post("/settings/restore", {"backup": undo.id})
    assert providers(app) == ["Kept", "Mistake"]


def test_download_then_start_again_on_a_new_server(sam, app, tmp_path, make_app):
    add_provider(app, "Oakbank")
    page = sam.post("/settings/backup").text
    link = re.search(r'/settings/backup/[^"]+', page)[0]
    saved = sam.get(link).data

    new = make_app()
    new.config["DATA_DIR"] = tmp_path / "elsewhere"
    new.people = type(new.people)(tmp_path / "elsewhere", 2**12)
    b = Browser(new)
    form = {"how": "restore", "password": "wrong wrong wrong"}
    r = b.post("/new-login", form | {"file": (io.BytesIO(saved), "b.zip")})
    assert "doesn&#39;t open this backup" in r.text and not new.people.any()
    b.post(
        "/new-login", {"how": "restore", "password": PASSWORD, "file": (io.BytesIO(saved), "b.zip")}
    )
    assert b.signed_in()
    assert providers(new) == ["Oakbank"]


def test_restoring_a_login_that_exists_is_refused(sam, app):
    sam.post("/settings/backup")
    invite = code_in(sam.post("/settings/invite"))
    raw = files(app)[0].path.read_bytes()
    r = Browser(app).post(
        "/new-login",
        {
            "how": "restore",
            "invite": invite,
            "password": PASSWORD,
            "file": (io.BytesIO(raw), "b.zip"),
        },
    )
    assert "already in use" in r.text
    assert sam.signed_in()


def test_a_large_file_can_be_uploaded(sam):
    for size in (70_000, 1_500_000):
        upload = {"file": (io.BytesIO(os.urandom(size)), "b.zip")}
        r = sam.post("/settings/restore", upload)
        assert "too large" not in r.text and "backup" in r.text


def test_backups_belong_to_one_person(sam, app):
    invite = code_in(sam.post("/settings/invite"))
    jo = Browser(app).create("Jo", invite=invite)
    sam.post("/settings/backup")
    mine = files(app, app.people.by_name("Sam"))[0]
    assert "no longer here" in jo.get(f"/settings/backup/{mine.id}").text
    assert "Choose a backup" in jo.post("/settings/restore", {"backup": mine.id}).text
    upload = {"file": (io.BytesIO(mine.path.read_bytes()), "b.zip")}
    assert "different login" in jo.post("/settings/restore", upload).text


def _zip(**parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in parts.items():
            z.writestr(name.replace("_", "."), data)
    return buf.getvalue()


@pytest.mark.parametrize(
    "raw", [b"", b"not a zip", _zip(other="x"), _zip(vault_json="{}", folio_db="x")]
)
def test_junk_uploads_change_nothing(sam, app, raw):
    add_provider(app, "Kept")
    r = sam.post("/settings/restore", {"file": (io.BytesIO(raw), "b.zip")})
    assert 'class="toast error"' in r.text
    assert providers(app) == ["Kept"]


def test_a_damaged_backup_is_noticed(sam, app):
    sam.post("/settings/backup")
    info, db_bytes = backups.read(files(app)[0].path)
    bad = bytearray(db_bytes)
    bad[len(bad) // 2] ^= 1
    key = app.people.all()[0].unlock(PASSWORD)
    assert backups.check(db_bytes, key)
    assert not backups.check(bytes(bad), key)


@pytest.mark.parametrize("bad", ["../../vault.json", "20260101-000000_auto.zip/..", "x"])
def test_only_listed_backups_can_be_fetched(sam, bad):
    assert sam.get(f"/settings/backup/{bad}").status_code in (400, 404)


def test_old_backups_thin_out_to_one_a_month(sam, app):
    here = backups.folder(app.config["BACKUP_DIR"], app.people.all()[0])
    here.mkdir(parents=True)
    day = datetime(2026, 1, 1)
    for i in range(120):
        (here / f"{day + timedelta(days=i):%Y%m%d-%H%M%S}_auto.zip").write_bytes(b"")
    backups._tidy(app.config["BACKUP_DIR"], app.people.all()[0])
    left = [b.id[:8] for b in files(app)]
    assert len(left) == 30 + 3
    assert left[-3:] == ["20260331", "20260228", "20260131"]


def test_delete_login_keeps_its_backups(sam, app):
    person = app.people.all()[0]
    assert "wrong" in sam.post("/settings/delete", {"current": "nope"}).text
    sam.post("/settings/delete", {"current": PASSWORD})
    assert not app.people.any()
    assert not person.folder.exists()
    assert len(files(app, person)) == 1


def test_going_back_a_version_from_the_command_line(sam, app):
    add_provider(app, "Old")
    sam.post("/settings/backup")
    good = files(app)[0]
    sam.post("/sign-out")
    person = app.people.all()[0]
    engine = database.make_engine(person.db_path, person.unlock(PASSWORD))
    with engine.begin() as c:
        c.exec_driver_sql("UPDATE alembic_version SET version_num = '9999'")
    assert "newer version" in sam.sign_in().text
    run = app.test_cli_runner().invoke
    assert good.id in run(args=["backups"]).output
    assert run(args=["restore", "Sam", "nope"]).exit_code == 1
    assert run(args=["restore", "Sam", good.id]).exit_code == 0
    sam.sign_in()
    assert sam.signed_in()
    assert providers(app) == ["Old"]
