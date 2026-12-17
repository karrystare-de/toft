"""toft.core.tenant: TOFT_HOME, the tenant name rule and a tenant's context."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import NAME_RULE, TenantContext, check_name, toft_home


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
