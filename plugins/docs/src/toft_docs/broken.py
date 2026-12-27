"""The links of a document that lead nowhere, each with what it may have been meant to be: for the
list on the document's page (`docs.broken_links`).

**What is one.** `[[name]]` that nothing here is called, or was called once; one that names what is
in the trash; `[[name#section]]` of a document that has no such section now; `![[file]]` that the
library doesn't have. One that names something archived is none: its page is there. `![[preset:x]]`
names no artifact, so nothing is said of it; and when personal can't be read now, nothing of its
names.

**The text** is the document's as it is now, unsaved words too, at its `edit`: each place is said as
the editor counts, by its line and the letters before it there.

**A fix** is what would stand there in its place, with the same section and the same words shown:
the names nearest to it (`artifacts.near_names`), or the nearest sections. It leads to what it says,
which is asked before it is offered. This changes nothing: the editor puts one in, as its reader's
own change, and only while the place is still as it was said."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError, close_names
from toft.core.markdown import Heading, outline_of
from toft.core.mentions import Mention, Reading, escaped, mentions_in, readings, shown_as, shows
from toft.core.params import Params
from toft.core.personal import own_part
from toft.core.titles import checked_title
from toft.dispatch import Outcome, Request
from toft_docs.base import DocsRead
from toft_docs.documents import Document, Documents
from toft_docs.first_lines import LONG, section_at, words_of_heading
from toft_docs.handlers import reading
from toft_docs.params import DOCUMENT
from toft_docs.sentences import sentence

MOST = 100  # places of a text
NAMES = 50  # so many names are looked for by their spelling (`artifacts.near_names`)
FIXES = 3
_ENDS = re.compile(r"\r\n|\r|\n")
_PRESET = re.compile(r"\s*preset:", re.IGNORECASE)
_WORDS = re.compile(r"\\?\|")  # what starts the words that are shown; in a table's row with a `\`

type Named = Mapping[str, Any]
type Fix = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class BrokenLinksParams(Params):
    doc: str = field(metadata={"help": "Title or id."})


@dataclass(frozen=True)
class Wrong:
    """A link that leads nowhere: why, and what it names all the same (`of`)."""

    mention: Mention
    why: str  # nobody, trash or section
    of: Named | None = None

    @property
    def names(self) -> list[Reading]:
        """What it may name, the shortest first: a `#` and a `|` are seldom of a name."""
        return list(readings(self.mention.link))[::-1]


class BrokenLinks(DocsRead):
    """Say which links of a document lead nowhere, and what each may have been meant to be."""

    name = "docs.broken_links"
    params_cls = BrokenLinksParams
    hidden = True

    def on_handle(self, request: Request[BrokenLinksParams]) -> Outcome:
        documents = self.documents
        doc = documents.named(request.params.doc)
        doc.whole  # noqa: B018 - one made halfway has no text, and says why
        with reading(documents, doc) as catalog:
            now = catalog.current(doc.id)
        if now is None:  # deleted for good just now
            raise documents.not_found("", personal=doc.personal)
        links = Links(documents, doc, now.text)
        wrong = links.wrong()
        told = wrong[:MOST]
        fixed = doc.personal or documents.tenant.read_only or documents.tenant.archived
        fixes = {} if fixed else links.fixes(told)
        places = [
            _place(now.text, one, spot, fixes.get(one.mention.link, ()), fixed=fixed)
            for one, spot in zip(told, _spots(now.text, told), strict=True)
        ]
        report = {"edit": now.row.edit, "places": places, "more": len(wrong) - len(told)}
        return Outcome(report=report, warnings=links.warnings)


class Links:
    """The links of one text, and what the artifacts module says of them."""

    def __init__(self, documents: Documents, doc: Document, text: str) -> None:
        self._documents, self._doc, self._text = documents, doc, text
        self._headings: dict[str, Sequence[Heading] | None] = {}  # of each document, by its id
        self.warnings: tuple[Issue, ...] = ()  # why personal's names can't be told

    def wrong(self) -> list[Wrong]:
        says = [
            one
            for one in mentions_in(self._text)
            if one.sure and not (one.shows and _PRESET.match(one.target))
        ]
        means, self.warnings = self._means(one.link for one in says)
        wrong = []
        for one in says:
            of = means[one.link]
            if of is None:
                if not (self.warnings and _is_personals(one)):
                    wrong.append(Wrong(one, "nobody"))
            elif of["gone"]:
                wrong.append(Wrong(one, "trash", of))
            elif self._lacks(of):
                wrong.append(Wrong(one, "section", of))
        return wrong

    def _means(self, links: Iterable[str]) -> tuple[Mapping[str, Named | None], tuple[Issue, ...]]:
        asked = list(dict.fromkeys(links))
        if not asked:
            return {}, ()
        said = self._documents.context.dispatch("artifacts.mentioned", texts={self._doc.ref: asked})
        return said.report["texts"][0]["means"], said.warnings

    def _lacks(self, of: Named) -> bool:
        """Whether a section is named that the document has not."""
        if of["type"] != DOCUMENT or not of["heading"]:
            return False
        headings = self._headings_of(of["id"])
        return headings is not None and section_at(headings, of["heading"]) is None

    def _headings_of(self, id_: str) -> Sequence[Heading] | None:
        """The headings of a document; None when they can't be told."""
        if id_ not in self._headings:
            text = self._text if id_ == self._doc.ref else self._text_of(id_)
            is_told = text is not None and len(text) <= LONG
            self._headings[id_] = outline_of(text).headings if is_told else None
        return self._headings[id_]

    def _text_of(self, id_: str) -> str | None:
        catalog = self._documents.catalog(personal=id_ != own_part(id_))
        if catalog is None:
            return None
        with catalog:
            now = catalog.current(own_part(id_))
        return None if now is None else now.text

    def fixes(self, wrong: Sequence[Wrong]) -> dict[str, list[Fix]]:
        """For each link what may stand in its place, the best first: at most `FIXES`, and for a
        section the document itself besides."""
        each = {one.mention.link: one for one in wrong}
        near = self._near(one for one in each.values() if one.why != "section")
        thought = {
            link: _sections_near(one, one.of, self._headings_of(one.of["id"]) or ())
            if one.of is not None and one.why == "section"
            else _names_near(one, self._doc, near[one.mention.shows])
            for link, one in each.items()
        }
        leads, _ = self._means(fix["link"] for its in thought.values() for fix in its)
        return {
            link: [
                fix | {"link": _bracketed(self._mended(fix["link"], to))}
                for fix in its
                if (to := leads[fix["link"]]) is not None and to["id"] == fix["id"]
            ]
            for link, its in thought.items()
        }

    def _mended(self, link: str, to: Named) -> str:
        """The link without its section when that document has none of the name."""
        return _to_the_whole(link, to["end"]) if self._lacks(to) else link

    def _near(self, wrong: Iterable[Wrong]) -> dict[bool, Mapping[str, Sequence[Named]]]:
        """The artifacts with the nearest names, by each name that nothing has: for files that are
        shown (True), and for all else."""
        asked: dict[bool, dict[str, None]] = {}
        for one in wrong:
            names = asked.setdefault(one.mention.shows, {})
            names.update(dict.fromkeys(name.name for name in one.names))
        return {
            shown: self._documents.context.dispatch(
                "artifacts.near_names", names=list(names)[:NAMES], shown=shown, but=self._doc.ref
            ).report["near"]
            for shown, names in asked.items()
        }


