"""A restore that leaves the secrets out, for a passphrase that is lost: everything else comes back,
no secret is copied, written over or deleted, and the way back to the level as it was is there."""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing

import pytest

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import describe
from toft.dispatch import asked_first
from toft.session import operations
from toft.testing import MemorySecrets, add_profile
from toft.vault.restoring import NoteSecrets
from toft_backup import restoring
from toft_backup.params import RestoreParams

from .conftest import (
    PASSPHRASE,
    SECRET,
    back_up,
    failed,
    level,
    ok,
    place,
    restore,
    session,
    tree,
    write,
)
from .test_places import lacking  # noqa: F401 a fixture
from .test_restore import snapshot, unchanged
from .test_settings import set_words, words

NEWER = "N3WER-SECRET-MARKER-41ac"
WAY = "--without-secrets"
X = "SECRETS_NOT_SET_ASIDE"


class Watched(MemorySecrets):
    """A keyring that says what was done to it."""

    def __init__(self) -> None:
        super().__init__()
        self.done: list[str] = []

    def get(self, service, key):
        self.done.append("get")
        return super().get(service, key)

    def set(self, service, key, value):
        self.done.append("set")
        super().set(service, key, value)

    def delete(self, service, key):
        self.done.append("delete")
        super().delete(service, key)


@pytest.fixture
def secrets() -> Watched:
    return Watched()


@pytest.fixture
def name(filled, secrets) -> str:
    """A backup of a level with two logins and a profile that needs no secret, changed since."""
    add_profile(filled, "crm", "echo", secret="the crm's")
    add_profile(filled, "open", "echo")
    made = back_up(filled)
    ok(filled.dispatch("lookups.set", name="currency", data="USD"))
    write("files/raw/new.txt", b"new")
    secrets.done.clear()
    return made


def without(s, name: str, **params):
    return s.dispatch("backup.restore", name=name, without_secrets=True, **params)


def entry(s, secrets, profile: str) -> tuple[str, str]:
    """Where the keyring has a profile's secret."""
    with closing(sqlite3.connect(level() / "catalogs/vault.sqlite")) as con:
        (found,) = con.execute(
            "SELECT id FROM profiles WHERE name = ? AND archived_at IS NULL", (profile,)
        )
    return ("toft/t", found[0])


def warned(result, code: str):
    (found,) = [w for w in result.warnings if w.code == code]
    return found


def works(s, profile: str) -> bool:
    """Whether a call finds the profile's secret."""
    said = ok(s.dispatch("vault.doctor"))
    lost = [f["profile"] for f in said["findings"] if f["code"] == "SECRET_UNAVAILABLE"]
    return profile not in lost and profile not in str(said["notes"])


# -- what comes back -------------------------------------------------------------------------------


def test_everything_but_the_secrets_comes_back_and_no_passphrase_is_asked_for(
    filled, name, secrets
):
    kept = dict(secrets.entries)
    done = without(filled, name)
    report = ok(done)
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
    assert tree(level() / "files") == {"raw/one.txt": b"one", "raw/deep/two.txt": b"two"}
    assert secrets.entries == kept and set(secrets.done) == {"get"}
    assert (report["secrets"], report["without_secrets"]) == (0, True)
    assert report["secrets_here"] == ["crm", "erp"]
    assert (report["without_secret"], report["set_secret"]) == ([], [])
    assert "NEEDS_SECRET" not in [w.code for w in done.warnings]


def test_the_settings_come_back_too_and_nothing_is_left_to_do(filled, name):
    set_words(filled, "ORA7")
    ok(without(filled, name))
    assert words(filled) == [] and filled.dispatch("backup.doctor").warnings == ()
    ok(filled.dispatch("backup.delete", name=name))  # it is in no restore's way any more


def test_the_profiles_that_need_their_secret_again_are_named_each_with_its_command(
    filled, name, secrets
):
    """This computer has the one's secret, and lost the other's."""
    del secrets.entries[entry(filled, secrets, "crm")]
    done = without(filled, name)
    report = ok(done)
    assert (report["secrets_here"], report["without_secret"]) == (["erp"], ["crm"])
    assert report["set_secret"] == [{"profile": "crm", "command": "toft vault edit crm --secret -"}]
    said = warned(done, "NEEDS_SECRET")
    assert "crm" in said.message and "erp" not in said.message
    assert "toft vault edit crm --secret -" in said.hint
    # and once the passphrase is found
    assert f"toft backup take-secret {name}" in said.hint


