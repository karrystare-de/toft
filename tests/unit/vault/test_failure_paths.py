"""The vault's failure paths: what a failed step undoes or keeps, and what it says (ticket 19:
every refusal says how to fix it, and a failed add or edit leaves nothing half done)."""

from __future__ import annotations

import json
import sqlite3

import toft_echo
from toft.contracts import Status
from toft.core.config import ConnectorConfig, ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import ModuleSpec
from toft.testing import MemorySecrets, add_profile, inline_session
from toft.vault.catalog import VaultCatalog

from .conftest import ASKER, SECRET, RefusingSecrets, failed, ok, session


def _profiles_artifacts(s) -> list[dict]:
    return ok(s.dispatch("artifacts.find", type="profile", status="all"))["artifacts"]


def _taken_artifact_name(s, name: str) -> None:
    """Leave an active `profile` artifact named `name` with no profile: the next register of
    that name is refused."""
    add_profile(s, name, "echo")
    ok(s.dispatch("vault.archive", name=name))
    (art,) = [a for a in _profiles_artifacts(s) if a["name"] == name]
    ok(s.dispatch("artifacts.set_status", id=art["id"], status="active"))


def test_a_failed_write_of_the_artifact_id_undoes_the_row_secret_and_artifact(monkeypatch):
    real = VaultCatalog.update

    def broken(self, profile_id, **changes):
        if "artifact_id" in changes:
            raise sqlite3.OperationalError("disk I/O error")
        return real(self, profile_id, **changes)

    monkeypatch.setattr(VaultCatalog, "update", broken)
    secrets = MemorySecrets()
    with session(secrets=secrets) as s:
        res = s.dispatch("vault.add", name="erp", platform="echo", secret=SECRET)
        assert res.status is Status.FAILED
        assert ok(s.dispatch("vault.list"))["profiles"] == []
        assert secrets.entries == {}
        assert _profiles_artifacts(s) == []  # the registered artifact was removed again
        assert SECRET not in json.dumps(res.to_dict(), default=str)


def test_an_undo_that_fails_says_where_the_secret_was_left():
    secrets = RefusingSecrets("delete")
    with session(secrets=secrets) as s:
        _taken_artifact_name(s, "taken")
        res = s.dispatch("vault.add", name="taken", platform="echo", secret=SECRET)
        assert res.status is Status.FAILED
        ((service, key),) = secrets.entries  # the undo could not delete it
        hint = res.errors[0].hint
        assert f"may be left in the OS keyring under service {service}, user {key}" in hint
        assert SECRET not in json.dumps(res.to_dict(), default=str)


def test_a_refused_store_leaves_an_edit_undone():
    secrets = RefusingSecrets()
    with session(secrets=secrets) as s:
        before = add_profile(s, "erp", "echo", settings={"host": "db1"})
        secrets.refuse.add("set")
        res = s.dispatch("vault.edit", name="erp", settings={"host": "db2"}, secret=SECRET)
        failed(res, "KEYRING_UNAVAILABLE")
        after = ok(s.dispatch("vault.show", name="erp"))
        assert after == {k: v for k, v in before.items() if k != "note"}  # nothing changed
        assert secrets.entries == {}


def _busy_row_updates(monkeypatch, then=lambda: None) -> None:
    """The catalog refuses an update that sets has_secret, as when another process holds it
    (after calling `then`)."""
    real = VaultCatalog.update

    def busy(self, profile_id, **changes):
        if "has_secret" in changes:
            then()
            raise HandlerError(
                ErrorCategory.RESOURCE, "CATALOG_BUSY", "vault.sqlite is locked", "retry"
            )
        return real(self, profile_id, **changes)

    monkeypatch.setattr(VaultCatalog, "update", busy)


