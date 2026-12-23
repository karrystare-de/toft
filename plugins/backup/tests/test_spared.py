"""What `prune` and `delete` leave though it is old, or named: a backup that a restore still needs,
one that is being made, and one whose date can't be right."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from toft.contracts import Status
from toft.core import level_copy
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.level_backup import Level
from toft.testing import MemorySecrets, add_profile

from .conftest import SECRET, back_up, failed, level, ok, place, restore, session, tree
from .test_list_prune import dated, names, s  # noqa: F401 - the fixture: it keeps the last two


def prune(s, **params):  # noqa: F811
    result = s.dispatch("backup.prune", **params)
    return result, {one["name"]: one["why"] for one in result.report["spared"]}


def snapshot() -> dict[str, dict[str, bytes]]:
    return {"backups": tree(place()), "level": tree(level() / "replaced")}


@pytest.fixture
def old(s) -> str:  # noqa: F811
    """The oldest of four backups, which prune would delete with the one before it."""
    add_profile(s, "erp", "echo", secret=SECRET)
    newest = back_up(s)
    dated(newest, 9), dated(newest, 5)
    return dated(newest, 3)


# -- a restore that is not through -----------------------------------------------------------------


@pytest.fixture
def unfinished(s, old, monkeypatch) -> str:  # noqa: F811
    """`old`, whose restore could not put its secret back."""

    def refuse(self, service, key, value):
        raise HandlerError(ErrorCategory.EXTERNAL, "SECRET_STORE_FAILED", "it is locked", "Unlock")

    with monkeypatch.context() as locked:
        locked.setattr(MemorySecrets, "set", refuse)
        s.dispatch("vault.archive", name="erp")
        assert restore(s, old).status is Status.PARTIAL
    return old


def test_the_backup_that_ends_a_restore_is_kept_until_it_did(s, unfinished):  # noqa: F811
    before = snapshot()
    planned, spared = prune(s, dry_run=True)
    assert "restore" in spared[unfinished] and snapshot() == before
    done, spared = prune(s)
    assert done.status is Status.SUCCESS and set(spared) == {unfinished}
    assert done.report["backups"] == planned.report["backups"] and done.report["deleted"] == 1
    (warning,) = [w for w in done.warnings if w.code == "BACKUP_SPARED"]
    assert unfinished in warning.message and warning.hint
    error = failed(s.dispatch("backup.delete", name=unfinished), "BACKUP_NEEDED")
    assert f"toft backup restore {unfinished}" in error.hint
    failed(s.dispatch("backup.delete", name=unfinished, dry_run=True), "BACKUP_NEEDED")
    ok(restore(s, unfinished))  # what the hint says
    assert prune(s)[1] == {} and unfinished not in names(s)


# -- while something works with it -----------------------------------------------------------------


@pytest.fixture
def during(monkeypatch, secrets):
    """`during(holder, name, act, when)`: `act(session)` in another session, once, right before a
    call of `holder.name` whose arguments `when` picks. What it gave comes in the list."""

    def begin(holder, name, act, when=lambda *_: True) -> list:
        real, got = getattr(holder, name), []

        def hooked(*args, **kwargs):
            if not got and when(*args):
                got.append(None)
                with session(secrets=secrets) as other:
                    got[0] = act(other)
            return real(*args, **kwargs)

        monkeypatch.setattr(holder, name, hooked)
        return got

    return begin


def test_a_backup_that_is_being_restored_is_not_deleted(s, old, during):  # noqa: F811
    from toft_backup.configs import BackupConfig

    def act(_):
        with session(backup=BackupConfig(keep_last=2)) as other:
            deleted = other.dispatch("backup.delete", name=old)
            return deleted, prune(other, dry_run=True), prune(other)

    got = during(Level, "stage", act)
    ok(restore(s, old))
    ((deleted, (_, planned), (done, spared)),) = got
    assert "restore" in failed(deleted, "BACKUP_IN_USE").message
    assert set(planned) == set(spared) == {old} and done.report["deleted"] == 1
    ok(s.dispatch("backup.delete", name=old))  # now it can go
    assert [p.name for p in place().glob(".*")] == []


def test_a_level_that_is_read_through_is_not_deleted(s, old, during):  # noqa: F811
    """The one a restore just set aside: its restore is what undoes this one."""

    def act(other):
        (aside,) = [
            b["name"] for b in ok(other.dispatch("backup.list"))["backups"] if b["replaced"]
        ]
        return other.dispatch("backup.delete", name=aside)

    got = during(level_copy.Copying, "round", act, when=lambda copying: copying._target is None)
    aside = ok(restore(s, old))["replaced_level"]
    failed(got[0], "BACKUP_IN_USE")
    ok(restore(s, aside))
    assert [p.name for p in (level() / "replaced").glob(".*")] == []


def test_a_backup_that_is_being_made_is_named(s, during):  # noqa: F811
    first = back_up(s)

    def act(other):
        (making,) = place().glob(".making-*[0-9]")
        name = making.name.removeprefix(".making-")
        before = set(place().rglob("*"))  # by name: its lock can't be read
        planned, done = prune(other, dry_run=True)[1], prune(other)[1]
        assert set(place().rglob("*")) == before
        return name, planned, done, other.dispatch("backup.delete", name=name)

    got = during(level_copy.Copying, "round", act)
    second = back_up(s)
    ((name, planned, done, deleted),) = got
    assert name == second and planned == done and "made" in done[name]
    assert "made" in failed(deleted, "BACKUP_IN_USE").message
    assert set(names(s)) == {first, second}


def test_a_lock_that_a_dead_process_left_holds_nothing(s, old):  # noqa: F811
    left = place() / f".using-{old}.lock"
    left.write_bytes(b"")
    before = snapshot()
    assert prune(s, dry_run=True)[1] == {} and snapshot() == before
    assert prune(s)[1] == {} and not left.exists() and old not in names(s)


# -- a clock that was wrong ------------------------------------------------------------------------


def test_backups_of_a_wrong_clock_push_none_out_and_stay(s):  # noqa: F811
    """Ten made in 2031, and then one with the clock put right: that one is the newest."""
    before = back_up(s)
    then = {"made_at": "2031-01-01T08:05:00.000+00:00"}
    wrong = [dated(before, day, **then) for day in (1, 2, 3)]
    older, oldest = dated(before, 9), dated(before, 8)
    made = back_up(s)
    planned, _ = prune(s, dry_run=True)
    done, spared = prune(s)
    assert planned.report["kept"] == done.report["kept"] == [made, before]
    assert [b["name"] for b in done.report["backups"]] == [older, oldest]
    assert set(spared) == set(wrong) and "2031" in spared[wrong[0]]
    assert set(names(s)) == {made, before, *wrong}
    ok(s.dispatch("backup.delete", name=wrong[0]))  # and one that is named goes


def test_a_wrong_date_is_said_as_the_backup_s_name_says_it(s, monkeypatch):  # noqa: F811
    """In local time: late in the evening of UTC it is another day in Asia."""
    with monkeypatch.context() as wrong:
        then = datetime(2031, 1, 1, 20, 30, tzinfo=UTC)
        wrong.setattr("toft_backup.handlers.now", lambda: then)
        name = back_up(s)
    day, at = name.removeprefix("t-").split("T")
    _, spared = prune(s)
    assert spared == {name: f"it is dated {day} {at[:2]}:{at[2:]}, which is still to come"}


def test_a_clock_that_is_wrong_now_deletes_nothing(s, monkeypatch):  # noqa: F811
    first = back_up(s)
    others = [dated(first, day) for day in (9, 5, 3)]
    monkeypatch.setattr("toft_backup.handlers.now", lambda: datetime(1999, 1, 1, tzinfo=UTC))
    done, spared = prune(s)
    assert done.report["deleted"] == 0 and set(spared) == {first, *others}
