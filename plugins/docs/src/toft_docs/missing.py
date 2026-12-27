"""`docs.add_sections`: what the template of a document's kind has and the document has not.

**Which template.** Today's of its kind, the level's own or the built-in one; for a design, today's
of the one of the five that it was made of. A section is a `##` heading of it, with all that stands
under it there. What is above its first section is the start of a text, and never added.

**Which are missing.** One that no heading of the document is called as: a heading of any level
counts, in any case, with or without accents, a number before its words, signs around them, or as a
link. "Step 1" and "Step 2" are two, and so are "30 days" and "60 days" of one template. A heading
with a fill-in is there whatever that said when the document was made. One that the template has
under a section of its own ("Context" of the "Diagrams") is no section where it stands under that.
One that an earlier version of the document had was renamed, or taken out: it is told so, and only
added when it is asked for by name, as nobody wants what they renamed a second time.

**Where one goes.** Behind the section that is before it in the template and in the document too;
else before the one after it; else at the end. It gets the level that its neighbour has. It never
goes inside another section of the template: where the neighbour stands in one, that one is it.

**Nothing else of the text changes**, not a line end: the text is what it was, with whole lines put
between two of its lines. Read again, it must have the headings it had and the new ones: a text
whose end takes them for a part of itself (a code block that nothing closes) is refused.

What the fill-ins say is of the document: the day it was made, the title and the initiative it has
now.

**No longer than it takes to read it.** A text may have a million letters and two hundred versions,
and one pattern that goes back over a line stands still for minutes, with every other thread. So
what a text says is read line by line, and a word sign by sign."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.markdown import Heading, as_name, outline_of
from toft.core.personal import personal_part
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange
from toft_docs.catalog import DocsCatalog
from toft_docs.design_templates import DESIGN
from toft_docs.documents import Document
from toft_docs.fill_ins import between, filled, used_in
from toft_docs.level_templates import InUse, templates_in
from toft_docs.params import DocParams
from toft_docs.templates import design_template, template_of
from toft_docs.writing import TRIES, Cut, Text, checked_text, cut, holding

SECTION = 2  # the level of a template's headings that are its sections
DEEPEST = 6
LOOKED_BACK = 200  # versions that are looked through for a section that was there
READ_BACK = 20_000_000  # and characters of them
READ_WHOLE = 5_000_000  # of those, in versions that may have had one
_LINE = re.compile(r"([^\r\n]*)(\r\n|\r|\n|\Z)")
_LINE_END = re.compile(r"\r\n|\r|\n")
_OF_A_NAME = "+#&"  # signs that are part of a word: C# and C++ are two names


# -- the template ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Name:
    """What a heading is called, however it is typed: `## 2. **Options**:` is `options`, with the
    number `2`."""

    words: str
    number: str = ""


@dataclass(frozen=True)
class Part:
    """A heading of a template, of the first or the second level, with the text from it to the next
    such one, filled in. `title`: what it is listed as, with a number behind it when one before it
    is called the same. `around`: what stands around its fill-ins, when there are words among it.
    `inner`: what the headings under it are called."""

    title: str
    level: int
    text: str
    name: Name
    around: tuple[str, ...]
    inner: frozenset[str]


def name_of(title: str) -> Name:
    words = _words_of(title)
    if len(words) > 1 and _is_number(words[0]):
        return Name(" ".join(words[1:]), words[0])
    return Name(" ".join(words) or as_name(title))


def _words_of(title: str) -> list[str]:
    """The words of a title: in small letters, without accents and the signs around each."""
    apart = unicodedata.normalize("NFKD", _said(title).casefold())
    plain = "".join(c for c in apart if not unicodedata.combining(c))
    return [word for each in plain.split() if (word := _bare(each))]


def _said(title: str) -> str:
    """A title with no target of a link: `[Steps](#x)` says Steps."""
    said, at = [], 0
    while (mid := title.find("](", at)) >= 0 and (end := title.find(")", mid)) >= 0:
        is_link = title.find("[", at, mid) >= 0
        said.append(title[at : mid if is_link else end + 1])
        at = end + 1
    return "".join(said) + title[at:]


def _bare(word: str) -> str:
    start, end = 0, len(word)
    while start < end and not _is_of_a_name(word[start]):
        start += 1
    while end > start and not _is_of_a_name(word[end - 1]):
        end -= 1
    return word[start:end]


def _is_of_a_name(sign: str) -> bool:
    return sign.isalnum() or sign in _OF_A_NAME


def _is_number(word: str) -> bool:
    return all(part.isdecimal() for part in word.split("."))


def parts_of(template: str, fill: Callable[[str], str]) -> list[Part]:
    """The parts of a template's text, filled in by `fill`, which puts no line end in."""
    text = _LINE_END.sub("\n", template)
    lines = text.split("\n")
    heads = [one for one in outline_of(text).headings if one.level <= SECTION]
    ends = [one.line for one in heads[1:]] + [len(lines)] * bool(heads)
    titles = [" ".join(fill(one.title).split()) for one in heads]
    parts = []
    for one, end, title, listed in zip(heads, ends, titles, _apart(titles), strict=True):
        its = fill("\n".join(lines[one.line : end])).rstrip()
        inner = {name_of(under.title).words for under in outline_of(its).headings[1:]}
        parts.append(
            Part(listed, one.level, its, name_of(title), _around(one.title), frozenset(inner))
        )
    return parts


