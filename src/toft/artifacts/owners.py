"""The operations only an artifact's module runs: `register`, `register_all`, `update`, `touch`,
`rename`, `remove`, `remove_all` and `set_classification` (a child call from that module; anyone
else is NOT_OWNER), and `marks`, which it reads before it takes one of its own away. They are
hidden, as a person makes an artifact through its module's own commands."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, ClassVar

from toft.artifacts import fields
from toft.artifacts.base import (
    ID,
    REPAIR,
    ArtifactsHandler,
    Report,
    change,
    exists_error,
    move,
    owned,
    take_name,
    writer,
)
from toft.artifacts.catalog import MAIN, ArtifactCatalog, ArtifactRow, Filter, Stage, now
from toft.artifacts.levels import Levels
from toft.artifacts.reads import Read
from toft.core.classification import Classification
from toft.core.descriptions import checked_tags, description
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.params import Params
from toft.dispatch import ModuleSpec, Request

# The one module that registers an artifact under an id it gives (the design: a scope's
# artifact has the scope's id); any other gets a new one.
ID_GIVER = "storage"
RENAMED = "ARTIFACT_RENAMED"


@dataclass(frozen=True, kw_only=True)
class RegisterParams(Params):
    type: str = field(metadata={"help": "One of the calling module's artifact types."})
    name: str = field(
        metadata={
            "help": "Unique per type among active artifacts, in any case, unless the module's "
            "spec lets that type share names."
        }
    )
    kind: str | None = field(
        default=None,
        metadata={"help": "What it is within its type, as the module names it (design)."},
    )
    made_in: str = field(
        default=MAIN, metadata={"help": "Where it was made: main, or a project scope's name."}
    )
    description: str | None = field(
        default=None, metadata={"help": "What it is.", "unrecorded": True}
    )
    classification: Classification | None = field(
        default=None, metadata={"help": "How sensitive its data is."}
    )
    tags: list[str] | None = field(
        default=None,
        metadata={"help": "Tags, as artifacts.tag takes them.", "unrecorded": True},
    )
    stage: Stage | None = field(default=None, metadata={"help": "Its first stage, if it has one."})
    unsorted: bool = field(default=False, metadata={"help": "It waits in the inbox."})
    id: str | None = field(
        default=None, metadata={"help": "Use this id (storage: the scope's).", "internal": True}
    )
    instead_of: list[str] | None = field(
        default=None,
        metadata={
            "help": "Its name is to be its alone, and stays so while it is put away: refused while "
            "another of its type has it, of any status, but for these (ids), which give it up.",
            "internal": True,
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only say whether it would be registered."}
    )


@dataclass(frozen=True, kw_only=True)
class RegisterAllParams(Params):
    type: str = field(metadata={"help": "One of the calling module's artifact types."})
    names: list[str] = field(metadata={"help": "The name of each.", "unrecorded": True})


@dataclass(frozen=True, kw_only=True)
class IdParams(Params):
    id: str = field(metadata=ID)


@dataclass(frozen=True, kw_only=True)
class IdsParams(Params):
    ids: list[str] = field(metadata={"help": "The artifacts' ids."})


@dataclass(frozen=True, kw_only=True)
class UpdateParams(IdParams):
    kind: str | None = field(
        default=None, metadata={"help": "What it is within its type now (default: as it was)."}
    )
    made_as: dict[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "What it would have been registered with, for one whose making stopped: any of "
            "its kind, stage, tags, description and unsorted. The report's `was` puts them back.",
            "unrecorded": True,
            "internal": True,
        },
    )
    last: str | None = field(
        default=None,
        metadata={
            "help": "Only when nothing changed it since: `at` of the report of the change that "
            "this one takes back.",
            "internal": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class RenameParams(Params):
    id: str = field(metadata=ID)
    name: str = field(metadata={"help": "The new name.", "positional": True})
    expected: str | None = field(
        default=None,
        metadata={"help": "The name it was found by: refused when it has another by now."},
    )
    active: bool = field(
        default=False,
        metadata={"help": "Make it active with that name, in the same change."},
    )
    instead_of: list[str] | None = field(
        default=None,
        metadata={
            "help": "Its name is to be its alone, and stays so while it is put away: refused while "
            "another of its type has it, of any status, but for these (ids), which give it up.",
            "internal": True,
        },
    )
    takes_back: list[str] | None = field(
        default=None,
        metadata={
            "help": "The `marks` of the change that this one takes back: when nothing changed it "
            "since, it has the one it had before that.",
            "internal": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class ClassifyParams(Params):
    id: str = field(metadata=ID)
    level: Classification | None = field(
        metadata={"help": "public, internal, confidential or restricted (None clears it)."}
    )


class Register(ArtifactsHandler):
    """Register an artifact the calling module made (modules only)."""

    name = "artifacts.register"
    params_cls = RegisterParams
    hidden = True
    may_give_ids: ClassVar[str | None] = ID_GIVER  # the one module; None: each, of its types

    def run(self, levels: Levels, p: RegisterParams, r: Request) -> Report:
        module, spec = self.owner(r, p.type)
        if p.id and self.may_give_ids not in (None, module):
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "NOT_OWNER",
                f"only {ID_GIVER} registers an artifact under an id it gives, not {module}",
                "Leave out `id`; register gives the new id.",
            )
        row = self.row(p, module, spec)
        cat = self.catalog(levels)
        if p.dry_run:
            alone = row.status == "active" and not row.shared_name
            if alone and cat.active_named(row.type, row.name_key) is not None:
                raise exists_error(cat, row.type, row.name, given=row.name)
            return {"type": row.type, "name": row.name, "dry_run": True}
        if p.id and (there := cat.artifact(p.id)) is not None:
            owned(there, module)  # registering again is nothing new for its owner
            return self.already(there)
        try:
            with cat.transaction():
                cat.add(row)
                if p.instead_of is not None:
                    take_name(cat, row, p.instead_of)
        except HandlerError as exc:
            if exc.code != "CATALOG_DUPLICATE":
                raise
            return self.taken(cat, row)
        return {"id": row.id, "type": row.type, "name": row.name, "created": True}

    def row(self, p: RegisterParams, module: str, spec: ModuleSpec) -> ArtifactRow:
        """What is to be registered, under a new id when none is given."""
        name = fields.name(p.name)
        archived = p.stage == "archived"
        at = now()
        return ArtifactRow(
            id=p.id or new_id(), type=p.type, kind=fields.kind(p.kind), module=module, name=name,
            name_key=fields.name_key(name), made_in=self.made_in(p.made_in),
            description=description(p.description),
            tags=tuple(checked_tags(p.tags)) if p.tags is not None else (),
            classification=p.classification, status="archived" if archived else "active",
            superseded_by=None, archived_because="chosen" if archived else None, stage=p.stage,
            prior_stage=None, unsorted=p.unsorted, shared_name=p.type in spec.shared_names,
            created_at=at, updated_at=at,
        )  # fmt: skip

    def already(self, there: ArtifactRow) -> Report:
        """Its owner has one under the id that is given."""
        return _already(there)

    def taken(self, cat: ArtifactCatalog, row: ArtifactRow) -> Report:
        """An active artifact has the name."""
        raise exists_error(cat, row.type, row.name, given=row.name) from None

    def owner(self, r: Request, type_: str) -> tuple[str, ModuleSpec]:
        """The calling module and its spec; NOT_OWNER for a call that comes from none."""
        if r.caller is None:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "NOT_OWNER",
                "artifacts are registered by the module that makes them",
                "Make it with its module's operation (e.g. toft storage create NAME); tags, "
                "descriptions, status and links are open to everyone.",
            )
        return r.caller, self.spec_of(r.caller, type_)

    def spec_of(self, module: str, type_: str) -> ModuleSpec:
        """The calling module's own spec, once it says that `type_` is one of its types."""
        spec = next((m for m in self.context.dispatcher.modules() if m.name == module), None)
        types = spec.artifact_types if spec is not None else ()
        if spec is None or type_ not in types:
            raise fields.invalid(
                f"the {module} module registers no artifact type {fields.shown(type_)}",
                f"{did_you_mean(type_, types)} Its types: "
                f"{', '.join(types) or '(none: set ModuleSpec.artifact_types)'}.".lstrip(),
            )
        return spec

    def made_in(self, made_in: str) -> str:
        """`main`, or the id of the project scope named `made_in` (storage tells), whose
        name a report shows as it is then."""
        if made_in == MAIN:
            return MAIN
        scope = self.context.dispatch("storage.show", scope=made_in).report
        if scope.get("kind") != "project":
            raise fields.invalid(
                f"made_in names a {scope.get('kind')} scope, not a project",
                "Pass main, or a project scope's name (toft storage list --kind project).",
            )
        return str(scope["id"])