def test_a_newer_secret_on_this_computer_is_the_one_that_stays(filled, name, secrets):
    ok(filled.dispatch("vault.edit", name="erp", secret=NEWER))
    ok(without(filled, name))
    assert secrets.entries[entry(filled, secrets, "erp")] == NEWER


def test_on_another_computer_every_login_needs_its_secret(filled, name, secrets):
    secrets.entries.clear()
    report = ok(without(filled, name))
    assert (report["secrets_here"], report["without_secret"]) == ([], ["crm", "erp"])
    assert secrets.entries == {}


def said_of(s, profile: str) -> tuple[bool, str]:
    """What the vault lists of a profile's secret, and the word its page and Start here have."""
    [listed] = [p for p in ok(s.dispatch("vault.list"))["profiles"] if p["name"] == profile]
    [shown] = [p for p in ok(s.dispatch("vault.overview"))["profiles"] if p["name"] == profile]
    return listed["has_secret"], shown["secret"]


def test_a_login_without_its_secret_does_not_look_ready_anywhere(filled, name, secrets):
    del secrets.entries[entry(filled, secrets, "crm")]
    without(filled, name, dry_run=True)
    assert said_of(filled, "crm") == (True, "set")  # a dry run changes nothing
    ok(without(filled, name))
    assert said_of(filled, "crm") == (False, "not_set")
    assert said_of(filled, "erp") == (True, "set")
    assert "crm" in str(ok(filled.dispatch("vault.doctor"))["notes"])
    ok(take(filled, name))
    assert said_of(filled, "crm") == (True, "set")
    assert "crm" not in str(ok(filled.dispatch("vault.doctor"))["notes"])


def test_a_stop_while_the_keyring_asks_loses_no_answer(filled, name, secrets, monkeypatch):
    """The restore is through by then, and whoever stopped the look is told what came of it."""

    def stopped(self, service, key):
        raise KeyboardInterrupt

    with monkeypatch.context() as asks:
        asks.setattr(Watched, "get", stopped)
        done = without(filled, name)
        with pytest.raises(KeyboardInterrupt):  # nothing is done yet
            without(filled, name, dry_run=True)
    report = ok(done)
    assert report["replaced_level"] and report["secrets_untold"] == ["crm", "erp"]
    assert (report["secrets_here"], report["without_secret"]) == ([], [])
    said = warned(done, "KEYRING_NOT_ASKED")
    assert "crm, erp" in said.message and "toft vault doctor" in said.hint
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
    assert said_of(filled, "crm") == (True, "set")


def test_a_computer_without_a_keyring_restores_all_the_same(filled, name):
    """Where the secrets are to come back it is refused, as nothing would keep them."""

    class Unusable(MemorySecrets):
        def unusable(self):
            return "the OS keyring's backend keeps no secret"

        def get(self, service, key):
            return None

    with session(secrets=Unusable()) as there:
        filled.close()
        assert WAY in failed(restore(there, name), "SECRET_STORE_UNUSABLE").hint
        done = without(there, name)
        assert ok(done)["without_secret"] == ["crm", "erp"]
        assert "toft vault doctor" in warned(done, "SECRET_STORE_UNUSABLE").hint


def locked(*_):
    raise HandlerError(ErrorCategory.RESOURCE, "KEYRING_UNAVAILABLE", "it is locked", "Unlock")


def test_a_locked_keyring_stops_nothing(filled, name, secrets, monkeypatch):
    with monkeypatch.context() as now:
        now.setattr(Watched, "get", locked)
        done = without(filled, name)
    report = ok(done)
    assert report["secrets_untold"] == ["crm", "erp"] and report["without_secret"] == []
    said = warned(done, "KEYRING_UNAVAILABLE")
    assert "crm, erp" in said.message and "toft vault doctor" in said.hint
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
    assert works(filled, "erp")


def test_a_vault_that_is_busy_at_the_last_look_is_told_and_the_level_is_restored(
    filled, name, monkeypatch
):
    def busy(*_):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is locked", "Again.")

    monkeypatch.setattr(NoteSecrets, "with_secret", busy)
    done = without(filled, name)
    assert ok(done)["without_secret"] == [] and warned(done, "CATALOG_BUSY")
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"


