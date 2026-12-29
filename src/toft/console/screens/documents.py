"""Screens 9 and 10: the Knowledge home, a level's documents and their trash, and a document's
page, which reads and writes one.

A document's text comes from its own answer (`docs.show`), exactly as it is kept, and goes back in
a request that may be as large as the longest text `docs` takes.

No text that was typed is given up for another. One that `docs` refuses, since another came before
it (DRAFT_STALE), is kept `aside`: a version of its own, under the text the document has. A page
that closes gets no answer it could show, so what it leaves (`left`) is put there at once, or as
soon as it can be."""

from __future__ import annotations

import zlib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from toft.console.screens.base import (
    Action,
    Asked,
    Report,
    Route,
    limit_of,
    limited,
    warn_not_emptied,
)
from toft.console.screens.previews import preview
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PREFIX

TEXT_MAX = 10_000_000  # bytes of UTF-8 a document holds (`DocsConfig`)
# of a request that carries one: JSON writes a control character, one byte, as six
BODY = 6 * TEXT_MAX + 64 * 1024
WRITING = ("text", "base", "writer", "number")
BY_TEXT = {"part": True, "beyond_titles": True}  # as while one types, and none a second time
PRESET = "preset"  # the type of a preset's artifact
ASIDE = "Kept aside"  # the name of a version whose text another one came before
PART = "Kept aside: only what was typed last"


def found(asked: Asked) -> Report:
    """The first `limit` documents, and whether there are more, as the artifacts' list."""
    limit = limit_of(asked)
    rows = asked.read("docs.list", **{**asked.given, "limit": limit + 1})
    if asked.given.get("status") == "trashed":
        warn_not_emptied(asked, "documents")
    return limited("documents", rows, limit)


def in_texts(asked: Asked) -> Report:
    """The documents that say in their text what the list's titles are filtered by, each with the
    line that has it, the best match first: none that `found` has for the same filters."""
    limit = limit_of(asked)
    given = {"status": "active", **asked.given, "limit": limit + 1}  # those that `found` shows
    return limited("documents", asked.read("docs.search", **given, **BY_TEXT), limit)


def words(asked: Asked) -> Report:
    """The kinds there are, each with its fields, and what the page edits by."""
    return {
        "kinds": asked.read("docs.kinds").get("kinds", []),
        "settings": asked.read("docs.settings"),
    }


def document(asked: Asked) -> Report:
    """The document, and what of the text that was typed last there is not in it."""
    asked.warnings += asked.leaving.told(asked.level, asked.path["id"], "this document")
    return asked.read("docs.show", doc=asked.path["id"], **asked.given)


def versions(asked: Asked) -> Report:
    limit = limit_of(asked)
    rows = asked.read("docs.versions", doc=asked.path["id"], limit=limit + 1)
    return limited("versions", rows, limit)


def diff(asked: Asked) -> Report:
    return asked.read("docs.diff", doc=asked.path["id"], **asked.given)


def new(asked: Action) -> Report:
    return asked.do("docs.new", **asked.given)


def draft(asked: Action) -> Report:
    done = asked.do("docs.draft", id=asked.path["id"], **asked.given)
    asked.leaving.seen(asked.level, asked.path["id"])
    return done


def place(asked: Action) -> Report:
    """Keep where its cursor is, for the next time its page opens."""
    return asked.do("docs.place", id=asked.path["id"], **asked.given)


def aside(asked: Action) -> Report:
    """Keep a text as a version, before the one the document has."""
    return _aside(asked, asked.given.get("text"))


def follow(asked: Action) -> Report:
    """What a `[[link]]` of the text names, by its `target`, as it is written there: `names` is
    None when nothing has that name. It only reads: a POST, as the target is a part of the text."""
    id_, target = asked.path["id"], str(asked.given.get("target", ""))
    texts = asked.read("artifacts.mentioned", texts={id_: [target]})["texts"]
    return {"names": texts[0]["means"][target] if texts else None}


def backlinks(asked: Action) -> Report:
    """Where the texts of `sources`, documents that link to this one, say it. It only reads: a POST,
    as they may be a hundred."""
    return asked.read(
        "docs.backlinks",
        from_cli=False,
        of=asked.path["id"],
        sources=asked.given.get("sources", []),
    )


def unlinked(asked: Asked) -> Report:
    """Where other texts say its title in plain words. It may read many of them, so it is asked
    apart from what else the page asks for."""
    return asked.read("docs.unlinked", of=asked.path["id"])