class RegisterAll(Register):
    """Register several artifacts the calling module made, all or none (modules only): of a type
    whose artifacts may have the same name."""

    name = "artifacts.register_all"
    params_cls = RegisterAllParams
    history_keys = ("count",)
    touches = False  # its caller names what it made

    def run(self, levels: Levels, p: RegisterAllParams, r: Request) -> Report:  # type: ignore[override]
        module, spec = self.owner(r, p.type)
        if p.type not in spec.shared_names:
            raise fields.invalid(
                f"two artifacts of the type {fields.shown(p.type)} can't have the same name",
                "Register each with artifacts.register.",
            )
        at, cat, ids = now(), self.catalog(levels), []
        with cat.transaction():
            for name in map(fields.name, p.names):
                ids.append(new_id())
                cat.add(ArtifactRow(
                    id=ids[-1], type=p.type, kind=None, module=module, name=name,
                    name_key=fields.name_key(name), made_in=MAIN, description=None, tags=(),
                    classification=None, status="active", superseded_by=None,
                    archived_because=None, stage=None, prior_stage=None, unsorted=False,
                    shared_name=True, created_at=at, updated_at=at,
                ))  # fmt: skip
        return {"type": p.type, "count": len(ids), "ids": ids}


class Ensure(Register):
    """Register an artifact, or give the module's active one that has the name (modules only).
    `created` in the report says which."""

    name = "artifacts.ensure"

    def spec_of(self, module: str, type_: str) -> ModuleSpec:
        spec = super().spec_of(module, type_)
        if type_ in spec.shared_names:
            raise fields.invalid(
                f"artifacts of type {type_} may share a name, so none is the one to give",
                "Register each with artifacts.register.",
            )
        return spec

    def taken(self, cat: ArtifactCatalog, row: ArtifactRow) -> Report:
        there = cat.active_named(row.type, row.name_key)
        if there is None:  # archived meanwhile
            return super().taken(cat, row)
        owned(there, row.module)
        return _already(there)


