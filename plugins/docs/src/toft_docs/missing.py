"""`docs.add_sections`: what the template of a document's kind has and the document has not.

**Which template.** Today's of its kind, the level's own or the built-in one; for a design, today's
of the one of the five that it was made of. A section is a `##` heading of it, with all that stands
under it there. What is above its first section is the start of a text, and never added.

**Which are missing.** One that no heading of the document is called as: a heading of any level
counts, in any case, with or without accents, a number before it, signs around it. A heading with a
fill-in is there whatever that said when the document was made. One that an earlier version of the
document had was renamed, or taken out: it is told so, and only added when it is asked for by name,
as nobody wants what they renamed a second time.

**Where one goes.** Behind the section that is before it in the template and in the document too;
else before the one after it; else at the end. It gets the level that its neighbour has.

**Nothing else of the text changes**, not a line end: the text is what it was, with whole lines put
between two of its lines. Read again, it must have the headings it had and the new ones: a text
whose end takes them for a part of itself (a code block that nothing closes) is refused.

What the fill-ins say is of the document: the day it was made, the title and the initiative it has
now."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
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
_LINE = re.compile(r"([^\r\n]*)(\r\n|\r|\n|\Z)")
_LINE_END = re.compile(r"\r\n|\r|\n")
_NUMBER = re.compile(r"[\W_]*(?:\d+(?:\.\d+)+[.)]?|\d+[.)])\s+")
_AROUND = re.compile(r"\A(?:(?![+#&])[\W_])+|(?:(?![+#&])[\W_])+\Z")  # C# and C++ are two names
_MAY_BE_ONE = re.compile(
    r"^ {0,3}#{1,6}[ \t]+([^\r\n]+)|^([^\r\n]*\w[^\r\n]*)(?:\r\n|\r|\n) {0,3}(?:-+|=+)[ \t]*$",
    re.MULTILINE,
)


# -- the template ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Part:
    """A heading of a template, of the first or the second level, with the text from it to the next
    such one. `is_it`: whether a heading's name (`name_of`) is its."""

    title: str
    level: int
    text: str
    is_it: Callable[[str], bool]


def name_of(title: str) -> str:
    """What a heading is called, however it is typed: `## 2. **Options**:` is `options`."""
    apart = unicodedata.normalize("NFKD", title.casefold())
    plain = "".join(c for c in apart if not unicodedata.combining(c))
    words = (_AROUND.sub("", word) for word in _NUMBER.sub("", plain, count=1).split())
    return " ".join(filter(None, words)) or as_name(title)


def parts_of(template: str, fill: Callable[[str], str]) -> list[Part]:
    """The parts of a template's text, filled in by `fill`, which puts no line end in."""
    text = _LINE_END.sub("\n", template)
    lines = text.split("\n")
    heads = [one for one in outline_of(text).headings if one.level <= SECTION]
    ends = [one.line for one in heads[1:]] + [len(lines)] * bool(heads)
    return [
        Part(
            title=" ".join(fill(one.title).split()),
            level=one.level,
            text=fill("\n".join(lines[one.line : end])).rstrip(),
            is_it=_called(one.title, name_of(fill(one.title))),
        )
        for one, end in zip(heads, ends, strict=True)
    ]


def _called(title: str, name: str) -> Callable[[str], bool]:
    """Whether a name is that of a template's heading. One with a fill-in, and words beside it, is
    known by the words; one that is a fill-in alone, by what that says now."""
    said = [name_of(part) for part in between(title)]
    if len(said) == 1 or not any(said):
        return lambda other: other == name
    known = re.compile(".*".join(map(re.escape, said)), re.DOTALL)
    return lambda other: other == name or known.fullmatch(other) is not None


# -- what is missing, and where it goes ------------------------------------------------------------


@dataclass(frozen=True)
class Gap:
    """A section that a text has not: its `part` of the template, the line of the text that it goes
    before (as many as there are: at the end), the `level` it gets there, and the place in words."""

    part: Part
    line: int
    level: int
    where: str


def gaps_in(text: str, parts: Sequence[Part]) -> list[Gap]:
    """The sections of a template that `text` has not, in the template's order."""
    heads, end = outline_of(text).headings, len(_lines(text))
    names = [name_of(one.title) for one in heads]
    at = [next((n for n, name in enumerate(names) if part.is_it(name)), None) for part in parts]
    return [
        _gap(part, parts, at, n, heads, end)
        for n, part in enumerate(parts)
        if part.level == SECTION and at[n] is None
    ]


def _gap(
    part: Part, parts: Sequence[Part], at: Sequence[int | None], n: int,
    heads: Sequence[Heading], end: int,
) -> Gap:  # fmt: skip
    """`at`: which of the text's headings each part is, if any."""
    for m in reversed(range(n)):
        if (here := at[m]) is not None:
            head, inside = heads[here], parts[m].level < SECTION
            # it ends before the next of its level; a title, before the first heading under it
            after = (one.line for one in heads[here + 1 :] if inside or one.level <= head.level)
            level = head.level + inside
            return Gap(part, next(after, end), level, f"after “{_shown(head)}”")
    for m in range(n + 1, len(parts)):
        if (here := at[m]) is not None:
            head = heads[here]
            level = head.level + (parts[m].level < SECTION)
            return Gap(part, head.line, level, f"before “{_shown(head)}”")
    return Gap(part, end, SECTION, "at the end")


