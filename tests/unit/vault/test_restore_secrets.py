"""`vault.restore_secrets`: a backup's secrets back under their profiles' ids, asked by the
backup module, as its restore does."""

from __future__ import annotations

from dataclasses import replace

import pytest

from toft import modules
from toft.contracts import Status
from toft.testing import MemorySecrets, add_profile

from .conftest import (
    PASSPHRASE,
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

OP = "vault.restore_secrets"


class AsBackup(Ask):
    """The asker, in the backup module."""

    name = "backup.call"
    module = "backup"


@pytest.fixture(autouse=True)
def _backup_asks(monkeypatch) -> None:
    listed = tuple(
        replace(m, handlers=(*m.handlers, AsBackup)) if m.name == "backup" else m
        for m in modules.MODULES
    )
    monkeypatch.setattr(modules, "MODULES", listed)


@pytest.fixture
def secrets() -> MemorySecrets:
    return MemorySecrets()


@pytest.fixture
def s(secrets):
    with session(secrets=secrets) as opened:
        yield opened


def restore(s, blob, passphrase=PASSPHRASE, **args):
    args = {"passphrase": passphrase, **args}
    return s.dispatch("backup.call", blob, op=OP, args=args)


@pytest.fixture
def blob(s) -> bytes:
    three_profiles(s)
    return s.dispatch("backup.call", op="vault.export", args={"passphrase": PASSPHRASE}).value


def test_each_secret_goes_back_under_its_own_id(s, secrets, blob):
    before = dict(secrets.entries)
    secrets.entries.clear()
    report = ok(restore(s, blob))
    assert secrets.entries == before and before  # the same ids, and only those
    assert (report["restored"], report["no_profile"]) == (["erp"], [])
    assert report["without_secret"] == [] and report["dry_run"] is False


def test_a_dry_run_opens_the_export_and_writes_nothing(s, secrets, blob):
    secrets.entries.clear()
    report = ok(restore(s, blob, dry_run=True))
    assert secrets.entries == {}
    assert (report["profiles"], report["with_secret"], report["dry_run"]) == (2, ["erp"], True)


@pytest.mark.parametrize("dry_run", [True, False])
def test_another_passphrase_opens_nothing(s, secrets, blob, dry_run):
    secrets.entries.clear()
    failed(restore(s, blob, "another one", dry_run=dry_run), "EXPORT_NOT_DECRYPTED")
    assert secrets.entries == {}


def test_an_entry_no_active_profile_has_is_named_and_written_nowhere(s, secrets, blob):
    ok(s.dispatch("vault.archive", name="erp"))  # it has a new id when it is added again
    add_profile(s, "erp", "echo", secret="another")
    kept = dict(secrets.entries)
    result = restore(s, blob)
    assert result.report["no_profile"] == ["erp"] and result.report["restored"] == []
    assert [w.code for w in result.warnings] == []  # the stand-in passes no warnings on
    assert secrets.entries == kept


def test_a_profile_left_without_its_secret_is_named(s, secrets, blob):
    add_profile(s, "since", "echo", secret="made after the backup")
    secrets.entries.clear()
    report = ok(restore(s, blob))
    assert (report["restored"], report["without_secret"]) == (["erp"], ["since"])


def test_a_store_that_works_no_more_is_said_before_and_stops_no_other(s, blob):
    with session("t", secrets=RefusingSecrets("set")) as locked:
        result = locked.dispatch("backup.call", blob, op=OP, args={"passphrase": PASSPHRASE})
        assert result.status is Status.SUCCESS and result.report["restored"] == []


def test_only_the_backup_module_asks_and_no_run_keeps_a_secret(s, blob):
    failed(ask(s, OP, blob, passphrase=PASSPHRASE), "NOT_FOR_CALLER")
    failed(s.dispatch(OP, blob, passphrase=PASSPHRASE), "CHILD_ONLY")
    failed(restore(s, None), "INVALID_PARAMS")
    ok(restore(s, blob))
    kept = run_rows(s)
    assert SECRET not in kept and PASSPHRASE not in kept and "TFTVAULT" not in kept
