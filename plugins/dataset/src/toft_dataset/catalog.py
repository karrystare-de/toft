"""The dataset catalog: each lake table's note and contract, kept in main (light: no driver).

One row per table, keyed by its lake's scope id and its folder's name (`Key`), so an alias
change (`toft storage mark --alias`) or a scope rename keeps both, and a new lake that takes
an old alias starts with none. A dropped table's row is marked with its trash id: writes,
`check` and `show` don't see it until `dataset.restore` clears the mark. A row with neither a
note nor a contract is removed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any, NamedTuple, Self

from toft.core import rules as core_rules
from toft.core.catalog import Catalog, Row
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft_dataset.refs import Located

MIGRATIONS = (
    """
    CREATE TABLE entries (
        lake_id TEXT NOT NULL,
        folder TEXT NOT NULL,
        note TEXT,
        rules_json TEXT,
        updated_at TEXT NOT NULL,
        trash_id TEXT,
        PRIMARY KEY (lake_id, folder)
    );
    CREATE INDEX entries_trash ON entries (trash_id) WHERE trash_id IS NOT NULL
    """,
)
_THIS = "WHERE lake_id = ? AND folder = ?"  # a Key's row
_LIVE = f"{_THIS} AND trash_id IS NULL"


class Key(NamedTuple):
    """A table's place: its lake's scope id and its folder in the lake."""

    lake_id: str
    folder: str


def key_of(found: Located) -> Key:
    return Key(found.lake_id, found.ref.table)


@dataclass(frozen=True)
class Entry:
    """A table's note and its contract's rules (None when it has none, or when they can't be
    read: `unreadable` then says why, by the error's type or code only). `lakes`: the lake of
    each table its relationship rules name (`alias.table`) when it was set, by its scope id,
    as the alias may be another lake's since. `contract_id` is another each time a contract is
    set, and `set_at` the table's newest version then: later ones were written under it.
    `digest` is another when the note or the stored contract is."""

    note: str | None
    rules: list[dict[str, Any]] | None
    updated_at: str
    unreadable: str | None = None
    lakes: dict[str, str] = field(default_factory=dict)
    contract_id: str | None = None
    set_at: int | None = None
    digest: str = ""

    def told(self, made: Mapping[str, Any]) -> dict[str, Any]:
        """What a read of the version `made` (as `tables.describe` tells it) says of the
        contract: how many rules, its `id`, `checked_as` (what a `dataset.check` of this
        contract at this version keeps in run history), and `tested`: whether the write that
        made the version tested its rows by it, as every write of toft's does."""
        if self.unreadable is not None:
            return {"unreadable": True}
        if self.rules is None:
            return {"count": 0}
        if made["run_id"] is None:  # nobody tested what another tool wrote
            tested = False
        elif self.set_at is None:  # set before a contract kept that
            tested = (made["at"] or "") > self.updated_at
        else:
            tested = made["version"] > self.set_at
        return {
            "count": len(self.rules),
            "id": self.contract_id,
            "checked_as": checked_as(self.contract_id, made["version"]),
            "tested": tested,
        }


NO_ENTRY = Entry(None, None, "")


def checked_as(contract_id: str | None, version: int) -> str | None:
    """A contract at a version of its table, as `dataset.check` keeps it in run history."""
    return None if contract_id is None else f"{contract_id}@{version}"


def mark_of(stamp: str, entry: Entry | None) -> str:
    """What is another once the table (its log's `stamp`), its note or its contract is."""
    return f"{stamp}.{entry.digest}" if entry is not None else stamp


@dataclass(frozen=True)
class Stored:
    """A row as the doctor reads it: the table's key, its entry, and the trash id that hides
    a dropped table's (None while the table is live)."""

    key: Key
    entry: Entry
    trash_id: str | None


@dataclass(frozen=True)
class Change:
    """What a change found: whether the table had a contract, and the trash id of a dropped
    table's entry it replaced (restoring that table then brings back neither); and the id of the
    contract it set."""

    had_rules: bool
    replaced_dropped: str | None
    contract_id: str | None = None


class DatasetCatalog(Catalog):
    NAME = "dataset"
    MIGRATIONS = MIGRATIONS

    def carry_over(self, today: Self | None) -> None:
        """The trash stays today's in a restore, and so do the entries of the tables in it, which
        `dataset.restore` makes live again. A table that is live in the backup keeps its own,
        though one of its name was dropped since: a table has one row."""
        if today is None:
            return
        with self.transaction():
            self.execute("DELETE FROM entries WHERE trash_id IS NOT NULL")
            self.take_rows(today, "entries", "trash_id IS NOT NULL", over=False)

    def entry(self, key: Key) -> Entry | None:
        """The table's entry; None when it has none, or only a dropped table's."""
        row = self._live(key)
        return None if row is None else _read(row)

    def _live(self, key: Key) -> Row | None:
        return self.one(f"SELECT note, rules_json, updated_at FROM entries {_LIVE}", key)

    def entries(self) -> list[Stored]:
        """Every row, live and dropped, by lake and folder, one whose rules can't be read
        too. One SELECT: a consistent read that waits for no writer."""
        rows = self.query("SELECT * FROM entries ORDER BY lake_id, folder")
        return [Stored(Key(r["lake_id"], r["folder"]), _read(r), r["trash_id"]) for r in rows]

    def set_note(
        self, key: Key, note: str | None, now: str, *, was: str | None = None
    ) -> Change | None:
        """Set the table's note (None clears it). Its contract stays as it is stored, unread,
        a damaged one too. `was`: the note it is to replace ("" for none); None is returned, and
        nothing done, when the table has another."""
        with self.transaction():
            row = self._live(key)
            if was is not None and was != ((row and row["note"]) or ""):
                return None
            return self._put(key, row, note, None if row is None else row["rules_json"], now)

    def set_rules(
        self,
        key: Key,
        rules: list[dict[str, Any]] | None,
        now: str,
        *,
        lakes: Mapping[str, str] | None = None,
        version: int | None = None,
        replaces: str | None = None,
    ) -> Change | None:
        """Replace the table's contract (None removes it) and the `lakes` its rules name, a
        damaged one too: that is how it is put right. Its note stays. `version`: the table's
        newest one, which no write has tested by these rules. `replaces`: the id of the contract
        it is to replace ("" for none); None is returned, and nothing done, when the table has
        another."""
        contract_id = new_id()
        contract = {"id": contract_id, "set_at": version, "lakes": dict(lakes or {})}
        kept = None if rules is None else json.dumps({**contract, "rules": rules})
        with self.transaction():
            row = self._live(key)
            if replaces is not None and replaces != ((row and _read(row).contract_id) or ""):
                return None
            note = None if row is None else row["note"]
            change = self._put(key, row, note, kept, now)
        return change if rules is None else replace(change, contract_id=contract_id)

    def mark(self, key: Key, trash_id: str) -> None:
        """Hide the dropped table's entry, tied to its trash item."""
        self.execute(f"UPDATE entries SET trash_id = ? {_LIVE}", (trash_id, *key))

    def unmark(self, trash_id: str) -> Key | None:
        """Make the entry the drop with this trash id hid live again: whose it is, or None
        when that drop hid none (or a new table's took its place)."""
        with self.transaction():
            row = self.one("SELECT lake_id, folder FROM entries WHERE trash_id = ?", (trash_id,))
            if row is None:
                return None
            self.execute("UPDATE entries SET trash_id = NULL WHERE trash_id = ?", (trash_id,))
        return Key(row["lake_id"], row["folder"])

    def remove(self, listed: Stored) -> bool:
        """Remove a row as `entries` listed it: False, and it stays, when it has changed since
        (set again, dropped, restored, or gone)."""
        gone = self.execute(
            f"DELETE FROM entries {_THIS} AND trash_id IS ? AND updated_at = ? RETURNING folder",
            (*listed.key, listed.trash_id, listed.entry.updated_at),
        )
        return bool(gone)

    def _put(
        self, key: Key, was: Row | None, note: str | None, rules_json: str | None, now: str
    ) -> Change:
        """Write the table's live row, or remove it when it would be empty. A key has one row,
        so a dropped table's is replaced: a new table of the name never gets its note or
        contract."""
        had = was is not None and was["rules_json"] is not None
        if note is None and rules_json is None:
            self.execute(f"DELETE FROM entries {_LIVE}", key)
            return Change(had, None)
        dropped = self.one(f"SELECT trash_id FROM entries {_THIS} AND trash_id IS NOT NULL", key)
        self.execute(
            "INSERT OR REPLACE INTO entries "
            "(lake_id, folder, note, rules_json, updated_at, trash_id) "
            "VALUES (?, ?, ?, ?, ?, NULL)",
            (*key, note, rules_json, now),
        )
        return Change(had, None if dropped is None else str(dropped["trash_id"]))


def _read(row: Row) -> Entry:
    """The row's entry. Stored rules are read as a contract's are given (`load_rules`): any
    other text (not JSON, `null`, a rule no contract keeps) is `unreadable`, never no
    contract. A lake that is missing from `lakes` is no lake's: its rule finds no table."""
    note, stored, at = row["note"], row["rules_json"], row["updated_at"]
    digest = hashlib.sha256(json.dumps([note, stored]).encode()).hexdigest()[:16]
    if stored is None:
        return Entry(note, None, at, digest=digest)
    try:
        kept = json.loads(stored)
        kept = kept if isinstance(kept, dict) else {}  # what holds no rules: INVALID_RULES
        rules = core_rules.load_rules(kept.get("rules"), stored=True)
        lakes, contract_id, version = kept.get("lakes"), kept.get("id"), kept.get("set_at")
        return Entry(
            note,
            rules,
            at,
            lakes=lakes if isinstance(lakes, dict) else {},
            # one set before a contract had an id goes by when its entry was last changed
            contract_id=contract_id if isinstance(contract_id, str) else at,
            set_at=version if isinstance(version, int) else None,
            digest=digest,
        )
    except ValueError as exc:  # not JSON
        return Entry(note, None, at, type(exc).__name__, digest=digest)
    except HandlerError as exc:  # rules no contract keeps
        return Entry(note, None, at, exc.code, digest=digest)


def contract_unreadable(table: str) -> HandlerError:
    """CONTRACT_UNREADABLE: the table's contract is stored, but damaged. Every write to the
    table, and a check of its contract, is refused until it is set again or cleared. It says
    nothing of the stored text, which can hold anything."""
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CONTRACT_UNREADABLE",
        f"{table}'s contract cannot be read",
        f"Set it again: toft dataset contract {table} --rules-scope SCOPE --rules-file FILE, "
        f"or remove it: toft dataset contract {table} --clear.",
    )