def _apart(titles: Iterable[str]) -> Iterator[str]:
    """The titles, with a number behind each that is called as one before it."""
    many, taken = Counter[Name](), set[Name]()
    for title in titles:
        name, listed = name_of(title), title
        while name_of(listed) in taken:
            many[name] += 1
            listed = f"{title} ({many[name] + 1})"
        taken.add(name_of(listed))
        yield listed


def _around(title: str) -> tuple[str, ...]:
    """What stands before, between and after the fill-ins of a title, as names have it. None when
    it has no fill-in, or nothing else: it is known by its name alone then."""
    words = [_words_of(part) for part in between(title)]
    if words[0] and _is_number(words[0][0]):
        del words[0][0]
    said = tuple(map(" ".join, words))
    return said if len(said) > 1 and any(said) else ()


class _Known:
    """Which parts of a template a heading's title is that of."""

    def __init__(self, parts: Sequence[Part]) -> None:
        self.parts = parts
        self.by_words: dict[str, list[int]] = {}
        for n, part in enumerate(parts):
            self.by_words.setdefault(part.name.words, []).append(n)
        self.with_fill_ins = [n for n, part in enumerate(parts) if part.around]
        self.asked: dict[str, tuple[Name, list[int]]] = {}

    def of(self, title: str) -> tuple[Name, list[int]]:
        """What a title is called, and the parts that are called so."""
        if title not in self.asked:
            name = name_of(title)
            its = self.by_words.get(name.words, [])
            if len({self.parts[n].name.number for n in its}) > 1:  # nothing else tells them apart
                its = [n for n in its if self.parts[n].name.number == name.number]
            more = [
                n
                for n in self.with_fill_ins
                if n not in its and _is_around(self.parts[n].around, name.words)
            ]
            self.asked[title] = name, [*its, *more]
        return self.asked[title]


def _is_around(around: Sequence[str], words: str) -> bool:
    """Whether a name begins and ends as this does, with the rest between, in its order."""
    first, *middle, last = around
    if not words.startswith(first):
        return False
    at = len(first)
    for one in middle:
        if (at := words.find(one, at)) < 0:
            return False
        at += len(one)
    return len(words) - len(last) >= at and words.endswith(last)


# -- what is missing, and where it goes ------------------------------------------------------------


@dataclass(frozen=True)
class Now:
    """A text with its headings and its lines, each line with its end: one that the text ends with
    starts no other."""

    text: str
    heads: Sequence[Heading]
    lines: Sequence[tuple[str, str]]

    @classmethod
    def of(cls, text: str) -> Now:
        lines = [(line, end) for line, end in _LINE.findall(text) if line or end]
        return cls(text, outline_of(text).headings, lines)


@dataclass(frozen=True)
class Gap:
    """A section that a text has not: its `part` of the template, the `n`th; the line of the text
    that it goes before (as many as there are: at the end), the `level` it gets there, and the
    place in words."""

    part: Part
    n: int
    line: int
    level: int
    where: str


@dataclass(frozen=True)
class _Places:
    """Where the parts of a template are among the headings of a text. `at`: for each part the
    first heading that is it. `outer`: for each heading the outermost section of the template that
    it stands in, or is, as its heading and its part. `ends`: the line each one's text ends at."""

    at: Sequence[int | None]
    outer: Sequence[tuple[int, int] | None]
    ends: Sequence[int]


