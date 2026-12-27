"""toft.core.tenant: TOFT_HOME, a tenant's context, which tenant a call runs in, and that a
path in another tenant's folder is refused. The tenant list is seeded through `TenantCatalog`
(the `seed` fixture), so these tests need no tenants module."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from toft.core import tenant
from toft.core.catalog import Catalog
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import case_insensitive, refuse_other_tenant
from toft.core.scoped_paths import ReadOnlyPath
from toft.core.tenant import (
    TenantContext,
    last_worked,
    resolve_tenant,
    toft_home,
    worked_in,
)
from toft.dispatch import (
    Dispatcher,
    Handler,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
)


def test_toft_home_is_the_variable_or_dot_toft_in_the_user_folder(monkeypatch, tmp_path):
    assert toft_home() == tmp_path / "toft_home"  # the root conftest sets it
    monkeypatch.delenv("TOFT_HOME")
    assert toft_home() == Path.home() / ".toft"
    monkeypatch.setenv("TOFT_HOME", "")  # set but empty: not a folder
    assert toft_home() == Path.home() / ".toft"


@pytest.fixture
def root(tmp_path) -> Path:
    root = tmp_path / "toft_home" / "tenants" / "acme"
    (root / "catalogs").mkdir(parents=True)
    return root


def test_a_context_gives_its_catalogs_files_and_temp(root):
    ctx = TenantContext("acme", root, "prod", False)
    assert (ctx.name, ctx.root, ctx.environment, ctx.archived) == ("acme", root, "prod", False)
    assert ctx.catalog_path("vault") == root / "catalogs" / "vault.sqlite"
    assert ctx.files_root == root / "files"
    assert ctx.temp == root / "temp"


@pytest.mark.parametrize("module", ["../../beta/catalogs/vault", "a/b", "..", "Vault", "", "con"])
def test_a_catalog_path_is_only_for_a_module_name_that_follows_the_segment_rule(root, module):
    """A module name is joined into the tenant's catalogs folder: one that is not a plain name
    (`../../beta/catalogs/vault`) would lead out of it, into another tenant's."""
    ctx = TenantContext("acme", root, None, False)
    with pytest.raises(HandlerError) as e:
        ctx.catalog_path(module)
    assert e.value.code == "INVALID_NAME" and e.value.message.startswith("module name")
    assert ctx.catalog_path("vault.v2") == root / "catalogs" / "vault.v2.sqlite"


def test_a_context_is_frozen(root):
    ctx = TenantContext("acme", root, None, False)
    with pytest.raises(FrozenInstanceError):
        ctx.archived = True  # type: ignore[misc]


def test_a_modules_catalog_opens_in_the_contexts_catalogs_folder(root):
    class Notes(Catalog):
        NAME = "notes"

    ctx = TenantContext("acme", root, None, False)
    assert Notes.for_tenant(ctx).path == root / "catalogs" / "notes.sqlite"


@pytest.mark.parametrize("bad", ["Prod", "dev.1", "con", ""])
def test_an_environment_name_follows_the_tenant_name_rule(root, bad):
    with pytest.raises(HandlerError) as e:
        TenantContext("acme", root, bad, False)
    assert e.value.code == "INVALID_NAME" and e.value.message.startswith("environment name")
    ctx = TenantContext("acme", root, None, False)
    with pytest.raises(HandlerError) as e:  # a changed copy is checked again
        replace(ctx, environment=bad)
    assert e.value.code == "INVALID_NAME"


def test_a_tenant_name_is_checked_too(root):
    with pytest.raises(HandlerError) as e:
        TenantContext("Acme", root, None, False)
    assert e.value.code == "INVALID_NAME" and e.value.message.startswith("tenant name")


