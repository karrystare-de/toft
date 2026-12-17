"""The operations that read: `get`, `find`, `recent`, `related`, and the lists the shell
completes from (`names`, `types`). A read opens the level's catalog only if it exists, so it
makes nothing, and touches no artifact (`@last` never moves on a read)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from toft.artifacts import fields
from toft.artifacts.base import ID, ArtifactsHandler, Report, lister
from toft.artifacts.catalog import (
    ArtifactCatalog,
    ArtifactRow,
    ArtifactStatus,
    Filter,
    LinkRow,
    Stage,
)
from toft.artifacts.levels import PREFIX, RUN, Found, Levels
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Request

RECENT_RUNS = 500  # `recent` reads this many of the latest runs
TYPE: dict[str, Any] = {"complete": "artifact_type"}


@dataclass(frozen=True, kw_only=True)
class GetParams(Params):
    id: str | None = field(default=None, metadata=ID)
    type: str | None = field(default=None, metadata={"help": "With --name: its type.", **TYPE})
    name: str | None = field(default=None, metadata={"help": "Its whole name, with --type."})


@dataclass(frozen=True, kw_only=True)
class FindParams(Params):
    type: str | None = field(default=None, metadata={"help": "Only this type.", **TYPE})
    name: str | None = field(
        default=None,
        metadata={
            "help": "Part of the name, any case (--exact: the whole name); personal:NAME looks "
            "in personal from a tenant."
        },
    )
    exact: bool = field(default=False, metadata={"help": "Match --name whole, in any case."})
    tags: list[str] = field(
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
        default=None, metadata={"help": "Only these types (comma-separated).", **TYPE}
    )
    of: str | None = field(
        default=None,
        metadata={
            "help": "Only the types a field of this kind takes (scope: scope, project or lake; "
            "project: project): what @last reads."
        },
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
class NoParams(Params):
    pass


class Read(ArtifactsHandler):
    safety_tier = "S0"
    touches = False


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


class Get(Read):
    """Show one artifact: by id, first part of an id or name, or by --type and --name."""

    name = "artifacts.get"
    params_cls = GetParams

    def run(self, levels: Levels, p: GetParams, r: Request) -> Report:
        if p.id:
            found = levels.resolve(p.id)
        elif p.name:
            found = self.by_name(levels, p.type, p.name)
        else:
            raise fields.invalid(
                "which artifact?", "Pass an id (or @last), or --type TYPE --name NAME."
            )
        at = levels.where(found.ref)
        assert at.catalog is not None  # it was found there
        into = len(at.catalog.links_to(found.row.id))
        if found.personal and levels.own is not None:  # the tenant's links to it too
            into += len(levels.own.links_to(found.ref))
        return found.report() | {
            "made_in": levels.made_in(found),
            "links_out": len(at.catalog.links_from(found.row.id)),
            "links_in": into,
        }

    @staticmethod
    def by_name(levels: Levels, type_: str | None, name: str) -> Found:
        at = levels.where(name)
        rows = at.catalog.named(fields.name_key(at.key), type_) if at.catalog else []
        if not rows:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "ARTIFACT_NOT_FOUND",
                f"no {type_ or 'artifact'} named {fields.shown(name)}",
                "Find them: toft artifacts find --name PART",
            )
        return Found(rows[0], personal=at.personal)


class Find(Read):
    """Find artifacts by type, name (or --exact name), tags, text, status or stage, the newest
    change first."""

    name = "artifacts.find"
    params_cls = FindParams

    def run(self, levels: Levels, p: FindParams, r: Request) -> Report:
        if p.limit < 1:
            raise fields.invalid("`limit` is below 1", "Pass --limit 1 or more.")
        if p.exact and p.name is None:
            raise fields.invalid(
                "--exact matches --name whole, and no name is given",
                "Pass --name NAME with --exact, or leave out --exact.",
            )
        at = levels.where(p.name or "")
        name = fields.name_key(at.key) if p.name else ""  # `personal:` alone: every one
        wanted = fields.tags(p.tags) if p.tags else []
        found = Filter(
            type=p.type, name_key=name if p.exact else None,
            status=None if p.status == "all" else p.status, stage=p.stage, unsorted=p.unsorted,
        )  # fmt: skip
        out = []
        for row in at.catalog.found(found) if at.catalog is not None else []:
            if self.matches(row, name, wanted, p):
                out.append(line(Found(row, personal=at.personal)))
                if len(out) == p.limit:
                    break
        return {"artifacts": out}

    @staticmethod
    def matches(row: ArtifactRow, name: str, wanted: list[str], p: FindParams) -> bool:
        if name and not p.exact and name not in row.name_key:
            return False
        if not all(any(fields.tag_matches(w, t) for t in row.tags) for w in wanted):
            return False
        hay = " ".join([row.name, row.description or "", *row.tags]).casefold()
        return not p.text or p.text.casefold() in hay


class Recent(Read):
    """The artifacts the latest runs touched, the newest first, archived ones too: what @last
    names."""

    name = "artifacts.recent"
    params_cls = RecentParams
    recorded = False  # resolving @last must never become the last run itself

    def run(self, levels: Levels, p: RecentParams, r: Request) -> Report:
        if p.limit < 1:
            raise fields.invalid("`limit` is below 1", "Pass --limit 1 or more.")
        types = self.types(p)
        seen: dict[str, str] = {}  # artifact id -> the newest run that touched it
        for run in self.latest_runs():
            for aid in run["artifacts"]:
                seen.setdefault(str(aid), str(run["run_id"]))
        out = []
        for aid, run_id in seen.items():
            found = levels.touched(aid)
            if found is not None and (types is None or found.row.type in types):
                out.append({**line(found), "run_id": run_id})
                if len(out) == p.limit:
                    break
        return {"artifacts": out}

    def types(self, p: RecentParams) -> set[str] | None:
        """The types asked for: --type's, or those a field of kind --of takes: the artifact
        types of the module that lists its names, or the one type it is named after when
        that module lists only some of its names (`project`: storage lists projects only);
        None for any (an `artifact` field)."""
        if p.type:
            return {t.strip() for t in p.type.split(",")}
        if p.of is None:
            return None
        holder = lister(self.context.dispatcher, p.of)
        if holder is None:
            raise fields.invalid(
                f"no module lists the names of a {fields.shown(p.of)} field",
                "Pass a field type @last fills: artifact or scope.",
            )
        if holder.name == self.module:
            return None
        narrowed = bool(holder.names[p.of].where) and p.of in holder.artifact_types
        return {p.of} if narrowed else set(holder.artifact_types)

    def latest_runs(self) -> list[dict[str, Any]]:
        """The latest runs of the level's history; none when nothing is recorded yet."""
        result = self.context.dispatch("runs.recent", limit=RECENT_RUNS, check=False)
        if not result.ok and result.errors[0].code == "NO_RUNS":
            return []
        return list(result.raise_for_error().report["runs"])


