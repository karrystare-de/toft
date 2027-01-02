"""The tenant commands through the Dispatcher: create, list, show, archive and unarchive, and
the personal level the first tenant brings."""

from __future__ import annotations

import sqlite3
import stat
import sys
import threading
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import TENANT_NAME_RULE
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.tenants import MODULE
from toft.tenants.configs import TenantConfig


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
    assert e.code == "INVALID_NAME" and TENANT_NAME_RULE in e.hint
    assert not toft_home().exists()


def test_a_bad_name_is_refused_with_one_that_would_do(tenants):
    """One that is free: the page offers it as well."""
    for given, fix in (
        ("Acme Retail", "acme-retail"),
        ("Gämma & Söhne", "gamma--sohne"),
        ("St. Gallen AG", "st-gallen-ag"),
        ("acme.com", "acme-com"),
        ("CON", "con-1"),
    ):
        assert (
            f"Try {fix}: toft tenant create {fix}"
            in err(tenants.dispatch("tenant.create", name=given)).hint
        )
        ok(tenants.dispatch("tenant.create", name=fix))
        assert "Try " not in err(tenants.dispatch("tenant.create", name=given)).hint
    for given in ("Personal", "///", ""):
        assert "Try " not in err(tenants.dispatch("tenant.create", name=given)).hint


def test_a_display_name_is_kept_trimmed_and_an_empty_one_is_none(tenants):
    for name, given, kept in (
        ("acme", "  Acme Cafe\u0301 ", "Acme Café"),
        ("beta", "", None),
        ("gamma", "  ", None),
        ("delta", "D" * 200, "D" * 200),
    ):
        made = ok(tenants.dispatch("tenant.create", name=name, display_name=given))
        assert made["display_name"] == kept


@pytest.mark.parametrize("given", ["A" * 201, "Acme\nRetail", "Ac\u200bme", "\u3164", "\u2800"])
def test_a_display_name_no_page_could_show_is_refused_and_makes_nothing(tenants, given):
    e = err(tenants.dispatch("tenant.create", name="acme", display_name=given))
    assert e.code == "INVALID_PARAMS" and "at most 200 characters" in e.message
    assert given not in e.message + e.hint
    assert not toft_home().exists()


def test_an_existing_name_is_tenant_exists(tenants):
    ok(tenants.dispatch("tenant.create", name="acme"))
    e = err(tenants.dispatch("tenant.create", name="acme"))
    assert e.code == "TENANT_EXISTS" and "toft tenant show acme" in e.hint
    assert "another name" in e.hint


def test_a_half_made_tenant_is_finished(create):
    """Folders left by a create that stopped before its row was written are taken over."""
    home = toft_home()
    (home / "tenants" / "half" / "files").mkdir(parents=True)
    (home / "tenants" / "half" / "files" / "kept.csv").write_text("a\n", encoding="utf-8")
    create("half")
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


def test_list_shows_every_tenant_by_its_number_personal_first_and_marked(tenants, create):
    assert ok(tenants.dispatch("tenant.list"))["tenants"] == []
    assert not toft_home().exists()  # reading makes nothing
    create("beta", "acme")
    ok(tenants.dispatch("tenant.archive", name="beta"))
    listed = ok(tenants.dispatch("tenant.list"))["tenants"]
    assert [t["name"] for t in listed] == ["personal", "beta", "acme"]
    assert [t["personal"] for t in listed] == [True, False, False]
    assert [t["status"] for t in listed] == ["active", "archived", "active"]
    assert all(t["created_at"] for t in listed)


def current(d: Dispatcher) -> list[str]:
    return [t["name"] for t in ok(d.dispatch("tenant.list"))["tenants"] if t["current"]]


