"""`artifacts.views`: the saved views (a name, a `find` filter, the columns and the sort a list
shows), the pinned artifacts and the recently opened ones of a level. A view's filter is
refused when `find` would refuse it, so a saved view always runs; run history keeps it as its
length only.

It is S0, as a list is a read: so that it lists in an archived tenant and on personal read
from a tenant, a change says so (`changes`), and the base refuses it there."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.artifacts import fields
from toft.artifacts.base import ID, ArtifactsHandler, Report
from toft.artifacts.catalog import SHOWN, ArtifactCatalog, ViewKind, ViewRow, now
from toft.artifacts.levels import Levels
from toft.artifacts.reads import FindParams
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.params import Params, parse
from toft.dispatch import Request

RECENT_KEPT = 20  # the recently opened artifacts a level keeps
FILTER_KEYS = tuple(f.name for f in dataclasses.fields(FindParams))

Action = Literal["list", "save", "delete", "pin", "unpin", "visit"]


@dataclass(frozen=True, kw_only=True)
class ViewsParams(Params):
    action: Action = field(
        default="list",
        metadata={
            "help": "list (the default), save or delete a view, pin or unpin an artifact, or "
            "visit one (it goes first among the recent ones).",
            "positional": True,
        },
    )
    name: str | None = field(
        default=None, metadata={"help": "The view's name (save, delete).", "positional": True}
    )
    id: str | None = field(
        default=None,
        metadata={**ID, "positional": False, "help": "The artifact (pin, unpin, visit)."},
    )
    filter: dict[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "What the view finds: find's params as KEY=VALUE (type=report).",
            "unrecorded": True,
        },
    )
    columns: list[str] = field(
        default_factory=list, metadata={"help": "The columns it shows, in order."}
    )
    sort: str | None = field(
        default=None, metadata={"help": "The column it sorts on; -COLUMN for newest first."}
    )


class Views(ArtifactsHandler):
    """List, save and delete saved views; pin, unpin and visit artifacts."""

    name = "artifacts.views"
    params_cls = ViewsParams
    safety_tier = "S0"
    history_keys = ("action",)
    touches = False

    def changes(self, params: Any) -> bool:
        return params.action != "list"

    def run(self, levels: Levels, p: ViewsParams, r: Request) -> Report:
        if p.action == "list":
            return self.listed(levels)
        cat = self.catalog(levels)
        if p.action in ("save", "delete"):
            name = self.view_name(p)
            if p.action == "save":
                return self.save(cat, name, p)
            row = cat.view("view", name)
            if row is None:
                raise not_found(f"no saved view {fields.shown(name)}")
            cat.drop_view(row.id)
            return {"action": "delete", "name": name}
        if p.id is None:
            raise fields.invalid(
                f"{p.action} takes an artifact",
                f"Pass it with --id: toft artifacts views {p.action} --id ID",
            )
        found = levels.resolve(p.id)
        ref = found.ref
        if p.action == "pin":
            if cat.view("pin", ref) is None:
                cat.add_view(row_for("pin", ref))
        elif p.action == "unpin":
            row = cat.view("pin", ref)
            if row is None:
                raise not_found(f"{found.label} is not pinned")
            cat.drop_view(row.id)
        else:  # visit: first among the recent ones, the oldest past RECENT_KEPT dropped
            with cat.transaction():
                old = cat.view("recent", ref)
                if old is not None:
                    cat.drop_view(old.id)
                cat.add_view(row_for("recent", ref))
                cat.trim("recent", RECENT_KEPT)
        return {"action": p.action, "id": ref, "name": found.name}

    @staticmethod
    def view_name(p: ViewsParams) -> str:
        if not p.name:
            raise fields.invalid(
                f"{p.action} takes a view's name",
                f"Pass it: toft artifacts views {p.action} NAME",
            )
        return fields.one_line(p.name, "name", fields.NAME_MAX)

    def save(self, cat: ArtifactCatalog, name: str, p: ViewsParams) -> Report:
        """Save view `name` (a view saved again is replaced), when find would take it."""
        given = valid_filter(p.filter)
        for column in p.columns:
            refuse_unknown_column(column)
        if p.sort is not None:
            refuse_unknown_column(p.sort.removeprefix("-"))
        values = {
            "filter": json.dumps(given, ensure_ascii=False),
            "columns": json.dumps(p.columns),
            "sort": p.sort,
        }
        with cat.transaction():
            old = cat.view("view", name)
            if old is None:
                cat.add_view(row_for("view", None, name=name, **values))
            else:
                cat.change_view(old.id, **values)
        return {"action": "save", "name": name}

    def listed(self, levels: Levels) -> Report:
        cat = levels.own
        if cat is None:
            return {"views": [], "pins": [], "recent": []}

        def artifact(row: ViewRow) -> Report:
            assert row.artifact is not None
            found = levels.find(row.artifact)
            name = found.name if found is not None else "(gone)"
            kind = found.row.type if found is not None else "-"
            return {"id": row.artifact, "type": kind, "name": name, "at": row.updated_at}

        return {
            "views": [
                {
                    "name": v.name,
                    "filter": json.loads(v.filter),
                    "columns": json.loads(v.columns),
                    "sort": v.sort,
                }
                for v in cat.views("view")
            ],
            "pins": [artifact(v) for v in cat.views("pin")],
            "recent": [artifact(v) for v in cat.views("recent")],
        }


def row_for(
    kind: ViewKind, artifact: str | None, *, name: str | None = None, **values: Any
) -> ViewRow:
    at = now()
    return ViewRow(
        id=new_id(), kind=kind, name=name, artifact=artifact,
        filter=values.get("filter", "{}"), columns=values.get("columns", "[]"),
        sort=values.get("sort"), created_at=at, updated_at=at,
    )  # fmt: skip


def valid_filter(given: dict[str, Any]) -> dict[str, Any]:
    """`given` when it is a filter `find` takes (its params, without `limit`'s default)."""
    for key in given:
        if key not in FILTER_KEYS:
            raise fields.invalid(
                f"a view's filter has no key {fields.shown(key)}",
                f"{did_you_mean(key, FILTER_KEYS)} It takes find's params: "
                f"{', '.join(FILTER_KEYS)}.".lstrip(),
            )
    for value in given.values():
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str):
                fields.refuse_secret(item, "filter")
    parse(FindParams, given, from_cli=True)  # refuses what find would refuse
    return dict(given)


def refuse_unknown_column(column: str) -> None:
    if column not in SHOWN:
        raise fields.invalid(
            f"an artifact has no column {fields.shown(column)}",
            f"{did_you_mean(column, SHOWN)} Its columns: {', '.join(SHOWN)}.".lstrip(),
        )


def not_found(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "VIEW_NOT_FOUND",
        message,
        "See the views, pins and recent artifacts: toft artifacts views",
    )