class Related(Read):
    """What an artifact links to and what links to it, as a small tree."""

    name = "artifacts.related"
    params_cls = RelatedParams

    def run(self, levels: Levels, p: RelatedParams, r: Request) -> Report:
        if not 1 <= p.depth <= 5:
            raise fields.invalid("`depth` is not 1-5", "Pass --depth 1 to 5.")
        start = levels.resolve(p.id)
        lines: list[Report] = []
        seen = {start.ref}

        def walk(ref: str, depth: int) -> None:
            for arrow, link, other in edges(levels, ref, p.direction):
                kind, name, status = self.end(levels, other)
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

    def end(self, levels: Levels, target: str) -> tuple[str, str, str]:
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


def edges(levels: Levels, ref: str, direction: str) -> list[tuple[str, LinkRow, str]]:
    """Each link of artifact `ref` (an id, or `personal:<id>` from a tenant): the arrow, the
    link, and the other end as a reference from the call's level."""
    at = levels.where(ref)
    if at.catalog is None:
        return []

    def other(end: str) -> str:  # personal's own ids, as the tenant names them
        plain = not end.startswith((RUN, PREFIX))
        return f"{PREFIX}{end}" if at.personal and plain else end

    found: list[tuple[str, LinkRow, str]] = []
    if direction in ("out", "both"):
        found += [("->", x, other(x.target)) for x in at.catalog.links_from(at.key)]
    if direction in ("in", "both"):
        found += [("<-", x, other(x.source_id)) for x in at.catalog.links_to(at.key)]
        if at.personal and levels.own is not None:  # the tenant's own links to it
            found += [("<-", x, x.source_id) for x in levels.own.links_to(ref)]
    return found


class Names(Read):
    """The active artifacts' names, for completion; from a tenant, personal's as
    personal:NAME too."""

    name = "artifacts.names"
    params_cls = NoParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: NoParams, r: Request) -> Report:
        rows = [Found(x) for x in _active(levels.own)]
        if levels.from_tenant:
            rows += [Found(x, personal=True) for x in _active(levels.personal())]
        return {"artifacts": [{"name": f.name, "type": f.row.type} for f in rows]}


def _active(cat: ArtifactCatalog | None) -> list[ArtifactRow]:
    return [] if cat is None else cat.active()


class Types(Read):
    """List the artifact types each module registers."""

    name = "artifacts.types"
    params_cls = NoParams
    recorded = False

    def run(self, levels: Levels, p: NoParams, r: Request) -> Report:
        return {
            "types": [
                {"type": t, "module": m.name}
                for m in self.context.dispatcher.modules()
                for t in m.artifact_types
            ]
        }


HANDLERS = (Get, Find, Recent, Related, Names, Types)
