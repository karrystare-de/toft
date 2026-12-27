"""`docs.search`: the documents whose last version holds the words that were typed, the best match
first, each with the few words around them, from the level's search index and, from a tenant,
personal's.

The index knows words, and the artifacts module knows a document's kind, tags, stage and dates:
the matches are asked of the index, and then the best of them of `artifacts.find`, more of them
until enough are left. A draft is found once it is a version, and nothing in the trash is.

A snippet is the owner's text: it is in the answer and nowhere else, and run history keeps how long
the search was, not its words."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.personal import PREFIX, from_tenant, own_part
from toft.core.search import (
    INDEX_STALE,
    Typed,
    check_limit,
    folded_words,
    fts_query,
    holds_words,
    phrase,
    search_words,
    snippet_of,
)
from toft.dispatch import Outcome, Request
from toft_docs.base import DocsHandler
from toft_docs.catalog import Rank
from toft_docs.documents import Documents
from toft_docs.kinds import kind_named, kind_of
from toft_docs.listing import levels_read
from toft_docs.params import DOCUMENT, SearchParams

EXAMPLE = 'toft docs search "extract by scn"'
HIT = {
    "title": str,
    "kind": str,
    "snippet": str,
    "tags": list,
    "stage": str,
    "status": str,
    "updated": str,
    "level": str,
    "id": str,
}
type Hit = dict[str, Any]


class Search(DocsHandler):
    """Search the text of the documents for words, the best match first, with snippets.

    Each word must be in the last version of the text, in any case and with or without its marks
    (doi soat finds Đối soát); what has the marks as you typed them comes first. docs list --title
    finds one by its title. A document in the trash is not found, and an archived one is."""

    name = "docs.search"
    params_cls = SearchParams
    safety_tier = "S0"
    reads_only = True
    tables = {"documents": HIT}

    def on_handle(self, request: Request[SearchParams]) -> Outcome:
        p, documents = request.params, self.documents
        words = search_words(p.text, EXAMPLE)
        check_limit(p.limit)
        kind = kind_named(p.kind).name if p.kind is not None else None
        warnings: list[Issue] = []
        ranked: list[tuple[Rank, Hit]] = []
        for personal in levels_read(from_tenant(documents.tenant), p.level):
            try:
                ranked += level_hits(documents, p, kind, words, personal, warnings)
            except HandlerError as exc:
                if not personal:
                    raise mendable(documents, exc) from None
                message = f"personal's documents are left out: {exc.message}"
                warnings.append(Issue(exc.code, message, exc.hint, exc.category))
        ranked.sort(key=lambda one: one[0])  # each level's index ranks its own documents
        found = [hit for _, hit in ranked[: p.limit]]
        metrics = {"documents": len(found)}
        return Outcome(report={"documents": found}, warnings=tuple(warnings), metrics=metrics)


def mendable(documents: Documents, error: HandlerError) -> HandlerError:
    """`error`, whose hint makes the search index again in a tenant that is archived too."""
    if error.code != INDEX_STALE or not documents.tenant.archived:
        return error
    return HandlerError(error.category, error.code, error.message, documents.repair)


def level_hits(
    documents: Documents,
    p: SearchParams,
    kind: str | None,
    words: list[str],
    personal: bool,
    warnings: list[Issue],
) -> list[tuple[Rank, Hit]]:
    """The best matches of one level, each with its rank."""
    catalog = documents.catalog(personal=personal)
    if catalog is None:
        return []
    query = fts_query(p.text, EXAMPLE, term=starting if p.part else phrase)
    with catalog:
        ranks = dict(catalog.matching(query, Typed(words, starts=p.part)))
        found: list[tuple[Rank, Hit]] = []
        for ids in growing(list(ranks), p.limit):
            rows, told = kept(documents, p, kind, personal, ids)
            for id_ in ids:
                if (row := rows.get(id_)) is not None and len(found) < p.limit:
                    _, text = catalog.last(id_) or (0, "")  # its words are found all the same
                    found.append((ranks[id_], hit(row, snippet_of(text, words, starts=p.part))))
            if len(found) == p.limit:
                break
        else:
            told = told if ranks else ()
    warnings += told
    return found


def starting(word: str) -> str:
    return phrase(word) + "*"


def growing(ids: list[str], size: int) -> Iterator[list[str]]:
    """The matches in turn, `size` of them and then four times as many each time: without a filter
    the first are enough."""
    at = 0
    while at < len(ids):
        yield ids[at : at + size]
        at, size = at + size, size * 4


def kept(
    documents: Documents, p: SearchParams, kind: str | None, personal: bool, ids: list[str]
) -> tuple[dict[str, dict[str, Any]], tuple[Issue, ...]]:
    """Those of `ids` that the filters leave, as `artifacts.find` gives each, by their own id."""
    found = documents.context.dispatch(
        "artifacts.find",
        type=DOCUMENT,
        kind=kind,
        name=PREFIX if personal else None,
        tags=p.tags or [],
        stage=p.stage,
        since=p.since,
        before=p.before,
        date=p.date,
        unsorted=p.unsorted,
        status=p.status,
        level="personal" if personal or not from_tenant(documents.tenant) else "tenant",
        limit=len(ids),
        wide=True,
        ids=ids,
    )
    rows = found.report["artifacts"]
    if p.beyond_titles:  # by the rule that `docs.list` finds a title by
        typed = folded_words(own_part(p.text))
        rows = [one for one in rows if not holds_words(own_part(str(one["name"])), typed)]
    return {own_part(str(one["id"])): one for one in rows}, found.warnings


def hit(one: dict[str, Any], snippet: str | None) -> Hit:
    return {
        "title": one["name"],
        "kind": kind_of(one["kind"]).name,
        "snippet": snippet or "",
        "tags": one["tags"].split(", ") if one["tags"] else [],
        "stage": one["stage"],
        "status": one["status"],
        "updated": one["updated_at"],
        "level": one["level"],
        "id": one["id"],
    }