def broken_links(asked: Asked) -> Report:
    """The links of its text that lead nowhere, as the text is now, each with what it may have been
    meant to be."""
    return asked.read("docs.broken_links", doc=asked.path["id"])


def link_mention(asked: Action) -> Report:
    """Make a link of the title of the document `to` where this one says it in plain words: at the
    place that was shown, in the text that was (`edit`)."""
    return asked.do("docs.link_mention", from_cli=False, doc=asked.path["id"], **asked.given)


def linkable(asked: Action) -> Report:
    """What the `[[` that is typed in the text may go on with, by the `text` behind it. It only
    reads, as `follow`, and the document itself is not among it."""
    return asked.read("artifacts.linkable", from_cli=False, but=asked.path["id"], **asked.given)


def shown(asked: Action) -> Report:
    """What each `![[...]]` of the text shows: a file of the library or a preset (`preset`: its
    call and its last run here), or why there is none. It only reads, as `follow`."""
    links = asked.given.get("links", [])
    said = asked.read("docs.library_shown", from_cli=False, doc=asked.path["id"], links=links)
    presets = [one for one in said["shown"].values() if one and one["is"] == PRESET]
    if presets:
        lines = {line["id"]: line for line in asked.read("runs.presets")["presets"]}
        own = {line["name"] for line in lines.values()}
        for one in presets:
            line = lines.get(one["id"])  # one that is put away is in no list
            one["preset"] = line and _card(line, own)
    return said


def _card(line: Mapping[str, Any], names: Collection[str]) -> Report:
    """What the card of a preset says of it. `runs`: whether it can. `own`: of one of personal's,
    which a tenant does not run, whether the tenant has one of that name itself."""
    return {
        **{key: line[key] for key in ("operation", "last_status", "last_run_at", "last_run")},
        "runs": line["asks_for"] is not None,
        "own": line["name"].startswith(PREFIX) and line["name"].removeprefix(PREFIX) in names,
    }


def _aside(asked: Action, text: Any, name: str = ASIDE) -> Report:
    kept = asked.do("docs.save", doc=asked.path["id"], text=text, name=name, aside=True)
    mine = kept["version"]
    return {"mine": mine, "theirs": kept.get("latest", mine), "edit": kept["edit"]}


def left(asked: Action) -> Report:
    """Keep what a page leaves as it closes as a version: the `text` it had, or of one too long to
    send then, the `pieces` that make it of the text there is (and as `base` the edit it was made
    from, when that lacks what toft changed in it since); without either, the draft. When
    another text came before that, nobody can tell what the whole one was: what was typed is
    kept alone. It may be done twice (`Route.insists`): the second adds nothing."""
    id_, given = asked.path["id"], dict(asked.given)
    pieces, text = given.pop("pieces", None), given.pop("text", None)
    if pieces is not None or text is not None:
        now = asked.read("docs.show", doc=id_)
        if pieces is not None:
            (text, typed), base = _whole(now["text"], pieces), now["edit"]
            given.setdefault("base", base)  # unless what toft changed in that one is not in it
            if text is None:
                if typed:
                    _aside(asked, typed, PART)
                return {"kept": "part" if typed else "none"}
        if not _drafted(asked, {**given, "text": text}):
            _aside(asked, text)
            return {"kept": "aside"}
        try:
            asked.do("docs.save", doc=id_)
        except HandlerError:  # the text is the draft, which the next page keeps as a version
            return {"kept": "draft"}
        return {"kept": "latest"}
    asked.do("docs.save", doc=id_)
    return {"kept": "latest"}


def _drafted(asked: Action, writing: Mapping[str, Any]) -> bool:
    """Whether the document took the text; False when another one came before it."""
    try:
        return bool(asked.do("docs.draft", id=asked.path["id"], **writing)["kept"])
    except HandlerError as exc:
        if exc.code != "DRAFT_STALE":
            raise
        return False


@dataclass(frozen=True)
class _Piece:
    """What a page changed of a text too long to send whole. It says which text that was by its
    length and CRC-32, and counts as JavaScript does, in UTF-16."""

    length: int
    sum: int
    start: int
    end: int
    insert: str

    @classmethod
    def read(cls, given: Mapping[str, Any]) -> _Piece:
        numbers = [given[name] for name in ("length", "sum", "from", "to")]
        if not all(type(number) is int for number in numbers):
            raise TypeError
        given["insert"].encode("utf-8")  # half of a character is no text
        return cls(*numbers, given["insert"])

    def of(self, raw: bytes) -> bool:
        return (self.length * 2, self.sum) == (len(raw), zlib.crc32(raw))

    def into(self, raw: bytes) -> str:
        start, end = 2 * self.start, 2 * self.end
        if not 0 <= start <= end <= len(raw):
            raise ValueError
        return (raw[:start] + self.insert.encode("utf-16-le") + raw[end:]).decode("utf-16-le")


