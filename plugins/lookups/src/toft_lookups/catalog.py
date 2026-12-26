"""`LookupCatalog`: the tenant's lookups, `catalogs/lookups.sqlite`. Each lookup is a name, its
value as JSON text, its tags (a JSON list), its description, and for a copy of one of
personal's, where it came from (`derived_from`).

The search index that `lookups.search` reads (`lookups_words`, FTS5) holds each lookup's
name, description, tags and value, under the lookup's rowid. Triggers keep it in step, so
every write to a row writes the index in the same statement and no crash can fall between
the two; `lookups.doctor` finds it out of step and makes it again from the rows. It holds the
text as `index_text` writes it; what a search shows is the row's.

Ported from debox dc3289409f21, `debox.registry.db` (migration 1) and
`debox.registry.lookups.LookupStore`, where a lookup was a namespace and a key."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from toft.core.search import IndexedCatalog, SearchIndex, Typed, index_text

SEARCH = "lookups_words"
_BEFORE = "lookups_search"  # the index that it took the place of
# what the index holds of a row (`new`, `old` or the table), in the index's column order:
# the tags as words (`fx iso`)
_VALUES = (
    "{0}.name",
    "{0}.description",
    "(SELECT group_concat(value, ' ') FROM json_each({0}.tags))",
    "{0}.value",
)
_INDEXED = "name, description, tags, value"


def _indexed(row: str) -> str:
    return ", ".join(index_text(value.format(row)) for value in _VALUES)


def _indexed_before(row: str) -> str:
    """The same as migration 1 has it."""
    return ", ".join(value.format(row) for value in _VALUES)


TRIGGERS = ("lookups_search_add", "lookups_search_drop", "lookups_search_change")


def _index(name: str, indexed: Callable[[str], str]) -> tuple[str, ...]:
    """The search index `name` and what keeps it in step, with what `indexed` has of a row."""
    return (
        f"""CREATE VIRTUAL TABLE {name} USING fts5(
        {_INDEXED}, tokenize = 'unicode61 remove_diacritics 2'
    )""",
        f"""CREATE TRIGGER {TRIGGERS[0]} AFTER INSERT ON lookups BEGIN
        INSERT INTO {name} (rowid, {_INDEXED}) VALUES (new.rowid, {indexed("new")});
    END""",
        f"""CREATE TRIGGER {TRIGGERS[1]} AFTER DELETE ON lookups BEGIN
        DELETE FROM {name} WHERE rowid = old.rowid;
    END""",
        f"""CREATE TRIGGER {TRIGGERS[2]} AFTER UPDATE ON lookups BEGIN
        DELETE FROM {name} WHERE rowid = old.rowid;
        INSERT INTO {name} (rowid, {_INDEXED}) VALUES (new.rowid, {indexed("new")});
    END""",
    )


# how a person rebuilds the index of their level, and of personal from a tenant
REPAIR = "toft lookups doctor --repair"
PERSONAL_REPAIR = "toft --tenant personal lookups doctor --repair"
# how a person brings personal's catalog up to date: a personal session opens it to write
UPGRADE = "toft --tenant personal lookups doctor"
WITHOUT_MARKS = 2  # the migration that made it find a word without its marks
INDEX = SearchIndex(
    name=SEARCH,
    before=_BEFORE,
    since=WITHOUT_MARKS,
    rows="lookups",
    what="the lookups",
    columns=tuple(_INDEXED.split(", ")),
    values=_indexed,
    triggers=TRIGGERS,
    statements=_index(SEARCH, _indexed),
    repair=REPAIR,
    personal_repair=PERSONAL_REPAIR,
)

MIGRATIONS = (
    ";\n".join(
        (
            """CREATE TABLE lookups (
        name TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        tags TEXT NOT NULL DEFAULT '[]',
        description TEXT,
        updated_at TEXT NOT NULL,
        derived_from TEXT
    )""",
            *_index(_BEFORE, _indexed_before),
            f"""INSERT INTO {_BEFORE} (rowid, {_INDEXED})
        SELECT rowid, {_indexed_before("lookups")} FROM lookups""",
        )
    ),
    # 2: a search index that finds a word without its marks (`index_text`):
    # `IndexedCatalog.migrated` makes it from the rows
    "",
)
# How much a match counts in each indexed column (bm25), in the index's order: the name most,
# then a tag, then the description and the value, so a lookup named by the words comes first.
WEIGHTS = {"name": 8.0, "description": 1.0, "tags": 2.0, "value": 1.0}
_RANK = f"bm25({SEARCH}, {', '.join(map(str, WEIGHTS.values()))})"
_COLUMNS = ("name", "value AS value_json", "tags", "description", "updated_at", "derived_from")


def _row(table: str = "") -> str:
    """The columns a `LookupRow` is read from, of `table` (`l.`): the value's size too."""
    columns = ", ".join(table + c for c in _COLUMNS)
    return f"{columns}, length(CAST({table}value AS BLOB)) AS bytes"


