"""`ModuleSpec.catalog`: every module names the class of the catalog it keeps, so a restore can
migrate and settle the backup's copy of each one."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from toft.core.catalog import Catalog
from toft.modules import MODULES

ROOT = Path(__file__).parents[2]
NAMED = re.compile(r'^    NAME = "([a-z]+)"$', re.MULTILINE)
CATALOGS = {m.name: m.catalog for m in MODULES if m.catalog is not None}

# A restore puts a backup's copy of each catalog in place, while the tenant's `temp/` (the trash,
# temp scopes), sessions, jobs and processes stay today's. So a table or a column about any of
# those, or about a run (an undo names one), is one a restore must have an answer for.
OF_NOW = re.compile(
    r"trash|temp|session|token|ticket|^jobs?$|process|(^|_)pid$|(^|_)run(_id)?s?$|"
    r"(^|_)locks?$|undo|^changes$|^begun(_at)?$|draft|writer"
)


def about_now(cls: type[Catalog], folder: Path) -> set[str]:
    """The tables and columns of a catalog whose names say that they are about such things."""
    found = set()
    with cls(folder / f"{cls.NAME}.sqlite") as catalog:
        for table in catalog.query("SELECT name FROM sqlite_schema WHERE type = 'table'"):
            if OF_NOW.search(table["name"]):
                found.add(table["name"])
            for column in catalog.query(f"SELECT name FROM pragma_table_info('{table['name']}')"):
                if OF_NOW.search(column["name"]):
                    found.add(f"{table['name']}.{column['name']}")
    return found


def without_an_answer(cls: type[Catalog], folder: Path) -> set[str]:
    return about_now(cls, folder) if cls.carry_over is Catalog.carry_over else set()


def test_every_catalog_is_named_by_its_module():
    places = [*(ROOT / "src/toft").glob("*/catalog.py"), *ROOT.glob("plugins/*/src/*/catalog.py")]
    kept = {n for p in places for n in NAMED.findall(p.read_text(encoding="utf-8"))}
    named = {m.name: m.catalog.NAME for m in MODULES if m.catalog is not None}
    assert named == {name: name for name in kept}
    assert {"artifacts", "runs", "sessions", "storage", "vault", "lookups", "work"} <= kept


@pytest.mark.parametrize("module", CATALOGS)
def test_a_catalog_about_what_a_restore_leaves_alone_says_what_becomes_of_it(tmp_path, module):
    """`Catalog.carry_over`: without it a restored level has rows about another level's trash,
    processes and undos."""
    assert without_an_answer(CATALOGS[module], tmp_path) == set()


def test_a_new_catalog_that_says_nothing_is_found(tmp_path):
    class New(Catalog):
        NAME = "new"
        MIGRATIONS = (
            "CREATE TABLE kept (id TEXT, note TEXT)",
            "CREATE TABLE rows (id TEXT, trash_id TEXT, temp_scope TEXT, pid INTEGER, run_id TEXT)",
        )

    found = {"rows.trash_id", "rows.temp_scope", "rows.pid", "rows.run_id"}
    assert without_an_answer(New, tmp_path) == found

    class Settled(New):
        def carry_over(self, today):
            pass

    assert without_an_answer(Settled, tmp_path) == set()
