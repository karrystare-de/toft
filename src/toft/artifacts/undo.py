"""`artifacts.undo`: take back one of the owner's last changes, and nothing else.

A change an owner makes (`artifacts.tag`, `describe`, `set-stage`, `set-status`, `sort`, `link`,
`unlink`) keeps what it replaced in the level's catalog, under its run's id (`Journal`): each
column it set, and the links it added and dropped. Undo puts that back in one transaction,
after it held it against what is there now:

- a tag it added goes and one it removed comes back, whatever happened to the other tags;
- any other column goes back only while it still holds what the change set, else CHANGED_SINCE:
  to undo it would take the later change back too;
- one whose thing went to the trash since stays archived (`toft.artifacts.whereabouts`);
- a link it added goes, and one it dropped comes back as it was (its id, its writer, its time);
- when nothing else changed the artifact since, it is said to be last changed when it was before:
  so the change before this one finds it as it left it, and can be undone next.

A change a module makes for a call of its own (storage archives a trashed scope's artifact) is
not kept: the module's operation is what takes it back. The last `CHANGES_KEPT` are kept, each
until it is undone, for an hour (`UNDO_FOR`): the first change to the level's artifacts after that
erases it. `artifacts.undoable` says which there are, for the page of a run and for Ctrl+Z in the
console."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field

from toft.artifacts import fields
from toft.artifacts.base import ArtifactsHandler, Report, change, refuse_cycle
from toft.artifacts.catalog import CHANGES_KEPT, ArtifactCatalog, ArtifactRow, ChangeRow, LinkRow
from toft.artifacts.levels import Found, Levels
from toft.artifacts.reads import Read
from toft.artifacts.whereabouts import refuse_away
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Request


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that made the change: its whole id (toft runs list, or `undo` in the "
            "change's report).",
            "positional": True,
            "complete": "run",
        }
    )


class Undo(ArtifactsHandler):
    """Undo one of your last changes to an artifact: its tags, description, stage, status or
    links.

    It takes back that change only, and is refused once a later one changed the same thing."""

    name = "artifacts.undo"
    params_cls = UndoParams

    def run(self, levels: Levels, p: UndoParams, r: Request) -> Report:
        cat = self.catalog(levels)
        self.refuse_away(cat, p.run_id, r)
        with cat.transaction():
            kept = cat.kept_change(p.run_id.strip().upper())
            if kept is None:
                raise HandlerError(
                    ErrorCategory.NOT_FOUND,
                    "CHANGE_NOT_FOUND",
                    "no change to undo by that run here",
                    f"The last {CHANGES_KEPT} changes made to artifacts can be undone, each once "
                    "and for an hour. See the artifact's runs: toft runs list --artifact ID",
                )
            take_back(cat, kept)
            cat.drop_change(kept.run_id)
        return {"id": kept.artifact, "undone": kept.operation, "run_id": kept.run_id}

    def refuse_away(self, cat: ArtifactCatalog, run_id: str, r: Request) -> None:
        """As `artifacts.set_status` refuses it, for an artifact whose thing went since and that
        would be archived no more. Asked before the catalog is locked."""
        kept = cat.kept_change(run_id.strip().upper())
        for artifact_id, columns in kept.journal.rows.items() if kept is not None else ():
            row = cat.artifact(artifact_id)
            before, _ = columns.get("status", ("archived", None))
            if row is not None and before != "archived":
                refuse_away(self.context, Found(row), r.caller)


class Undoable(Read):
    """The changes that `artifacts.undo` can still take back, the newest first (screens only)."""

    name = "artifacts.undoable"
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: Params, r: Request) -> Report:
        kept = levels.own.kept_changes() if levels.own is not None else ()
        return {
            "changes": [
                {
                    "run_id": one.run_id,
                    "operation": one.operation,
                    "artifact": one.artifact,
                    "made_at": one.made_at,
                }
                for one in kept
            ]
        }


def take_back(cat: ArtifactCatalog, kept: ChangeRow) -> None:
    """Put back what a change replaced; CHANGED_SINCE when it isn't as the change left it."""
    what = kept.journal
    for link in what.added:
        if cat.link(link["id"]) is None:
            raise changed_since("the link it added is gone already")
        cat.drop_link(link["id"])
    for artifact_id, columns in what.rows.items():
        row = cat.artifact(artifact_id)
        if row is None:
            raise changed_since("the artifact is gone")
        has, back = row.stored(), {}
        for column, (before, after) in columns.items():
            if column == "tags":
                back["tags"] = tags_back(row.tags, json.loads(before), json.loads(after))
            elif has[column] != after:
                raise changed_since(f"its {column.replace('_', ' ')} was changed again")
            else:
                back[column] = before
        put_back(cat, row, back)
        before, after = what.at.get(artifact_id, (None, None))
        if before is not None and row.updated_at == after:
            cat.changed_at(artifact_id, before)
    for link in what.dropped:
        old = LinkRow(**link)
        if cat.link_between(old.source_id, old.type, old.target) is None:
            cat.add_link(old)


def put_back(cat: ArtifactCatalog, row: ArtifactRow, back: dict[str, object]) -> None:
    by = back.get("superseded_by")
    if isinstance(by, str):
        if cat.artifact(by) is None:
            raise changed_since("the artifact that superseded it is gone")
        refuse_cycle(cat, row.id, by)
    change(cat, row, **back)


def tags_back(now: Sequence[str], before: list[str], after: list[str]) -> list[str]:
    """The tags now, without those the change added and with those it removed: just as they were
    when nothing else changed them since."""
    if list(now) == after:
        return before
    kept, set_ = fields.name_keys(before), fields.name_keys(after)
    left = [t for t in now if fields.name_key(t) in kept or fields.name_key(t) not in set_]
    have = fields.name_keys(left)
    removed = [t for t in before if fields.name_key(t) not in set_ | have]
    return left + removed


def changed_since(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CHANGED_SINCE",
        f"it can't be undone any more: {why}",
        "Undo takes back one change and no later one, so nothing was changed. Change it as you "
        "want it now.",
    )


HANDLERS = (Undo, Undoable)
