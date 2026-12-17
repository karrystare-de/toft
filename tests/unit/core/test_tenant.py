"""toft.core.tenant: TOFT_HOME, the tenant name rule, a tenant's context, which tenant a call
runs in, and that a path in another tenant's folder is refused."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.catalog import Catalog
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import case_insensitive
from toft.core.tenant import (
    NAME_RULE,
    TenantContext,
    check_name,
    refuse_other_tenant,
    resolve_tenant,
    toft_home,
)
from toft.dispatch import (
    Dispatcher,
    Handler,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
)
from toft.tenants import MODULE as TENANTS


def test_toft_home_is_the_variable_or_dot_toft_in_the_user_folder(monkeypatch, tmp_path):
    assert toft_home() == tmp_path / "toft_home"  # the root conftest sets it
    monkeypatch.delenv("TOFT_HOME")
    assert toft_home() == Path.home() / ".toft"
    monkeypatch.setenv("TOFT_HOME", "")  # set but empty: not a folder
    assert toft_home() == Path.home() / ".toft"


@pytest.fixture
def root(tmp_path) -> Path:
    return tmp_path / "toft_home" / "tenants" / "acme"


def test_a_context_gives_its_catalogs_files_and_temp(root):
    ctx = TenantContext("acme", root, "prod", False)
    assert (ctx.name, ctx.root, ctx.environment, ctx.archived) == ("acme", root, "prod", False)
    assert ctx.catalog_path("vault") == root / "catalogs" / "vault.sqlite"
    assert ctx.files_root == root / "files"
    assert ctx.temp == root / "temp"


def test_a_context_is_frozen(root):
    ctx = TenantContext("acme", root, None, False)
    with pytest.raises(FrozenInstanceError):
        ctx.archived = True  # type: ignore[misc]


def test_a_modules_catalog_opens_in_the_contexts_catalogs_folder(root):
    class Notes(Catalog):
        NAME = "notes"

    ctx = TenantContext("acme", root, None, False)
    assert Notes.for_tenant(ctx).path == root / "catalogs" / "notes.sqlite"


GOOD = ["acme", "a", "7", "acme_2-b", "x" * 100, "personal", "con1", "prod"]
BAD = ["Acme", "a b", "-x", "_x", "", "x" * 101, "../x", "dev.1", "a/b", "é", "acme\n"]
RESERVED = ["con", "nul", "aux", "prn", "com1", "com0", "lpt9"]


@pytest.mark.parametrize("name", GOOD)
def test_a_name_that_follows_the_rule_is_kept(name):
    assert check_name(name) == name


@pytest.mark.parametrize("name", BAD + RESERVED)
def test_a_name_that_breaks_the_rule_or_is_reserved_is_invalid_name(name):
    with pytest.raises(HandlerError) as e:
        check_name(name)
    assert (e.value.code, e.value.category) == ("INVALID_NAME", ErrorCategory.INVALID_INPUT)
    assert NAME_RULE in e.value.hint and "Windows reserved name" in e.value.hint
    if len(name) > 1:  # what was typed may be anything: it is never repeated
        assert name not in e.value.message
        assert name in RESERVED or name not in e.value.hint  # the hint lists the reserved


def test_the_message_says_which_rule_and_what_was_named():
    with pytest.raises(HandlerError) as e:
        check_name("con", "environment name")
    assert e.value.message == "environment name is a Windows reserved name"
    with pytest.raises(HandlerError) as e:
        check_name("Acme")
    assert e.value.message == "tenant name breaks the name rule"
    with pytest.raises(HandlerError) as e:
        check_name(7)  # type: ignore[arg-type]
    assert e.value.message == "tenant name is not text"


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


def create(*names: str) -> Path:
    """Create tenants through the tenant commands; TOFT_HOME."""
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(TENANTS)
        for name in names:
            assert d.dispatch("tenant.create", name=name).status is Status.SUCCESS
    return toft_home()


def refused(home: Path, requested: str | None, code: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        resolve_tenant(home, requested)
    assert e.value.code == code and e.value.hint
    return e.value


def test_the_only_employer_tenant_is_taken_personal_is_not_counted():
    home = create("acme")
    ctx = resolve_tenant(home, None)
    assert ctx == TenantContext("acme", home / "tenants" / "acme", None, False)
    assert resolve_tenant(home, "personal").name == "personal"  # named, it is taken


def test_with_no_tenant_the_hint_says_how_to_create_one():
    home = toft_home()
    e = refused(home, None, "TENANT_REQUIRED")
    assert e.hint == "Run: toft tenant create NAME"
    assert not home.exists()  # resolving makes nothing


def test_with_two_employer_tenants_one_must_be_named_and_the_hint_lists_them():
    home = create("beta", "acme")
    e = refused(home, None, "TENANT_REQUIRED")
    assert "acme, beta" in e.hint and "TOFT_TENANT=NAME" in e.hint and "--tenant" in e.hint
    assert resolve_tenant(home, "beta").name == "beta"


def test_toft_tenant_comes_before_the_only_employer_tenant(monkeypatch):
    home = create("acme")
    monkeypatch.setenv("TOFT_TENANT", "personal")
    assert resolve_tenant(home, None).name == "personal"
    create("beta")
    monkeypatch.setenv("TOFT_TENANT", "beta")
    assert resolve_tenant(home, None).name == "beta"
    assert resolve_tenant(home, "beta").name == "beta"  # naming it again is fine


def test_asking_for_another_tenant_than_toft_tenant_is_locked(monkeypatch):
    home = create("acme", "beta")
    monkeypatch.setenv("TOFT_TENANT", "acme")
    for other in ("beta", "personal"):
        e = refused(home, other, "TENANT_LOCKED")
        assert e.category is ErrorCategory.PERMISSION
        assert "'acme'" in e.message and "TOFT_TENANT" in e.hint


def test_an_unknown_tenant_is_not_found_with_the_close_name(monkeypatch):
    home = create("acme")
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


def test_the_context_of_an_archived_tenant_says_archived_and_refuses_changes():
    home = create("acme")
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(TENANTS)
        d.dispatch("tenant.archive", name="acme")
        archived = resolve_tenant(home, "acme")
        assert archived.archived is True
        assert codes(archived) == {"s0": "ok", "s1": "TENANT_ARCHIVED", "s2": "TENANT_ARCHIVED"}
        d.dispatch("tenant.unarchive", name="acme")
        live = resolve_tenant(home, "acme")
        assert live.archived is False
        assert codes(live) == {"s0": "ok", "s1": "ok", "s2": "ok"}


def test_a_path_in_another_tenants_folder_is_refused(tmp_path):
    home = create("acme", "beta")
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


def test_a_link_into_another_tenant_is_refused_by_where_it_leads(tmp_path, link):
    home = create("acme", "beta")
    link(tmp_path / "shortcut", home / "tenants/beta/files")
    with pytest.raises(HandlerError) as e:
        refuse_other_tenant(home, "acme", tmp_path / "shortcut" / "x.csv", "x.csv")
    assert e.value.code == "OTHER_TENANT_PATH"


def test_every_tenant_may_read_personal_but_personal_reads_no_tenant():
    home = create("acme")
    mine = home / "tenants/personal/files/notes.md"
    assert refuse_other_tenant(home, "acme", mine, "notes.md").tenant == "personal"
    with pytest.raises(HandlerError) as e:
        refuse_other_tenant(home, "personal", home / "tenants/acme/files/x.csv", "x.csv")
    assert e.value.code == "OTHER_TENANT_PATH" and "'personal'" in e.value.hint


def test_another_tenant_is_found_by_file_identity_not_spelling():
    """On a case-insensitive volume (Windows, macOS) TENANTS/Beta is beta's folder; on a
    case-sensitive one it is another folder, outside every tenant."""
    home = create("acme", "beta")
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