def test_of_many_logins_the_first_three_commands_are_said(filled, name, secrets):
    for n in range(2):
        add_profile(filled, f"more{n}", "echo", secret="one more")
    name = back_up(filled)
    secrets.entries.clear()
    said = warned(without(filled, name), "NEEDS_SECRET")
    assert said.hint.count("toft vault edit ") == 3 and "(and so on)" in said.hint
    assert all(one in str(said) for one in ("crm", "erp", "more0", "more1"))


def test_secrets_that_are_damaged_in_the_backup_stop_nothing(filled, name):
    (place() / name / "secrets.tftvault").write_bytes(b"nonsense")
    assert WAY in failed(restore(filled, name), "BACKUP_DAMAGED").hint
    ok(without(filled, name))


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_backup_of_which_the_secrets_alone_are_gone_is_not_restored_as_if_it_had_them(
    filled, name, secrets, dry_run
):
    (place() / name / "secrets.tftvault").unlink()
    before = snapshot()
    error = failed(restore(filled, name, dry_run=dry_run), "BACKUP_DAMAGED")
    assert "secrets.tftvault" in error.message
    assert f"toft backup restore {name} {WAY}" in error.hint  # what still can be had
    unchanged(before)
    assert secrets.done == []


def test_a_backup_of_which_the_secrets_alone_are_gone_is_restored_without_them(filled, name):
    (place() / name / "secrets.tftvault").unlink()
    (listed,) = ok(filled.dispatch("backup.list"))["backups"]
    assert (listed["whole"], listed["gone"]) == (False, "secrets.tftvault")
    assert ok(without(filled, name, dry_run=True))["secrets_here"] == ["crm", "erp"]
    done = without(filled, name)
    assert ok(done)["without_secrets"] is True and done.status is Status.SUCCESS
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"


def test_no_secret_and_no_name_of_one_is_in_history(filled, name, secrets):
    done = without(filled, name)
    ok(done)
    kept = ok(filled.dispatch("runs.show", run_id=done.run_id))["result"]["report"]
    assert (kept["secrets"], kept["without_secrets"]) == (0, True)
    data = b"".join(p.read_bytes() for p in (level() / "catalogs").glob("runs.sqlite*"))
    for text in (SECRET, "the crm's"):
        assert text.encode() not in data and text not in str(done) + json.dumps(done.to_dict())


def test_settings_that_could_not_be_put_back_are_all_that_it_waits_for(filled, name, monkeypatch):
    """Whoever does it again is not asked for a passphrase, and one whose backup is gone since is
    told of the settings alone."""
    refused = Issue("CATALOG_BUSY", "the tenant list is locked", "Try again.")

    def fails(self, checked):
        return (), restoring._again([refused], checked)

    monkeypatch.setattr(restoring.Restore, "put_settings_back", fails)
    done = without(filled, name)
    assert done.status is Status.PARTIAL
    (error,) = done.errors
    assert f"to put the settings back too: toft backup restore {name} {WAY}" in error.hint
    (left,) = filled.dispatch("backup.doctor").warnings
    assert left.code == "RESTORE_UNFINISHED" and "secret" not in left.message
    needed = failed(filled.dispatch("backup.delete", name=name), "BACKUP_NEEDED")
    assert "put its settings back" in needed.message
    shutil.rmtree(place() / name)
    (left, _) = filled.dispatch("backup.doctor").warnings
    assert "toft tenant settings t" in left.hint and "vault" not in left.hint


# -- it is asked for, never a fallback ------------------------------------------------------------


def test_who_is_asked_before_it_runs_reads_what_does_not_come_back():
    [info] = [one for one in operations() if one.name == "backup.restore"]

    def question(**params) -> str:
        return " ".join(asked_first(info, RestoreParams(**params)))

    plain = question(name="n", passphrase=PASSPHRASE)
    assert "kept" in plain and "passwords" not in plain
    without = question(name="n", without_secrets=True)
    assert "passwords and keys do not come back" in without
    assert "secrets" not in without  # and nothing beside it says that they do
    assert question(name="n", without_secrets=True, dry_run=True) == ""


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_passphrase_and_no_secrets_is_a_contradiction(filled, name, secrets, dry_run):
    before = snapshot()
    error = failed(restore(filled, name, without_secrets=True, dry_run=dry_run), "INVALID_PARAMS")
    assert "not both" in error.message and PASSPHRASE not in str(error)
    unchanged(before)
    assert secrets.done == []


