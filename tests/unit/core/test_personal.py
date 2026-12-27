"""The personal level as a tenant reads it: `personal:NAME`, the read-only rule, and its
catalog opened read-only, an outdated one refused with the command that brings it up."""

from __future__ import annotations

import pytest

from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import ROW_NAME_RULE
from toft.core.personal import (
    OUTDATED,
    PERSONAL,
    PREFIX,
    LevelName,
    from_tenant,
    level_name,
    personal_catalog,
    personal_part,
    read_levels,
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


def test_a_name_is_the_level_s_own_or_personal_s_with_the_prefix():
    theirs = level_name("personal:rates", "the probe's name", from_tenant=True)
    assert (theirs, theirs.shown) == (LevelName("rates", personal=True), "personal:rates")
    mine = level_name("rates", "the probe's name", from_tenant=True)
    assert (mine, mine.shown) == (LevelName("rates"), "rates")
    # at personal itself the prefix names its own
    assert level_name("personal:rates", "the probe's name", from_tenant=False) == mine


@pytest.mark.parametrize("text", ["", "Rates", "personal:", "personal:Rates", "a b", "a" * 101])
def test_a_name_that_breaks_the_row_name_rule_is_refused_with_the_rule(text):
    with pytest.raises(HandlerError) as raised:
        level_name(text, "the probe's name", from_tenant=True)
    error = raised.value
    assert (error.code, error.message) == ("INVALID_NAME", "the probe's name breaks the name rule")
    assert ROW_NAME_RULE in (error.hint or "")


def test_a_change_to_one_of_personal_s_things_from_a_tenant_is_refused():
    refuse_change(False, "x.set")
    with pytest.raises(HandlerError) as raised:
        refuse_change(True, "x.set")
    assert raised.value.code == "PERSONAL_READ_ONLY"
    assert raised.value.category is ErrorCategory.PERMISSION
    assert "x.set" in raised.value.message and "personal session" in raised.value.hint


@pytest.fixture(autouse=True)
def the_levels_folders():
    for name in ("acme", PERSONAL):
        (TenantContext.at(toft_home(), name).root / "catalogs").mkdir(parents=True)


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


def levels(tenant: str) -> list[tuple[bool, list[str] | None, str | None]]:
    """Each level `read_levels` reads from `tenant`: whether it is personal's, what its catalog
    holds (None: it has none open), and the code it was left out with."""
    context = TenantContext.at(toft_home(), tenant)
    found = []
    for level in read_levels(Probe, context, UPGRADE, "probes"):
        held = level.catalog and [r["v"] for r in level.catalog.query("SELECT v FROM a")]
        found.append((level.personal, held, level.left_out and level.left_out.code))
    return found


def put(tenant: str, value: str) -> None:
    with Probe.for_tenant(TenantContext.at(toft_home(), tenant)) as catalog:
        catalog.execute("INSERT INTO a (v) VALUES (?)", (value,))


def test_a_tenant_reads_its_own_catalog_then_personal_s_and_personal_only_its_own():
    assert levels("acme") == [(False, None, None), (True, None, None)]
    put("acme", "ours")
    put(PERSONAL, "mine")
    assert levels("acme") == [(False, ["ours"], None), (True, ["mine"], None)]
    assert levels(PERSONAL) == [(False, ["mine"], None)]


def test_an_outdated_personal_is_left_out_with_why_and_the_tenant_s_own_still_read(monkeypatch):
    put("acme", "ours")
    put(PERSONAL, "mine")
    monkeypatch.setattr(Probe, "MIGRATIONS", (*Probe.MIGRATIONS, "CREATE TABLE later (x)"))
    assert levels("acme") == [(False, ["ours"], None), (True, None, OUTDATED)]
    *_, theirs = read_levels(Probe, TenantContext.at(toft_home(), "acme"), UPGRADE, "probes")
    assert theirs.left_out is not None and UPGRADE in (theirs.left_out.hint or "")
    message = theirs.left_out.message
    assert message.startswith("personal's probes are left out: personal's probe catalog is older")