_ROW = _row()


def tag_set(tags: Iterable[str]) -> tuple[str, ...]:
    """Tags as the catalog keeps them: each once, sorted."""
    return tuple(sorted(set(tags)))


@dataclass(frozen=True, kw_only=True)
class LookupRow:
    """One lookup as the catalog keeps it: its value as JSON text (`value_json`; `value()`
    reads it), its tags (`tag_set`'s), and the value's size in bytes of UTF-8."""

    name: str
    value_json: str
    tags: tuple[str, ...]
    description: str | None
    updated_at: str
    derived_from: str | None  # a copy's: the lookup it was copied from (`personal:rates`)
    bytes: int

    @classmethod
    def read(cls, *, tags: str, **columns: Any) -> LookupRow:
        """The row from its columns: the tags read from their JSON list."""
        return cls(tags=tuple(json.loads(tags)), **columns)

    def same(self, value_json: str, tags: Iterable[str], description: str | None) -> bool:
        """Whether the row holds this value, these tags and this description already."""
        kept = (self.value_json, self.tags, self.description)
        return kept == (value_json, tag_set(tags), description)

    def value(self) -> Any:
        return json.loads(self.value_json)


@dataclass(frozen=True, kw_only=True)
class SearchHit:
    """A lookup `lookups.search` found, and whether it has the marks that were typed."""

    row: LookupRow
    as_typed: bool


def now() -> str:
    """A change's time: ISO 8601 in UTC, to the microsecond."""
    return datetime.now(UTC).isoformat(timespec="microseconds")


class LookupCatalog(IndexedCatalog):
    NAME = "lookups"
    MIGRATIONS = MIGRATIONS
    INDEX = INDEX

    def entry(self, name: str) -> LookupRow | None:
        return self.one(f"SELECT {_ROW} FROM lookups WHERE name = ?", (name,), row=LookupRow.read)

    def entries(self, tag: str | None = None) -> list[LookupRow]:
        """Every lookup by name; with `tag`, only those that have it."""
        return self.query(
            f"SELECT {_ROW} FROM lookups WHERE ? IS NULL"
            " OR EXISTS (SELECT 1 FROM json_each(tags) WHERE value = ?) ORDER BY name",
            (tag, tag),
            row=LookupRow.read,
        )

    def names(self) -> list[str]:
        return [r["name"] for r in self.query("SELECT name FROM lookups ORDER BY name")]

    def put(
        self,
        name: str,
        value_json: str,
        tags: Iterable[str],
        description: str | None,
        derived_from: str | None = None,
    ) -> LookupRow:
        """Keep `value_json` under `name` with `tags` (kept as `tag_set` gives them), made or
        replaced, changed now; the row. `derived_from` is what a copy was copied from."""
        tags_json = json.dumps(list(tag_set(tags)), ensure_ascii=False)
        (row,) = self.execute(
            "INSERT INTO lookups (name, value, tags, description, updated_at, derived_from)"
            " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (name) DO UPDATE SET"
            " value = excluded.value, tags = excluded.tags, description = excluded.description,"
            " updated_at = excluded.updated_at, derived_from = excluded.derived_from"
            f" RETURNING {_ROW}",
            (name, value_json, tags_json, description, now(), derived_from),
            row=LookupRow.read,
        )
        return row

    def drop(self, name: str) -> None:
        self.execute("DELETE FROM lookups WHERE name = ?", (name,))

    def matching(self, query: str, typed: Typed, limit: int) -> list[SearchHit]:
        """The lookups an FTS5 `query` matches, up to `limit`: those with the marks that were
        `typed` first, then the best."""
        said = " || char(10) || ".join(f"coalesce({v.format('l')}, '')" for v in _VALUES)
        marks, asked = (f"has_marks({said}, ?)", (typed.asked,)) if typed else ("1", ())
        found = self.query(
            f"SELECT {_row('l.')}, {marks} AS as_typed FROM {SEARCH}"
            f" JOIN lookups l ON l.rowid = {SEARCH}.rowid"
            f" WHERE {SEARCH} MATCH ? ORDER BY as_typed DESC, {_RANK}, l.name LIMIT ?",
            (*asked, query, limit),
        )
        hits = [SearchHit(as_typed=bool(r.pop("as_typed")), row=LookupRow.read(**r)) for r in found]
        return self.sure(hits, typed)