def _already(there: ArtifactRow) -> Report:
    note = "already registered"
    return {"id": there.id, "type": there.type, "created": False, "note": note}


MADE_AS: dict[str, Callable[[Any], Any]] = {
    "kind": fields.kind,
    "stage": lambda stage: stage,
    "tags": lambda tags: tuple(checked_tags(tags)) if tags else (),
    "description": description,
    "unsorted": bool,
}


class Update(ArtifactsHandler):
    """Say that what an artifact stands for changed, or its kind did (its module only)."""

    name = "artifacts.update"
    params_cls = UpdateParams
    hidden = True

    def run(self, levels: Levels, p: UpdateParams, r: Request) -> Report:
        its = {name: MADE_AS[name](value) for name, value in p.made_as.items()}
        its |= {"kind": fields.kind(p.kind)} if p.kind is not None else {}
        cat = self.catalog(levels)
        with cat.transaction():
            row = self.changeable(levels, p.id).row
            owned(row, r.caller)
            if p.last in (None, row.mark):
                change(cat, row, **({"kind": row.kind} | its))  # which notes when it changed
            now = cat.artifact(row.id) or row
        report: Report = {"id": row.id, "kind": now.kind}
        if p.made_as:
            report |= {"at": now.mark, "was": {name: getattr(row, name) for name in its}}
        return report