def refused(home: Path, requested: str | None, code: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        resolve_tenant(home, requested)
    assert e.value.code == code and e.value.hint
    return e.value


def test_the_only_employer_tenant_is_taken_personal_is_not_counted(seed):
    home = seed("personal", "acme")
    ctx = resolve_tenant(home, None)
    assert ctx == TenantContext("acme", home / "tenants" / "acme", None, False)
    assert resolve_tenant(home, "personal").name == "personal"  # named, it is taken


def test_with_no_tenant_the_hint_says_how_to_create_one():
    home = toft_home()
    e = refused(home, None, "TENANT_REQUIRED")
    assert e.hint == "Run: toft tenant create NAME"
    assert not home.exists()  # resolving makes nothing


def test_with_two_employer_tenants_one_must_be_named_and_the_hint_lists_them(seed):
    home = seed("personal", "beta", "acme")
    e = refused(home, None, "TENANT_REQUIRED")
    assert "acme, beta" in e.hint and "TOFT_TENANT=NAME" in e.hint and "--tenant" in e.hint
    assert resolve_tenant(home, "beta").name == "beta"


def test_an_archived_employer_is_not_counted_for_the_only_one(seed):
    home = seed("personal", "acme", "old", archived=("old",))
    assert resolve_tenant(home, None).name == "acme"
    assert resolve_tenant(home, "old").archived is True  # named, it is taken: reads work


@pytest.mark.parametrize("archived", [("old",), ("old", "older")])
def test_with_only_archived_employers_the_hint_says_how_to_unarchive_one(seed, archived):
    home = seed("personal", *archived, archived=archived)
    e = refused(home, None, "TENANT_REQUIRED")
    assert "toft tenant unarchive NAME" in e.hint and ", ".join(sorted(archived)) in e.hint
    assert "--tenant" in e.hint  # naming one still opens it to read


def test_with_two_active_employers_the_archived_are_listed_and_marked(seed):
    home = seed("personal", "beta", "acme", "old", archived=("old",))
    e = refused(home, None, "TENANT_REQUIRED")
    assert "acme, beta, old (archived), or personal" in e.hint


def test_toft_tenant_comes_before_the_only_employer_tenant(seed, monkeypatch):
    home = seed("personal", "acme")
    monkeypatch.setenv("TOFT_TENANT", "personal")
    assert resolve_tenant(home, None).name == "personal"
    seed("beta")
    monkeypatch.setenv("TOFT_TENANT", "beta")
    assert resolve_tenant(home, None).name == "beta"
    assert resolve_tenant(home, "beta").name == "beta"  # naming it again is fine


def test_asking_for_another_tenant_than_toft_tenant_is_locked(seed, monkeypatch):
    home = seed("personal", "acme", "beta")
    monkeypatch.setenv("TOFT_TENANT", "acme")
    for other in ("beta", "personal"):
        e = refused(home, other, "TENANT_LOCKED")
        assert e.category is ErrorCategory.PERMISSION
        assert "'acme'" in e.message and "TOFT_TENANT" in e.hint


@pytest.mark.parametrize("locked", ["Acme", "../x", "acme\nsecret", "x" * 101])
def test_a_locked_tenant_is_repeated_only_when_it_follows_the_name_rule(seed, monkeypatch, locked):
    """TOFT_TENANT may hold anything: like TENANT_NOT_FOUND, TENANT_LOCKED repeats it only
    when it is a tenant name."""
    home = seed("personal", "acme")
    monkeypatch.setenv("TOFT_TENANT", locked)
    e = refused(home, "acme", "TENANT_LOCKED")
    assert locked not in e.message and locked not in e.hint
    assert e.message == "this process works only in the tenant TOFT_TENANT names"


def test_an_unknown_tenant_is_not_found_with_the_close_name(seed, monkeypatch):
    home = seed("personal", "acme")
    e = refused(home, "acmee", "TENANT_NOT_FOUND")
    assert e.hint == "Did you mean `acme`? Tenants: acme, personal."
    monkeypatch.setenv("TOFT_TENANT", "acmee")
    e = refused(home, None, "TENANT_NOT_FOUND")
    assert e.hint.startswith("Did you mean `acme`?") and "TOFT_TENANT names it" in e.hint
    monkeypatch.delenv("TOFT_TENANT")
    e = refused(toft_home().parent / "empty_home", "acme", "TENANT_NOT_FOUND")
    assert e.hint.startswith("Run: toft tenant create NAME")


def tiered(tier: str) -> type[Handler]:
    def on_handle(self: Handler, request: Request) -> Outcome:
        return Outcome()

    body = {"__doc__": "x", "name": f"t.{tier.lower()}", "module": "t", "safety_tier": tier}
    return type(tier, (Handler,), {**body, "on_handle": on_handle})


TIERS = ModuleSpec("t", ModuleConfig, tuple(tiered(t) for t in ("S0", "S1", "S2")))


def codes(tenant: TenantContext) -> dict[str, str]:
    """What each tier's operation gives in `tenant`: `ok`, or the error's code."""
    with Dispatcher(tenant, {}, NullRunStore()) as d:
        d.register(TIERS)
        results = {t: d.dispatch(f"t.{t}") for t in ("s0", "s1", "s2")}
    return {t: r.errors[0].code if r.errors else "ok" for t, r in results.items()}


def test_the_context_of_an_archived_tenant_says_archived_and_refuses_changes(seed):
    home = seed("personal", "acme", "beta", archived=("beta",))
    archived = resolve_tenant(home, "beta")
    assert archived.archived is True
    assert codes(archived) == {"s0": "ok", "s1": "TENANT_ARCHIVED", "s2": "TENANT_ARCHIVED"}
    live = resolve_tenant(home, "acme")
    assert live.archived is False
    assert codes(live) == {"s0": "ok", "s1": "ok", "s2": "ok"}


def test_personal_read_from_a_tenant_session_runs_s0_and_refuses_changes(seed):
    """A tenant session reads personal through a read-only context of it: S0 runs, S1 and S2
    are PERSONAL_READ_ONLY, with how to change personal instead."""
    home = seed("personal", "acme")
    reader = TenantContext.at(home, "personal", read_only=True)
    assert reader.read_only is True and TenantContext.at(home, "personal").read_only is False
    assert codes(reader) == {"s0": "ok", "s1": "PERSONAL_READ_ONLY", "s2": "PERSONAL_READ_ONLY"}
    with Dispatcher(reader, {}, NullRunStore()) as d:
        d.register(TIERS)
        (e,) = d.dispatch("t.s1").errors
    assert e.category is ErrorCategory.PERMISSION
    assert e.message == "personal is read-only from a tenant session; t.s1 could change it"
    assert 'toft.init(tenant="personal")' in e.hint and "promote" in e.hint
    assert codes(TenantContext.at(home, "personal")) == {"s0": "ok", "s1": "ok", "s2": "ok"}


def test_every_path_of_a_read_only_context_is_read_only(seed):
    """Read-only travels with the paths, so a catalog a handler opens from any of them is
    read-only too, not only one opened with `for_tenant`."""
    home = seed("personal")
    reader = TenantContext.at(home, "personal", read_only=True)
    for path in (reader.root, reader.catalog_path("notes"), reader.files_root / "a", reader.temp):
        assert isinstance(path, ReadOnlyPath), path
    assert Catalog(reader.root / "catalogs" / "notes.sqlite").read_only
    writer = replace(reader, read_only=False)
    assert writer.root == reader.root and not isinstance(writer.root, ReadOnlyPath)
    assert isinstance(replace(writer, read_only=True).catalog_path("notes"), ReadOnlyPath)


def test_a_path_in_another_tenants_folder_is_refused(seed, tmp_path):
    home = seed("acme", "beta")
    t = home / "tenants"
    with pytest.raises(HandlerError) as e:
        refuse_other_tenant(home, "acme", t / "beta/files/x.csv", "their/x.csv")
    assert (e.value.code, e.value.category) == ("OTHER_TENANT_PATH", ErrorCategory.PERMISSION)
    assert e.value.message == "their/x.csv is in another tenant's folder"
    assert "'acme'" in e.value.hint
    assert refuse_other_tenant(home, "acme", t / "acme/files/x.csv", "x").area == "files"
    assert refuse_other_tenant(home, "acme", tmp_path / "x.csv", "x").area == "outside"
    for other in (t / "beta", t / "beta/catalogs/vault.sqlite", t / "gone/files/x.csv"):
        with pytest.raises(HandlerError):
            refuse_other_tenant(home, "acme", other, "x")


def test_a_link_into_another_tenant_is_refused_by_where_it_leads(seed, tmp_path, link):
    home = seed("acme", "beta")
    link(tmp_path / "shortcut", home / "tenants/beta/files")
    with pytest.raises(HandlerError) as e:
        refuse_other_tenant(home, "acme", tmp_path / "shortcut" / "x.csv", "x.csv")
    assert e.value.code == "OTHER_TENANT_PATH"


def test_every_tenant_may_read_personal_but_personal_reads_no_tenant(seed):
    home = seed("personal", "acme")
    mine = home / "tenants/personal/files/notes.md"
    assert refuse_other_tenant(home, "acme", mine, "notes.md").tenant == "personal"
    with pytest.raises(HandlerError) as e:
        refuse_other_tenant(home, "personal", home / "tenants/acme/files/x.csv", "x.csv")
    assert e.value.code == "OTHER_TENANT_PATH" and "'personal'" in e.value.hint


def test_another_tenant_is_found_by_file_identity_not_spelling(seed):
    """On a case-insensitive volume (Windows, macOS) TENANTS/Beta is beta's folder; on a
    case-sensitive one it is another folder, outside every tenant."""
    home = seed("personal", "acme", "beta")
    spelled = home / "TENANTS" / "Beta" / "files" / "x.csv"
    personal = home / "Tenants" / "PERSONAL" / "files"
    if case_insensitive(home / "tenants"):
        with pytest.raises(HandlerError) as e:
            refuse_other_tenant(home, "acme", spelled, "x.csv")
        assert e.value.code == "OTHER_TENANT_PATH"
        assert refuse_other_tenant(home, "acme", personal, "files").tenant == "personal"
        assert refuse_other_tenant(home, "acme", home / "TENANTS/ACME/files", "x").area == "files"
    else:
        assert refuse_other_tenant(home, "acme", spelled, "x.csv").area == "home"


# -- a runtime's tenant ------------------------------------------------------------------------


def test_a_runtimes_tenant_has_its_name_environment_and_the_calls_temp_folder_only(tmp_path):
    """Inside a ticket, the tenant is its name, its environment and the call's temp folder:
    catalogs and files stay in main, so reaching them is NOT_GRANTED, and nothing is made."""
    temp = tmp_path / "temp"
    temp.mkdir()
    t = TenantContext.for_runtime("acme", "dev", temp)
    assert (t.name, t.environment, t.archived, t.read_only) == ("acme", "dev", False, False)
    assert t.temp == temp and t.root == temp

    class Notes(Catalog):
        NAME = "notes"

    reaches = {
        "catalog_path": lambda: t.catalog_path("runs"),
        "files_root": lambda: t.files_root,
        "folders": lambda: t.folders,
        "a catalog": lambda: Notes.for_tenant(t),
    }
    for what, reach in reaches.items():
        with pytest.raises(HandlerError) as e:
            reach()
        assert (e.value.code, e.value.category) == ("NOT_GRANTED", ErrorCategory.PERMISSION), what
        # core's words only: how a plugin declares its reads and writes is dispatch's
        assert "main" in e.value.hint and "plan" not in e.value.hint, what
    assert list(temp.iterdir()) == []


def test_a_runtimes_tenant_refuses_a_name_the_rule_refuses(tmp_path):
    with pytest.raises(HandlerError) as e:
        TenantContext.for_runtime("Acme", None, tmp_path)
    assert e.value.code == "INVALID_NAME"


def is_a_test_runs_own(home: Path) -> bool:
    return home.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())


