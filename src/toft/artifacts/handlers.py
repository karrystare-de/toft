"""The artifacts operations.

Owner-only operations (`register`, `rename`, `remove`, `set_classification`) need
`request.caller` to be the module that registered the artifact; they are hidden, as only a
module runs them. Everything else is open to anyone at the level. Run history keeps ids and
counts only: names, descriptions and tags are the owner's text.

A read opens the level's catalog only if it exists, so it makes nothing (personal's, read
from a tenant session, included); a change opens it to write, made on first use."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from toft.artifacts import checks
from toft.artifacts.catalog import (
    OWNER,
    ArtifactCatalog,
    ArtifactRow,
    ArtifactStatus,
    LinkRow,
    LinkType,
    Stage,
    now,
)
from toft.artifacts.levels import PREFIX, RUN, Found, Levels, personal_part
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.params import Params
from toft.dispatch import Handler, Outcome, Request

STORAGE = "storage"  # the one module that registers an artifact under an id it gives
MAIN = "main"  # `made_in` for what was made in main, not in a project
RECENT_RUNS = 500  # `recent` reads this many of the latest runs
REPAIR = "toft artifacts doctor --repair"
WARNINGS = "_warnings"  # a report key the base takes out: the call's warnings

ID: dict[str, Any] = {
    "help": "An artifact: its id, its first characters, its unique name, personal:NAME (from a "
    "tenant) or @last.",
    "positional": True,
    "complete": "artifact",
}
TAGS: dict[str, Any] = {
    "help": "Tags: several words, comma-separated text (a,b) or a JSON list; nest one with "
    "/ (oracle/performance).",
    "positional": True,
}

type Report = dict[str, Any]


def _error(category: ErrorCategory, code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(category, code, message, hint)


# -- params ------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class IdParams(Params):
    id: str = field(metadata=ID)


@dataclass(frozen=True, kw_only=True)
class RegisterParams(Params):
    type: str = field(metadata={"help": "One of the calling module's artifact types."})
    name: str = field(metadata={"help": "Unique per type among active artifacts."})
    made_in: str = field(
        default=MAIN, metadata={"help": "Where it was made: main, or a project scope's name."}
    )
    description: str | None = field(default=None, metadata={"help": "What it is."})
    classification: Classification | None = field(
        default=None, metadata={"help": "How sensitive its data is."}
    )
    tags: list[str] | None = field(
        default=None, metadata={"help": "Tags, checked as artifacts.tag checks them."}
    )
    stage: Stage | None = field(default=None, metadata={"help": "Its first stage, if it has one."})
    unsorted: bool = field(default=False, metadata={"help": "It waits in the inbox."})
    id: str | None = field(
        default=None, metadata={"help": "Use this id (storage: the scope's).", "internal": True}
    )


@dataclass(frozen=True, kw_only=True)
class RenameParams(Params):
    id: str = field(metadata=ID)
    name: str = field(metadata={"help": "The new name.", "positional": True})


@dataclass(frozen=True, kw_only=True)
class ClassifyParams(Params):
    id: str = field(metadata=ID)
    level: Classification | None = field(
        metadata={"help": "public, internal, confidential or restricted (None clears it)."}
    )


@dataclass(frozen=True, kw_only=True)
class GetParams(Params):
    id: str | None = field(default=None, metadata=ID)
    type: str | None = field(
        default=None, metadata={"help": "With --name: its type.", "complete": "artifact_type"}
    )
    name: str | None = field(default=None, metadata={"help": "Its whole name, with --type."})


@dataclass(frozen=True, kw_only=True)
class FindParams(Params):
    type: str | None = field(
        default=None, metadata={"help": "Only this type.", "complete": "artifact_type"}
    )
    name: str | None = field(
        default=None,
        metadata={
            "help": "Part of the name, any case (--exact: the whole name); personal:NAME looks "
            "in personal from a tenant."
        },
    )
    exact: bool = field(
        default=False, metadata={"help": "Match --name whole, case too: the name it has."}
    )
    tags: list[str] | str = field(
        default_factory=list,
        metadata={"help": "Has all these tags (a nested one counts for its parent)."},
    )
    text: str | None = field(
        default=None, metadata={"help": "Text in the name, description or tags, any case."}
    )
    status: ArtifactStatus | Literal["all"] = field(
        default="active", metadata={"help": "Only this status (default active), or all."}
    )
    stage: Stage | None = field(default=None, metadata={"help": "Only this stage."})
    unsorted: bool | None = field(
        default=None, metadata={"help": "Only those in the inbox (--unsorted), or the sorted ones."}
    )
    limit: int = field(default=100, metadata={"help": "At most this many (default 100)."})


@dataclass(frozen=True, kw_only=True)
class RecentParams(Params):
    type: str | None = field(
        default=None,
        metadata={"help": "Only these types (comma-separated).", "complete": "artifact_type"},
    )
    limit: int = field(default=10, metadata={"help": "At most this many (default 10)."})


@dataclass(frozen=True, kw_only=True)
class RelatedParams(Params):
    id: str = field(metadata=ID)
    direction: Literal["both", "out", "in"] = field(
        default="both", metadata={"help": "out: its links, in: links to it, or both."}
    )
    depth: int = field(default=1, metadata={"help": "Follow links this many steps (1-5)."})


@dataclass(frozen=True, kw_only=True)
class TagParams(Params):
    id: str = field(metadata=ID)
    tags: list[str] | str = field(metadata=TAGS)


@dataclass(frozen=True, kw_only=True)
class DescribeParams(Params):
    id: str = field(metadata=ID)
    text: str = field(metadata={"help": "The description ('' clears it).", "positional": True})


@dataclass(frozen=True, kw_only=True)
class StatusParams(Params):
    id: str = field(metadata=ID)
    status: ArtifactStatus = field(
        metadata={
            "help": "active, archived or superseded (with --superseded-by). Anything but "
            "superseded drops the supersedes link to it.",
            "positional": True,
        }
    )
    superseded_by: str | None = field(
        default=None,
        metadata={"help": "The artifact replacing it (for superseded).", "complete": "artifact"},
    )


@dataclass(frozen=True, kw_only=True)
class StageParams(Params):
    id: str = field(metadata=ID)
    stage: Stage = field(
        metadata={
            "help": "captured, researching, designed, building, validated, reusable, in_use or "
            "archived, in any order; archived archives it.",
            "positional": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class LinkParams(Params):
    source: str = field(metadata=ID)
    type: LinkType = field(metadata={"help": "How source relates to target.", "positional": True})
    target: str = field(
        metadata={
            "help": "An artifact (id, first part or name), run:RUN_ID, or, from a tenant, "
            "personal:NAME.",
            "positional": True,
            "complete": "artifact",
        }
    )


@dataclass(frozen=True, kw_only=True)
class UnlinkParams(Params):
    link_id: str = field(
        metadata={
            "help": "The link's id or its first characters (toft artifacts related ID).",
            "positional": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class NoParams(Params):
    pass


# -- the base ------------------------------------------------------------------------------------


class ArtifactsHandler(Handler):
    """Opens the level's catalog for a call (`writes`: to change it), runs `run`, and gives
    the report's `id` as the artifact the call touched (`touches`)."""

    module = "artifacts"
    params_cls: ClassVar[type[Params]] = IdParams
    safety_tier = "S1"
    history_keys: ClassVar[tuple[str, ...]] = ("id",)
    touches: ClassVar[bool] = True

    def writes(self, params: Any) -> bool:
        return self.safety_tier != "S0"

    def on_handle(self, request: Request) -> Outcome:
        tenant = self.context.tenant
        own = (
            ArtifactCatalog.for_tenant(tenant)
            if self.writes(request.params)
            else ArtifactCatalog.existing(tenant)
        )
        if own is not None:
            own.open()
        levels = Levels(tenant, own)
        try:
            report = self.run(levels, request.params, request)
        finally:
            levels.close()
            if own is not None:
                own.close()
        warnings = tuple(report.pop(WARNINGS, ()))
        touched = (report["id"],) if self.touches and "id" in report else ()
        return Outcome(report=report, warnings=warnings, artifacts=touched)

    def run(self, levels: Levels, p: Any, r: Request) -> Report:
        raise NotImplementedError

    @staticmethod
    def catalog(levels: Levels) -> ArtifactCatalog:
        """The level's catalog, open to write."""
        assert levels.own is not None  # a change opens it with `for_tenant`
        return levels.own

    def changeable(self, levels: Levels, ref: str) -> Found:
        """The artifact `ref` names, refused when it is personal's read from a tenant."""
        found = levels.resolve(ref)
        found.refuse_change(self.name)
        return found