def test_list_marks_the_tenant_toft_would_take(tenants, create, monkeypatch):
    create("acme")
    assert current(tenants) == ["acme"]  # the only employer tenant; personal is not counted
    create("beta")
    assert current(tenants) == []  # two: none is taken without a name
    ok(tenants.dispatch("tenant.archive", name="beta"))
    assert current(tenants) == ["acme"]  # an archived one is not counted
    monkeypatch.setenv("TOFT_TENANT", "beta")
    assert current(tenants) == ["beta"]
    monkeypatch.setenv("TOFT_TENANT", "personal")
    assert current(tenants) == ["personal"]


def test_toft_tenant_holds_the_tenant_commands_to_its_tenant_and_personal(
    tenants, create, monkeypatch
):
    create("acme", "beta")
    monkeypatch.setenv("TOFT_TENANT", "acme")
    listed = ok(tenants.dispatch("tenant.list"))["tenants"]
    assert [t["name"] for t in listed] == ["personal", "acme"]
    assert ok(tenants.dispatch("tenant.show", name="personal"))["name"] == "personal"
    assert ok(tenants.dispatch("tenant.archive", name="acme"))["status"] == "archived"
    assert ok(tenants.dispatch("tenant.unarchive", name="acme"))["status"] == "active"
    calls = [
        ("tenant.show", {"name": "beta"}),
        ("tenant.show", {"name": "nope"}),  # unknown or not: no name leaks out
        ("tenant.archive", {"name": "beta"}),
        ("tenant.unarchive", {"name": "beta"}),
        ("tenant.create", {"name": "gamma"}),
    ]
    for operation, params in calls:
        e = err(tenants.dispatch(operation, **params))
        assert (e.code, e.category) == ("TENANT_LOCKED", ErrorCategory.PERMISSION), operation
        assert "'acme'" in e.message and "unset TOFT_TENANT" in e.hint
        assert "beta" not in e.message + e.hint.replace(params["name"], "")
    assert sorted(stored(toft_home())) == ["acme", "beta", "personal"]  # gamma: not made


def test_toft_tenant_may_name_a_tenant_to_create(tenants, monkeypatch):
    monkeypatch.setenv("TOFT_TENANT", "acme")
    assert ok(tenants.dispatch("tenant.create", name="acme"))["name"] == "acme"
    assert err(tenants.dispatch("tenant.create", name="acme")).code == "TENANT_EXISTS"


def test_a_toft_tenant_that_breaks_the_name_rule_is_not_repeated(tenants, create, monkeypatch):
    create("acme")
    monkeypatch.setenv("TOFT_TENANT", "Bad Name!")
    e = err(tenants.dispatch("tenant.show", name="acme"))
    assert e.code == "TENANT_LOCKED" and "Bad Name!" not in e.message + e.hint
    assert [t["name"] for t in ok(tenants.dispatch("tenant.list"))["tenants"]] == ["personal"]


def test_show_gives_one_tenant(tenants):
    home = toft_home()
    ok(tenants.dispatch("tenant.create", name="acme", display_name="Acme Corp"))
    shown = ok(tenants.dispatch("tenant.show", name="acme"))
    assert (shown["name"], shown["display_name"]) == ("acme", "Acme Corp")
    assert shown["status"] == "active"
    assert shown["root"] == str(home / "tenants" / "acme") and shown["personal"] is False
    personal = ok(tenants.dispatch("tenant.show", name="personal"))
    assert personal["personal"] is True and personal["root"] == str(home / "tenants" / "personal")


def test_an_unknown_name_is_tenant_not_found_with_the_close_name(tenants, create):
    create("acme", "beta")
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


def test_archive_and_unarchive_set_the_status_and_say_when_nothing_changed(tenants, create):
    create("acme")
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


def test_archiving_says_that_the_secrets_stay_in_the_keyring(tenants, create):
    create("acme")
    (warned,) = tenants.dispatch("tenant.archive", name="acme").raise_for_error().warnings
    assert warned.code == "SECRETS_STAY" and "OS keyring" in warned.message
    assert "toft --tenant acme vault archive PROFILE" in warned.hint
    assert tenants.dispatch("tenant.archive", name="acme").warnings == ()  # it was done before
    assert tenants.dispatch("tenant.unarchive", name="acme").warnings == ()


