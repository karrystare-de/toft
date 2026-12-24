"""`[[name]]` in a text: a link to the artifact of that name, as a document writes one
(`mentions_in`), what each can mean (`readings`), and the text with other names in them
(`reworded`). The docs plugin reads its texts with these, and the artifacts module finds what
each names, so both read a link one way.

**What is one.** Two brackets on both sides, on one line, with something between them. None is one
that Markdown shows as it is typed: in a code block or a code span (`toft.core.markdown`), or with
a backslash before it. `![[name]]`, which shows a file inside the text, mentions it too.

**Two links of one name.** `[[plan.png]]` and `![[plan.png]]` may mean two things, a document and a
file of the library: so what tells one from the other goes with a target wherever it is asked for,
kept or changed. `Mention.link` is the target of `[[name]]`, and the whole of `![[name]]`, which no
target can be. `readings` and `reworded` take both.

**What it means.** `[[name]]`, `[[name#heading]]` (a section of it), `[[name|words]]` (shown as
those words), and with the artifact's type or `personal:` before it: `[[query:orders]]`,
`[[personal:orders]]`. A name may hold a `#`, a `|` or a `:` itself, so no reading of the text
alone tells where it ends: `readings` gives each start of the target up to one of those, the
longest first, and the first that an artifact has as its name is what it means. So
`[[C# notes]]` needs nothing special. Only a bracket in a name needs a backslash (`escaped`).
A name with more than `MOST_CUTS` of those is found without a heading or words after it alone.

Each takes a time that grows with the text's length alone, whatever is in it."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from itertools import islice

from toft.core.markdown import code_in
from toft.core.personal import personal_part

LONGEST = 1000  # characters between the brackets: more is no link
MOST_CUTS = 20  # the first `#` and `|` of a target, each of which may end the name
_NAME_MAX = 200  # an artifact's name is no longer
_MARK = r"[!-/:-@\[-`{-~]"  # what a backslash takes its meaning from, as in Markdown
_ESCAPED = re.compile(rf"\\({_MARK})")
# an escaped mark, which is no link's start, or a link (of three brackets, the last two start it)
_LINK = re.compile(
    rf"\\{_MARK}|(!?)\[\[(?!\[)"
    rf"((?:[^\[\]\\\r\n]|\\{_MARK}|\\(?!{_MARK})|\[(?!\[)|\](?!\])){{1,{LONGEST}}}+)\]\]"
)
_CUT = re.compile(rf"\\?[#|]|\\{_MARK}")  # or an escaped mark, a `\` too, which ends none
_TYPED = re.compile(r"\s*([a-z][a-z0-9_]*):")
SHOWS, _ENDS = "![[", "]]"  # around the target of what a text shows


@dataclass(frozen=True)
class Mention:
    """One link of a text: what is between its brackets, as written (`target`), and where that
    starts and ends in the text. Not `sure` where another reader of Markdown may take it, or its
    end, for code: it is a link, and nothing changes what is written there (`reworded`). It
    `shows` what it names where a `!` is before it."""

    start: int
    end: int
    target: str
    sure: bool = True
    shows: bool = False

    @property
    def link(self) -> str:
        """The target, or all of a link that shows it: two links of a text with the same one mean
        the same."""
        return shown_as(self.target) if self.shows else self.target


@dataclass(frozen=True)
class Reading:
    """One thing a target can mean: the artifact `name`, of `type` when one is given, of personal
    when `personal`; at its section `heading`. `start` and `end` are where the name is in the
    link (`Mention.link`), as written."""

    name: str
    type: str | None
    personal: bool
    heading: str | None
    start: int
    end: int


def mentions_in(text: str) -> Iterator[Mention]:
    """The links of a Markdown text, in order."""
    if "[[" not in text:
        return
    code = code_in(text)
    for found in _LINK.finditer(text):
        if found[2] is not None and not code.has(found.start(2) - 2):
            sure = not code.is_doubtful(found.start(2) - 2, found.end())
            yield Mention(*found.span(2), found[2], sure, shows=bool(found[1]))


def readings(link: str) -> Iterator[Reading]:
    """What `link` (`Mention.link`) can mean: the first of these that an artifact is called is
    it."""
    before = len(SHOWS) if shows(link) else 0
    for one in _readings(target_of(link)):
        yield replace(one, start=one.start + before, end=one.end + before) if before else one


def shown_as(target: str) -> str:
    """The `Mention.link` of what a text shows by `target`."""
    return f"{SHOWS}{target}{_ENDS}"


def shows(link: str) -> bool:
    """Whether a `Mention.link` is of what a text shows: no target holds two brackets."""
    return link.startswith(SHOWS)


def _readings(target: str) -> Iterator[Reading]:
    part = personal_part(target.lstrip())
    first = 0 if part is None else len(target) - len(part)
    kind = _TYPED.match(target, first)
    marks = (m for m in _CUT.finditer(target, first) if m[0][-1] in "#|")
    cuts = [(m.start(), m.end(), m[0][-1]) for m in islice(marks, MOST_CUTS)]
    words = [end for end, _, mark in cuts if mark == "|"]  # where the shown words start
    for end, rest, mark in [(len(target), len(target), ""), *reversed(cuts)]:
        typed = [(kind[1], kind.end())] if kind and kind.end() <= end else []
        for type_, start in ((None, first), *typed):
            written = target[start:end]
            name = plain(written)
            if 0 < len(name) <= _NAME_MAX:
                heading = None
                if mark == "#":
                    after = next((at for at in words if at >= rest), len(target))
                    heading = plain(target[rest:after]) or None
                blank = len(written) - len(written.lstrip())
                stop = start + len(written.rstrip())
                yield Reading(name, type_, part is not None, heading, start + blank, stop)


def reworded(text: str, links: Mapping[str, str]) -> str:
    """`text` with another target in each link (`Mention.link`) that `links` has: nothing else of
    it is another. A link that another reader may take for code stays as it is (`Mention.sure`)."""
    parts, at = [], 0
    for one in mentions_in(text) if links else ():
        other = links.get(one.link) if one.sure else None
        if other is not None:
            parts += [text[at : one.start], target_of(other)]
            at = one.end
    return "".join([*parts, text[at:]])


def target_of(link: str) -> str:
    """What a `Mention.link` has between its brackets."""
    return link[len(SHOWS) : -len(_ENDS)] if shows(link) else link


def renames(text: str, links: Mapping[str, str]) -> int:
    """How many links `reworded` gives another target."""
    return sum(one.sure and one.link in links for one in mentions_in(text))


def escaped(name: str) -> str:
    """`name` as a target holds it: with a backslash before each bracket, and before a backslash
    that would take the next character's meaning."""
    return re.sub(rf"[\[\]]|\\(?={_MARK}|\Z)", r"\\\g<0>", name)


def plain(written: str) -> str:
    """A name or a heading as it is, of how a target writes it: in NFC, without its backslashes
    and the blanks around it."""
    said = _ESCAPED.sub(r"\1", written) if "\\" in written else written
    return unicodedata.normalize("NFC", said).strip()