def test_a_missing_or_wrong_passphrase_changes_nothing_and_says_the_other_way(
    filled, name, secrets
):
    before, kept = snapshot(), dict(secrets.entries)
    for error in (
        failed(filled.dispatch("backup.restore", name=name), "PASSPHRASE_REQUIRED"),
        failed(restore(filled, name, ""), "PASSPHRASE_REQUIRED"),
        failed(restore(filled, name, "WRONG"), "EXPORT_NOT_DECRYPTED"),
        failed(restore(filled, name, "WRONG", dry_run=True), "EXPORT_NOT_DECRYPTED"),
    ):
        assert f"toft backup restore {name} {WAY}" in error.hint
        assert "set again" in error.hint  # what it costs
    ok(restore(filled, name, "", dry_run=True))  # it needs none
    unchanged(before)
    assert secrets.entries == kept


# -- the way back ----------------------------------------------------------------------------------


def test_going_back_has_every_login_work_again(filled, name, secrets):
    """The level as it was has a login more, and a newer secret of another."""
    ok(filled.dispatch("vault.edit", name="erp", secret=NEWER))
    add_profile(filled, "since", "echo", secret="made since")
    kept, before = dict(secrets.entries), snapshot()
    done = without(filled, name)
    aside = ok(done)["replaced_level"]
    left = warned(done, "SECRETS_NOT_SET_ASIDE")
    assert "OS keyring" in left.hint and "no passphrase" in left.hint
    assert not (level() / "replaced" / aside / "secrets.tftvault").exists()
    listed = {b["name"]: b for b in ok(filled.dispatch("backup.list"))["backups"]}
    assert (listed[aside]["secrets"], listed[aside]["needs_passphrase"]) == (0, False)
    assert listed[name]["needs_passphrase"] is True

    back = filled.dispatch("backup.restore", name=aside)  # nothing to open: nothing to give
    assert ok(back)["secrets_here"] == ["crm", "erp", "since"]
    assert secrets.entries == kept and snapshot() == before
    assert all(works(filled, one) for one in ("crm", "erp", "since"))


def test_going_back_says_which_logins_may_have_an_older_secret(filled, name, secrets):
    """A restore with the passphrase put the backup's older secret into the keyring meanwhile. The
    level that goes back has no copy of its own, and the one which that restore set aside has."""
    ok(filled.dispatch("vault.edit", name="erp", secret=NEWER))
    add_profile(filled, "hr", "echo", secret="in no backup")
    first = ok(without(filled, name))["replaced_level"]
    assert "until" in warned(filled.dispatch("backup.restore", name=first, dry_run=True), X).hint
    add_profile(filled, "later", "echo", secret="of the level between")
    second = ok(restore(filled, name))["replaced_level"]
    third = ok(restore(filled, name))["replaced_level"]
    for dry_run in (True, False):
        done = filled.dispatch("backup.restore", name=first, dry_run=dry_run)
        said = warned(done, "SECRET_MAY_BE_OLDER")
        assert f"toft backup take-secret {second} erp" in said.hint and third not in str(said)
        assert "crm, erp" in said.message  # no more is known: nothing of a secret is kept
        assert "hr" not in said.message and "later" not in said.message
        assert "toft vault test" in said.hint
    ok(filled.dispatch("backup.take_secret", name=second, profile="erp", passphrase=PASSPHRASE))
    assert secrets.entries[entry(filled, secrets, "erp")] == NEWER


@pytest.mark.parametrize("why", ["locked", "gone"])
def test_so_may_those_whose_secret_is_not_told_or_not_there(
    filled, name, secrets, monkeypatch, why
):
    """The one from before that restore is in the level it set aside, whatever the keyring says."""
    first = ok(without(filled, name))["replaced_level"]
    ok(restore(filled, name))
    if why == "gone":
        secrets.entries.clear()
    with monkeypatch.context() as now:
        if why == "locked":
            now.setattr(Watched, "get", locked)
        for dry_run in (True, False):
            done = filled.dispatch("backup.restore", name=first, dry_run=dry_run)
            assert "crm, erp" in warned(done, "SECRET_MAY_BE_OLDER").message


def test_going_back_is_quiet_when_nothing_put_a_secret_into_the_keyring_since(
    filled, name, secrets
):
    ok(restore(filled, name))  # before it: what the level has now is what it was set aside with
    first = ok(without(filled, name))["replaced_level"]
    ok(without(filled, name))
    back_up(filled)
    for dry_run in (True, False):
        done = filled.dispatch("backup.restore", name=first, dry_run=dry_run)
        assert "SECRET_MAY_BE_OLDER" not in [w.code for w in done.warnings]


