"""`lookups.doctor`, which `toft doctor` runs: the search index out of step with the lookups
(SEARCH_INDEX_STALE, which `--repair` makes again from them), and from a tenant, personal's
catalog older than this toft (CATALOG_OUTDATED, which a personal session brings up to date)."""

from __future__ import annotations

import sqlite3

import pytest

import toft_lookups
from toft.core.tenant import TenantContext, toft_home
from toft.testing import inline_session, tenant_command

from .conftest import CURRENCY, ok, put, refused
from .test_levels import UPGRADE, outdate

REPAIR = "toft lookups doctor --repair"


# as a disk that fails overwrites it: every page of the search index, and the list of its parts
PAGES_ZERO = "UPDATE lookups_words_data SET block = zeroblob(length(block)) WHERE id > 10"
PARTS_ZERO = PAGES_ZERO.replace("id > 10", "id = 10")


def catalog_file(tenant: str = "t"):
    return TenantContext.at(toft_home(), tenant).catalog_path("lookups")


def damage(sql: str, tenant: str = "t") -> None:
    con = sqlite3.connect(catalog_file(tenant), autocommit=True)
    try:
        con.execute(sql)
    finally:
        con.close()


def codes(result) -> list[str]:
    return [f["code"] for f in ok(result).report["findings"]]


def test_a_level_with_no_lookups_or_a_sound_index_has_no_finding(s):
    assert ok(s.dispatch("lookups.doctor")).report == {"found": 0, "findings": []}
    put(s, "currency", CURRENCY)
    assert codes(s.dispatch("lookups.doctor")) == []


@pytest.mark.parametrize(
    "sql, what",
    [
        ("DROP TRIGGER lookups_search_change", "a trigger is missing"),
        ("DROP TABLE lookups_words", "the search index is missing"),
        ("DELETE FROM lookups_words", "holds other text than the lookups"),
        (PARTS_ZERO, "the search index is damaged"),
    ],
)
def test_a_stale_index_is_a_finding_that_repair_makes_again(s, sql, what):
    put(s, "currency", CURRENCY)
    damage(sql)
    found = s.dispatch("lookups.doctor")
    assert codes(found) == ["SEARCH_INDEX_STALE"]
    (w,) = found.warnings
    assert what in w.message and w.hint == REPAIR
    repaired = ok(s.dispatch("lookups.doctor", repair=True)).report
    assert [r["outcome"] for r in repaired["repaired"]] == ["fixed"]
    assert codes(s.dispatch("lookups.doctor")) == []
    put(s, "currency", {"978": "EUR"})  # the triggers keep it in step again
    found = ok(s.dispatch("lookups.search", text="EUR")).report["lookups"]
    assert [r["name"] for r in found] == ["currency"]


@pytest.mark.parametrize("sql", [PAGES_ZERO, PARTS_ZERO])
def test_an_overwritten_index_is_no_empty_answer_and_names_its_repair(s, sql):
    put(s, "currency", CURRENCY)
    damage(sql)
    (e,) = refused(s.dispatch("lookups.search", text="currency"), "SEARCH_INDEX_STALE").errors
    assert REPAIR in e.hint and "the lookups are whole" in e.message
    if sql == PARTS_ZERO:
        (e,) = refused(s.dispatch("lookups.set", name="rates", data=1), "SEARCH_INDEX_STALE").errors
        assert REPAIR in e.hint
    ok(s.dispatch("lookups.doctor", repair=True))
    put(s, "rates", 1)
    (found,) = ok(s.dispatch("lookups.search", text="currency")).report["lookups"]
    assert found["name"] == "currency"


@pytest.mark.parametrize("sql", [PAGES_ZERO, "DROP TABLE lookups_words"])
def test_personals_broken_index_leaves_personal_out_of_a_search_with_a_warning(s, personal, sql):
    put(personal, "rates", CURRENCY)
    put(s, "currency", CURRENCY)
    damage(sql, "personal")
    for text, names in (("currency", ["currency"]), ("rates", [])):
        found = ok(s.dispatch("lookups.search", text=text))
        assert [r["name"] for r in found.report["lookups"]] == names
        (w,) = found.warnings
        assert w.code == "SEARCH_INDEX_STALE" and "personal's lookups are left out" in w.message
        assert "toft --tenant personal lookups doctor --repair" in w.hint


def test_an_outdated_personal_is_a_finding_only_a_personal_session_fixes(s, personal, monkeypatch):
    put(personal, "rates", CURRENCY)
    outdate(monkeypatch)
    found = s.dispatch("lookups.doctor")
    assert codes(found) == ["CATALOG_OUTDATED"] and found.warnings[0].hint == UPGRADE
    repaired = s.dispatch("lookups.doctor", repair=True)
    assert [r["outcome"] for r in repaired.report["repaired"]] == ["failed"]
    assert UPGRADE in repaired.errors[0].hint
    assert codes(personal.dispatch("lookups.doctor")) == []  # it opens it to write
    assert codes(s.dispatch("lookups.doctor")) == []


def test_repair_is_refused_where_nothing_may_change(s):
    with inline_session("old", modules=(toft_lookups.MODULE,)) as old:
        put(old, "currency", CURRENCY)
    tenant_command("tenant.archive", name="old")
    with inline_session("old", modules=(toft_lookups.MODULE,)) as old:
        refused(old.dispatch("lookups.doctor", repair=True), "TENANT_ARCHIVED")
        assert codes(old.dispatch("lookups.doctor")) == []  # a plain run reads, archived too
    refused(s.personal.dispatch("lookups.doctor", repair=True), "PERSONAL_READ_ONLY")


def test_personal_read_from_a_tenant_is_checked_without_a_write(s, personal):
    put(personal, "rates", CURRENCY)
    assert codes(s.personal.dispatch("lookups.doctor")) == []