def owned(row: ArtifactRow, caller: str | None) -> None:
    """NOT_OWNER for anyone but the module that registered `row`."""
    if caller != row.module:
        raise _error(
            ErrorCategory.PERMISSION,
            "NOT_OWNER",
            f"{row.type} {row.name!r} belongs to the {row.module} module",
            f"Change it through the {row.module} module's operations (toft {row.module} "
            "--help); tags, descriptions, status, stage and links are open to everyone "
            "(toft artifacts tag|describe|set_status|set_stage|link).",
        )


def exists_error(cat: ArtifactCatalog, type_: str, name: str) -> HandlerError:
    """ARTIFACT_EXISTS: an active `type_` already has `name`; the hint names it."""
    other = cat.active_named(type_, name)
    if other is None:
        hint = "Pick another name, or archive the other one: toft artifacts set_status ID archived"
    else:
        hint = (
            f"{other.id} has that name. Pick another name, or archive it: "
            f"toft artifacts set_status {other.id} archived"
        )
        if other.module == STORAGE:
            hint += f"; if its scope is gone: {REPAIR}"
    return _error(
        ErrorCategory.CONFLICT,
        "ARTIFACT_EXISTS",
        f"an active {type_} {name!r} already exists",
        hint,
    )


def change(cat: ArtifactCatalog, row: ArtifactRow, **changes: Any) -> None:
    """Change `row`, refused with ARTIFACT_EXISTS when that makes an active name twice."""
    try:
        cat.change(row.id, **changes)
    except HandlerError as exc:
        if exc.code != "CATALOG_DUPLICATE":
            raise
        raise exists_error(cat, row.type, changes.get("name", row.name)) from None


