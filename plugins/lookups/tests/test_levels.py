"""Lookups at each level: an archived tenant reads them and changes none (TENANT_ARCHIVED); a
tenant session reads personal's with the `personal:` prefix and changes none of them
(PERSONAL_READ_ONLY); a personal session's prefix names its own."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

import toft_lookups
from toft.session import Session
from toft.testing import inline_session

from .conftest import CURRENCY, ok, put, refused, tenant_command


@pytest.fixture
def personal(s) -> Iterator[Session]:
    """A personal session beside `s` (tenant t, which made personal with it)."""
    with inline_session("personal", modules=(toft_lookups.MODULE,)) as session:
        yield session


def names(result) -> list[str]:
    return [r["name"] for r in ok(result).report["lookups"]]


def test_an_archived_tenant_reads_its_lookups_and_changes_none(s):
    put(s, "currency", CURRENCY)
    with inline_session("old", modules=(toft_lookups.MODULE,)) as old:
        put(old, "currency", CURRENCY)
    tenant_command("tenant.archive", name="old")
    with inline_session("old", modules=(toft_lookups.MODULE,)) as old:
        for op, params in (("lookups.set", {"data": 1}), ("lookups.remove", {})):
            refused(old.dispatch(op, name="currency", **params), "TENANT_ARCHIVED")
        assert ok(old.dispatch("lookups.get", name="currency")).report["value"] == CURRENCY
        assert names(old.dispatch("lookups.list")) == ["currency"]
        assert names(old.dispatch("lookups.search", text="VND")) == ["currency"]


def test_a_tenant_reads_personal_s_lookups_with_the_prefix(s, personal):
    put(personal, "currency", CURRENCY, tags=("fx",))
    put(s, "currency", {"own": True})  # a plain name is always the tenant's own
    mine = ok(s.dispatch("lookups.get", name="currency")).report
    theirs = ok(s.dispatch("lookups.get", name="personal:currency")).report
    assert (mine["value"], theirs["value"]) == ({"own": True}, CURRENCY)
    assert theirs["name"] == "personal:currency"
    assert names(s.dispatch("lookups.list")) == ["currency", "personal:currency"]
    assert names(s.dispatch("lookups.list", tag="fx")) == ["personal:currency"]
    assert names(s.dispatch("lookups.search", text="VND")) == ["personal:currency"]


def test_a_tenant_changes_none_of_personal_s_lookups(s, personal):
    put(personal, "currency", CURRENCY)
    for op, params in (("lookups.set", {"data": 1}), ("lookups.remove", {})):
        error = refused(s.dispatch(op, name="personal:currency", **params), "PERSONAL_READ_ONLY")
        assert "personal session" in error.errors[0].hint
        refused(s.personal.dispatch(op, name="currency", **params), "PERSONAL_READ_ONLY")
    assert ok(personal.dispatch("lookups.get", name="currency")).report["value"] == CURRENCY


def test_personal_read_through_s_personal_is_personal_s_own(s, personal):
    put(personal, "currency", CURRENCY)
    got = ok(s.personal.dispatch("lookups.get", name="currency")).report
    assert (got["name"], got["value"]) == ("currency", CURRENCY)
    assert names(s.personal.dispatch("lookups.list")) == ["currency"]


def test_an_unknown_personal_name_is_refused_with_personal_s_close_names(s, personal):
    put(personal, "currency", CURRENCY)
    put(s, "branch", {"001": 10})
    error = refused(s.dispatch("lookups.get", name="personal:curency"), "LOOKUP_NOT_FOUND")
    hint = error.errors[0].hint
    assert "Did you mean `personal:currency`?" in hint and "branch" not in hint


def test_a_tenant_reads_personal_before_it_has_any_lookup(s):
    assert names(s.dispatch("lookups.list")) == []
    refused(s.dispatch("lookups.get", name="personal:currency"), "LOOKUP_NOT_FOUND")


def test_a_personal_session_s_prefix_names_its_own(s, personal):
    put(personal, "personal:currency", CURRENCY)
    assert ok(personal.dispatch("lookups.get", name="currency")).report["value"] == CURRENCY
    got = ok(personal.dispatch("lookups.get", name="personal:currency")).report
    assert got["name"] == "currency"
    assert names(personal.dispatch("lookups.list")) == ["currency"]
    ok(personal.dispatch("lookups.remove", name="personal:currency"))
    assert names(personal.dispatch("lookups.list")) == []
    assert names(s.dispatch("lookups.list")) == []  # a personal session reads no tenant
