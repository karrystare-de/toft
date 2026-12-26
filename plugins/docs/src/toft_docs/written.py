"""`docs.written`: what was written in a level from one day to another, for the page that looks back
at a week (the day plugin's `day.week`).

**What counts.** A document that got a version on one of those days, or whose draft was typed then.
Its text as it was before them and as it was after them are compared: one that only had its
`[[links]]` follow a new title was not written by anybody, and one that was changed and changed
back says what it said. The daily logs are told by their days alone, whenever a line of one was
changed. What is in the trash is left out; one that artifacts lost has no title to tell it by, and a
warning says how many those are."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.days import parse_day
from toft.core.errors import ErrorCategory
from toft.core.mentions import mentions_in
from toft.core.params import Params
from toft.core.personal import from_tenant
from toft.core.search import check_limit
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsRead
from toft_docs.catalog import DocsCatalog, WrittenRow
from toft_docs.params import DOCUMENT, invalid

LISTED = 500


@dataclass(frozen=True, kw_only=True)
class WrittenParams(Params):
    first: str = field(metadata={"help": "The first day: 2026-12-14."})
    last: str = field(metadata={"help": "The last day: 2026-12-20."})
    but: list[str] = field(
        default_factory=list, metadata={"help": "None of these documents, each by its id."}
    )
    limit: int = field(default=LISTED, metadata={"help": f"At most this many (default {LISTED})."})


class Written(DocsRead):
    """Tell which of the level's own documents were made or changed on some days.

    The last one first, and beside them which of those days have a daily log."""

    name = "docs.written"
    params_cls = WrittenParams
    hidden = True

    def on_handle(self, request: Request[WrittenParams]) -> Outcome:
        p, today = request.params, clock.today()
        check_limit(p.limit)
        first, last = parse_day(p.first, "first", today), parse_day(p.last, "last", today)
        if last < first:
            raise invalid("`last` is before `first`", "Give the first day and then the last.")
        catalog = self.documents.catalog()
        if catalog is None:
            return Outcome(report={"documents": [], "total": 0, "logs": []})
        since, until = clock.begins(first), clock.begins(last + timedelta(days=1))
        with catalog:
            logs = catalog.logs_between(str(first), str(last))
            written = _written(catalog, stamp(since), stamp(until))
            found = [one for one in written if one.id not in p.but]
        about = self.about([one.id for one in found])
        lines = [_line(one, about[one.id]) for one in found if one.id in about]
        return Outcome(
            report={
                "documents": lines[: p.limit],
                "total": len(lines),
                "logs": [{"day": day, "id": id_} for day, id_ in logs.items()],
            },
            warnings=self.lost(len(found) - len(lines)),
        )

    def lost(self, many: int) -> tuple[Issue, ...]:
        if not many:
            return ()
        said = f"{many} document(s) are left out: toft's artifacts lost them, and their titles"
        hint = f"Bring them back: {self.documents.repair}"
        return (Issue("DOCUMENT_UNREGISTERED", said, hint, ErrorCategory.CONFLICT),)

    def about(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        """What artifacts has of these documents, but for those that it lost."""
        if not ids:
            return {}
        level = "tenant" if from_tenant(self.documents.tenant) else "personal"
        found = self.context.read(
            "artifacts.find",
            type=DOCUMENT, ids=ids, status="all", level=level, limit=len(ids), wide=True,
        )  # fmt: skip
        return {str(one["id"]): dict(one) for one in found.report["artifacts"]}


def _written(catalog: DocsCatalog, since: str, until: str) -> Iterator[WrittenRow]:
    for one in catalog.written_between(since, until):
        if one.draft or one.first == 1 or _says_another(catalog, one):
            yield one


def _says_another(catalog: DocsCatalog, one: WrittenRow) -> bool:
    """Whether its text says something else than before those days. A text that can't be compared,
    as the version before is gone, counts as written."""
    before, after = catalog.text(one.id, one.first - 1), catalog.text(one.id, one.last)
    if before is None or after is None:
        return True
    if before == after or before.count("\n") != after.count("\n"):  # no title holds a line's end
        return before != after
    return _but_links(before) != _but_links(after)


def _but_links(text: str) -> str:
    """The text without what its links name."""
    parts, at = [], 0
    for one in mentions_in(text):
        parts.append(text[at : one.start])
        at = one.end
    return "".join([*parts, text[at:]])


def _line(one: WrittenRow, about: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": about["name"],
        "kind": about["kind"],
        "new": one.first == 1,
        "versions": one.versions,
        "draft": bool(one.draft),
        "written": one.at,
        "status": about["status"],
        "id": one.id,
    }


HANDLERS = (Written,)
