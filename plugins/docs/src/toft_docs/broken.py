"""The links of a document that lead nowhere, each with what it may have been meant to be: for the
list on the document's page (`docs.broken_links`).

**What is one.** `[[name]]` that nothing here is called, or was called once; one that names what is
in the trash; `[[name#section]]` of a document that has no such section now; `![[file]]` that the
library doesn't have. One that names something archived is none: its page is there. `![[preset:x]]`
names no artifact, so nothing is said of it; and when personal can't be read now, nothing of its
names. A section is looked for as the page does that goes there (`toft_docs.headings`), and where
that can't be told, in a very long text or behind `MOST_READ`, nothing is said.

**The text** is the document's as it is now, unsaved words too, at its `edit`: each place is said as
the editor counts, by its line and the letters before it there.

**A fix** is what would stand there in its place, with the same section, the same words shown and
the same `!`: the names nearest to it (`artifacts.near_names`), or the nearest sections. It leads to
what it says, which is asked before it is offered. This changes nothing: the editor puts one in, as
its reader's own change, and only while the place is still as it was said.

The page asks it as its text is typed, so each text that is linked to is read once, all of a level
together, and so much is compared at most."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError, close_names
from toft.core.mentions import (
    SHOWS,
    Mention,
    Reading,
    escaped,
    mentions_in,
    readings,
    shown_as,
    shows,
    target_of,
)
from toft.core.params import Params
from toft.core.personal import PREFIX, own_part
from toft.core.titles import checked_title
from toft.dispatch import Outcome, Request
from toft_docs.base import DocsRead
from toft_docs.documents import Document, Documents
from toft_docs.first_lines import LONG
from toft_docs.handlers import reading
from toft_docs.headings import Headings, words_of_heading
from toft_docs.params import DOCUMENT
from toft_docs.plain_words import for_a_row, is_in_its_place, is_in_row
from toft_docs.sentences import by_level, sentence

MOST = 100  # places of a text
NAMES = 50  # so many names are looked for by their spelling (`artifacts.near_names`)
FIXES = 3
MOST_READ = 8_000_000  # characters: the texts whose sections are linked to, and looks at a fix
MOST_COMPARED = 20_000  # headings, over all the sections that are gone
_MAY_BE_CODE = re.compile(r"[`<]")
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
            _place(now.text, one, spot, links.fitting(one, fixes), fixed=fixed)
            for one, spot in zip(told, _spots(now.text, told), strict=True)
        ]
        report = {"edit": now.row.edit, "places": places, "more": len(wrong) - len(told)}
        return Outcome(report=report, warnings=links.warnings)


class Links:
    """The links of one text, and what the artifacts module says of them."""

    def __init__(self, documents: Documents, doc: Document, text: str) -> None:
        self._documents, self._doc, self._text = documents, doc, text
        self._headings: dict[str, Headings | None] = {}  # of each document that was read, by its id
        self._left, self._compared = MOST_READ, 0
        self.warnings: tuple[Issue, ...] = ()  # why personal's names can't be told

    def wrong(self) -> list[Wrong]:
        says = [
            one
            for one in mentions_in(self._text)
            if one.sure and not (one.shows and _PRESET.match(one.target))
        ]
        means, self.warnings = self._means(one.link for one in says)
        self._read(means.values())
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

    def _read(self, named: Iterable[Named | None]) -> None:
        """Read the headings of the documents of which these name a section, each once; None for
        those that can't be told."""
        ids = {one["id"]: None for one in named if one is not None and _names_section(one)}
        new = [id_ for id_ in ids if id_ not in self._headings]
        self._headings |= dict.fromkeys(new)
        for personal, its in by_level(new).items():
            catalog = self._documents.catalog(personal=personal)
            if catalog is None:
                continue
            with catalog:
                for id_ in its:
                    ref = f"{PREFIX}{id_}" if personal else id_
                    now = catalog.current(id_) if self._left > 0 else None
                    text = self._text if ref == self._doc.ref else now and now.text
                    if text is not None and len(text) <= LONG:
                        self._left -= len(text)
                        self._headings[ref] = Headings(text)

    def _lacks(self, of: Named) -> bool:
        """Whether a section is named that the document has not (`_read`)."""
        headings = self._headings.get(of["id"]) if _names_section(of) else None
        return headings is not None and headings.at(of["heading"]) is None

    def fixes(self, wrong: Sequence[Wrong]) -> dict[str, list[Fix]]:
        """For each link what may stand in its place, the best first: at most `FIXES`, and for a
        section the document itself besides."""
        each = {one.mention.link: one for one in wrong}
        near = self._near(one for one in each.values() if one.why != "section")
        thought = {
            link: self._sections_near(one, one.of)
            if one.of is not None and one.why == "section"
            else _names_near(one, self._doc, near[one.mention.shows])
            for link, one in each.items()
        }
        leads, _ = self._means(fix["link"] for its in thought.values() for fix in its)
        self._read(leads.values())
        return {
            link: [
                fix | {"link": mended}
                for fix in its
                if (to := leads[fix["link"]]) is not None
                and to["id"] == fix["id"]
                and _is_one(mended := _bracketed(self._mended(fix["link"], to)))
            ]
            for link, its in thought.items()
        }

    def fitting(self, one: Wrong, fixes: Mapping[str, Sequence[Fix]]) -> list[Fix]:
        """Those that do no more in that place than they say: a name with a "`" in it could make
        code of what is around it, and end other links."""
        start, end = _span(one.mention)
        its = fixes.get(one.mention.link, ())
        if is_in_row(self._text, start, end):
            its = [fix | {"link": for_a_row(fix["link"])} for fix in its]
        fit = []
        for fix in its:
            if _MAY_BE_CODE.search(fix["link"]) or _MAY_BE_CODE.search(one.mention.link):
                self._left -= len(self._text)
                if self._left < 0 or not is_in_its_place(self._text, start, end, fix["link"]):
                    continue
            fit.append(fix)
        return fit

    def _mended(self, link: str, to: Named) -> str:
        """The link without its section when that document has none of the name."""
        return _to_the_whole(link, to["end"]) if self._lacks(to) else link

    def _sections_near(self, one: Wrong, of: Named) -> list[Fix]:
        """The link to the nearest sections, and then to the document itself."""
        link, end = one.mention.link, of["end"]
        its = {name: of[name] for name in ("id", "name", "type", "kind")} | {"level": None}
        headings = self._headings.get(of["id"])
        first: Mapping[str, int] = {} if headings is None else headings.first
        self._compared += len(first)
        if self._compared > MOST_COMPARED:
            first = {}
        fixes = []
        for words in close_names(words_of_heading(of["heading"]), first, most=FIXES):
            assert headings is not None  # one of its own is near
            title = headings.each[first[words]].title
            fixes.append(its | {"link": _with(link, end, f"#{escaped(_said(title))}"),
                                "section": title})  # fmt: skip
        return [*fixes, its | {"link": _to_the_whole(link, end)}]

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