def test_a_test_that_undoes_its_monkeypatch_is_not_in_the_owners_home(monkeypatch, tmp_path):
    """`monkeypatch.undo()` takes back the TOFT_HOME the test was given too (`_toft_env`)."""
    monkeypatch.undo()
    assert toft_home() != tmp_path / "toft_home"  # it was taken back
    assert is_a_test_runs_own(toft_home())
    assert os.environ["PYTHON_KEYRING_BACKEND"] == "keyring.backends.fail.Keyring"


@pytest.mark.parametrize("given", [None, ""])
def test_nor_is_one_that_takes_toft_home_away(monkeypatch, given):
    """The user's folder is the test run's own as well."""
    monkeypatch.delenv("TOFT_HOME")
    if given is not None:
        monkeypatch.setenv("TOFT_HOME", given)
    assert toft_home().name == ".toft" and is_a_test_runs_own(toft_home())


@pytest.mark.parametrize("without", [(), ("TOFT_HOME",)])
def test_nor_is_a_program_it_starts_then(monkeypatch, without):
    monkeypatch.undo()
    for name in without:
        monkeypatch.delenv(name)
    code = (
        "import os; from toft.core.tenant import toft_home; "
        "print(toft_home()); print(os.environ['PYTHON_KEYRING_BACKEND'])"
    )
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    home, keyring = ran.stdout.splitlines()
    assert is_a_test_runs_own(Path(home)) and Path(home) == toft_home()
    assert keyring == "keyring.backends.fail.Keyring"


