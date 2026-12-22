"""`LookupCatalog`: the tenant's lookups, `catalogs/lookups.sqlite`. Each lookup is a name, its
value as JSON text, its tags (a JSON list), its description, and for a copy of one of
personal's, where it came from (`derived_from`).

The search index that `lookups.search` reads (`lookups_search`, FTS5) holds each lookup's
name, description, tags and value, under the lookup's rowid. Triggers keep it in step, so
every write to a row writes the index in the same statement and no crash can fall between
the two; `lookups.doctor` finds it out of step and makes it again from the rows.

Ported from debox dc3289409f21, `debox.registry.db` (migration 1) and
`debox.registry.lookups.LookupStore`, where a lookup was a namespace and a key."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from toft.core.search import HIGHLIGHT, IndexedCatalog, SearchIndex, bounded_snippet

SEARCH = "lookups_search"
# what the index holds of a row (`new`, `old` or the table), in the index's column order:
# the tags as words (`fx iso`)
_TAGS = "(SELECT group_concat(value, ' ') FROM json_each({0}.tags))"
_INDEXED = "name, description, tags, value"


def _indexed(row: str) -> str:
    return f"{row}.name, {row}.description, {_TAGS.format(row)}, {row}.value"


TRIGGERS = ("lookups_search_add", "lookups_search_drop", "lookups_search_change")
# The search index and what keeps it in step, filled from the rows: migration 1 makes it, and
# `rebuild_index` makes it again.
SEARCH_INDEX = (
    f"""CREATE VIRTUAL TABLE {SEARCH} USING fts5(
        {_INDEXED}, tokenize = 'unicode61 remove_diacritics 2'
    )""",
    f"""CREATE TRIGGER {TRIGGERS[0]} AFTER INSERT ON lookups BEGIN
        INSERT INTO {SEARCH} (rowid, {_INDEXED}) VALUES (new.rowid, {_indexed("new")});
    END""",
    f"""CREATE TRIGGER {TRIGGERS[1]} AFTER DELETE ON lookups BEGIN
        DELETE FROM {SEARCH} WHERE rowid = old.rowid;
    END""",
    f"""CREATE TRIGGER {TRIGGERS[2]} AFTER UPDATE ON lookups BEGIN
        DELETE FROM {SEARCH} WHERE rowid = old.rowid;
        INSERT INTO {SEARCH} (rowid, {_INDEXED}) VALUES (new.rowid, {_indexed("new")});
    END""",
    f"""INSERT INTO {SEARCH} (rowid, {_INDEXED})
        SELECT rowid, {_indexed("lookups")} FROM lookups""",
)
# how a person rebuilds the index of their level, and of personal from a tenant
REPAIR = "toft lookups doctor --repair"
PERSONAL_REPAIR = "toft --tenant personal lookups doctor --repair"
# how a person brings personal's catalog up to date: a personal session opens it to write
UPGRADE = "toft --tenant personal lookups doctor"
INDEX = SearchIndex(
    name=SEARCH,
    rows="lookups",
    what="the lookups",
    columns=tuple(_INDEXED.split(", ")),
    values=_indexed,
    triggers=TRIGGERS,
    statements=SEARCH_INDEX,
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
            *SEARCH_INDEX,
        )
    ),
)
# a snippet's words around the match, at most (each cut by `bounded_snippet` too)
SNIPPET_WORDS = 12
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
    """A lookup `lookups.search` found, and its snippet: a few words around the matched ones,
    each between `HIGHLIGHT`s."""

    row: LookupRow
    snippet: str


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

    def matching(self, query: str, limit: int) -> list[SearchHit]:
        """The lookups an FTS5 `query` matches, the best first, up to `limit`."""
        found = self.query(
            f"SELECT {_row('l.')}, snippet({SEARCH}, -1, ?, ?, '…', {SNIPPET_WORDS}) AS snippet"
            f" FROM {SEARCH} JOIN lookups l ON l.rowid = {SEARCH}.rowid"
            f" WHERE {SEARCH} MATCH ? ORDER BY {_RANK}, l.name LIMIT ?",
            (HIGHLIGHT, HIGHLIGHT, query, limit),
        )
        return [
            SearchHit(
                row=LookupRow.read(**_without(r, "snippet")),
                snippet=bounded_snippet(r["snippet"]),
            )
            for r in found
        ]


def _without(row: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k != key}
