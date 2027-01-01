"""`artifacts.views`: the saved views (a name, a `find` filter, the columns and the sort a list
shows), the pins and Recent of a level. A view's filter is refused when `find` would refuse it, so a
saved view always runs; run history keeps it as its length only. What can be pinned and what Recent
holds, and the console's own four operations for them, is in `toft.artifacts.pages`; how the pins
are changed is in `toft.artifacts.pins`.

It is S0, as a list is a read: so that it lists in an archived tenant and on personal read
from a tenant, a change says so (`changes`), and the base refuses it there.

The console has one of its own: `artifacts.saved` lists the saved views with recording off (an
operation that may change something is never read so), with whether each could be saved as it is
(`valid`)."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from toft.artifacts import fields
from toft.artifacts.base import ID, ArtifactsHandler, Report
from toft.artifacts.catalog import SHOWN, ArtifactCatalog, ViewRow, now
from toft.artifacts.levels import Levels
from toft.artifacts.pages import PAGE, TITLE, Kept, both_lists, of_artifact, page_kept, visit
from toft.artifacts.pins import Pins
from toft.artifacts.reads import FindFilters, Finding, FindParams, Read, refuse_unknown_column
from toft.core.descriptions import one_line, refuse_secret
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.params import Params, parse
from toft.dispatch import HandlerContext, Request

VIEWS_COUNTED = 50  # `saved` counts what at most this many views show
LISTED = (*SHOWN, "level", "links", "broken")  # the columns a list may show, those of `wide` too
# find's params a view's filter takes; its columns and sort are the view's own
FILTER_KEYS = (*(f.name for f in dataclasses.fields(FindFilters)), "limit")

Action = Literal["list", "save", "delete", "pin", "unpin", "move", "rename", "visit", "forget"]


@dataclass(frozen=True, kw_only=True)
class ViewsParams(Params):
    action: Action = field(
        default="list",
        metadata={
            "help": "list (the default); save or delete a view; pin or unpin a view (NAME), an "
            "artifact (--id) or a page of the console (--page), move such a pin (--place), or "
            "rename that of a filtered list (NAME); visit one (it goes first in Recent, what was "
            "opened last), or forget all of Recent (a terminal asks first, as nothing in it takes "
            "that back; the console has Undo for what is forgotten there, for an hour).",
            "positional": True,
            "asks_first": {
                "save": "A saved view of this name is replaced, and toft keeps no copy of it.",
                "delete": "The saved view is deleted, and toft keeps no copy of it.",
                "forget": "Recent, what was opened last in this level, is emptied, and nothing in "
                "a terminal takes that back; the console has Undo, for an hour, of what is "
                "forgotten there. The pins stay.",
            },
            "deletes_for_good": ("delete", "forget"),
        },
    )
    name: str | None = field(
        default=None,
        metadata={
            "help": "The view's name (save, delete, pin, unpin); with --page, the pin's own "
            "(pin, rename: none takes it back).",
            "positional": True,
            "complete": "view",
        },
    )
    id: str | None = field(
        default=None,
        metadata={**ID, "positional": False, "help": "The artifact (pin, unpin, move, visit)."},
    )
    page: str | None = field(default=None, metadata=PAGE)
    title: str | None = field(default=None, metadata=TITLE)
    place: int | None = field(
        default=None, metadata={"help": "Where the pin stands, from 1 (move; pin: last, if none)."}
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


class Views(ArtifactsHandler):
    """List, save and delete saved views; pin views, artifacts and pages of the console."""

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
            return listed(self.context, levels)
        cat = self.catalog(levels)
        said: Report = {"action": p.action, "dry_run": p.dry_run}
        if p.action == "forget":
            return said | {"forgotten": forget(cat, p.dry_run)}
        if p.action in ("save", "delete"):
            name = self.view_name(p)
            if p.action == "save":
                return self.save(cat, name, p)
            row = self.saved_view(cat, name)
            if not p.dry_run:
                cat.drop_view(row.id)
            return said | held_by(row)
        if p.action in ("pin", "unpin") and p.name is not None and p.id is None and p.page is None:
            return self.pin_view(cat, self.view_name(p), p)
        return said | self.of_page(levels, cat, p)

    def of_page(self, levels: Levels, cat: ArtifactCatalog, p: ViewsParams) -> Report:
        """What is done with an artifact, or with a page of the console."""
        refuse_neither(p)
        if p.action == "visit":
            one = self.one(levels, p)
            if not p.dry_run:
                visit(cat, one)
            return one.told()
        pins = Pins(self.context, levels, cat)
        if p.action == "pin":
            return pins.add(self.one(levels, p), p.place, p.name, p.dry_run)
        key = pins.key(p.id, p.page)
        if p.action == "unpin":
            return pins.take_off(key, p.dry_run)
        if p.action == "rename":
            return pins.rename(key, p.name, p.dry_run)
        assert p.place is not None  # `refuse_neither`
        return pins.move(key, p.place, p.dry_run)

    def one(self, levels: Levels, p: ViewsParams) -> Kept:
        if p.id is not None:
            return of_artifact(levels.resolve(p.id))
        assert p.page is not None  # `refuse_neither`
        return page_kept(self.context, levels, p.page, p.title)

    @staticmethod
    def saved_view(cat: ArtifactCatalog, name: str) -> ViewRow:
        """The saved view `name`; VIEW_NOT_FOUND, with the closest name, for none."""
        row = cat.view(name)
        if row is None:
            near = did_you_mean(name, [view.name for view in cat.views()])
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
            old = cat.view(name)
            if old is None and not p.dry_run:
                at = now()
                cat.add_view(ViewRow(new_id(), name, **values, created_at=at, updated_at=at))
            elif old is not None and not p.dry_run:
                cat.change_view(old.id, **values)
        return {"action": "save", "dry_run": p.dry_run, "name": name, "replaced": old is not None}


class Saved(Finding, Read):
    """List the level's saved views, as the console reads them."""

    name = "artifacts.saved"
    params_cls = SavedParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: SavedParams, r: Request) -> Report:
        report: Report = {"views": saved_views(levels)}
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


