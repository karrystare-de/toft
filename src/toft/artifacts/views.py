"""`artifacts.views`: the saved views (a name, a `find` filter, the columns and the sort a list
shows), the pinned artifacts and the recently opened ones of a level. A view's filter is
refused when `find` would refuse it, so a saved view always runs; run history keeps it as its
length only.

It is S0, as a list is a read: so that it lists in an archived tenant and on personal read
from a tenant, a change says so (`changes`), and the base refuses it there.

The console has two of its own: `artifacts.saved` lists the same with recording off (an
operation that may change something is never read so), with whether each view could be saved as it
is (`valid`), and `artifacts.visit` puts an artifact its page opened first among the recent ones,
which is no run: history holds work."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from toft.artifacts import fields
from toft.artifacts.base import ID, ArtifactsHandler, Report
from toft.artifacts.catalog import SHOWN, ArtifactCatalog, ViewKind, ViewRow, now
from toft.artifacts.levels import Found, Levels
from toft.artifacts.reads import FindFilters, Finding, FindParams, Read, refuse_unknown_column
from toft.core.descriptions import one_line, refuse_secret
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.params import Params, parse
from toft.dispatch import Request

RECENT_KEPT = 20  # the recently opened artifacts a level keeps
VIEWS_COUNTED = 50  # `saved` counts what at most this many views show
GONE = "(gone)"  # the name of what a pin or a visit names no more
LISTED = (*SHOWN, "level", "links", "broken")  # the columns a list may show, those of `wide` too
# find's params a view's filter takes; its columns and sort are the view's own
FILTER_KEYS = (*(f.name for f in dataclasses.fields(FindFilters)), "limit")

Action = Literal["list", "save", "delete", "pin", "unpin", "visit"]


@dataclass(frozen=True, kw_only=True)
class ViewsParams(Params):
    action: Action = field(
        default="list",
        metadata={
            "help": "list (the default), save or delete a view, pin or unpin a view (NAME) or an "
            "artifact (--id), or visit an artifact (it goes first among the recent ones).",
            "positional": True,
            "asks_first": {
                "save": "A saved view of this name is replaced, and toft keeps no copy of it.",
                "delete": "The saved view is deleted, and toft keeps no copy of it.",
            },
            "deletes_for_good": ("delete",),
        },
    )
    name: str | None = field(
        default=None,
        metadata={
            "help": "The view's name (save, delete, pin, unpin).",
            "positional": True,
            "complete": "view",
        },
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
    dry_run: bool = field(
        default=False,
        metadata={"help": "Only say what ACTION would do: of a view to delete, all that it holds."},
    )


@dataclass(frozen=True, kw_only=True)
class SavedParams(Params):
    counted: bool = field(
        default=False, metadata={"help": "How many artifacts each view shows too."}
    )
    trash: bool = field(
        default=True,
        metadata={
            "help": "Count what is in the trash among them, as artifacts find lists it. False: "
            "without it, as the console's list of documents is."
        },
    )


@dataclass(frozen=True, kw_only=True)
class VisitParams(Params):
    id: str = field(metadata=ID)


class Views(ArtifactsHandler):
    """List, save and delete saved views; pin and unpin views and artifacts."""

    name = "artifacts.views"
    params_cls = ViewsParams
    safety_tier = "S0"
    changes_with = ("ACTION other than list",)
    history_keys = ("action",)
    touches = False

    def changes(self, params: Any) -> bool:
        return params.action != "list"

    def run(self, levels: Levels, p: ViewsParams, r: Request) -> Report:
        if p.action == "list":
            return listed(levels)
        cat = self.catalog(levels)
        if p.action in ("save", "delete"):
            name = self.view_name(p)
            if p.action == "save":
                return self.save(cat, name, p)
            row = self.saved_view(cat, name)
            if not p.dry_run:
                cat.drop_view(row.id)
            return {"action": "delete", "dry_run": p.dry_run, **held_by(row)}
        if p.action in ("pin", "unpin") and p.name is not None and p.id is None:
            return self.pin_view(cat, self.view_name(p), p)
        if p.id is None:
            raise fields.invalid(
                f"{p.action} takes an artifact",
                f"Pass it with --id: toft artifacts views {p.action} --id ID"
                + ("" if p.action == "visit" else "; for a saved view, pass its NAME instead"),
            )
        left = cat.view("pin", p.id) if p.action == "unpin" else None
        done = {"action": p.action, "dry_run": p.dry_run}
        if left is not None and levels.find(p.id) is None:  # personal's, which went without it
            if not p.dry_run:
                cat.drop_view(left.id)
            return {**done, "id": p.id, "name": GONE}
        found = levels.resolve(p.id)
        pinned = cat.view("pin", found.ref)
        if p.action == "unpin" and pinned is None:
            raise not_found(f"{found.label} is not pinned").of(found.called)
        if not p.dry_run:
            if p.action == "visit":
                visit(cat, found)
            elif p.action == "unpin":
                cat.drop_view(pinned.id)
            elif pinned is None:
                cat.add_view(row_for("pin", found.ref))
        return {**done, "id": found.ref, "name": found.name}

    @staticmethod
    def saved_view(cat: ArtifactCatalog, name: str) -> ViewRow:
        """The saved view `name`; VIEW_NOT_FOUND, with the closest name, for none."""
        row = cat.view("view", name)
        if row is None:
            near = did_you_mean(name, [str(v.name) for v in cat.views("view")])
            raise not_found(f"no saved view {fields.shown(name)}", near).of(near)
        return row

    def pin_view(self, cat: ArtifactCatalog, name: str, p: ViewsParams) -> Report:
        row = self.saved_view(cat, name)
        if p.action == "unpin" and not row.pinned:
            raise not_found(f"the view {fields.shown(name)} is not pinned")
        if not p.dry_run:
            cat.change_view(row.id, pinned=p.action == "pin")
        return {"action": p.action, "dry_run": p.dry_run, "name": name}

    @staticmethod
    def view_name(p: ViewsParams) -> str:
        if not p.name:
            raise fields.invalid(
                f"{p.action} takes a view's name",
                f"Pass it: toft artifacts views {p.action} NAME",
            )
        return one_line(p.name, "name", fields.NAME_MAX)

    def save(self, cat: ArtifactCatalog, name: str, p: ViewsParams) -> Report:
        """Save view `name` (a view saved again is replaced), when find would take it."""
        given = valid_view(p.filter, p.columns, p.sort)
        values = {
            "filter": json.dumps(given, ensure_ascii=False),
            "columns": json.dumps(p.columns),
            "sort": p.sort,
        }
        with cat.transaction():
            old = cat.view("view", name)
            if old is None and not p.dry_run:
                cat.add_view(row_for("view", None, name=name, **values))
            elif old is not None and not p.dry_run:
                cat.change_view(old.id, **values)
        return {"action": "save", "dry_run": p.dry_run, "name": name, "replaced": old is not None}


class Saved(Finding, Read):
    """List the level's saved views, pinned artifacts and recently opened ones, as the console
    reads them."""

    name = "artifacts.saved"
    params_cls = SavedParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: SavedParams, r: Request) -> Report:
        report = listed(levels)
        for view in report["views"]:
            view["valid"] = is_valid(view)
        for view in report["views"][:VIEWS_COUNTED] if p.counted else ():
            view["artifacts"] = self.counted(levels, view["filter"], p.trash)
        return report

    def counted(self, levels: Levels, given: dict[str, Any], trash: bool) -> int | None:
        """How many artifacts a view shows; None for one an older toft saved with a filter this
        one does not take: the view says so itself when it is opened."""
        try:
            places = self.looked_in(levels, parse(FindParams, given, from_cli=True))
        except HandlerError:
            return None
        return sum(
            at.catalog.count(replace(narrowed, trash=trash))
            for at, narrowed in places
            if at.catalog is not None
        )


class Visit(ArtifactsHandler):
    """Put an artifact first among the recently opened ones: its page was opened."""

    name = "artifacts.visit"
    params_cls = VisitParams
    safety_tier = "S0"  # as `views visit` is; refused where a change is (`changes`)
    hidden = True
    recorded = False
    touches = False

    def changes(self, params: Any) -> bool:
        return True

    def run(self, levels: Levels, p: VisitParams, r: Request) -> Report:
        found, cat = levels.resolve(p.id), self.catalog(levels)
        visit(cat, found)
        pinned = cat.view("pin", found.ref) is not None  # which its page says
        return {"id": found.ref, "name": found.name, "pinned": pinned}


def visit(cat: ArtifactCatalog, found: Found) -> None:
    """First among the recent ones, the oldest past `RECENT_KEPT` dropped."""
    with cat.transaction():
        old = cat.view("recent", found.ref)
        if old is not None:
            cat.drop_view(old.id)
        cat.add_view(row_for("recent", found.ref))
        cat.trim("recent", RECENT_KEPT)


def listed(levels: Levels) -> Report:
    cat = levels.own
    if cat is None:
        return {"views": [], "pins": [], "recent": []}

    def artifact(row: ViewRow) -> Report:
        assert row.artifact is not None
        found = levels.find(row.artifact)
        gone = {"type": "-", "name": GONE, "status": "missing", "kind": None}
        shown = gone if found is None else found.shown()
        # it is archived too, which says nothing of the way back
        away = found is not None and found.row.archived_because == "gone"
        return {**shown, "id": row.artifact, "at": row.updated_at, "gone": away}

    return {
        "views": [held_by(v) for v in cat.views("view")],
        "pins": [artifact(v) for v in cat.views("pin")],
        "recent": [artifact(v) for v in cat.views("recent")],
    }


def held_by(view: ViewRow) -> Report:
    """All that a saved view holds."""
    return {
        "name": view.name,
        "filter": json.loads(view.filter),
        "columns": json.loads(view.columns),
        "sort": view.sort,
        "pinned": view.pinned,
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


def valid_view(given: dict[str, Any], columns: Sequence[str], sort: str | None) -> dict[str, Any]:
    """The filter `given`, when it, the columns and the sort are those of a list `find` makes."""
    valid = valid_filter(given)
    for column in columns:
        refuse_unknown_column(column, LISTED)
    if sort is not None:
        refuse_unknown_column(sort.removeprefix("-"))
    return valid


def is_valid(view: Mapping[str, Any]) -> bool:
    """Whether a view that is kept could be saved as it is: not one with something in it that only
    another toft knows, a later one or an older."""
    try:
        valid_view(view["filter"], view["columns"], view["sort"])
    except HandlerError:
        return False
    return True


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
                refuse_secret(item, "filter")
    parse(FindParams, given, from_cli=True)  # refuses what find would refuse
    return dict(given)


def not_found(message: str, near: str = "") -> fields.Naming:
    return fields.Naming(
        ErrorCategory.NOT_FOUND,
        "VIEW_NOT_FOUND",
        message,
        f"{near} See the views, pins and recent artifacts: toft artifacts views".lstrip(),
    )


HANDLERS = (Views, Saved, Visit)
