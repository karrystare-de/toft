"""The library of designs: each with its stage, the projects that implement it, its baseline and
how far its review checklist is.

What is asked of every design is asked once: the documents of the kind (`toft_docs.listing`), what
the docs catalog keeps of them, and the links `implements` that lead to one. Personal's designs are
listed beside a tenant's, read-only, and what is wrong with its catalogs leaves the tenant's own."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, get_args

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.personal import own_part
from toft.core.search import check_limit
from toft.core.titled import EVERY
from toft.dispatch import Outcome, Request
from toft_docs.base import DocsRead
from toft_docs.catalog import DesignRow
from toft_docs.design_templates import DESIGN
from toft_docs.designs import NONE_KEPT
from toft_docs.documents import Documents
from toft_docs.kinds import StageName
from toft_docs.listing import listed
from toft_docs.params import DesignsParams, ListParams
from toft_docs.templates import design_template

IMPLEMENTS = "implements"
STAGES: tuple[str, ...] = get_args(StageName)
ARCHIVED = "archived"
LINE = {
    "title": str,
    "template": str,
    "stage": str,
    "projects": list,
    "baseline": int,
    "baseline_saved_at": str,
    "since": int,
    "ticked": int,
    "lines": int,
    "version": int,
    "status": str,
    "updated": str,
    "level": str,
    "id": str,
}
type Line = dict[str, Any]


@dataclass
class Projects:
    """The projects that implement a design: their names, by the design's id; and of every one of
    them how many it implements."""

    of: dict[str, list[str]] = field(default_factory=dict)
    all: Counter[str] = field(default_factory=Counter)
    levels: dict[str, str] = field(default_factory=dict)

    def named(self, name: str) -> str:
        """The project `name` names, in any case; PROJECT_NOT_FOUND, with the closest."""
        for one in self.all:
            if one.casefold() == name.strip().casefold():
                return one
        near = did_you_mean(name.strip(), self.all)
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "PROJECT_NOT_FOUND",
            "no project of that name implements a design here",
            f"{near} Those that do: {', '.join(sorted(self.all)[:20]) or 'none yet'}. Link one: "
            "toft artifacts link PROJECT implements DESIGN".lstrip(),
        )


class DesignList(DocsRead):
    """List the designs, each with its projects, its baseline and its review checklist's progress.

    An archived one is listed when its stage is asked for."""

    name = "docs.design_list"
    params_cls = DesignsParams
    tables = {
        "designs": LINE,
        "counts": {"stage": str, "designs": int},
        "projects": {"name": str, "level": str, "designs": int},
    }

    def on_handle(self, request: Request[DesignsParams]) -> Outcome:
        p, documents = request.params, self.documents
        check_limit(p.limit)
        found = listed(
            documents,
            ListParams(kind=DESIGN, title=p.title, level=p.level, status="all", limit=EVERY),
        )
        among = None if p.among is None else set(p.among)
        rows = [one for one in found.lines if among is None or one["id"] in among]
        kept = kept_of(documents, [one["id"] for one in rows])
        projects = implementing(documents, {one["id"] for one in rows})
        lines = [line(one, kept.get(one["id"], NONE_KEPT), projects) for one in rows]
        if p.project is not None:
            name = projects.named(p.project)
            lines = [one for one in lines if name in one["projects"]]
        elif p.implemented is not None:
            lines = [one for one in lines if bool(one["projects"]) == (p.implemented == "yes")]
        counts = Counter(one["stage"] for one in lines)
        asked = p.stages or [stage for stage in STAGES if stage != ARCHIVED]
        unticked = [one for one in lines if one["ticked"] < one["lines"]]
        lines = [one for one in lines if one["stage"] in asked]
        report = {
            "designs": in_order(lines, p.sort)[: p.limit],
            "found": len(lines),
            "open": sum(one["stage"] == "designed" for one in unticked),
            "counts": [{"stage": stage, "designs": counts[stage]} for stage in STAGES],
            "projects": [
                {"name": name, "level": projects.levels[name], "designs": n}
                for name, n in sorted(projects.all.items(), key=lambda one: one[0].casefold())
            ],
        }
        metrics = {"designs": len(report["designs"])}
        return Outcome(report=report, warnings=tuple(found.warnings), metrics=metrics)


def kept_of(documents: Documents, refs: list[str]) -> dict[str, DesignRow]:
    """What the docs catalogs keep of these designs, by the id the call's level names each by."""
    kept: dict[str, DesignRow] = {}
    for personal in (False, True):
        here = {own_part(ref): ref for ref in refs if (own_part(ref) != ref) == personal}
        catalog = documents.catalog(personal=personal) if here else None
        if catalog is not None:
            with catalog:
                kept |= {here[id_]: row for id_, row in catalog.designs(here).items()}
    return kept


def implementing(documents: Documents, designs: set[str]) -> Projects:
    """The projects with a link `implements` to one of these designs."""
    if not designs:
        return Projects()
    graph = documents.context.dispatch(
        "artifacts.graph", link_types=[IMPLEMENTS], linked=True, limit=EVERY, link_limit=EVERY
    ).report
    projects = {n["id"]: n for n in graph["nodes"] if n["type"] == "project"}
    found = Projects()
    for link in graph["links"]:
        source = projects.get(link["source"])
        if source is not None and link["target"] in designs:
            name = str(source["name"])
            found.of.setdefault(link["target"], []).append(name)
            found.all[name] += 1
            found.levels[name] = str(source["level"])
    return found


def line(one: dict[str, Any], kept: DesignRow, projects: Projects) -> Line:
    return {
        "title": one["title"],
        "template": design_template(kept.template).name,
        "stage": one["state"],
        "projects": sorted(projects.of.get(one["id"], ()), key=str.casefold),
        "baseline": kept.baseline,
        "baseline_saved_at": kept.baseline_saved_at,
        "since": kept.since if kept.baseline is not None else None,
        "ticked": kept.ticked,
        "lines": kept.lines,
        "version": one["version"],
        "status": one["status"],
        "updated": one["updated"],
        "level": one["level"],
        "id": one["id"],
    }


def in_order(lines: list[Line], sort: str) -> list[Line]:
    """The designs, which come the last changed first, in the order asked for."""
    if sort == "title":
        return sorted(lines, key=lambda one: str(one["title"]).casefold())
    if sort == "stage":
        return sorted(lines, key=lambda one: STAGES.index(one["stage"]))
    if sort == "checklist":
        return sorted(lines, key=lambda one: -one["ticked"] / (one["lines"] or 1))
    return lines