TAKES_BACK = {
    "help": "Per artifact the `marks` of the change of it that is taken back now: when nothing "
    "changed it since, it has the one it had before that."
}


def marks_of(
    cat: ArtifactCatalog, was: ArtifactRow, takes_back: Mapping[str, Sequence[str]]
) -> list[str]:
    """The mark that an artifact that was just changed had before that, and the one it has now: the
    one it had at first, once what changed it is taken back."""
    before, after = takes_back.get(was.id, (None, None))
    if before is not None and was.mark in (before, after):
        cat.set_mark(was.id, before)
    now = cat.artifact(was.id) or was
    return [was.mark, now.mark]


@dataclass(frozen=True, kw_only=True)
class TouchParams(IdsParams):
    takes_back: dict[str, list[str]] = field(default_factory=dict, metadata=TAKES_BACK)


class Touch(ArtifactsHandler):
    """Say that what several artifacts stand for changed: `update` of each at once (their module
    only). Its `marks`: the one that each had before (`ArtifactRow.mark`), and has now."""

    name = "artifacts.touch"
    params_cls = TouchParams
    hidden = True
    history_keys = ("touched",)
    touches = False

    def run(self, levels: Levels, p: TouchParams, r: Request) -> Report:
        found = [self.changeable(levels, id_).row for id_ in dict.fromkeys(p.ids)]
        for row in found:
            owned(row, r.caller)
        cat, marks = self.catalog(levels), dict[str, list[str]]()
        with cat.transaction():
            for row in found:
                was = cat.artifact(row.id) or row
                change(cat, was, kind=was.kind)  # which notes when it changed
                marks[row.id] = marks_of(cat, was, p.takes_back)
        return {"touched": len(found), "marks": marks}


@dataclass(frozen=True, kw_only=True)
class KindsParams(Params):
    kinds: dict[str, dict[str, Any]] = field(
        metadata={
            "help": "Per artifact its `kind` and its `stage`: what it `was` and what it is `now`.",
            "unrecorded": True,
        }
    )
    takes_back: dict[str, list[str]] = field(default_factory=dict, metadata=TAKES_BACK)


class SetKinds(ArtifactsHandler):
    """Set the kind and the stage of several artifacts, all or none (their module only). Refused
    when one is another kind by now, or at another stage, than it was. Its `marks`: the one that
    each had before, and has now."""

    name = "artifacts.set_kinds"
    params_cls = KindsParams
    hidden = True
    history_keys = ("set",)
    touches = False

    def run(self, levels: Levels, p: KindsParams, r: Request) -> Report:
        cat, marks = self.catalog(levels), dict[str, list[str]]()
        with cat.transaction():
            for id_, its in p.kinds.items():
                row = self.changeable(levels, id_).row
                owned(row, r.caller)
                if {"kind": row.kind, "stage": row.stage} != its["was"]:
                    raise HandlerError(
                        ErrorCategory.CONFLICT,
                        "KIND_CHANGED",
                        "one of them has another kind or stage by now, so none was changed",
                        f"See it: toft artifacts get {row.id}. Then do it again.",
                    )
                change(cat, row, kind=fields.kind(its["now"]["kind"]), stage=its["now"]["stage"])
                marks[row.id] = marks_of(cat, row, p.takes_back)
        return {"set": len(p.kinds), "marks": marks}