def test_a_backup_with_its_own_secrets_is_not_told_of_another_s(filled, name):
    ok(restore(filled, name))
    done = without(filled, name)
    assert "SECRET_MAY_BE_OLDER" not in [w.code for w in done.warnings]


def test_a_passphrase_typed_on_the_way_back_is_not_used(filled, name, secrets):
    """Nothing in that level tells whether it is the right one, and a copy of today's secrets that
    a slip of the hand locks for good is worse than none: this restore writes over none of them."""
    aside = ok(without(filled, name))["replaced_level"]
    planned = restore(filled, aside, "a sl1p", dry_run=True)
    kept = dict(secrets.entries)
    ok(restore(filled, aside, "", dry_run=True))
    secrets.done.clear()
    done = restore(filled, aside, "a sl1p")
    again = ok(done)["replaced_level"]
    assert [w.code for w in planned.warnings] == [w.code for w in done.warnings]
    assert warned(done, "SECRETS_NOT_SET_ASIDE")
    assert not (level() / "replaced" / again / "secrets.tftvault").exists()
    assert secrets.entries == kept and secrets.done == ["get", "get"]  # to see that each is there


def test_the_passphrase_s_own_words_say_who_needs_none():
    [asked] = [f for f in describe(RestoreParams) if f.name == "passphrase"]
    assert "set aside without its secrets has none" in asked.help


def test_a_login_that_lost_its_secret_since_is_named_on_the_way_back(filled, name, secrets):
    """To archive a profile deletes its secret, and the level as it was has the same one."""
    aside = ok(without(filled, name))["replaced_level"]
    ok(filled.dispatch("vault.archive", name="erp"))
    for dry_run in (True, False):
        done = filled.dispatch("backup.restore", name=aside, dry_run=dry_run)
        assert ok(done)["without_secret"] == ["erp"] and ok(done)["secrets_here"] == ["crm"]
        # there is no copy in it to take one from
        assert "take-secret" not in warned(done, "NEEDS_SECRET").hint


def test_a_level_without_logins_has_nothing_to_say_of_them(s):
    name = back_up(s)
    done = without(s, name)
    assert ok(done)["secrets_here"] == [] and done.warnings == ()


def test_a_vault_that_cannot_be_read_is_no_reason_to_stop(filled, name, secrets):
    for path in level().glob("catalogs/vault.sqlite*"):
        path.unlink()
    write("catalogs/vault.sqlite", b"no catalog at all" * 400)
    done = without(filled, name)
    assert ok(done)["secrets_here"] == ["crm", "erp"]
    assert "can't be read" in warned(done, "SECRETS_NOT_SET_ASIDE").message


# -- a dry run says the same ----------------------------------------------------------------------

OF_THE_WAY = ("without_secrets", "secrets_here", "without_secret", "set_secret", "secrets_untold")


def test_a_dry_run_says_beforehand_what_the_restore_says(filled, name, secrets):
    """By the ids of the backup's profiles: the level's own `erp` is another one by now."""
    ok(filled.dispatch("vault.archive", name="erp"))
    add_profile(filled, "erp", "echo", secret="of another erp")
    before, kept = snapshot(), dict(secrets.entries)
    secrets.done.clear()
    planned = without(filled, name, dry_run=True)
    unchanged(before)
    assert secrets.entries == kept and set(secrets.done) == {"get"}
    done = without(filled, name)
    assert ok(planned)["without_secret"] == ["erp"]
    for key in OF_THE_WAY:
        assert ok(planned)[key] == ok(done)[key], key
    assert [w.code for w in planned.warnings] == [w.code for w in done.warnings]
    assert "replaced_level" not in ok(planned) and ok(planned)["holds"]["secrets"]
    assert ok(planned)["secrets"] == 0  # of those that the backup holds, none comes back