def supersede(cat: ArtifactCatalog, old: str, new: str | None, by: str) -> str | None:
    """Keep `old.superseded_by` and the link `new supersedes old` in step (None: no longer
    superseded); a cycle is SUPERSEDES_CYCLE. Gives the link's id."""
    cat.execute("DELETE FROM links WHERE type = 'supersedes' AND target = ?", (old,))
    if new is None:
        return None
    seen, at = {new}, new
    while (row := cat.artifact(at)) is not None and row.superseded_by:
        at = row.superseded_by
        if at == old or at in seen:
            raise _error(
                ErrorCategory.CONFLICT,
                "SUPERSEDES_CYCLE",
                f"{new} is itself superseded by {old}, directly or through a chain",
                f"Make one active again first: toft artifacts set_status {new} active",
            )
        seen.add(at)
    link = new_id()
    cat.add_link(LinkRow(link, new, "supersedes", old, now(), by))
    return link


def set_status(
    cat: ArtifactCatalog, row: ArtifactRow, status: str, by: str | None, writer: str
) -> None:
    """Set `row`'s status (and who supersedes it), the supersedes link with it, as one."""
    with cat.transaction():
        change(cat, row, status=status, superseded_by=by)
        supersede(cat, row.id, by, writer)


def writer(r: Request) -> str:
    """Who writes a link: the module that called, or the owner."""
    return r.caller or OWNER


# -- owner-only ----------------------------------------------------------------------------------