def _is_personals(one: Mention) -> bool:
    return any(name.personal for name in readings(one.link))


def _names_near(one: Wrong, doc: Document, near: Mapping[str, Sequence[Named]]) -> list[Fix]:
    target, is_shown = one.mention.target, one.mention.shows
    if target.lstrip().startswith("#") and not is_shown:  # a section of this text, as elsewhere
        link = f"{escaped(own_part(doc.title))}{target.lstrip()}"
        return [{"link": link, "id": doc.ref, "name": doc.title, "type": DOCUMENT,
                 "kind": doc.kind.name, "level": None}]  # fmt: skip
    found: dict[str, Fix] = {}
    for name in one.names:
        rest = one.mention.link[name.end : -2 if is_shown else None]  # its section, and its words
        for its in near.get(name.name, ()):
            link = f"{its['link']}{rest}"
            found.setdefault(its["id"], {
                "link": shown_as(link) if is_shown else link, "id": its["id"], "name": its["name"],
                "type": its["type"], "kind": its["kind"], "level": its["level"],
            })  # fmt: skip
    return list(found.values())[:FIXES]


def _sections_near(one: Wrong, of: Named, headings: Sequence[Heading]) -> list[Fix]:
    """The link to the nearest sections, and then to the document itself."""
    target, end = one.mention.target, of["end"]
    shown = _words_shown(target, end)
    its = {name: of[name] for name in ("id", "name", "type", "kind")} | {"level": None}
    plain = {words_of_heading(one.title): one.title for one in headings}
    near = close_names(words_of_heading(of["heading"]), plain, most=FIXES)
    fixes = [
        its | {"link": f"{target[:end]}#{escaped(_said(plain[key]))}{shown}",
               "section": plain[key]}
        for key in near
    ]  # fmt: skip
    return [*fixes, its | {"link": _to_the_whole(target, end)}]