def test_a_dry_run_reads_the_backup_of_an_older_schema(filled, name, monkeypatch):
    """A newer toft has one more column, say: the backup's catalog is brought up to date in memory,
    and neither its file nor its digest changes."""
    from toft.vault.catalog import VaultCatalog

    before = tree(place() / name)
    newer = (*VaultCatalog.MIGRATIONS, "CREATE TABLE later (id TEXT)")
    monkeypatch.setattr(VaultCatalog, "MIGRATIONS", newer)
    planned = without(filled, name, dry_run=True)
    assert ok(planned)["secrets_here"] == ["crm", "erp"]
    assert tree(place() / name) == before
    assert ok(without(filled, name))["secrets_here"] == ["crm", "erp"]


def test_a_damaged_vault_in_the_backup_is_said_by_the_dry_run(filled, name):
    (place() / name / "catalogs/vault.sqlite").write_bytes(b"nonsense" * 100)
    before = snapshot()
    failed(without(filled, name, dry_run=True), "BACKUP_DAMAGED")
    failed(without(filled, name), "BACKUP_DAMAGED")
    unchanged(before)


# -- once the passphrase is found -----------------------------------------------------------------


def take(s, name: str, **params):
    return s.dispatch("backup.take_secret", name=name, passphrase=PASSPHRASE, **params)


def test_all_that_are_missing_can_be_taken_at_once(filled, name, secrets):
    """Over none that is there: it may be the newer one."""
    secrets.entries.clear()
    ok(without(filled, name))
    ok(filled.dispatch("vault.edit", name="erp", secret=NEWER))
    done = take(filled, name)
    report = ok(done)
    assert (report["restored"], report["kept_secrets"]) == (["crm"], ["erp"])
    assert (ok(take(filled, name))["restored"], secrets.done[-1]) == ([], "get")  # it has it now
    assert secrets.entries[entry(filled, secrets, "erp")] == NEWER
    assert secrets.entries[entry(filled, secrets, "crm")] == "the crm's"
    assert f"take-secret {name} erp" in warned(done, "SECRET_KEPT").hint
    ok(take(filled, name, profile="erp"))
    assert secrets.entries[entry(filled, secrets, "erp")] == SECRET


def test_a_dry_run_says_which_would_be_taken_and_which_replaced(filled, name, secrets):
    ok(without(filled, name))
    secrets.entries.pop(entry(filled, secrets, "crm"))
    ok(filled.dispatch("vault.edit", name="erp", secret=NEWER))
    before, profiles = dict(secrets.entries), ok(filled.dispatch("vault.list"))
    looked = take(filled, name, dry_run=True)
    said = ok(looked)
    assert (said["restored"], said["replaced"], said["kept_secrets"]) == (["crm"], [], ["erp"])
    for profile, replaced in (("erp", ["erp"]), ("crm", [])):  # crm's is not there now
        one = ok(take(filled, name, profile=profile, dry_run=True))
        assert (one["dry_run"], one["profile"], one["replaced"]) == (True, profile, replaced)
    failed(take(filled, name, profile="epr", dry_run=True), "SECRET_NOT_IN_BACKUP")
    assert secrets.entries == before and ok(filled.dispatch("vault.list")) == profiles
    done = take(filled, name)
    assert ok(done) == {**said, "dry_run": False}
    assert looked.warnings == done.warnings  # it says of none that it has no secret, as it gets one
    assert ok(take(filled, name, profile="erp"))["replaced"] == ["erp"]
    assert ok(take(filled, name, profile="erp"))["replaced"] == []  # it has the very one now


@pytest.mark.parametrize("one", [{}, {"profile": "crm"}])
def test_a_dry_run_notes_no_secret_of_a_profile_that_had_none(filled, name, secrets, one):
    def noted() -> int:
        with closing(sqlite3.connect(level() / "catalogs/vault.sqlite")) as con, con:
            return con.execute("SELECT has_secret FROM profiles WHERE name = 'crm'").fetchone()[0]

    ok(without(filled, name))
    secrets.entries.pop(entry(filled, secrets, "crm"))
    with closing(sqlite3.connect(level() / "catalogs/vault.sqlite")) as con, con:
        con.execute("UPDATE profiles SET has_secret = 0 WHERE name = 'crm'")
    ok(take(filled, name, dry_run=True, **one))
    assert noted() == 0
    ok(take(filled, name, **one))
    assert noted() == 1


def test_a_secret_whose_profile_is_gone_is_told_for_what_it_is(filled, name, secrets):
    ok(without(filled, name))
    ok(filled.dispatch("vault.archive", name="erp"))
    add_profile(filled, "erp", "echo")  # another one, that only has its name
    done = take(filled, name)
    assert ok(done)["restored"] == []
    said = warned(done, "SECRET_WITHOUT_PROFILE")
    assert "no longer" in said.message and "erp" in said.message and "crm" not in said.message
    assert "while the backup was made" not in str(said) and "toft vault add" in said.hint
    assert SECRET not in secrets.entries.values()


