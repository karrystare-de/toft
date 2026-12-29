"""What every artifacts operation shares: the handler base, which opens the level's catalog
for a call, and the rules more than one operation applies (who owns an artifact, a name
taken, and how status and stage move together)."""

from __future__ import annotations

import dataclasses
from collections.abc import Collection
from typing import Any, ClassVar

from toft.artifacts.catalog import OWNER, ArtifactCatalog, ArtifactRow, Journal, LinkRow, now
from toft.artifacts.fields import Naming, name_key
from toft.artifacts.levels import Found, Levels
from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.dispatch import Dispatcher, Handler, ModuleSpec, Outcome, Request, refuse_changes

REPAIR = "toft artifacts doctor --repair"
WARNINGS = "_warnings"  # a report key the base takes out: the call's warnings
ERRORS = "_errors"  # and the errors of a call that did part of its work

ID: dict[str, Any] = {
    "help": "An artifact: its id, its first characters, its unique name, personal:NAME (from a "
    "tenant) or @last.",
    "positional": True,
    "complete": "artifact",
}
# of an operation that changes it: personal is only read from a tenant
OWN_ID = ID | {"help": "An artifact: its id, its first characters, its unique name or @last."}

type Report = dict[str, Any]


class ArtifactsHandler(Handler):
    """Opens the level's catalog for a call (to write when it `changes` something), runs
    `run`, and gives the report's `id` as the artifact the call touched (`touches`).

    An S0 operation that changes something only when asked (`views save`, `doctor
    --repair`) says so in `changes`: it is refused here where the Dispatcher refuses any
    change, on personal read from a tenant and in an archived tenant."""

    module = "artifacts"
    params_cls: ClassVar[type[Params]] = Params
    safety_tier = "S1"
    history_keys: ClassVar[tuple[str, ...]] = ("id",)
    touches: ClassVar[bool] = True
    # whether what the owner changes with it is kept, for `artifacts.undo`: it then runs in one
    # transaction, with what it kept
    undoable: ClassVar[bool] = False

    def changes(self, params: Any) -> bool:
        return self.safety_tier != "S0"

    def on_handle(self, request: Request) -> Outcome:
        tenant = self.context.tenant
        assert tenant is not None  # artifacts operations need a tenant
        writes = self.changes(request.params)
        if writes:
            refuse_changes(tenant, self.name)
        own = ArtifactCatalog.for_tenant(tenant) if writes else ArtifactCatalog.existing(tenant)
        if own is not None:
            own.open()
            if writes:
                own.forget_changes()
        levels = Levels(tenant, own)
        try:
            if self.undoable:
                params = self.looked_up(levels, request)  # before the catalog is locked
                report = self.kept(levels, dataclasses.replace(request, params=params))
            else:
                report = self.run(levels, request.params, request)
        except Naming as refused:
            for name in refused.names:
                self.context.mark_secret(name)
            raise
        finally:
            levels.close()
            if own is not None:
                own.close()
        warnings = (*report.pop(WARNINGS, ()), *levels.warnings)
        errors = tuple(report.pop(ERRORS, ()))
        touched = self.touched(report)
        status = Status.PARTIAL if errors else Status.SUCCESS
        return Outcome(status, report, warnings, errors, artifacts=touched)

    def touched(self, report: Report) -> tuple[str, ...]:
        """The artifacts that the call touched: what run history lists it by."""
        return (str(report["id"]),) if self.touches and "id" in report else ()

    def looked_up(self, levels: Levels, r: Request) -> Any:
        """The params with what `run` needs of another module looked up. `kept` holds the catalog's
        lock over `run`, so an undoable operation's `run` dispatches nothing."""
        return r.params

    def kept(self, levels: Levels, r: Request) -> Report:
        """`run` in one transaction, with what it replaced: its report's `undo` is the run id
        `artifacts.undo` takes, when it changed something and the owner made the change."""
        cat = self.catalog(levels)
        with cat.transaction():
            if r.caller is not None:  # its module's operation is what takes it back
                return self.run(levels, r.params, r)
            cat.journal = journal = Journal()
            report = self.run(levels, r.params, r)
            if journal:
                cat.keep_change(r.run_id, self.name, self.touched(report)[0], journal)
                report["undo"] = r.run_id
        return report

    def run(self, levels: Levels, p: Any, r: Request) -> Report:
        raise NotImplementedError

    @staticmethod
    def catalog(levels: Levels) -> ArtifactCatalog:
        """The level's catalog, open to write."""
        assert levels.own is not None  # a change opens it with `for_tenant`
        return levels.own

    def changeable(self, levels: Levels, ref: str, type_: str | None = None) -> Found:
        """The artifact `ref` names (of `type_` alone, when one is given), refused when it is
        personal's read from a tenant."""
        found = levels.resolve(ref, type_)
        found.refuse_change(self.name)
        return found


def owned(row: ArtifactRow, caller: str | None) -> None:
    """NOT_OWNER for anyone but the module that registered `row`."""
    if caller != row.module:
        raise Naming(
            ErrorCategory.PERMISSION,
            "NOT_OWNER",
            f"{row.type} {row.name!r} belongs to the {row.module} module",
            f"Change it through the {row.module} module's operations (toft {row.module} "
            "--help); tags, descriptions, status, stage and links are open to everyone "
            "(toft artifacts tag, describe, set-status, set-stage or link).",
        ).of(repr(row.name))