def test_an_edit_whose_row_update_fails_keeps_the_old_secret(monkeypatch):
    """`vault edit --secret` stores the new secret before it updates the row: when the update
    fails, the old secret is put back (or the new entry deleted, when there was none)."""
    secrets = MemorySecrets()
    with session(secrets=secrets) as s:
        erp = add_profile(s, "erp", "echo", secret="the-old-secret", settings={"host": "db1"})
        bare = add_profile(s, "bare", "echo")
        before = {n: ok(s.dispatch("vault.show", name=n)) for n in ("erp", "bare")}
        _busy_row_updates(monkeypatch)
        for name in ("erp", "bare"):
            res = s.dispatch("vault.edit", name=name, settings={"host": "db2"}, secret=SECRET)
            failed(res, "CATALOG_BUSY")
            assert SECRET not in json.dumps(res.to_dict(), default=str)
            assert ok(s.dispatch("vault.show", name=name)) == before[name]
        assert secrets.entries == {("toft/t", erp["id"]): "the-old-secret"}
        assert ("toft/t", bare["id"]) not in secrets.entries


def test_an_edit_whose_undo_fails_says_where_the_secret_is(monkeypatch):
    secrets = RefusingSecrets()
    with session(secrets=secrets) as s:
        erp = add_profile(s, "erp", "echo", secret="the-old-secret")
        _busy_row_updates(monkeypatch, then=lambda: secrets.refuse.add("set"))  # undo refused
        res = s.dispatch("vault.edit", name="erp", secret=SECRET)
        e = failed(res, "CATALOG_BUSY")
        assert f"service toft/t, user {erp['id']}" in e.hint
        assert "toft vault edit erp --secret -" in e.hint
        text = json.dumps(res.to_dict(), default=str)
        assert SECRET not in text and "the-old-secret" not in text


def _lose_the_artifact(s, name: str) -> None:
    profile = ok(s.dispatch("vault.show", name=name))
    with VaultCatalog.for_tenant(s.context) as cat:
        cat.update(profile["id"], artifact_id="01NOSUCHARTIFACT000000000")


def test_an_archive_whose_secret_cannot_be_deleted_warns_and_still_archives():
    secrets = RefusingSecrets("delete")
    with session(secrets=secrets) as s:
        erp = add_profile(s, "erp", "echo", secret=SECRET)
        add_profile(s, "plain", "echo")
        res = s.dispatch("vault.archive", name="erp")
        assert res.status is Status.SUCCESS, res.errors
        (warn,) = res.warnings
        assert warn.code == "SECRET_NOT_DELETED" and "erp is archived" in warn.message
        assert f"service toft/t, user {erp['id']}" in warn.hint
        assert SECRET not in json.dumps(res.to_dict(), default=str)
        failed(s.dispatch("vault.show", name="erp"), "PROFILE_ARCHIVED")  # archived anyway
        assert list(secrets.entries) == [("toft/t", erp["id"])]  # it could not be deleted
        res = s.dispatch("vault.archive", name="plain")  # no secret: the store is not asked
        assert res.status is Status.SUCCESS and res.warnings == ()


def test_a_lost_artifact_keeps_the_edit_and_the_archive_with_a_warning():
    with session() as s:
        add_profile(s, "erp", "echo")
        _lose_the_artifact(s, "erp")
        res = s.dispatch("vault.edit", name="erp", tag="prod")
        assert res.status is not Status.FAILED, res.errors
        (warn,) = [w for w in res.warnings if w.code == "ARTIFACT_NOT_UPDATED"]
        assert "old classification" in warn.message and warn.hint
        shown = ok(s.dispatch("vault.show", name="erp"))
        assert (shown["environment"], shown["classification"]) == ("prod", "confidential")

        res = s.dispatch("vault.archive", name="erp")
        assert res.status is not Status.FAILED, res.errors
        (warn,) = [w for w in res.warnings if w.code == "ARTIFACT_NOT_ARCHIVED"]
        assert "toft artifacts set_status 01NOSUCHARTIFACT000000000 archived" in warn.hint
        failed(s.dispatch("vault.show", name="erp"), "PROFILE_ARCHIVED")  # archived anyway


BARE = ModuleSpec("bare", ModuleConfig, (), connector_configs={"bareplat": ConnectorConfig})


def test_an_owner_without_connector_schema_is_named():
    with inline_session(modules=(toft_echo.MODULE, ASKER, BARE)) as s:
        e = failed(
            s.dispatch("vault.add", name="x", platform="bareplat"), "CONNECTOR_SCHEMA_MISSING"
        )
        assert "bare.connector_schema" in e.message
        assert "toft.dispatch.connector_schema_handler('bare')" in e.hint
        assert ok(s.dispatch("vault.list"))["profiles"] == []