# -- the level last worked in ----------------------------------------------------------------------


def test_the_level_worked_in_last_is_the_first_of_those_that_are_remembered(tmp_path):
    assert last_worked(tmp_path) == ()
    for name in ("acme", "northwind", "personal", "acme"):
        worked_in(tmp_path, name)
    assert last_worked(tmp_path) == ("acme", "personal", "northwind")


def test_the_same_level_again_writes_nothing(tmp_path):
    worked_in(tmp_path, "acme")
    before = (tmp_path / "worked.json").stat()
    worked_in(tmp_path, "acme")
    assert (tmp_path / "worked.json").stat() == before
    assert [one.name for one in tmp_path.iterdir()] == ["worked.json"]


@pytest.mark.parametrize(
    "held", [b"", b"{", b"[]", b"7", b'{"levels": 3}', b'{"levels": [3, null, "../x", "A B"]}']
)
def test_a_note_that_cant_be_read_says_nothing_and_is_written_anew(tmp_path, held):
    (tmp_path / "worked.json").write_bytes(held)
    assert last_worked(tmp_path) == ()
    worked_in(tmp_path, "acme")
    assert last_worked(tmp_path) == ("acme",)


def test_a_home_that_is_gone_or_a_name_that_is_none_is_no_error(tmp_path):
    assert not worked_in(tmp_path / "gone", "acme")
    assert worked_in(tmp_path, "../acme")  # there is nothing to write again
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows holds a file that is open")
def test_a_note_that_another_program_reads_for_a_moment_is_written_after_it(tmp_path):
    worked_in(tmp_path, "acme")
    held = open(tmp_path / "worked.json", "rb")  # noqa: SIM115  (let go by the thread)
    letting_go = threading.Timer(0.2, held.close)
    letting_go.start()
    assert worked_in(tmp_path, "northwind")
    letting_go.join()
    assert last_worked(tmp_path) == ("northwind", "acme")


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows holds a file that is open")
def test_a_note_that_stays_held_is_not_taken_for_written(tmp_path, monkeypatch):
    monkeypatch.setattr(tenant, "WORKED_S", 0.05)
    worked_in(tmp_path, "acme")
    with open(tmp_path / "worked.json", "rb"):
        assert not worked_in(tmp_path, "northwind")
    assert [one.name for one in tmp_path.iterdir()] == ["worked.json"]
    assert last_worked(tmp_path) == ("acme",)
    assert worked_in(tmp_path, "northwind")  # what is done there next
    assert last_worked(tmp_path) == ("northwind", "acme")