def _whole(text: str, given: Any) -> tuple[str | None, str]:
    """The text a page had, by the first of the pieces `given` that was made from `text`; None
    when none was. And what was typed, as the first piece has it: all since the text the page
    last saw kept."""
    raw = text.encode("utf-16-le")
    try:
        pieces = [_Piece.read(piece) for piece in given]
        return next((one.into(raw) for one in pieces if one.of(raw)), None), pieces[0].insert
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_REQUEST",
            "a piece of a text is not one the console can put in",
            "Reload the page: it may be older than the console.",
        ) from None


def _changing(operation: str, takes: tuple[str, ...] = (), body: int = 0) -> Route:
    """A POST that changes the document its path names, by the operation of that name."""

    def answer(asked: Action) -> Report:
        return asked.do(f"docs.{operation}", doc=asked.path["id"], **asked.given)

    path = f"documents/{{id}}/{operation.removeprefix('set_')}"
    return Route("POST", path, answer, takes=takes, body=body)


def set_kind_many(asked: Action) -> Report:
    """One kind for the documents that a list ticks: this one's, and that of artifacts."""
    return asked.do("docs.set_kind_many", **asked.given)


ROUTES = (
    Route(
        "GET",
        "documents",
        found,
        takes=(
            *("kind", "without_kind", "title", "tags", "stage", "status", "level"),
            *("sort", "limit"),
        ),
    ),
    Route(
        "GET",
        "documents/texts",
        in_texts,
        takes=("text", "kind", "without_kind", "tags", "stage", "status", "level", "limit"),
        apart=True,
    ),
    Route("GET", "documents/words", words),
    Route("POST", "many/kind", set_kind_many, takes=("kind", "docs", "seen", "dry_run")),
    Route("GET", "documents/{id}", document, takes=("from_version", "unless_edit"), exact=True),
    Route("GET", "documents/{id}/versions", versions, takes=("limit",)),
    Route("GET", "documents/{id}/diff", diff, takes=("a", "b", "context")),
    Route(
        "POST",
        "documents/new",
        new,
        takes=(
            "title",
            "kind",
            "template",
            "initiative",
            "derived_from",
            "text",
            "tags",
            "description",
            "unsorted",
        ),  # fmt: skip
        body=BODY,
    ),
    Route("POST", "documents/{id}/draft", draft, takes=WRITING, body=BODY),
    Route("POST", "documents/{id}/place", place, takes=("line", "letter")),
    Route("POST", "documents/{id}/follow", follow, takes=("target",)),
    Route("POST", "documents/{id}/preview", preview, takes=("target",), apart=True),
    Route("POST", "documents/{id}/backlinks", backlinks, takes=("sources",)),
    Route("GET", "documents/{id}/unlinked", unlinked, apart=True),
    Route("GET", "documents/{id}/broken_links", broken_links, apart=True),
    Route(
        "POST", "documents/{id}/link_mention", link_mention, takes=("to", "edit", "start", "end")
    ),
    Route("POST", "documents/{id}/linkable", linkable, takes=("text", "shown")),
    Route("POST", "documents/{id}/shown", shown, takes=("links",)),
    Route("POST", "documents/{id}/aside", aside, takes=("text",), body=BODY),
    # a browser lets a closing page send no more than the console takes of any request
    Route(
        "POST",
        "documents/{id}/left",
        left,
        takes=("pieces", *WRITING),
        insists=("text", "pieces"),
    ),
    _changing("save", ("name", "from_version", *WRITING), BODY),
    _changing("name_version", ("of_version", "name")),
    _changing("rename", ("to",)),
    # with `dry_run`, only what is missing of the template of its kind
    _changing("add_sections", ("sections", "dry_run")),
    # a line of its checklist becomes a task: the one that was meant, or none
    _changing("make_task", ("line", "says"), BODY),
    _changing("set_kind", ("kind",)),
    _changing("set_fields", ("fields",)),
    _changing("delete"),
    _changing("restore", ("as_",)),
    _changing("archive"),
    _changing("unarchive"),
)