def _shown(head: Heading) -> str:
    return " ".join(head.title.split())


def _lines(text: str) -> list[tuple[str, str]]:
    """The lines of a text, each with its line end: one that it ends with starts no other."""
    return [(line, end) for line, end in _LINE.findall(text) if line or end]


def with_sections(text: str, gaps: Iterable[Gap]) -> str:
    """The text with these sections put in; SECTIONS_NOT_ADDED when they would not be sections
    there, or others would be none any more."""
    lines = _lines(text)
    eol = next((end for _, end in lines if end), "\n")
    by_line: dict[int, list[str]] = {}
    for gap in gaps:
        by_line.setdefault(gap.line, []).append(at_level(gap.part.text, gap.level - SECTION))
    made: list[str] = []
    expected: list[tuple[int, str]] = []
    was = outline_of(text).headings
    for n in range(len(lines) + 1):
        if n in by_line:
            block = "\n\n".join(by_line[n])
            made += [_before(lines[:n], eol), block.replace("\n", eol), eol]
            made += [eol] if n < len(lines) else []
            expected += _headings(block)
        expected += [(one.level, one.title) for one in was if one.line == n]
        if n < len(lines):
            made += lines[n]
    new = "".join(made)
    if _headings(new) != expected:
        raise _not_added(text)
    return new


def _headings(text: str) -> list[tuple[int, str]]:
    return [(one.level, one.title) for one in outline_of(text).headings]


def _before(lines: Sequence[tuple[str, str]], eol: str) -> str:
    """What makes the line before a blank one."""
    if not lines:
        return ""
    line, end = lines[-1]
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


def were_there(catalog: DocsCatalog, id_: str, gaps: Sequence[Gap]) -> set[str]:
    """The titles of the sections that an earlier version had."""
    left, found, read = list(gaps), set[str](), 0
    numbers = [row.version for row in catalog.versions(id_, LOOKED_BACK)] if left else []
    for number in dict.fromkeys([1, *numbers][: LOOKED_BACK + 1]):
        text = catalog.text(id_, number) or ""
        read += len(text)
        if not left or read > READ_BACK:
            break
        # a look at what may be a heading is quick; only one that is called so is read in earnest
        names = {name_of(one[1] or one[2]) for one in _MAY_BE_ONE.finditer(text)}
        if any(gap.part.is_it(name) for gap in left for name in names):
            names = {name_of(one.title) for one in outline_of(text).headings}
            had = [gap for gap in left if any(map(gap.part.is_it, names))]
            found.update(gap.part.title for gap in had)
            left = [gap for gap in left if gap not in had]
    return found


# -- the operation ---------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class AddSectionsParams(DocParams):
    sections: list[str] | None = field(
        default=None,
        metadata={
            "help": "Only these of the missing ones, by their names. Without it, all but those "
            "that an earlier version of the document had.",
            "unrecorded": True,
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only list what is missing, and where it would go."}
    )


@dataclass(frozen=True)
class Plan:
    """What is missing of a document's text at `edit`, which `was_there`, and the `text` with those
    put in that are `asked` for."""

    edit: int
    gaps: Sequence[Gap]
    was_there: set[str]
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
                    "was_there": gap.part.title in plan.was_there,
                    "adds": gap in plan.asked,
                }
                for gap in plan.gaps
            ],
            "added": len(plan.asked),
            "changed": bool(plan.asked),
            "dry_run": p.dry_run,
        }
        if (note := said(parts, plan)) is not None:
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
    now = holding(catalog, id_)
    gaps = gaps_in(now.text, parts)
    before = were_there(catalog, id_, gaps)
    if wanted is None:
        asked = [gap for gap in gaps if gap.part.title not in before]
    else:
        asked = named(gaps, wanted)
    text = checked_text(with_sections(now.text, asked), most) if asked else now.text
    return Plan(now.row.edit, gaps, before, asked, text, now.row.draft_at is not None)


def named(gaps: Sequence[Gap], wanted: Sequence[str]) -> list[Gap]:
    """The gaps that `wanted` names; SECTION_NOT_MISSING for one that is none."""
    names = {name_of(one) for one in wanted}
    if unknown := names - {name_of(gap.part.title) for gap in gaps}:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECTION_NOT_MISSING",
            f"{len(unknown)} of the sections named are not missing, or the template has them not",
            "See which are, and what they are called: toft docs add-sections DOC --dry-run",
        )
    return [gap for gap in gaps if name_of(gap.part.title) in names]


def said(parts: Sequence[Part], plan: Plan) -> str | None:
    """Why a call adds nothing, or not all."""
    if not any(part.level == SECTION for part in parts):
        return "its template has no section, so none is missing"
    if not plan.gaps:
        return "it has every section of its template; nothing changed"
    if not plan.asked:
        return (
            "those that are missing were there before: renamed, or taken out. To add one again, "
            "name it with --sections"
        )
    return None


HANDLERS = (AddSections,)
