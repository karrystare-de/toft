"""The lookups catalog keeps its own formats: a lookup's tags as a sorted JSON list of each
tag once, and its value as JSON text (`value_json`), read back as the value (`value()`)."""

from __future__ import annotations

import json
import sqlite3

from toft.core.tenant import TenantContext, toft_home
from toft_lookups.catalog import LookupCatalog


def stored(catalog: LookupCatalog, name: str) -> tuple[str, str]:
    con = sqlite3.connect(catalog.path)
    try:
        return con.execute("SELECT value, tags FROM lookups WHERE name = ?", (name,)).fetchone()
    finally:
        con.close()


def test_the_catalog_keeps_tags_sorted_once_each_and_none_as_an_empty_list():
    tenant = TenantContext.at(toft_home(), "t")
    (tenant.root / "catalogs").mkdir(parents=True)
    with LookupCatalog.for_tenant(tenant) as catalog:
        row = catalog.put("fx", '{"704": "VND"}', ("iso", "fx", "iso"), None)
        assert row.tags == ("fx", "iso") and row.value_json == '{"704": "VND"}'
        assert row.value() == {"704": "VND"}
        bare = catalog.put("bare", "1", (), "a note")
        assert bare.tags == () and catalog.entry("bare") == bare
        assert row.same('{"704": "VND"}', ("iso", "fx"), None)
        assert not row.same('{"704": "VND"}', ("fx",), None)
    assert stored(catalog, "fx") == ('{"704": "VND"}', json.dumps(["fx", "iso"]))
    assert stored(catalog, "bare") == ("1", "[]")