def test_a_keyring_that_refuses_one_has_the_others_all_the_same(filled, name, secrets, monkeypatch):
    """What it said is told, and so is who still has none."""
    crm = entry(filled, secrets, "crm")
    secrets.entries.clear()
    ok(without(filled, name))
    add_profile(filled, "hr", "echo", secret="in no backup")
    del secrets.entries[entry(filled, secrets, "hr")]
    put = Watched.set

    def refuse(self, service, key, value):
        if (service, key) == crm:
            raise HandlerError(ErrorCategory.RESOURCE, "KEYRING_UNAVAILABLE", "locked", "Unlock")
        put(self, service, key, value)

    with monkeypatch.context() as locked:
        locked.setattr(Watched, "set", refuse)
        done = take(filled, name)
    assert done.status is Status.PARTIAL and done.report["restored"] == ["erp"]
    [error] = done.errors
    assert (error.code, "crm" in error.message) == ("KEYRING_UNAVAILABLE", True)
    assert "hr" in warned(done, "NEEDS_SECRET").message
    assert said_of(filled, "crm") == (False, "not_set") and works(filled, "erp")


def test_a_level_that_was_set_aside_without_them_has_none_to_take(filled, name):
    aside = ok(without(filled, name))["replaced_level"]
    error = failed(take(filled, aside), "SECRET_NOT_IN_BACKUP")
    assert "OS keyring" in error.hint


# -- every kind of level ---------------------------------------------------------------------------


def test_a_backup_that_is_not_whole_needs_both_words(filled, lacking):  # noqa: F811
    """Each refusal's command has the words that the call had, so nobody is sent in a circle."""
    call = f"toft backup restore {lacking}"
    plain = failed(filled.dispatch("backup.restore", name=lacking), "BACKUP_NOT_WHOLE")
    assert f"{call} --incomplete." in plain.hint
    given = failed(restore(filled, lacking), "BACKUP_NOT_WHOLE")
    assert f"{call} --incomplete --passphrase -." in given.hint
    asked = filled.dispatch("backup.restore", name=lacking, incomplete=True)
    needs = failed(asked, "PASSPHRASE_REQUIRED")
    assert f"{call} --incomplete --passphrase - " in needs.hint
    assert f"{call} --incomplete --without-secrets." in needs.hint
    wrong = failed(restore(filled, lacking, "WRONG", dry_run=True), "EXPORT_NOT_DECRYPTED")
    assert f"{call} --without-secrets --dry-run." in wrong.hint  # which still changes nothing
    left = failed(without(filled, lacking), "BACKUP_NOT_WHOLE")
    assert f"{call} --incomplete --without-secrets." in left.hint
    done = without(filled, lacking, incomplete=True)
    assert done.status is Status.PARTIAL and done.report["secrets_here"] == ["erp"]


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_backup_that_lost_its_vault_too_is_sent_no_way_that_is_refused(filled, name, dry_run):
    for file in ("secrets.tftvault", "catalogs/vault.sqlite"):
        (place() / name / file).unlink()
    for call in (
        filled.dispatch("backup.restore", name=name, dry_run=dry_run),
        restore(filled, name, dry_run=dry_run),
        without(filled, name, dry_run=dry_run),
    ):
        hint = failed(call, "BACKUP_DAMAGED").hint
        assert WAY not in hint and "--passphrase" not in hint and "toft backup list" in hint


def test_another_home_on_this_computer_uses_the_same_entries(
    filled, name, secrets, tmp_path, monkeypatch
):
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "other-home"))
    with session(secrets=secrets) as there:
        kept = dict(secrets.entries)
        done = without(there, name)
        assert ok(done)["secrets_here"] == ["crm", "erp"] and secrets.entries == kept
        assert "SECRETS_NOT_SET_ASIDE" not in [w.code for w in done.warnings]


def test_personal_too(s, secrets):
    with session("personal", secrets=secrets) as own:
        add_profile(own, "mail", "echo", secret=SECRET)
        name = back_up(own)
        report = ok(without(own, name))
        assert report["secrets_here"] == ["mail"] and list(secrets.entries.values()) == [SECRET]
