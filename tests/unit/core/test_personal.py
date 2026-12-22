"""The personal level as a tenant reads it: `personal:NAME`, the read-only rule, and its
catalog opened read-only, an outdated one refused with the command that brings it up."""

from __future__ import annotations

import pytest

from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import (
    OUTDATED,
    PERSONAL,
    PREFIX,
    from_tenant,
    personal_catalog,
    personal_part,
    refuse_change,
)
from toft.core.tenant import TenantContext, toft_home

UPGRADE = "toft --tenant personal probe doctor"


class Probe(Catalog):
    NAME = "probe"
    MIGRATIONS = ("CREATE TABLE a (v TEXT)",)


class Named:
    def __init__(self, name: str) -> None:
        self.name = name


def test_the_prefix_names_one_of_personal_s_things_from_a_tenant():
    assert f"{PERSONAL}:" == PREFIX
    assert (personal_part("personal:rates"), personal_part("rates")) == ("rates", None)
    assert from_tenant(Named("acme")) and not from_tenant(Named(PERSONAL))


def test_a_change_to_one_of_personal_s_things_from_a_tenant_is_refused():
    refuse_change(False, "x.set")
    with pytest.raises(HandlerError) as raised:
        refuse_change(True, "x.set")
    assert raised.value.code == "PERSONAL_READ_ONLY"
    assert raised.value.category is ErrorCategory.PERMISSION
    assert "x.set" in raised.value.message and "personal session" in raised.value.hint


def personal_file():
    return TenantContext.at(toft_home(), PERSONAL).catalog_path("probe")


def test_personal_s_catalog_is_none_until_personal_has_one_and_then_reads_only():
    assert personal_catalog(Probe, UPGRADE) is None
    assert not personal_file().exists()
    with Probe(personal_file()) as own:
        own.execute("INSERT INTO a (v) VALUES ('kept')")
    catalog = personal_catalog(Probe, UPGRADE)
    assert catalog is not None
    with catalog:
        assert catalog.read_only and catalog.query("SELECT v FROM a") == [{"v": "kept"}]


def test_an_outdated_personal_catalog_says_how_to_bring_it_up_to_date(monkeypatch):
    with Probe(personal_file()):
        pass
    monkeypatch.setattr(Probe, "MIGRATIONS", (*Probe.MIGRATIONS, "CREATE TABLE b (v TEXT)"))
    with pytest.raises(HandlerError) as raised:
        personal_catalog(Probe, UPGRADE)
    assert raised.value.code == OUTDATED == "CATALOG_OUTDATED"
    assert raised.value.message.startswith("personal's probe catalog is older than this toft")
    assert UPGRADE in raised.value.hint
    assert raised.value.__cause__ is None and raised.value.__suppress_context__