def _words_shown(target: str, end: int) -> str:
    """The words that are shown, behind the name, which ends at `end`, and its section."""
    words = _WORDS.search(target, end)
    return "" if words is None else target[words.start() :]


def _to_the_whole(target: str, end: int) -> str:
    return f"{target[:end]}{_words_shown(target, end)}"


def _said(heading: str) -> str:
    """A heading as a link says it: without the signs that would end it there."""
    return " ".join(re.sub(r"[|#]", " ", heading).split())


def _bracketed(link: str) -> str:
    return link if shows(link) else f"[[{link}]]"


def _place(
    text: str, one: Wrong, spot: tuple[int, int], fixes: Sequence[Named], *, fixed: bool
) -> dict[str, Any]:
    start = one.mention.start - (3 if one.mention.shows else 2)
    end = one.mention.end + 2
    before, after = sentence(text, start, end)
    of = one.of and {name: one.of[name] for name in ("id", "name", "type", "kind", "status")}
    return {
        "line": spot[0], "letter": spot[1], "link": text[start:end], "before": before,
        "after": after, "why": one.why, "of": of, "section": one.of and one.of["heading"],
        "fixes": list(fixes), "new": None if fixed or one.why != "nobody" else _title(one),
    }  # fmt: skip


def _title(one: Wrong) -> str | None:
    """The title of a new document that the link would lead to."""
    names = one.names
    if one.mention.shows or not names or any(name.type or name.personal for name in names):
        return None
    try:
        return checked_title(names[0].name, "title", "Ora plan")
    except HandlerError:
        return None


def _spots(text: str, wrong: Sequence[Wrong]) -> Iterator[tuple[int, int]]:
    """Where each stands, in the order of the text: its line, from 1, and how many letters of that
    are before it, as a browser counts letters (in UTF-16)."""
    line, begins, ends = 1, 0, _ENDS.finditer(text)
    next_ = next(ends, None)
    for one in wrong:
        start = one.mention.start - (3 if one.mention.shows else 2)
        while next_ is not None and next_.end() <= start:
            line, begins, next_ = line + 1, next_.end(), next(ends, None)
        yield line, len(text[begins:start].encode("utf-16-le", "surrogatepass")) // 2


HANDLERS = (BrokenLinks,)