def archived(name: str, goes_on: Callable[[str], Mapping[str, int]]) -> ExecutionResult:
    """`tenant.archive` where `goes_on` says what still goes on in the tenant."""
    with Dispatcher(None, {"tenant": TenantConfig(goes_on=goes_on)}, NullRunStore()) as d:
        d.register(MODULE)
        return d.dispatch("tenant.archive", name=name)


def test_archiving_says_what_still_runs_and_which_jobs_wait(create):
    create("acme", "beta")
    done = archived("acme", lambda name: {"running": 2, "waiting": 1})
    assert (ok(done)["running"], ok(done)["waiting"]) == (2, 1)
    go_on, wait, secrets = done.warnings
    assert (go_on.code, wait.code, secrets.code) == ("RUNS_GO_ON", "JOBS_WAIT", "SECRETS_STAY")
    assert go_on.message == "2 runs still go on in acme, to the end"
    assert "toft --tenant acme runs list --status running" in go_on.hint
    assert wait.message.startswith("1 job has ended and waits to be collected: it stays until")
    assert "toft tenant unarchive acme" in wait.hint
    quiet = archived("beta", lambda name: {"running": 0, "waiting": 0})
    assert [w.code for w in quiet.warnings] == ["SECRETS_STAY"]


def test_a_tenant_is_archived_though_what_runs_in_it_can_t_be_read(create):
    create("acme")

    def broken(name: str) -> Mapping[str, int]:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "the runs are busy", "Wait.")

    done = archived("acme", broken)
    assert ok(done)["status"] == "archived" and "running" not in ok(done)
    said = done.warnings[0]
    assert (said.code, said.hint) == ("RUNS_GO_ON", "Wait.") and "CATALOG_BUSY" in said.message


def test_the_tenant_commands_are_a_managing_module():
    assert MODULE in modules.MANAGING and MODULE.name == "tenant"
    ops = {h.name: h for h in MODULE.handlers}
    assert {n: h.safety_tier for n, h in ops.items()} == {
        "tenant.create": "S1",
        "tenant.list": "S0",
        "tenant.show": "S0",
        "tenant.overview": "S0",
        "tenant.week": "S0",
        "tenant.archive": "S1",
        "tenant.unarchive": "S1",
        "tenant.set_colour": "S1",
        "tenant.settings": "S0",
        "tenant.set_promote_words": "S1",
        "tenant.undo_settings": "S1",
        "tenant.promote": "S1",
        "tenant.promote_kinds": "S0",
        "tenant.use_here": "S1",
        "tenant.personal_things": "S0",
        "tenant.made_from": "S0",
        "tenant.copy_settings": "S0",
        "tenant.elsewhere": "S0",
        "tenant.restore_settings": "S1",
    }
    assert all(h.__doc__.splitlines()[0].endswith(".") for h in ops.values())  # their help


def test_the_tenant_commands_need_no_tenant_but_what_copies(tenants, create):
    of_a_tenant = [h.name for h in MODULE.handlers if h.needs_tenant]
    copying = ("promote", "promote_kinds", "use_here", "personal_things", "made_from")
    asking = ("elsewhere",)
    assert of_a_tenant == [f"tenant.{name}" for name in (*copying, *asking)]
    create("acme")
    assert ok(tenants.dispatch("tenant.archive", name="acme"))["status"] == "archived"
    assert ok(tenants.dispatch("tenant.unarchive", name="acme"))["status"] == "active"


OPERATIONS = {
    "tenant.create": {"name": "gamma"},
    "tenant.list": {},
    "tenant.show": {"name": "beta"},
    "tenant.archive": {"name": "beta"},
    "tenant.unarchive": {"name": "beta"},
}


