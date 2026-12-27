"""`vault.secrets_here`: which profiles have their secret in the OS keyring, asked by the backup
module: of a level that a restore put back without its secrets, and of a backup before that."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from toft import modules
from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Outcome
from toft.testing import MemorySecrets, add_profile

from .conftest import (
    SECRET,
    Ask,
    RefusingSecrets,
    ask,
    failed,
    ok,
    run_rows,
    session,
    three_profiles,
)

OP = "vault.secrets_here"


class AsBackup(Ask):
    """The asker, in the backup module, that says what the vault warned of too."""

    name = "backup.call"
    module = "backup"

    def on_handle(self, request):
        got = self.context.dispatch(request.params.op, request.value, **request.params.args)
        return Outcome(report=dict(got.report), warnings=got.warnings)


@pytest.fixture(autouse=True)
def _backup_asks(monkeypatch) -> None:
    listed = tuple(
        replace(m, handlers=(*m.handlers, AsBackup)) if m.name == "backup" else m
        for m in modules.MODULES
    )
    monkeypatch.setattr(modules, "MODULES", listed)


class Watched(MemorySecrets):
    """What is asked of the store, and that nothing is written to it."""

    def __init__(self) -> None:
        super().__init__()
        self.asked: list[str] = []

    def get(self, service, key):
        self.asked.append(key)
        return super().get(service, key)


@pytest.fixture
def secrets() -> Watched:
    return Watched()


@pytest.fixture
def s(secrets):
    with session(secrets=secrets) as opened:
        three_profiles(opened)
        add_profile(opened, "mail", "echo", secret="mail-secret")
        yield opened


def look(s, catalog=None):
    return s.dispatch("backup.call", catalog, op=OP)


def held(s) -> bytes:
    """The vault's catalog as a backup has it."""
    path = s.context.catalog_path("vault")
    with closing(sqlite3.connect(path)) as con:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path.read_bytes()


def ids(s) -> dict[str, str]:
    with closing(sqlite3.connect(s.context.catalog_path("vault"))) as con:
        return dict(con.execute("SELECT name, id FROM profiles WHERE archived_at IS NULL"))


def drop(secrets, profile_id: str) -> None:
    del secrets.entries[("toft/t", profile_id)]


def test_the_levels_profiles_are_told_apart(s, secrets):
    """`plain` never had a secret, and `old` is archived: nobody waits for theirs."""
    drop(secrets, ids(s)["mail"])
    report = ok(look(s))
    assert report == {
        "here": ["erp"],
        "lacks": {"mail": "toft vault edit mail --secret -"},
        "untold": [],
    }


def test_a_backups_catalog_is_asked_for_by_its_ids_and_not_by_its_names(s, secrets):
    """The level has another `erp` by now, with another secret."""
    backup, was = held(s), ids(s)
    ok(s.dispatch("vault.archive", name="erp"))
    add_profile(s, "erp", "echo", secret="the new one's")
    secrets.asked.clear()
    entries = dict(secrets.entries)
    report = ok(look(s, backup))
    assert (report["here"], list(report["lacks"])) == (["mail"], ["erp"])
    assert sorted(secrets.asked) == sorted([was["erp"], was["mail"]])
    assert secrets.entries == entries
    assert ok(look(s))["here"] == ["erp", "mail"]  # the level's own


def test_no_value_is_in_the_answer_or_in_a_run(s, secrets):
    result = look(s)
    ok(result)
    assert SECRET not in repr(result) + str(result.to_dict()) + run_rows(s)


def test_a_locked_keyring_is_asked_once_and_the_profiles_are_untold(s):
    class Locked(RefusingSecrets):
        asked = 0

        def get(self, service, key):
            self.asked += 1
            return super().get(service, key)

    locked = Locked("get")
    with session("t", secrets=locked) as other:
        result = look(other)
    assert result.status is Status.SUCCESS
    assert result.report == {"here": [], "lacks": {}, "untold": ["erp", "mail"]}
    (warned,) = result.warnings
    assert warned.code == "KEYRING_UNAVAILABLE" and warned.hint
    assert locked.asked == 1  # each time may ask its owner for a password


def test_a_secret_that_was_read_is_in_no_run_whatever_the_keyring_says_next(s, secrets):
    class Talkative(MemorySecrets):
        last = ""

        def get(self, service, key):
            if self.last:
                why = f"no entry after {self.last}"
                raise HandlerError(ErrorCategory.RESOURCE, "KEYRING_UNAVAILABLE", why, "Unlock it.")
            self.last = secrets.get(service, key)
            return self.last

    with session("t", secrets=Talkative()) as other:
        (warned,) = look(other).warnings
        kept = run_rows(other)
    assert SECRET in warned.message  # as this keyring has it
    assert "no entry after" in kept and SECRET not in kept


def test_a_store_that_keeps_nothing_has_none_of_them(s):
    class Unusable(MemorySecrets):
        def unusable(self):
            return "the OS keyring's backend keeps no secret"

        def get(self, service, key):
            raise AssertionError("asked for a secret it can't have")

    with session("t", secrets=Unusable()) as other:
        result = look(other)
    assert list(ok(result)["lacks"]) == ["erp", "mail"]
    (warned,) = result.warnings
    assert warned.code == "SECRET_STORE_UNUSABLE" and "toft vault doctor" in warned.hint


def test_a_level_with_no_logins_asks_the_store_nothing():
    class Untouched(MemorySecrets):
        def unusable(self):
            raise AssertionError("nobody has a secret")

    with session("t", secrets=Untouched()) as bare:
        add_profile(bare, "plain", "echo")
        assert ok(look(bare)) == {"here": [], "lacks": {}, "untold": []}


def test_only_the_backup_module_asks(s):
    failed(ask(s, OP), "NOT_FOR_CALLER")
    failed(s.dispatch(OP), "CHILD_ONLY")
    failed(look(s, "text"), "INVALID_PARAMS")