def listed(context: HandlerContext, levels: Levels) -> Report:
    """All three: at personal read from a tenant the views alone, as the rest is not told there."""
    views = saved_views(levels)
    if levels.tenant.read_only:
        return {"views": views, "pins": [], "recent": []}
    both = both_lists(context, levels)
    return {"views": views, "pins": both["pins"], "recent": both["recent"]}


def saved_views(levels: Levels) -> list[Report]:
    return [] if levels.own is None else [held_by(view) for view in levels.own.views()]


def forget(cat: ArtifactCatalog, dry_run: bool) -> int:
    """Empty Recent; how many it had, a page once for each day."""
    with cat.transaction():
        many = len(cat.pages("recent"))
        if not dry_run:
            cat.keep_recent(0)
    return many


def refuse_neither(p: ViewsParams) -> None:
    """INVALID_PARAMS unless it is of one thing, and a place is one."""
    how = f"toft artifacts views {p.action}"
    place = " --place 1" if p.action == "move" else ""
    if (p.id is None) == (p.page is None):
        or_view = (
            "; for a saved view, pass its NAME instead" if p.action in ("pin", "unpin") else ""
        )
        raise fields.invalid(
            f"{p.action} takes an artifact or a page, one of them",
            f"Pass it with --id or --page: {how} --id ID{place}, or "
            f"{how} --page runs{place}{or_view}",
        )
    if p.action == "move" and p.place is None:
        raise fields.invalid("move takes the place to move the pin to", f"Pass it: {how} --place 1")
    if p.place is not None and p.place < 1:
        raise fields.invalid("`place` is below 1", "The first pin is --place 1.")


def held_by(view: ViewRow) -> Report:
    """All that a saved view holds."""
    return {
        "name": view.name,
        "filter": json.loads(view.filter),
        "columns": json.loads(view.columns),
        "sort": view.sort,
        "pinned": view.pinned,
    }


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
        f"{near} See the views, the pins and what was opened last: toft artifacts views".lstrip(),
    )


HANDLERS = (Views, Saved)