@pytest.mark.parametrize("archived", [False, True])
@pytest.mark.parametrize("operation", OPERATIONS)
def test_a_tenants_session_runs_no_tenant_command(create, operation, archived):
    """These run without a tenant context: a session in acme may not show, archive or make
    another tenant, nor list them."""
    home = create("acme", "beta")
    with Dispatcher(TenantContext.at(home, "acme", archived=archived), {}, NullRunStore()) as d:
        d.register(MODULE)
        e = err(d.dispatch(operation, **OPERATIONS[operation]))
    assert (e.code, e.category) == ("TENANT_COMMAND_IN_TENANT", ErrorCategory.PERMISSION)
    assert e.message == f"{operation} runs only without a tenant"
    assert "toft tenant" in e.hint
    assert [r["name"] for r in stored(home).values() if r["status"] == "archived"] == []
    assert "gamma" not in stored(home)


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


AREAS = ("", "catalogs", "files", "temp")  # the tenant's folder, then the three it holds


def unlink(path: Path) -> None:
    """Remove the link at `path`, not what it leads to: a symlink, or a junction (a folder)."""
    if path.is_junction():
        path.rmdir()
    else:
        path.unlink()


@pytest.mark.parametrize("area", AREAS)
def test_a_link_where_a_new_tenants_folder_goes_is_refused(create, tenants, link, link_kind, area):
    """A link planted at a new tenant's folder, or at one of its three, would make the new
    tenant read and write another tenant's data: the create is refused and records nothing."""
    home = create("beta")
    gamma = home / "tenants" / "gamma"
    if area:
        gamma.mkdir()
    link(gamma / area if area else gamma, home / "tenants" / "beta" / area, link_kind)
    e = err(tenants.dispatch("tenant.create", name="gamma"))
    assert (e.code, e.category) == ("TENANT_FOLDER_BLOCKED", ErrorCategory.CONFLICT)
    planted = "/".join(filter(None, ("tenants/gamma", area)))
    assert e.message == f"{planted} is a link, not a folder of its own"
    assert "toft did not make it" in e.hint and "create the tenant again" in e.hint
    assert "gamma" not in stored(home)


def test_a_link_at_personal_or_the_tenants_folder_is_refused_too(
    tenants, link, link_kind, tmp_path
):
    home = toft_home()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (home / "tenants").mkdir(parents=True)
    link(home / "tenants" / "personal", elsewhere, link_kind)
    e = err(tenants.dispatch("tenant.create", name="acme"))
    assert (e.code, e.message.split(" is ")[0]) == ("TENANT_FOLDER_BLOCKED", "tenants/personal")
    assert not (home / "tenants.sqlite").exists() or stored(home) == {}  # nothing recorded
    unlink(home / "tenants" / "personal")
    (home / "tenants").rmdir()
    link(home / "tenants", elsewhere, link_kind)
    e = err(tenants.dispatch("tenant.create", name="acme"))
    assert e.code == "TENANT_FOLDER_BLOCKED" and e.message.startswith("tenants is a link")


@pytest.mark.parametrize("area", AREAS)
def test_a_file_where_a_new_tenants_folder_goes_is_refused_with_how_to_fix_it(
    create, tenants, area
):
    home = create("beta")
    blocked = home / "tenants" / "eps" / area if area else home / "tenants" / "eps"
    blocked.parent.mkdir(parents=True, exist_ok=True)
    blocked.write_text("x", encoding="utf-8")
    e = err(tenants.dispatch("tenant.create", name="eps"))
    assert e.code == "TENANT_FOLDER_BLOCKED"
    assert e.message == f"{blocked.relative_to(home).as_posix()} is a file, not a folder"
    assert str(blocked) in e.hint and "create the tenant again" in e.hint
    assert "eps" not in stored(home)
    blocked.unlink()  # moved aside, as the hint says: now it works
    assert ok(tenants.dispatch("tenant.create", name="eps"))["name"] == "eps"
