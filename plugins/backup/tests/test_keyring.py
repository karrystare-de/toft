"""The OS keyring is one for every TOFT_HOME on a computer, and a level's catalogs are not. So a
restore writes over a secret only when the level as it was accounts for it, and has it set aside."""

from __future__ import annotations

import json
import shlex

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.level_backup import Level
from toft.testing import add_profile, tenant_cli

from .conftest import (
    PASSPHRASE,
    SECRET,
    back_up,
    failed,
    level,
    ok,
    restore,
    session,
    write,
)

NEWER = "N3WER-SECRET-MARKER-41ac"


def only(secrets) -> str:
    (secret,) = secrets.entries.values()
    return secret


def change_secret(s, to: str = NEWER) -> None:
    ok(s.dispatch("vault.edit", name="erp", secret=to))


def kept(result) -> str:
    """The command that SECRET_KEPT, which names `erp`, gives to take the backup's."""
    assert result.report["kept_secrets"] == ["erp"]
    (warning,) = [w for w in result.warnings if w.code == "SECRET_KEPT"]
    assert "erp" in warning.message and SECRET not in str(result) and NEWER not in str(result)
    command = warning.hint[warning.hint.index("toft backup take-secret") :]
    return command.split(". ")[0].rstrip(".")


@pytest.fixture
def name(filled) -> str:
    return back_up(filled)


@pytest.fixture
def other_home(tmp_path, monkeypatch):
    """Another TOFT_HOME on this computer, with a tenant of the same name and the same keyring."""
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "other-home"))


def damage_the_vault() -> None:
    for path in level().glob("catalogs/vault.sqlite*"):
        path.unlink()
    write("catalogs/vault.sqlite", b"no catalog at all" * 400)


def test_a_newer_secret_of_the_level_is_set_aside_first(filled, name, secrets):
    change_secret(filled)
    report = ok(restore(filled, name))
    assert only(secrets) == SECRET and report["kept_secrets"] == []
    ok(restore(filled, report["replaced_level"]))
    assert only(secrets) == NEWER


def test_a_restore_into_another_home_leaves_a_newer_secret(filled, name, secrets, other_home):
    """The first home has gone on: its profile still has this secret, under the same id."""
    with session(secrets=secrets) as there:
        ok(there.dispatch("storage.list"))
    with session(secrets=secrets) as there:
        secrets.entries.update(dict.fromkeys(secrets.entries, NEWER))
        result = restore(there, name)
        ok(result)
        assert only(secrets) == NEWER
        kept(result)
        assert ok(there.dispatch("vault.list"))["profiles"][0]["has_secret"] is True


def test_the_same_secret_is_no_news(filled, name, secrets, other_home):
    with session(secrets=secrets) as there:
        result = restore(there, name)
        assert ok(result)["kept_secrets"] == [] and only(secrets) == SECRET
        assert "SECRET_KEPT" not in [w.code for w in result.warnings]


def test_a_vault_that_can_t_be_read_accounts_for_nothing(filled, name, secrets):
    change_secret(filled)
    damage_the_vault()
    result = restore(filled, name)
    kept(result)
    assert only(secrets) == NEWER
    (aside,) = [w for w in result.warnings if w.code == "SECRETS_NOT_SET_ASIDE"]
    assert "stay in the OS keyring" in aside.hint  # which is so


def test_a_secret_changed_right_after_it_was_set_aside_stays(filled, name, secrets, monkeypatch):
    """From another home: this one is closed."""
    real = Level.set_aside

    def set_aside(*args, **kwargs):
        done = real(*args, **kwargs)
        secrets.entries.update(dict.fromkeys(secrets.entries, NEWER))
        return done

    monkeypatch.setattr(Level, "set_aside", set_aside)
    kept(restore(filled, name))
    assert only(secrets) == NEWER


def test_a_secret_that_can_t_be_looked_at_is_not_written_over(
    filled, name, secrets, monkeypatch, other_home
):
    def refuse(self, service, key):
        raise HandlerError(ErrorCategory.EXTERNAL, "SECRET_STORE_FAILED", "it is locked", "Unlock")

    with session(secrets=secrets) as there:
        secrets.entries.update(dict.fromkeys(secrets.entries, NEWER))
        with monkeypatch.context() as locked:
            locked.setattr(type(secrets), "get", refuse)
            result = restore(there, name)
        assert "SECRET_STORE_FAILED" in [e.code for e in result.errors]
        assert only(secrets) == NEWER


@pytest.mark.parametrize("newer", [True, False])
def test_a_dry_run_says_which_secrets_would_stay(filled, name, secrets, other_home, newer):
    with session(secrets=secrets) as there:
        if newer:
            secrets.entries.update(dict.fromkeys(secrets.entries, NEWER))
        result = restore(there, name, dry_run=True)
        codes = [w.code for w in result.warnings]
        assert ("SECRET_KEPT" in codes) is newer and ok(result)["dry_run"] is True


def test_a_dry_run_is_quiet_about_a_secret_the_level_accounts_for(filled, name):
    change_secret(filled)
    assert restore(filled, name, dry_run=True).warnings == ()


def test_the_command_that_it_names_takes_the_backup_s(filled, name, secrets):
    damage_the_vault()
    secrets.entries.update(dict.fromkeys(secrets.entries, NEWER))
    command = shlex.split(kept(restore(filled, name)))
    assert command == ["toft", "backup", "take-secret", name, "erp"]
    ok(filled.dispatch("backup.take_secret", name=name, profile="erp", passphrase=PASSPHRASE))
    assert only(secrets) == SECRET


def test_taking_a_secret_is_a_command(capsys, monkeypatch):
    cli = tenant_cli(capsys, monkeypatch)
    _, out, _ = cli("backup", "create", "--passphrase", PASSPHRASE, "--json")
    name = json.loads(out)["report"]["name"]
    code, _, err = cli("backup", "take-secret", name, "erp", "--passphrase", PASSPHRASE)
    assert code == 3 and "SECRET_NOT_IN_BACKUP" in err  # not found: this level has no profile


def test_only_a_secret_that_is_in_the_backup_and_has_a_profile_is_taken(filled, name, secrets):
    add_profile(filled, "crm", "echo", secret="another")

    def take(profile: str, passphrase: str = PASSPHRASE, backup: str = name):
        args = {"name": backup, "profile": profile, "passphrase": passphrase}
        return filled.dispatch("backup.take_secret", **args)

    before = dict(secrets.entries)
    failed(take("crm"), "SECRET_NOT_IN_BACKUP")  # made since
    assert "erp" in failed(take("epr"), "SECRET_NOT_IN_BACKUP").hint
    failed(take("erp", "wrong"), "EXPORT_NOT_DECRYPTED")
    failed(take("erp", backup="t-1999-01-01T0000"), "BACKUP_NOT_FOUND")
    ok(filled.dispatch("vault.archive", name="erp"))
    failed(take("erp"), "PROFILE_NOT_FOUND")
    assert set(secrets.entries.values()) == set(before.values()) - {SECRET}


def test_no_run_keeps_a_secret_that_was_taken(filled, name):
    change_secret(filled)
    args = {"name": name, "profile": "erp", "passphrase": PASSPHRASE}
    done = filled.dispatch("backup.take_secret", **args)
    ok(done)
    data = b"".join(p.read_bytes() for p in (level() / "catalogs").glob("runs.sqlite*"))
    for text in (SECRET, NEWER, PASSPHRASE):
        assert text.encode() not in data and text not in str(done)