def _places(heads: Sequence[Heading], known: _Known, end: int) -> _Places:
    parts = known.parts
    at: list[int | None] = [None] * len(parts)
    outer: list[tuple[int, int] | None] = []
    ends = [end] * len(heads)
    above: list[
        tuple[int, list[int]]
    ] = []  # the headings that this one stands under, outermost first
    for n, head in enumerate(heads):
        while above and heads[above[-1][0]].level >= head.level:
            ends[above.pop()[0]] = head.line
        name, its = known.of(head.title)
        if any(name.words in parts[p].inner for _, others in above for p in others):
            its = []
        for p in its:
            if at[p] is None:
                at[p] = n
        above.append((n, its))
        sections = ((m, p) for m, others in above for p in others if parts[p].level == SECTION)
        outer.append(next(sections, None))
    return _Places(at, outer, ends)


def gaps_in(now: Now, parts: Sequence[Part]) -> list[Gap]:
    """The sections of a template that a text has not, in the template's order."""
    places = _places(now.heads, _Known(parts), len(now.lines))
    there = [n for n, one in enumerate(places.at) if one is not None]
    gaps = []
    for n, part in enumerate(parts):
        if part.level == SECTION and places.at[n] is None:
            i = bisect(there, n)
            gaps.append(_gap(now, parts, places, n, there[i - 1 : i], there[i : i + 1]))
    return gaps


def _gap(
    now: Now, parts: Sequence[Part], places: _Places, n: int,
    before: Sequence[int], later: Sequence[int],
) -> Gap:  # fmt: skip
    """`before` and `later`: the part that the text has next to this one, if any."""
    heads, end = now.heads, len(now.lines)
    for m in (*before, *later):
        here = places.at[m]
        assert here is not None
        top, its = places.outer[here] or (here, m)
        head = heads[top]
        if parts[m].level < SECTION and top == here:  # a title: what is under it goes a level down
            line = head.line
            if m < n:
                line = heads[here + 1].line if here + 1 < len(heads) else end
            level = head.level + 1
        else:
            line, level = (places.ends[top] if its < n else head.line), head.level
        side = "after" if its < n else "before"
        return Gap(parts[n], n, line, level, f"{side} “{_shown(head)}”")
    return Gap(parts[n], n, end, SECTION, "at the end")


def _shown(head: Heading) -> str:
    return " ".join(head.title.split())


def with_sections(now: Now, gaps: Iterable[Gap]) -> str:
    """The text with these sections put in; SECTIONS_NOT_ADDED when they would not be sections
    there, or others would be none any more."""
    lines = now.lines
    eol = next((end for _, end in lines if end), "\n")
    by_line: dict[int, list[str]] = {}
    for gap in gaps:
        by_line.setdefault(gap.line, []).append(at_level(gap.part.text, gap.level - SECTION))
    was = {one.line: (one.level, one.title) for one in now.heads}
    made: list[str] = []
    expected: list[tuple[int, str]] = []
    for n in range(len(lines) + 1):
        if n in by_line:
            block = "\n\n".join(by_line[n])
            made += [_before(lines[n - 1] if n else None, eol), block.replace("\n", eol), eol]
            made += [eol] if n < len(lines) else []
            expected += _headings(block)
        if n in was:
            expected.append(was[n])
        if n < len(lines):
            made += lines[n]
    new = "".join(made)
    if _headings(new) != expected:
        raise _not_added(now.text)
    return new


def _headings(text: str) -> list[tuple[int, str]]:
    return [(one.level, one.title) for one in outline_of(text).headings]


def _before(last: tuple[str, str] | None, eol: str) -> str:
    """What makes the line before a blank one."""
    if last is None:
        return ""
    line, end = last
    blank = not line.strip(" \t")
    return eol * ((not end) + (not blank))


def at_level(text: str, by: int) -> str:
    """The text with each heading `by` levels further down."""
    if not by:
        return text
    lines = text.split("\n")
    for one in reversed(outline_of(text).headings):
        signs = "#" * max(1, min(DEEPEST, one.level + by))
        lines[one.line : one.end] = [f"{signs} {_shown(one)}".rstrip()]
    return "\n".join(lines)


def _not_added(text: str) -> HandlerError:
    """Why: what the text ends in, or the template's own section."""
    code = outline_of(text).code.spans
    why = "what the text, or a section of the template, ends in would take the next heading in"
    how = "Close what is open there: a code block with ```, an HTML comment with -->."
    if code and code[-1][1] >= len(text.rstrip("\r\n")):
        line = len(_LINE_END.findall(text[: code[-1][0]])) + 1
        why = f"line {line} of the text starts a code block that nothing closes"
        how = "Close it with a line of ``` (or of ~~~, as it starts), and add them then."
    return HandlerError(
        ErrorCategory.CONFLICT, "SECTIONS_NOT_ADDED", f"no section was added: {why}", how
    )