class Rename(ArtifactsHandler):
    """Rename an artifact (its module only). A [[link]] to the name it had goes on naming it,
    until another artifact has that name."""

    name = "artifacts.rename"
    params_cls = RenameParams
    hidden = True

    def run(self, levels: Levels, p: RenameParams, r: Request) -> Report:
        cat = self.catalog(levels)
        with cat.transaction():  # no other rename comes between the look and the change
            row = self.changeable(levels, p.id).row
            owned(row, r.caller)
            if p.expected is not None and row.name != p.expected:
                raise HandlerError(  # no name: run history keeps this, and never a document's
                    ErrorCategory.CONFLICT,
                    RENAMED,
                    f"the {row.type} {row.id} has another name by now than the one expected",
                    f"Another call renamed it: see toft artifacts get {row.id}",
                )
            name = fields.name(p.name)
            change(cat, row, name=name)
            its = p.instead_of is None or not cat.gave_up(row)
            if fields.name_key(name) != row.name_key and its:
                cat.had_name(row.id, row.name_key)
            elif not its:
                cat.never_had_name(row)
            renamed = replace(row, name=name)
            if p.instead_of is not None:
                take_name(cat, renamed, p.instead_of)
            if p.active and row.status != "active":
                move(cat, renamed, writer(r), status="active")
            if p.takes_back is not None and row.mark == p.takes_back[1]:
                cat.set_mark(row.id, p.takes_back[0])
            now = cat.artifact(row.id) or row
        marks = [row.mark, now.mark]
        return {"id": row.id, "from": row.name, "to": name, "marks": marks}


class Marks(Read):
    """What tells whether anyone did anything to each artifact: the mark of its last change, the ids
    of its links both ways, whether it is pinned, and whether something typed for it is not saved.

    A module that made an artifact and is asked to take it back holds this against what it was
    when it was made: tags, a description, a stage, a link, are its owner's. One that is gone is
    left out. A tenant's link to a personal artifact is not seen from personal."""

    name = "artifacts.marks"
    params_cls = IdsParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: IdsParams, r: Request) -> Report:
        cat = levels.own
        if cat is None:
            return {"artifacts": []}
        rows = cat.found(Filter(status=None, ids=tuple(p.ids)))
        return {
            "artifacts": [
                {
                    "id": row.id,
                    "changed": row.mark,
                    "links": sorted(k.id for k in cat.links_from(row.id) + cat.links_to(row.id)),
                    "pinned": cat.pin(row.id) is not None,
                    **({"typed": True} if cat.has_draft(row.id) else {}),
                }
                for row in rows
            ]
        }


class Remove(ArtifactsHandler):
    """Remove an artifact and the links it makes; links to it stay, broken (its module only)."""

    name = "artifacts.remove"
    params_cls = IdParams
    hidden = True
    history_keys = ("id", "broken_links", "removed_links")
    touches = False

    def run(self, levels: Levels, p: IdParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        owned(row, r.caller)
        cat = self.catalog(levels)
        with cat.transaction():
            outgoing = len(cat.links_from(row.id))
            incoming = len(cat.links_to(row.id))
            cat.delete(row.id)
        report: Report = {"id": row.id, "removed_links": outgoing, "broken_links": incoming}
        if incoming:
            report["note"] = f"{incoming} link(s) to it are broken now; {REPAIR} drops them"
        return report


class RemoveAll(ArtifactsHandler):
    """Remove several artifacts with the links they make, all or none (their module only). One that
    is gone already is passed over."""

    name = "artifacts.remove_all"
    params_cls = IdsParams
    hidden = True
    history_keys = ("removed",)
    touches = False

    def run(self, levels: Levels, p: IdsParams, r: Request) -> Report:
        cat, removed = self.catalog(levels), 0
        with cat.transaction():
            for id_ in dict.fromkeys(p.ids):
                if (row := cat.artifact(id_)) is not None:
                    owned(row, r.caller)
                    cat.delete(id_)
                    removed += 1
        return {"removed": removed}


class SetClassification(ArtifactsHandler):
    """Set an artifact's classification (its module only)."""

    name = "artifacts.set_classification"
    params_cls = ClassifyParams
    hidden = True

    def run(self, levels: Levels, p: ClassifyParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        owned(row, r.caller)
        change(self.catalog(levels), row, classification=p.level)
        return {"id": row.id, "classification": p.level}


HANDLERS = (
    Register,
    RegisterAll,
    Ensure,
    Update,
    Touch,
    SetKinds,
    Rename,
    Marks,
    Remove,
    RemoveAll,
    SetClassification,
)