def take_name(cat: ArtifactCatalog, row: ArtifactRow, instead_of: Collection[str]) -> None:
    """Give `row`, which has its name already, that name alone: ARTIFACT_EXISTS when another of
    its type has it, of any status, but for those that give it up (`instead_of`, their ids). Run
    it in a transaction."""
    key = name_key(row.name)
    for other in cat.named(key, row.type):
        if other.id != row.id and other.id not in instead_of:
            raise exists_error(cat, row.type, other.name, other, given=row.name)
    cat.take_name(row, key)


def exists_error(
    cat: ArtifactCatalog,
    type_: str,
    name: str,
    other: ArtifactRow | None = None,
    *,
    given: str | None,
) -> Naming:
    """ARTIFACT_EXISTS: an active `type_` already has `name` (in any case), or `other` does; the
    hint names it. `given`: the name as the caller gave it, None when they gave none."""
    what, how = f"an active {type_} {name!r} already exists", "Pick another name"
    if other is not None and other.status != "active":
        what = f"a {type_} {name!r} already exists, which is {other.status}"
    else:
        other = cat.active_named(type_, name_key(name))
        how += f", or archive it: toft artifacts set_status {other.id if other else 'ID'} archived"
    held = f"{other.id} ({other.name}) has that name" if other else "Another one has that name"
    error = Naming(ErrorCategory.CONFLICT, "ARTIFACT_EXISTS", what, f"{held}. {how}")
    if name != given:
        error.of(repr(name))
    if other is not None and other.name != given:
        error.of(f"({other.name})")
    return error


def change(cat: ArtifactCatalog, row: ArtifactRow, **changes: Any) -> None:
    """Change `row`, refused with ARTIFACT_EXISTS when that makes an active name twice."""
    if "name" in changes:
        changes["name_key"] = name_key(changes["name"])
    try:
        cat.change(row.id, **changes)
    except HandlerError as exc:
        if exc.code != "CATALOG_DUPLICATE":
            raise
        name, given = changes.get("name", row.name), changes.get("name")
        raise exists_error(cat, row.type, name, given=given) from None


def settled(
    row: ArtifactRow, *, status: str | None = None, stage: str | None = None
) -> dict[str, Any]:
    """The status, stage and prior stage after setting `status` or `stage`, which move
    together: stage `archived` is status `archived` (and an archived artifact with a stage is
    at stage `archived`); leaving `archived` returns it to the stage it had before."""
    new_status, new_stage, prior = row.status, row.stage, row.prior_stage
    if stage is not None:
        if stage == "archived":
            new_status = "archived"
            prior = row.stage if row.stage != "archived" else row.prior_stage
        else:
            new_status = "active" if row.status == "archived" else row.status
            prior = None
        new_stage = stage
    elif status is not None:
        new_status = status
        if status == "archived" and row.stage not in (None, "archived"):
            new_stage, prior = "archived", row.stage
        elif status != "archived" and row.stage == "archived":
            new_stage, prior = row.prior_stage, None
    return {"status": new_status, "stage": new_stage, "prior_stage": prior}


def move(
    cat: ArtifactCatalog,
    row: ArtifactRow,
    writer: str,
    *,
    status: str | None = None,
    stage: str | None = None,
    by: str | None = None,
    because: str = "chosen",
) -> str | None:
    """Move `row` to `status` or `stage` (see `settled`), keeping `superseded_by`, the
    `supersedes` link to it and why it is archived in step: archived on purpose (`chosen`)
    stays so when its module archives it again. Run it in a transaction. Gives the new
    supersedes link's id."""
    fields = settled(row, status=status, stage=stage)
    now_status = fields["status"]
    by = (by or row.superseded_by) if now_status == "superseded" else None
    if row.status == "archived" and row.archived_because == "chosen":
        because = "chosen"
    fields["archived_because"] = because if now_status == "archived" else None
    if by is not None:
        refuse_cycle(cat, row.id, by)
    same_link = row.status == "superseded" and by == row.superseded_by
    change(cat, row, superseded_by=by, **fields)
    if same_link:
        return None
    cat.drop_supersedes_to(row.id)
    if by is None:
        return None
    link = new_id()
    cat.add_link(LinkRow(link, by, "supersedes", row.id, now(), writer))
    return link


def refuse_cycle(cat: ArtifactCatalog, old: str, new: str) -> None:
    """SUPERSEDES_CYCLE when `new` is itself superseded by `old`, directly or in a chain."""
    seen, at = {new}, new
    while (row := cat.artifact(at)) is not None and row.superseded_by:
        at = row.superseded_by
        if at == old or at in seen:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "SUPERSEDES_CYCLE",
                f"{new} is itself superseded by {old}, directly or through a chain",
                f"Make one active again first: toft artifacts set_status {new} active",
            )
        seen.add(at)


def writer(r: Request) -> str:
    """Who writes a link: the module that called, or the owner."""
    return r.caller or OWNER


def lister(dispatcher: Dispatcher, complete: str) -> ModuleSpec | None:
    """The module that lists the names of a `complete` field type (`ModuleSpec.names`)."""
    return next((m for m in dispatcher.modules() if complete in m.names), None)