# -- those that were there -------------------------------------------------------------------------


def were_there(texts: Iterable[str], parts: Sequence[Part], missing: Iterable[int]) -> set[int]:
    """Which of the `missing` parts of a template one of these texts had."""
    left, known, found, whole = set(missing), _Known(parts), set[int](), 0
    each = iter(texts)
    while left and (text := next(each, None)) is not None:
        # a look at what may be a heading is quick; only a text with one that is called so is read
        # whole, to know that it is one, and what it stands under
        if left.isdisjoint(n for title in set(_titles_in(text)) for n in known.of(title)[1]):
            continue
        whole += len(text)
        if whole > READ_WHOLE:
            break
        at = _places(outline_of(text).headings, known, 0).at
        had = {n for n in left if at[n] is not None}
        found |= had
        left -= had
    return found


def _titles_in(text: str) -> Iterator[str]:
    """What the headings of a text are titled, and what only looks like one, in code say."""
    lines, start = _LINE_END.split(text), 0
    for n, line in enumerate(lines):
        bare = line.strip(" \t")
        if bare[:1] == "#":
            title = bare.lstrip("#")
            ended = title.rstrip("#")
            yield ended if ended[-1:] in ("", " ", "\t") else title
        elif bare and bare[0] in "-=" and not bare.strip(bare[0]):
            yield " ".join(lines[start:n])  # what stands over it: a paragraph, or its last line
            yield lines[n - 1] if n else ""
        elif bare:
            continue
        start = n + 1


def _earlier(catalog: DocsCatalog, id_: str) -> Iterator[str]:
    """The texts of its versions: the first, and then from the last one back."""
    numbers, read = [row.version for row in catalog.versions(id_, LOOKED_BACK)], 0
    for number in dict.fromkeys([1, *numbers][: LOOKED_BACK + 1]):
        text = catalog.text(id_, number) or ""
        read += len(text)
        if read > READ_BACK:
            return
        yield text