def _names_section(of: Named) -> bool:
    return of["type"] == DOCUMENT and bool(of["heading"])


def _with(link: str, end: int, section: str) -> str:
    """A link (`Mention.link`) with this section behind its name, which ends at `end`, and with the
    words that it shows."""
    target, end = target_of(link), end - (len(SHOWS) if shows(link) else 0)
    words = _WORDS.search(target, end)
    target = f"{target[:end]}{section}{'' if words is None else target[words.start() :]}"
    return shown_as(target) if shows(link) else target


def _to_the_whole(link: str, end: int) -> str:
    return _with(link, end, "")


def _said(heading: str) -> str:
    """A heading as a link says it: without the signs that would end it there, which are none of its
    words (`words_of_heading`)."""
    return " ".join(re.sub(r"[|#]", "", heading).split())


def _bracketed(link: str) -> str:
    return link if shows(link) else f"[[{link}]]"


def _span(one: Mention) -> tuple[int, int]:
    """Where it stands with its brackets, and with the `!` before them."""
    return one.start - (3 if one.shows else 2), one.end + 2


def _is_one(written: str) -> bool:
    """Whether a text that has this has one link by it, and no other."""
    return [_bracketed(one.link) for one in mentions_in(written)] == [written]


def _place(
    text: str, one: Wrong, spot: tuple[int, int], fixes: Sequence[Named], *, fixed: bool
) -> dict[str, Any]:
    start, end = _span(one.mention)
    before, after = sentence(text, start, end)
    of = one.of and {name: one.of[name] for name in ("id", "name", "type", "kind", "status")}
    return {
        "line": spot[0], "letter": spot[1], "link": text[start:end], "before": before,
        "after": after, "why": one.why, "of": of, "section": one.of and one.of["heading"],
        "fixes": list(fixes), "new": None if fixed or one.why != "nobody" else _title(one),
    }  # fmt: skip


def _title(one: Wrong) -> str | None:
    """The title of a new document that the link would lead to. With a `#` in it nobody can tell
    whether it names a section: `[[` offers none for it either."""
    names, may_be_section = one.names, "#" in one.mention.target
    if one.mention.shows or may_be_section or not names:
        return None
    if any(name.type or name.personal for name in names):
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
        start, _ = _span(one.mention)
        while next_ is not None and next_.end() <= start:
            line, begins, next_ = line + 1, next_.end(), next(ends, None)
        yield line, len(text[begins:start].encode("utf-16-le", "surrogatepass")) // 2


HANDLERS = (BrokenLinks,)
