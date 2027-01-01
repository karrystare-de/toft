"""`dataset.whereabouts`: whether a lake table is there, in the trash, or gone, for the page of its
artifact, for what is pinned and was opened last, and before somebody makes the artifact active.

A table goes with its lake too, and its artifact stays as it is then: the lake's restore brings its
tables back. Its lake is known by the id that the artifact is tagged with, as its alias can be
another lake's by now. A table that toft did not write has no artifact: that one is asked for by its
name."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.errors import HandlerError
from toft.core.ids import is_id
from toft.core.personal import own_part
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import HandlerContext, Outcome, Request, Where, Whereabouts, WhereaboutsParams
from toft.dispatch.fetch import LAKE_TABLE
from toft_dataset import refs
from toft_dataset.handlers import DatasetHandler, Reading
from toft_dataset.manage import TRASH_TAG

THERE, GONE = Whereabouts(Where.THERE), Whereabouts(Where.GONE)


@dataclass(frozen=True)
class Table:
    """A table by its name. Of one with an artifact, the id of its lake too, and, while that is not
    active, those of the trash entries that its drops made: its name can be a newer table's then."""

    name: str
    lake: str | None = None
    drops: tuple[str, ...] = ()

    @classmethod
    def of(cls, artifact: Mapping[str, Any]) -> Table:
        lakes = refs.tagged(artifact, refs.LAKE_TAG)
        away = artifact["status"] != "active"  # a tag that a restore left behind says nothing
        drops = refs.tagged(artifact, TRASH_TAG) if away else []
        return cls(own_part(str(artifact["name"])), next(iter(lakes), None), tuple(drops))


class WhereIs(DatasetHandler):
    """Where lake tables are: there, in the trash, or gone from it.

    Of one of personal's, read from a tenant, it does not look for the folder: one that somebody
    deleted by hand is there for it."""

    name = "dataset.whereabouts"
    params_cls = WhereaboutsParams
    reads_only = True
    recorded = False
    hidden = True

    def on_handle(self, request: Request[WhereaboutsParams]) -> Outcome:
        p = request.params
        tables = {**self._with_artifacts(p), **{name: Table(name) for name in p.names}}
        lakes = None if p.personal else Lakes(self.context)
        asked = {key: self._to_ask(table, lakes) for key, table in tables.items()}
        said = self._storage({one for keys in asked.values() for one in keys}, p.personal)

        def where(key: str) -> Whereabouts:
            if key not in asked:
                return GONE
            return next((said[one] for one in asked[key] if said[one] != GONE),
                        GONE if asked[key] else THERE)  # fmt: skip

        return Outcome(report=p.told(where, where))

    def _with_artifacts(self, p: WhereaboutsParams) -> dict[str, Table]:
        """Those of `ids` that there are; one that is not has no table either."""
        if not p.ids:
            return {}
        rows = self.context.dispatch(
            "artifacts.find", type=LAKE_TABLE, ids=p.ids, status="all", wide=True,
            limit=len(p.ids), level="personal" if p.personal else None,
        ).report["artifacts"]  # fmt: skip
        return {own_part(str(row["id"])): Table.of(row) for row in rows}

    @staticmethod
    def _to_ask(table: Table, lakes: Lakes | None) -> tuple[str, ...]:
        """What storage is to be asked for, as the table went with it; nothing when it is there."""
        if table.drops or lakes is None:
            return table.drops or tuple(filter(None, (table.lake,)))
        return lakes.without(table)

    def _storage(self, things: Iterable[str], personal: bool) -> dict[str, Whereabouts]:
        ids = [one for one in things if is_id(one)]
        names = [one for one in things if not is_id(one)]
        if not ids and not names:
            return {}
        said = self.context.dispatch(
            "storage.whereabouts", ids=ids, names=names, personal=personal
        ).report
        return {
            one: Whereabouts(Where(at["state"]), at["until"], at["restore"])
            for of in ("ids", "names")
            for one, at in said[of].items()
        }


class Lakes:
    """The level's own lakes, each asked for its folder once."""

    def __init__(self, context: HandlerContext) -> None:
        self._ask = Reading(context)
        self._rows: list[Mapping[str, Any]] | None = None
        self._roots: dict[str, ScopedPath | None] = {}

    def without(self, table: Table) -> tuple[str, ...]:
        """What the trash may have that the table went with: its folder, or its lake. Nothing when
        it is there, or can't be looked for: what can't be read is not gone."""
        if self._rows is None:
            self._rows = refs.lakes(self._ask)
        alias, _, folder = table.name.partition(".")
        by, its = ("id", table.lake) if table.lake else ("alias", alias)
        row = next((row for row in self._rows if row[by] == its), None)
        if row is None:
            return (table.lake or f"lake:{alias}",)
        scope = str(row["name"])
        return () if self._has(scope, folder) else (f"{scope}/{folder}",)

    def _has(self, scope: str, folder: str) -> bool:
        if not refs.is_table_name(folder):
            return False
        try:
            if scope not in self._roots:
                self._roots[scope] = self._ask.path(scope)
            return refs.is_table(self._roots[scope] / folder)
        except (HandlerError, OSError):
            return True
