"""The list of documents: each level's artifacts, joined with what the docs catalog keeps of them.

The artifacts module filters, sorts and cuts the list, so it reads a page of documents however
many there are, and no text. Personal's are read apart from the tenant's: whatever is wrong with
its catalogs is a warning, and the tenant's own list stands."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PREFIX, from_tenant, own_part
from toft_docs.catalog import DocumentRow
from toft_docs.documents import REPAIR, Documents, left_halfway, restore_by
from toft_docs.kinds import kind_asked, kind_of
from toft_docs.params import DOCUMENT, ListParams, invalid

LINE = {
    "title": str,
    "kind": str,
    "state": str,  # its kind's own field: a decision's status, an idea's stage
    "tags": list,
    "links": int,
    "version": int,
    "draft": bool,
    "status": str,
    "updated": str,
    "mark": str,  # of its last change: what a change to many takes as `seen`
    "restore_by": str,
    "level": str,
    "id": str,
}
type Line = dict[str, Any]


@dataclass
class Listing:
    """The lines of a list, and the warnings about what is not in it."""

    lines: list[Line]
    warnings: list[Issue]


def listed(documents: Documents, p: ListParams) -> Listing:
    """The documents `p` asks for, over the levels the call reads."""
    kind = kind_asked(p.kind)
    p = replace(p, without_kind=kind_asked(p.without_kind))
    found = Listing([], [])
    for personal in levels_read(from_tenant(documents.tenant), p.level):
        try:
            found.lines += level_lines(documents, p, kind, personal, found.warnings)
        except HandlerError as exc:
            if not personal:
                raise
            message = f"personal's documents are left out: {exc.message}"
            found.warnings.append(Issue(exc.code, message, exc.hint, exc.category))
    # the order that `artifacts.find` has them in: personal's stand by their own titles and ids too
    if p.sort == "title":
        found.lines.sort(key=lambda one: (own_part(one["title"]).casefold(), own_part(one["id"])))
    else:
        found.lines.sort(key=lambda one: (one["updated"], own_part(one["id"])), reverse=True)
    del found.lines[p.limit :]
    return found


def levels_read(tenant: bool, level: str | None) -> list[bool]:
    """The levels a call reads, of `level` alone when one is asked for: for each whether it is
    personal's, read from a tenant (`tenant`: the call runs in one)."""
    if level == "tenant" and not tenant:
        raise invalid(
            "a personal session has no tenant level: it reads only personal's documents",
            "Leave out `level`; a tenant's documents are read in its own session "
            "(toft --tenant NAME docs list).",
        )
    return [
        personal
        for personal in ((False, True) if tenant else (False,))
        if level is None or (level == "personal") == (personal or not tenant)
    ]


def level_lines(
    documents: Documents, p: ListParams, kind: str | None, personal: bool, warnings: list[Issue]
) -> list[Line]:
    """One level's part of the list."""
    catalog = documents.catalog(personal=personal)
    gone: dict[str, str] = {}
    if catalog is not None:
        with catalog:
            gone = catalog.trashed()
    told: tuple[Issue, ...] = ()

    def find(limit: int, status: str, ids: list[str] | None = None) -> list[dict[str, Any]]:
        nonlocal told
        rows, told = artifacts(documents, p, kind, personal, limit, status, ids)
        return rows

    if p.status == "trashed":
        if not gone:
            return []
        found = find(p.limit, "all", ids=list(gone))
    else:
        found = find(p.limit, p.status)
        here = [one for one in found if own_part(one["id"]) not in gone]
        if len(here) < len(found) == p.limit:  # those in the trash took the place of others
            found = find(p.limit + len(gone), p.status)
            here = [one for one in found if own_part(one["id"]) not in gone]
        found = here[: p.limit]
    warnings += told  # an older artifacts catalog of personal's: its documents are left out
    rows = {}
    if catalog is not None:
        with catalog:
            rows = catalog.documents([own_part(one["id"]) for one in found])
    lines = [line(one, rows.get(own_part(one["id"]))) for one in found]
    unfinished = sum(
        own_part(one["id"]) not in rows and left_halfway(one["created_at"]) for one in found
    )
    if unfinished:
        warnings.append(unfinished_issue(unfinished, personal))
    return lines


def artifacts(
    documents: Documents,
    p: ListParams,
    kind: str | None,
    personal: bool,
    limit: int,
    status: str,
    ids: list[str] | None,
) -> tuple[list[dict[str, Any]], tuple[Issue, ...]]:
    """The artifacts of one level's documents that `p` asks for, in its order, and what the
    artifacts module warns of."""
    level = "personal" if personal or not from_tenant(documents.tenant) else "tenant"
    found = documents.context.dispatch(
        "artifacts.find",
        type=DOCUMENT,
        kind=kind,
        without_kind=p.without_kind,
        name=(PREFIX if personal else "") + own_part(p.title) if p.title else None,
        tags=p.tags or [],
        stage=p.stage,
        status=status,
        level=level,
        sort="name" if p.sort == "title" else "-updated_at",
        limit=limit,
        wide=True,
        ids=ids,
    )
    return list(found.report["artifacts"]), found.warnings


def line(one: dict[str, Any], row: DocumentRow | None) -> Line:
    """A document as a list shows it; `version` None when it was made only halfway."""
    kind = kind_of(one["kind"])
    values = kind.values(row.fields if row is not None else {}, one["stage"])
    trashed = row.trashed_at if row is not None else None
    return {
        "title": one["name"],
        "kind": kind.name,
        "state": next(iter(values.values()), None),
        "tags": one["tags"].split(", ") if one["tags"] else [],
        "links": one["links"],
        "version": row.latest if row is not None else None,
        "draft": row is not None and row.draft_at is not None,
        "status": "trashed" if trashed is not None else one["status"],
        "updated": one["updated_at"],
        "mark": one["mark"],
        "restore_by": stamp(restore_by(trashed)) if trashed is not None else None,
        "level": one["level"],
        "id": one["id"],
    }


def unfinished_issue(count: int, personal: bool) -> Issue:
    repair = REPAIR.replace("toft ", "toft --tenant personal ", 1) if personal else REPAIR
    return Issue(
        "DOCUMENT_UNFINISHED",
        f"{count} document(s) listed with no version have no text: making them stopped halfway",
        f"{repair} gives each its kind's template; making one again under its title does too.",
        ErrorCategory.CONFLICT,
    )
