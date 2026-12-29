import json
import os

import pytest

from my_folio import db as database
from my_folio.vault import People, VaultError, WrongSecret, tidy_code

GOOD = "correct horse battery"


@pytest.fixture
def people(tmp_path):
    return People(tmp_path, scrypt_n=2**12)


def test_password_and_code_both_open_the_same_key(people):
    person, key = people.create("Sam", GOOD)
    code = person.new_recovery_code(key, people.n)
    again = people.by_name("sam")
    assert again.unlock(GOOD) == key
    assert again.unlock_with_code(code) == key
    assert again.unlock_with_code(code.lower().replace("-", " ")) == key


@pytest.mark.parametrize("wrong", ["", "correct horse batter", GOOD + " ", GOOD.upper()])
def test_wrong_password(people, wrong):
    person, _ = people.create("Sam", GOOD)
    with pytest.raises(WrongSecret):
        person.unlock(wrong)


def test_code_can_be_misread():
    assert tidy_code("oil-0") == "0110"


def test_a_new_password_or_code_replaces_the_old_one(people):
    person, key = people.create("Sam", GOOD)
    old = person.new_recovery_code(key, people.n)
    other = people.by_name("Sam")  # as another browser would have loaded it
    new = person.new_recovery_code(key, people.n)
    other.set_password(key, "another long password", people.n)
    now = people.by_name("Sam")
    assert now.unlock("another long password") == now.unlock_with_code(new) == key
    for attempt in (lambda: now.unlock(GOOD), lambda: now.unlock_with_code(old)):
        with pytest.raises(WrongSecret):
            attempt()


def test_keys_cannot_be_moved_between_people(people):
    sam, _ = people.create("Sam", GOOD)
    jo, _ = people.create("Jo", "a different password")
    jo.info["locks"]["password"] = sam.info["locks"]["password"]
    with pytest.raises(WrongSecret):
        jo.unlock(GOOD)


def test_nothing_secret_is_written_in_the_clear(people):
    person, key = people.create("Sam", GOOD)
    code = person.new_recovery_code(key, people.n)
    engine = database.make_engine(person.db_path, key)
    database.upgrade(engine, person.db_path)
    with engine.begin() as c:
        c.exec_driver_sql("INSERT INTO providers (name) VALUES ('Very Private Bank')")
    raw = person.db_path.read_bytes() + person.vault_path.read_bytes()
    for secret in (
        b"Very Private Bank",
        b"providers",
        b"SQLite format",
        GOOD.encode(),
        code.encode(),
        key,
        key.hex().encode(),
    ):
        assert secret not in raw
    assert not database.opens(person.db_path, b"\0" * 32)
    assert database.opens(person.db_path, key)


@pytest.mark.skipif(os.name == "nt", reason="On Windows the profile folder itself is private")
def test_files_are_private(people):
    person, key = people.create("Sam", GOOD)
    database.upgrade(database.make_engine(person.db_path, key), person.db_path)
    assert person.folder.stat().st_mode & 0o077 == 0
    assert all(f.stat().st_mode & 0o077 == 0 for f in person.folder.iterdir())


@pytest.mark.parametrize("name", ["", "   ", "x" * 31, "../etc", "a<b"])
def test_bad_names(people, name):
    with pytest.raises(VaultError):
        people.create(name, GOOD)


def test_names_are_unique(people):
    people.create("Sam", GOOD)
    with pytest.raises(VaultError):
        people.create(" SAM ", GOOD)


def test_a_damaged_login_does_not_block_the_others(people):
    people.create("Sam", GOOD)
    jo, _ = people.create("Jo", GOOD)
    jo.vault_path.write_text("{")
    assert [p.name for p in people.all()] == ["Sam"]


def test_a_tampered_file_cannot_ask_for_all_the_memory(people):
    person, _ = people.create("Sam", GOOD)
    info = json.loads(person.vault_path.read_text())
    info["locks"]["password"]["n"] = 2**30
    person.vault_path.write_text(json.dumps(info))
    with pytest.raises(WrongSecret):
        people.by_name("Sam").unlock(GOOD)