class Register(ArtifactsHandler):
    """Register an artifact the calling module made (modules only)."""

    name = "artifacts.register"
    params_cls = RegisterParams
    hidden = True

    def run(self, levels: Levels, p: RegisterParams, r: Request) -> Report:
        if r.caller is None:
            raise _error(
                ErrorCategory.PERMISSION,
                "NOT_OWNER",
                "artifacts are registered by the module that makes them",
                "Make it with its module's operation (e.g. toft storage create NAME); tags, "
                "descriptions, status and links are open to everyone.",
            )
        self.refuse_type(r.caller, p.type)
        if p.id and r.caller != STORAGE:
            raise _error(
                ErrorCategory.PERMISSION,
                "NOT_OWNER",
                f"only storage registers an artifact under an id it gives, not {r.caller}",
                "Leave out `id`; register gives the new id.",
            )
        name = checks.name(p.name)
        row = ArtifactRow(
            id=p.id or new_id(), type=p.type, module=r.caller, name=name,
            made_in=self.made_in(p.made_in), description=checks.description(p.description),
            tags=tuple(checks.tags(p.tags)) if p.tags is not None else (),
            classification=p.classification, status="active", superseded_by=None,
            stage=p.stage, unsorted=p.unsorted, created_at=now(), updated_at=now(),
        )  # fmt: skip
        cat = self.catalog(levels)
        if p.id and (there := cat.artifact(p.id)) is not None:
            owned(there, r.caller)  # registering again is nothing new for its owner
            return {"id": there.id, "type": there.type, "note": "already registered"}
        try:
            cat.add(row)
        except HandlerError as exc:
            if exc.code != "CATALOG_DUPLICATE":
                raise
            raise exists_error(cat, row.type, row.name) from None
        return {"id": row.id, "type": row.type, "name": row.name}

    def refuse_type(self, module: str, type_: str) -> None:
        spec = next((m for m in self.context.dispatcher.modules() if m.name == module), None)
        types = spec.artifact_types if spec is not None else ()
        if type_ not in types:
            raise checks.invalid(
                f"the {module} module registers no artifact type {checks.shown(type_)}",
                f"{did_you_mean(type_, types)} Its types: "
                f"{', '.join(types) or '(none: set ModuleSpec.artifact_types)'}.".lstrip(),
            )

    def made_in(self, made_in: str) -> str:
        """`main`, or the name of a project scope (storage tells)."""
        if made_in == MAIN:
            return MAIN
        scope = self.context.dispatch("storage.show", scope=made_in).report
        if scope.get("kind") != "project":
            raise checks.invalid(
                f"made_in names a {scope.get('kind')} scope, not a project",
                "Pass main, or a project scope's name (toft storage list --kind project).",
            )
        return str(scope["name"])