# -- the operation ---------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class AddSectionsParams(DocParams):
    sections: list[str] | None = field(
        default=None,
        metadata={
            "help": "Only these of the missing ones, by the names that --dry-run lists them with. "
            "Without it, all but those that an earlier version of the document had.",
            "unrecorded": True,
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only list what is missing, and where it would go."}
    )


@dataclass(frozen=True)
class Plan:
    """What is missing of a document's text at `edit`, which of it `was_there` (by their `n`), and
    the `text` with those put in that are `asked` for."""

    edit: int
    gaps: Sequence[Gap]
    was_there: set[int]
    asked: Sequence[Gap]
    text: str
    is_draft: bool


class AddSections(DocsChange):
    """Add the sections that the template of a document's kind has and the document has not.

    Each goes where the template has it, with what stands under it there; the text that is there
    stays as it is, letter for letter. A section that an earlier version had was renamed or taken
    out: it is listed, and added only when --sections names it. --dry-run lists them all. It is one
    new version, so the one before brings the text back."""

    name = "docs.add_sections"
    params_cls = AddSectionsParams
    tables = {"missing": {"section": str, "where": str, "was_there": bool, "adds": bool}}
    history_keys = (
        "id", "kind", "template", "template_version", "added", "changed", "version", "dry_run",
    )  # fmt: skip

    def change(self, request: Request[AddSectionsParams]) -> Outcome:
        p, documents = request.params, self.documents
        documents.unsaid(*(p.sections or ()))
        found = documents.to_change(p.doc, self.name)
        found.whole  # noqa: B018 - one made halfway has no text
        documents.unsaid(found.title)
        used = self.template(found)
        parts = parts_of(used.text, self.fill(found, used.text))
        plan, done = self.add(found, parts, p)
        report: dict[str, Any] = {
            "id": found.id,
            "title": found.title,
            "kind": found.kind.name,
            "template": used.builtin.name,
            "template_version": used.version,
            "missing": [
                {
                    "section": gap.part.title,
                    "where": gap.where,
                    "was_there": gap.n in plan.was_there,
                    "adds": gap in plan.asked,
                }
                for gap in plan.gaps
            ],
            "added": len(plan.asked),
            "changed": bool(plan.asked),
            "dry_run": p.dry_run,
        }
        if (note := said(parts, plan, p.sections)) is not None:
            report["note"] = note
        if done is None:
            return Outcome(report=report, artifacts=() if p.dry_run else (found.id,))
        report |= {"version": done.version.version, "edit": done.row.edit}
        report["note"] = (
            f"The text before it: toft docs save {found.id} --from-version "
            f"{done.version.version - 1}"
        )
        warnings = documents.tell(found.id)
        return Outcome(report=report, warnings=warnings, artifacts=(found.id,))

    def template(self, found: Document) -> InUse:
        """Today's template of the document's kind, or of the one of the five it was made of."""
        name = template_of(found.kind).name
        if found.kind.name == DESIGN and (catalog := self.documents.catalog()) is not None:
            with catalog:
                kept = catalog.designs([found.id]).get(found.id)
            name = name if kept is None else design_template(kept.template).name
        return templates_in(self.documents)[name]

    def fill(self, found: Document, template: str) -> Callable[[str], str]:
        """What fills in a text of the template, for this document."""
        catalog, first = self.documents.catalog(), None
        if catalog is not None:
            with catalog:
                first = catalog.version(found.id, 1)
        day = clock.today() if first is None else clock.day_of(first.saved_at)
        name = self.initiative(found) if "initiative" in used_in(template) else None
        return lambda text: filled(text, day=day, title=found.title, initiative=name)

    def initiative(self, found: Document) -> str | None:
        """The name of the level's own initiative that the document is in: the first of them."""
        (thing,) = self.context.dispatch("work.initiatives_of", things=[found.id]).report["things"]
        names = [str(o["name"]) for o in thing["initiatives"] if personal_part(o["id"]) is None]
        self.documents.unsaid(*names)
        return names[0] if names else None

    def add(
        self, found: Document, parts: Sequence[Part], p: AddSectionsParams
    ) -> tuple[Plan, Cut | None]:
        """Put them in, unless it is a dry run; again when someone wrote in it meanwhile."""
        with self.documents.to_write() as catalog:
            for tries in range(TRIES + 1):
                plan = planned(catalog, found.id, parts, p.sections, self.settings.max_text_bytes)
                if p.dry_run or not plan.asked:
                    break
                try:
                    if plan.is_draft:  # so that the version before has all that was there
                        cut(catalog, found.id, None, None)
                    new = Text(text=plan.text, base=plan.edit)
                    return plan, cut(catalog, found.id, new, None)
                except HandlerError as exc:
                    if exc.code != "DRAFT_STALE" or tries == TRIES:
                        raise
        return plan, None


def planned(
    catalog: DocsCatalog, id_: str, parts: Sequence[Part], wanted: Sequence[str] | None, most: int
) -> Plan:
    held = holding(catalog, id_)
    now = Now.of(held.text)
    gaps = gaps_in(now, parts)
    before = were_there(_earlier(catalog, id_), parts, [gap.n for gap in gaps])
    new = [gap for gap in gaps if gap.n not in before]
    asked = new if wanted is None else named(gaps, wanted)
    text = checked_text(with_sections(now, asked), most) if asked else held.text
    return Plan(held.row.edit, gaps, before, asked, text, held.row.draft_at is not None)


def named(gaps: Sequence[Gap], wanted: Iterable[str]) -> list[Gap]:
    """The gaps that `wanted` names, as they are listed; SECTION_NOT_MISSING for one that is none.
    A name without a number is that of each that has only a number more."""
    whole = {name_of(gap.part.title): gap.n for gap in gaps}
    by_words: dict[str, list[int]] = {}
    for name, n in whole.items():
        by_words.setdefault(name.words, []).append(n)
    asked, unknown = set[int](), 0
    for one in {name_of(each) for each in wanted}:
        its = [whole[one]] if one in whole else by_words.get(one.words, [])
        if not its or (one.number and one not in whole and len(its) > 1):
            unknown += 1
        asked.update(its)
    if unknown:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECTION_NOT_MISSING",
            f"{unknown} of the sections named are not missing here, or are not in the template",
            "See which are, and what they are called: toft docs add-sections DOC --dry-run",
        )
    return [gap for gap in gaps if gap.n in asked]


def said(parts: Sequence[Part], plan: Plan, wanted: Sequence[str] | None) -> str | None:
    """Why a call adds nothing, or not all."""
    if not any(part.level == SECTION for part in parts):
        return "its template has no section, so none is missing"
    if not plan.gaps:
        return "it has every section of its template; nothing changed"
    if plan.asked:
        return None
    if wanted is not None:
        return "none was named, so none was added"
    return (
        "those that are missing were there before: renamed, or taken out. To add one again, "
        "name it with --sections"
    )


HANDLERS = (AddSections,)
