"""The tenant commands through the Dispatcher: create, list, show, archive and unarchive, and
the personal level the first tenant brings."""

from __future__ import annotations

import sqlite3
import stat
import sys
import threading
from collections.abc import Iterator, Mapping
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.tenant import NAME_RULE, TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.tenants import MODULE


@pytest.fixture
def tenants() -> Iterator[Dispatcher]:
    """A Dispatcher with no tenant, as the tenant commands run."""
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(MODULE)
        yield d


def ok(result: ExecutionResult) -> Mapping[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return result.report


def err(result: ExecutionResult) -> Issue:
    assert result.status is Status.FAILED
    (error,) = result.errors
    assert error.hint  # every refusal says how to fix it
    return error


def stored(home: Path) -> dict[str, dict[str, Any]]:
    """The tenant list's rows, read with sqlite3 itself."""
    with closing(sqlite3.connect(home / "tenants.sqlite")) as con:
        con.row_factory = sqlite3.Row
        return {r["name"]: dict(r) for r in con.execute("SELECT * FROM tenants")}


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def laid_out(home: Path, name: str) -> list[Path]:
    root = home / "tenants" / name
    return [root, root / "catalogs", root / "files", root / "temp"]


def test_create_lays_out_the_tenant_and_records_it(tenants):
    home = toft_home()
    report = ok(tenants.dispatch("tenant.create", name="acme", display_name="Acme Corp"))
    assert (report["name"], report["display_name"]) == ("acme", "Acme Corp")
    assert (report["status"], report["archived_at"]) == ("active", None)
    assert report["root"] == str(home / "tenants" / "acme") and report["personal"] is False
    row = stored(home)["acme"]
    assert (row["display_name"], row["status"], row["archived_at"]) == ("Acme Corp", "active", None)
    assert row["created_at"] == report["created_at"]
    assert datetime.fromisoformat(row["created_at"]).utcoffset() is not None  # UTC, said so
    folders = [home, home / "tenants", *laid_out(home, "acme")]
    assert all(p.is_dir() for p in folders)
    if sys.platform != "win32":  # Windows has no POSIX modes
        assert {p.name: mode(p) for p in folders} == {p.name: 0o700 for p in folders}
        assert mode(home / "tenants.sqlite") == 0o600


def test_the_first_tenant_also_makes_personal(tenants):
    home = toft_home()
    assert ok(tenants.dispatch("tenant.create", name="acme"))["personal_created"] is True
    personal = stored(home)["personal"]
    assert (personal["status"], personal["archived_at"]) == ("active", None)
    assert all(p.is_dir() for p in laid_out(home, "personal"))
    if sys.platform != "win32":
        assert all(mode(p) == 0o700 for p in laid_out(home, "personal"))
    assert ok(tenants.dispatch("tenant.create", name="beta"))["personal_created"] is False
    assert stored(home)["personal"] == personal  # made once, then left alone


def test_personal_is_a_reserved_name(tenants):
    e = err(tenants.dispatch("tenant.create", name="personal"))
    assert e.code == "TENANT_NAME_RESERVED" and "personal" in e.hint
    assert not toft_home().exists()  # nothing was made
    ok(tenants.dispatch("tenant.create", name="acme"))
    assert err(tenants.dispatch("tenant.create", name="personal")).code == "TENANT_NAME_RESERVED"


def test_personal_is_never_archived(tenants):
    ok(tenants.dispatch("tenant.create", name="acme"))
    e = err(tenants.dispatch("tenant.archive", name="personal"))
    assert e.code == "PERSONAL_NOT_ARCHIVABLE" and "never archived" in e.hint
    assert ok(tenants.dispatch("tenant.show", name="personal"))["status"] == "active"
    assert ok(tenants.dispatch("tenant.unarchive", name="personal"))["already"] is True


@pytest.mark.parametrize("bad", ["Acme", "a b", "-x", "", "x" * 101, "../x", "my.corp", "con"])
def test_a_bad_name_is_invalid_name_with_the_rule_in_the_hint(tenants, bad):
    e = err(tenants.dispatch("tenant.create", name=bad))
    assert e.code == "INVALID_NAME" and NAME_RULE in e.hint
    assert not toft_home().exists()


def test_an_existing_name_is_tenant_exists(tenants):
    ok(tenants.dispatch("tenant.create", name="acme"))
    e = err(tenants.dispatch("tenant.create", name="acme"))
    assert e.code == "TENANT_EXISTS" and "toft tenant show acme" in e.hint
    assert "another name" in e.hint


def test_a_half_made_tenant_is_finished():
    """Folders left by a create that stopped before its row was written are taken over."""
    home = toft_home()
    (home / "tenants" / "half" / "files").mkdir(parents=True)
    (home / "tenants" / "half" / "files" / "kept.csv").write_text("a\n", encoding="utf-8")
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(MODULE)
        ok(d.dispatch("tenant.create", name="half"))
    assert all(p.is_dir() for p in laid_out(home, "half"))
    assert (home / "tenants" / "half" / "files" / "kept.csv").exists()


def test_tenants_created_at_once_get_one_row_each_and_one_personal():
    """Two processes creating tenants at the same moment: the tenant list's write lock lets
    one in at a time, so a name is made once and personal once."""
    results: list[ExecutionResult] = []

    def create(name: str) -> None:
        with Dispatcher(None, {}, NullRunStore()) as d:
            d.register(MODULE)
            results.append(d.dispatch("tenant.create", name=name))

    threads = [threading.Thread(target=create, args=(n,)) for n in ("acme", "acme", "beta")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    codes = sorted(r.errors[0].code if r.errors else "ok" for r in results)
    assert codes == ["TENANT_EXISTS", "ok", "ok"]
    assert sorted(stored(toft_home())) == ["acme", "beta", "personal"]
    assert sum(bool(r.report.get("personal_created")) for r in results) == 1


def test_list_shows_every_tenant_personal_first_and_marked(tenants):
    assert ok(tenants.dispatch("tenant.list"))["tenants"] == []
    assert not toft_home().exists()  # reading makes nothing
    ok(tenants.dispatch("tenant.create", name="beta"))
    ok(tenants.dispatch("tenant.create", name="acme"))
    ok(tenants.dispatch("tenant.archive", name="beta"))
    listed = ok(tenants.dispatch("tenant.list"))["tenants"]
    assert [t["name"] for t in listed] == ["personal", "acme", "beta"]
    assert [t["personal"] for t in listed] == [True, False, False]
    assert [t["status"] for t in listed] == ["active", "active", "archived"]
    assert all(t["created_at"] for t in listed)


def current(d: Dispatcher) -> list[str]:
    return [t["name"] for t in ok(d.dispatch("tenant.list"))["tenants"] if t["current"]]


def test_list_marks_the_tenant_toft_would_take(tenants, monkeypatch):
    ok(tenants.dispatch("tenant.create", name="acme"))
    assert current(tenants) == ["acme"]  # the only employer tenant; personal is not counted
    ok(tenants.dispatch("tenant.create", name="beta"))
    assert current(tenants) == []  # two: none is taken without a name
    monkeypatch.setenv("TOFT_TENANT", "beta")
    assert current(tenants) == ["beta"]
    monkeypatch.setenv("TOFT_TENANT", "personal")
    assert current(tenants) == ["personal"]


def test_list_marks_the_dispatchers_own_tenant_as_current():
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(MODULE)
        ok(d.dispatch("tenant.create", name="acme"))
        ok(d.dispatch("tenant.create", name="beta"))
    with Dispatcher(TenantContext.at(toft_home(), "beta"), {}, NullRunStore()) as d:
        d.register(MODULE)
        assert current(d) == ["beta"]


def test_show_gives_one_tenant(tenants):
    home = toft_home()
    ok(tenants.dispatch("tenant.create", name="acme", display_name="Acme Corp"))
    shown = ok(tenants.dispatch("tenant.show", name="acme"))
    assert (shown["name"], shown["display_name"]) == ("acme", "Acme Corp")
    assert shown["status"] == "active"
    assert shown["root"] == str(home / "tenants" / "acme") and shown["personal"] is False
    personal = ok(tenants.dispatch("tenant.show", name="personal"))
    assert personal["personal"] is True and personal["root"] == str(home / "tenants" / "personal")


def test_an_unknown_name_is_tenant_not_found_with_the_close_name(tenants):
    ok(tenants.dispatch("tenant.create", name="acme"))
    ok(tenants.dispatch("tenant.create", name="beta"))
    for operation in ("tenant.show", "tenant.archive", "tenant.unarchive"):
        e = err(tenants.dispatch(operation, name="acmee"))
        assert e.code == "TENANT_NOT_FOUND" and "'acmee'" in e.message
        assert e.hint == "Did you mean `acme`? Tenants: acme, beta, personal."
    e = err(tenants.dispatch("tenant.show", name="ACME"))
    assert e.hint.startswith("Did you mean `acme`?")
    assert err(tenants.dispatch("tenant.show", name="zzz")).hint == "Tenants: acme, beta, personal."


def test_with_no_tenant_list_a_lookup_says_how_to_create_one_and_makes_nothing(tenants):
    for operation in ("tenant.show", "tenant.archive", "tenant.unarchive"):
        e = err(tenants.dispatch(operation, name="acme"))
        assert e.code == "TENANT_NOT_FOUND" and "toft tenant create NAME" in e.hint
    assert not toft_home().exists()


def test_archive_and_unarchive_set_the_status_and_say_when_nothing_changed(tenants):
    ok(tenants.dispatch("tenant.create", name="acme"))
    first = ok(tenants.dispatch("tenant.archive", name="acme"))
    assert (first["status"], first["already"]) == ("archived", False)
    assert datetime.fromisoformat(first["archived_at"]).utcoffset() is not None
    again = ok(tenants.dispatch("tenant.archive", name="acme"))
    assert (again["already"], again["archived_at"]) == (True, first["archived_at"])
    assert stored(toft_home())["acme"]["archived_at"] == first["archived_at"]
    back = ok(tenants.dispatch("tenant.unarchive", name="acme"))
    assert (back["status"], back["archived_at"], back["already"]) == ("active", None, False)
    assert ok(tenants.dispatch("tenant.unarchive", name="acme"))["already"] is True
    assert stored(toft_home())["acme"]["status"] == "active"


def test_the_tenant_commands_are_a_managing_module():
    assert MODULE in modules.MANAGING and MODULE.name == "tenant"
    ops = {h.name: h for h in MODULE.handlers}
    assert set(ops) == {f"tenant.{op}" for op in ("create", "list", "show", "archive", "unarchive")}
    assert {n: h.safety_tier for n, h in ops.items()} == {
        "tenant.create": "S1",
        "tenant.list": "S0",
        "tenant.show": "S0",
        "tenant.archive": "S1",
        "tenant.unarchive": "S1",
    }
    assert all(h.__doc__.splitlines()[0].endswith(".") for h in ops.values())  # their help


def test_the_tenant_commands_need_no_tenant_and_an_archived_one_does_not_refuse_them():
    assert not any(h.needs_tenant for h in MODULE.handlers)
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(MODULE)
        ok(d.dispatch("tenant.create", name="acme"))
        ok(d.dispatch("tenant.archive", name="acme"))
    archived = TenantContext.at(toft_home(), "acme", archived=True)
    with Dispatcher(archived, {}, NullRunStore()) as d:
        d.register(MODULE)
        assert ok(d.dispatch("tenant.unarchive", name="acme"))["status"] == "active"
        assert ok(d.dispatch("tenant.create", name="beta"))["name"] == "beta"


def test_an_existing_toft_home_keeps_its_mode(tenants):
    """TOFT_HOME may be a folder the owner chose (run.sh sets it to the current folder):
    toft makes its own folders private, never the owner's. (Windows shows a folder's
    read-only flag as 0o555, and no flag as 0o777.)"""
    home = toft_home()
    home.mkdir()
    chosen = 0o555 if sys.platform == "win32" else 0o755
    home.chmod(chosen)
    ok(tenants.dispatch("tenant.create", name="acme"))
    assert mode(home) == chosen