class Rename(ArtifactsHandler):
    """Rename an artifact (its module only)."""

    name = "artifacts.rename"
    params_cls = RenameParams
    hidden = True

    def run(self, levels: Levels, p: RenameParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        owned(row, r.caller)
        name = checks.name(p.name)
        change(self.catalog(levels), row, name=name)
        return {"id": row.id, "from": row.name, "to": name}


class Remove(ArtifactsHandler):
    """Remove an artifact and the links it makes; links to it stay, broken (its module only)."""

    name = "artifacts.remove"
    hidden = True
    history_keys = ("id", "broken_links", "removed_links")
    touches = False

    def run(self, levels: Levels, p: IdParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        owned(row, r.caller)
        cat = self.catalog(levels)
        with cat.transaction():
            outgoing = cat.links("source_id = ?", (row.id,))
            incoming = cat.links("target = ?", (row.id,))
            cat.execute("DELETE FROM links WHERE source_id = ?", (row.id,))
            cat.execute("DELETE FROM views WHERE artifact = ?", (row.id,))
            cat.delete(row.id)
        report: Report = {
            "id": row.id,
            "removed_links": len(outgoing),
            "broken_links": len(incoming),
        }
        if incoming:
            report["note"] = f"{len(incoming)} link(s) to it are broken now; {REPAIR} drops them"
        return report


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


# -- reads -----------------------------------------------------------------------------------


class Get(ArtifactsHandler):
    """Show one artifact: by id, first part of an id or name, or by --type and --name."""

    name = "artifacts.get"
    params_cls = GetParams
    safety_tier = "S0"
    touches = False

    def run(self, levels: Levels, p: GetParams, r: Request) -> Report:
        if p.id:
            found = levels.resolve(p.id)
        elif p.name:
            found = self.by_name(levels, p.type, p.name)
        else:
            raise checks.invalid(
                "which artifact?", "Pass an id (or @last), or --type TYPE --name NAME."
            )
        own_ref = found.row.id if found.personal else found.ref
        cat = levels.personal() if found.personal else levels.own
        assert cat is not None  # it was found there
        out = len(cat.links("source_id = ?", (found.row.id,)))
        into = len(cat.links("target = ?", (own_ref,)))
        if found.personal and levels.own is not None:  # the tenant's links to it too
            into += len(levels.own.links("target = ?", (found.ref,)))
        return {**found.report(), "links_out": out, "links_in": into}

    def by_name(self, levels: Levels, type_: str | None, name: str) -> Found:
        part = personal_part(name)
        personal = part is not None and levels.from_tenant
        cat = levels.personal() if part is not None else levels.own
        key = part if part is not None else name
        rows = (
            []
            if cat is None
            else cat.artifacts("name = ? AND (? IS NULL OR type = ?)", (key, type_, type_))
        )
        rows.sort(key=lambda x: x.status != "active")  # an active one first, then newest
        if not rows:
            raise _error(
                ErrorCategory.NOT_FOUND,
                "ARTIFACT_NOT_FOUND",
                f"no {type_ or 'artifact'} named {checks.shown(name)}",
                "Find them: toft artifacts find --name PART",
            )
        return Found(rows[0], personal=personal)


class Find(ArtifactsHandler):
    """Find artifacts by type, name (or --exact name), tags, text, status or stage, the newest
    change first."""

    name = "artifacts.find"
    params_cls = FindParams
    safety_tier = "S0"
    touches = False

    def run(self, levels: Levels, p: FindParams, r: Request) -> Report:
        if p.limit < 1:
            raise checks.invalid("`limit` is below 1", "Pass --limit 1 or more.")
        if p.exact and p.name is None:
            raise checks.invalid(
                "--exact matches --name whole, and no name is given",
                "Pass --name NAME with --exact, or leave out --exact.",
            )
        name = p.name
        part = personal_part(name) if name is not None else None
        personal = part is not None and levels.from_tenant
        cat = levels.personal() if part is not None else levels.own
        if part is not None:
            name = part or None  # `personal:` alone: every personal artifact
        rows = [] if cat is None else cat.artifacts(*where(p, name))
        wanted = checks.tags(p.tags) if p.tags else []
        out = []
        for row in rows:
            if name and not p.exact and name.casefold() not in row.name.casefold():
                continue
            if not all(any(checks.tag_matches(w, t) for t in row.tags) for w in wanted):
                continue
            hay = " ".join([row.name, row.description or "", *row.tags]).casefold()
            if p.text and p.text.casefold() not in hay:
                continue
            out.append(line(Found(row, personal=personal)))
            if len(out) == p.limit:
                break
        return {"artifacts": out}


def where(p: FindParams, name: str | None) -> tuple[str, tuple[Any, ...]]:
    """The SQL filter `find` applies: type, status, stage, unsorted, and an exact name (in
    SQL, so newer partial matches never crowd it out of the limit)."""
    clauses, args = ["1 = 1"], []
    status = None if p.status == "all" else p.status
    exact = name if p.exact else None
    for column, value in (("type", p.type), ("status", status), ("stage", p.stage),
                          ("name", exact)):  # fmt: skip
        if value is not None:
            clauses.append(f"{column} = ?")
            args.append(value)
    if p.unsorted is not None:
        clauses.append("unsorted = ?")
        args.append(int(p.unsorted))
    return " AND ".join(clauses), tuple(args)


def line(found: Found) -> Report:
    """An artifact as a list shows it."""
    row = found.row
    return {
        "id": found.ref,
        "type": row.type,
        "name": found.name,
        "status": row.status,
        "stage": row.stage,
        "tags": ", ".join(row.tags),
        "updated": row.updated_at[:19].replace("T", " "),
    }


class Recent(ArtifactsHandler):
    """The active artifacts the latest runs touched, the newest first (what @last names)."""

    name = "artifacts.recent"
    params_cls = RecentParams
    safety_tier = "S0"
    recorded = False  # resolving @last must never become the last run itself
    touches = False

    def run(self, levels: Levels, p: RecentParams, r: Request) -> Report:
        if p.limit < 1:
            raise checks.invalid("`limit` is below 1", "Pass --limit 1 or more.")
        types = {t.strip() for t in p.type.split(",")} if p.type else None
        seen: dict[str, str] = {}  # artifact id -> the newest run that touched it
        for run in self.latest_runs():
            for aid in run["artifacts"]:
                seen.setdefault(str(aid), str(run["run_id"]))
        out = []
        for aid, run_id in seen.items():
            found = levels.touched(aid)
            if found is None or found.row.status != "active":
                continue
            if types is None or found.row.type in types:
                out.append({**line(found), "run_id": run_id})
                if len(out) == p.limit:
                    break
        return {"artifacts": out}

    def latest_runs(self) -> list[dict[str, Any]]:
        """The latest runs of the level's history; none when nothing is recorded yet."""
        result = self.context.dispatch("runs.recent", limit=RECENT_RUNS, check=False)
        if not result.ok and result.errors[0].code == "NO_RUNS":
            return []
        return list(result.raise_for_error().report["runs"])


class Related(ArtifactsHandler):
    """What an artifact links to and what links to it, as a small tree."""

    name = "artifacts.related"
    params_cls = RelatedParams
    safety_tier = "S0"
    touches = False

    def run(self, levels: Levels, p: RelatedParams, r: Request) -> Report:
        if not 1 <= p.depth <= 5:
            raise checks.invalid("`depth` is not 1-5", "Pass --depth 1 to 5.")
        start = levels.resolve(p.id)
        lines: list[Report] = []
        seen = {start.ref}

        def walk(ref: str, depth: int) -> None:
            for arrow, link, other in self.edges(levels, ref, p.direction):
                kind, name, status = self.describe(levels, other)
                lines.append(
                    {
                        "link": "  " * (depth - 1) + f"{arrow} {link.type}",
                        "direction": arrow,
                        "type": link.type,
                        "id": other,
                        "kind": kind,
                        "name": name,
                        "status": status,
                        "link_id": link.id,
                        "written_by": link.written_by,
                        "created_at": link.created_at,
                    }
                )
                if depth < p.depth and other not in seen and kind not in ("run", "-"):
                    seen.add(other)
                    walk(other, depth + 1)

        walk(start.ref, 1)
        return {"artifact": start.label, "links": lines}

    @staticmethod
    def edges(levels: Levels, ref: str, direction: str) -> list[tuple[str, LinkRow, str]]:
        """Each link of artifact `ref` (an id, or `personal:<id>` from a tenant): the arrow,
        the link, and the other end as a reference from the call's level."""
        part = personal_part(ref)
        personal = part is not None and levels.from_tenant
        cat = levels.personal() if personal else levels.own
        key = part if personal else ref
        if cat is None:
            return []

        def other(end: str) -> str:  # personal's own ids, as the tenant names them
            plain = not end.startswith((RUN, PREFIX))
            return f"{PREFIX}{end}" if personal and plain else end

        found: list[tuple[str, LinkRow, str]] = []
        if direction in ("out", "both"):
            found += [("->", x, other(x.target)) for x in cat.links("source_id = ?", (key,))]
        if direction in ("in", "both"):
            found += [("<-", x, other(x.source_id)) for x in cat.links("target = ?", (key,))]
            if personal and levels.own is not None:  # the tenant's own links to it
                found += [("<-", x, x.source_id) for x in levels.own.links("target = ?", (ref,))]
        return found

    def describe(self, levels: Levels, target: str) -> tuple[str, str, str]:
        """The kind, name and status of a link's end: a run, an artifact, or `-` when it is
        gone (`missing`)."""
        if target.startswith(RUN):
            result = self.context.dispatch("runs.show", run_id=target[len(RUN) :], check=False)
            if not result.ok:
                return "run", "", "missing"
            return "run", str(result.report["operation"]), str(result.report["status"])
        found = levels.find(target)
        if found is None:
            return "-", "", "missing"
        return found.row.type, found.name, found.row.status


# -- open changes -------------------------------------------------------------------------------


class Tag(ArtifactsHandler):
    """Add tags to an artifact."""

    name = "artifacts.tag"
    params_cls = TagParams

    def run(self, levels: Levels, p: TagParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        tags = list(row.tags)
        have = {t.casefold() for t in tags}
        tags += [t for t in checks.tags(p.tags) if t.casefold() not in have]
        change(self.catalog(levels), row, tags=tags)
        return {"id": row.id, "tags": tags}


class Untag(ArtifactsHandler):
    """Remove tags from an artifact (any case)."""

    name = "artifacts.untag"
    params_cls = TagParams

    def run(self, levels: Levels, p: TagParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        drop = {t.casefold() for t in checks.tags(p.tags)}
        tags = [t for t in row.tags if t.casefold() not in drop]
        change(self.catalog(levels), row, tags=tags)
        return {"id": row.id, "tags": tags}


class Describe(ArtifactsHandler):
    """Set an artifact's description ('' clears it)."""

    name = "artifacts.describe"
    params_cls = DescribeParams

    def run(self, levels: Levels, p: DescribeParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        text = checks.description(p.text)
        change(self.catalog(levels), row, description=text)
        return {"id": row.id, "description": text}


class SetStatus(ArtifactsHandler):
    """Archive, supersede or reactivate an artifact."""

    name = "artifacts.set_status"
    params_cls = StatusParams

    def run(self, levels: Levels, p: StatusParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        by = None
        if p.status == "superseded":
            if not p.superseded_by:
                raise checks.invalid(
                    "superseded needs the artifact that replaces it",
                    f"Pass --superseded-by: toft artifacts set_status {row.id} superseded "
                    "--superseded-by NEW",
                )
            by = self.changeable(levels, p.superseded_by).row.id
            if by == row.id:
                raise _error(
                    ErrorCategory.INVALID_INPUT,
                    "SELF_LINK",
                    "an artifact can't supersede itself",
                    "Pass the newer artifact with --superseded-by.",
                )
        elif p.superseded_by:
            raise checks.invalid(
                f"--superseded-by goes with superseded, not {p.status}",
                "Leave out --superseded-by.",
            )
        set_status(self.catalog(levels), row, p.status, by, writer(r))
        return {"id": row.id, "status": p.status, "superseded_by": by}


class SetStage(ArtifactsHandler):
    """Move an artifact to a stage, in any order; archived archives it."""

    name = "artifacts.set_stage"
    params_cls = StageParams

    def run(self, levels: Levels, p: StageParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        cat = self.catalog(levels)
        status: str = row.status
        if p.stage == "archived":
            status = "archived"
        elif row.stage == "archived" and row.status == "archived":
            status = "active"  # revisited: it is in use again
        with cat.transaction():
            change(cat, row, stage=p.stage, status=status)
            if status != row.status:
                cat.change(row.id, superseded_by=None)
                supersede(cat, row.id, None, writer(r))
        return {"id": row.id, "stage": p.stage, "status": status}


class Sort(ArtifactsHandler):
    """Take an artifact out of the inbox: it is sorted."""

    name = "artifacts.sort"

    def run(self, levels: Levels, p: IdParams, r: Request) -> Report:
        row = self.changeable(levels, p.id).row
        if not row.unsorted:
            return {"id": row.id, "unsorted": False, "note": "already sorted; nothing changed"}
        change(self.catalog(levels), row, unsorted=False)
        return {"id": row.id, "unsorted": False}


class Link(ArtifactsHandler):
    """Link an artifact to another one, to a run (run:RUN_ID) or, from a tenant, to a personal
    artifact (personal:NAME)."""

    name = "artifacts.link"
    params_cls = LinkParams
    history_keys = ("id", "link_id")

    def run(self, levels: Levels, p: LinkParams, r: Request) -> Report:
        source = self.changeable(levels, p.source)
        target = self.target(levels, p)
        if target == source.ref:
            raise _error(
                ErrorCategory.INVALID_INPUT,
                "SELF_LINK",
                "an artifact can't link to itself",
                "Pick another target: toft artifacts find",
            )
        report: Report = {"id": source.ref, "type": p.type, "target": target}
        cat = self.catalog(levels)
        same = cat.links(
            "source_id = ? AND type = ? AND target = ?", (source.row.id, p.type, target)
        )
        if same:
            return {**report, "link_id": same[0].id, "note": "already linked; nothing changed"}
        if p.type == "supersedes":  # the link and the target's status go together
            old = levels.resolve(target).row
            with cat.transaction():
                change(cat, old, status="superseded", superseded_by=source.row.id)
                link = supersede(cat, old.id, source.row.id, writer(r))
        else:
            link = new_id()
            cat.add_link(LinkRow(link, source.row.id, p.type, target, now(), writer(r)))
        return {**report, "link_id": link}

    def target(self, levels: Levels, p: LinkParams) -> str:
        """The target as the link keeps it: an artifact's id, run:<id> or personal:<id>."""
        if p.target.startswith(RUN):
            if p.type == "supersedes":
                raise checks.invalid(
                    "a run can't be superseded", "Link supersedes to an artifact instead."
                )
            run = self.context.dispatch("runs.show", run_id=p.target[len(RUN) :])
            return RUN + str(run.report["run_id"])
        found = levels.resolve(p.target)
        if p.type == "supersedes":
            found.refuse_change(f"{self.name} supersedes")  # it would change personal's status
        return found.ref


class Unlink(ArtifactsHandler):
    """Remove one link (its id: toft artifacts related ID)."""

    name = "artifacts.unlink"
    params_cls = UnlinkParams
    history_keys = ("id", "link_id")

    def run(self, levels: Levels, p: UnlinkParams, r: Request) -> Report:
        cat = self.catalog(levels)
        link = self.find(cat, p.link_id)
        with cat.transaction():
            cat.drop_link(link.id)
            if link.type == "supersedes":  # the target is no longer superseded
                row = cat.artifact(link.target)
                if row is not None and row.superseded_by == link.source_id:
                    change(cat, row, status="active", superseded_by=None)
        return {"id": link.source_id, "link_id": link.id}

    @staticmethod
    def find(cat: ArtifactCatalog, ref: str) -> LinkRow:
        key = ref.strip().upper()
        rows = cat.links("substr(id, 1, ?) = ?", (len(key), key)) if key else []
        if len(rows) == 1:
            return rows[0]
        if rows:
            raise _error(
                ErrorCategory.INVALID_INPUT,
                "LINK_ID_AMBIGUOUS",
                f"several links start with {checks.shown(ref)}",
                f"Type more of the id; it matches {', '.join(x.id for x in rows[:5])}.",
            )
        raise _error(
            ErrorCategory.NOT_FOUND,
            "LINK_NOT_FOUND",
            f"no link {checks.shown(ref)} here",
            "See an artifact's links and their ids: toft artifacts related ID",
        )


# -- what the shell lists ------------------------------------------------------------------------


class Names(ArtifactsHandler):
    """The active artifacts' names, for completion; from a tenant, personal's as
    personal:NAME too."""

    name = "artifacts.names"
    params_cls = NoParams
    safety_tier = "S0"
    hidden = True
    recorded = False
    touches = False

    def run(self, levels: Levels, p: NoParams, r: Request) -> Report:
        rows = [Found(x) for x in _active(levels.own)]
        if levels.from_tenant:
            rows += [Found(x, personal=True) for x in _active(levels.personal())]
        return {"artifacts": [{"name": f.name, "type": f.row.type} for f in rows]}


def _active(cat: ArtifactCatalog | None) -> list[ArtifactRow]:
    return [] if cat is None else cat.artifacts("status = 'active'")


class Types(ArtifactsHandler):
    """List the artifact types each module registers."""

    name = "artifacts.types"
    params_cls = NoParams
    safety_tier = "S0"
    recorded = False
    touches = False

    def run(self, levels: Levels, p: NoParams, r: Request) -> Report:
        return {
            "types": [
                {"type": t, "module": m.name}
                for m in self.context.dispatcher.modules()
                for t in m.artifact_types
            ]
        }


HANDLERS = (
    Register, Rename, Remove, SetClassification, Get, Find, Recent, Related, Tag, Untag,
    Describe, SetStatus, SetStage, Sort, Link, Unlink, Names, Types,
)  # fmt: skip
