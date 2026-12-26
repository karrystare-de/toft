"""What a typed text says of what it is: the title in its first line, a web address, and what the
Inbox suggests to file it as. Plain rules, which the README lists for the person who reads them."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from toft.core.days import day_at_end
from toft.core.personal import PREFIX
from toft.core.titles import TITLE_MAX

_ADDRESS = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)
_MARK = re.compile(r"\A(?:#{1,6}|[-*+] \[[ xX]\]|[-*+]|>)[ \t]+(?=\S)")
_AWAY = re.compile(rf"(?:{PREFIX}|@)\s*", re.IGNORECASE)


@dataclass(frozen=True)
class Titled:
    """A typed text: its title, of its first line, and what stands under that. The whole text stands
    there when the title is not all that its line says."""

    title: str
    rest: str
    cut: bool  # the title is not the line as it was typed


def titled(text: str) -> Titled | None:
    """None for a text that shows nothing. Never refused for what its first line is: one that is too
    long is cut at a word, one that begins as something else is named by (`@`, `personal:`) begins
    after that, and what does not show is left out."""
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    first, _, rest = text.partition("\n")
    line = " ".join("".join(c if c.isprintable() else " " for c in first).split())
    title = _MARK.sub("", line, count=1)
    while (away := _AWAY.match(title)) is not None:
        title = title[away.end() :]
    if len(title) > TITLE_MAX:
        head = title[: TITLE_MAX - 1]
        at_word = head.rfind(" ")
        title = head[: at_word if at_word > TITLE_MAX // 2 else None].rstrip(" ,;:") + "\u2026"
    if not title:  # it says nothing (`@`): the next one says what it is
        below = titled(rest) if rest.strip() else None
        return None if below is None else Titled(below.title, text, cut=True)
    cut = title != " ".join(first.split())
    return Titled(title, text if cut else rest.strip("\n"), cut)


def lone_address(text: str) -> str | None:
    """The web address that is all `text` says."""
    text = text.strip()
    return text if _ADDRESS.fullmatch(text) else None


def is_address(text: str) -> bool:
    """Whether the text's first word is a web address."""
    return _ADDRESS.match(text.strip()) is not None


def without_scheme(address: str) -> str:
    """An address as a title says it: `docs.python.org/3/library/re.html`."""
    return re.sub(r"\Ahttps?://", "", address, flags=re.IGNORECASE).rstrip("/") or address


# -- what it may be filed as -----------------------------------------------------------------------

# **Rather nothing than a wrong one**: every suggestion of a list is filed at one press. The words
# are English ones.
#
# A line begins with something to do when its first word is a deed and nothing after it says that it
# is a thing (`Reply from Bo`). Of the words that are as often a thing (`Test results`, `Order 7`),
# only what follows can say it: an object (`Test the restore`), or a day or a priority at the end.
_DEEDS = frozenset(
    word
    for line in (
        "add arrange ask bring buy cancel confirm create delete fill find finish fix follow",
        "get give invite make migrate organise organize pay pick prepare put remind remove",
        "rename renew replace reply send submit tell tidy todo try upload verify",
    )
    for word in line.split()
)
_EITHER = frozenset(
    word
    for line in (
        "answer backup book call change check clean clear close compare copy email file",
        "install load look mail measure merge message move open order phone plan print read",
        "release repair report request restart return review run schedule set sign sort split",
        "start stop switch talk test update upgrade wait write",
    )
    for word in line.split()
)
_REACH = r"(?:call|email|mail|message|phone)"  # somebody: `Call Anna`, never `Order Books`
_THING = re.compile(
    r"\w+(?:\s*[:,;.]| (?:of|from|is|are|was|were|went|has|had)\b)|(?:fix|get) for\b"
)
_OBJECT = re.compile(
    r"\w+ (?:up )?(?:the|a|an|this|that|these|those|my|our|your|his|her|their|its|it|him|them|all|"
    r"every|each|some|if|whether)\b"
    r"|look (?:at|into|for|up)\b|(?:talk|write|reply) to\b|talk with\b|wait (?:for|until)\b"
    r"|call back\b"
)
_NAMED = re.compile(rf"(?i:{_REACH}) [^\W\d_a-z]")
# a line that says how something is, not what to do
_STATES = re.compile(
    r"\b(?:is|are|was|were|went|has|had|will|may|might|can|could|would|looks?|seems?)\b"
)
_FIRST = re.compile(r"[^\W\d_]+")
_WHEN = re.compile(r"\b(?:on|of|at|in|for|from|since|until|till|before|after|last|every|each|to)\Z")
_LABEL = re.compile(r"[a-z ]+\Z")  # a day by its name: `fri`, `next week`, and no `28 Dec`

_OVER = re.compile(
    r"\b(?:no|not|none|nothing|never|without|fixed|solved|resolved|gone|works?|worked|fine|ok|okay|"
    r"over|again now|handled|budget|if .* fails)\b"
)
_FAILED = re.compile(
    r".*(?:\bora-\d+|\b(?:fails|failed|failing|broken|crash(?:es|ed))\b"
    r"|\berrors?(?=:| (?:in|on|at|when|while|after|during|with|since|from)\b|\Z))"
)
_ERROR = re.compile(r"error:|ora-\d+")  # it begins with one
_HOW = re.compile(r"how to\b|steps to\b")
_DECIDED = re.compile(r"(?:(?:we|i) )?decided\b|decision(?::| to\b)")
_IDEA = re.compile(r"what if\b|idea\b")
_PRIORITY = re.compile(r"(?:^|\s)!(?:high|normal|low)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Suggestion:
    """What a capture may be filed as, and why; the initiative that it names."""

    kind: str
    why: str


def suggested(type_: str, kind: str | None, title: str, today: date) -> Suggestion | None:
    """What to file a capture as, by what it is and what its title says; None when nothing says it.
    `today`: the day it was captured, which its `fri` is of."""
    if type_ == "task":
        return Suggestion("task", "it is a task")
    if type_ == "library_file":
        return Suggestion("file", "it is a file")
    if type_ != "document":
        return None
    if kind == "reference":
        return Suggestion("reference", "it is a link")
    if kind not in (None, "note"):
        return Suggestion(str(kind), "it was captured as one")
    line = " ".join(title.casefold().split())
    if _IDEA.match(line):
        return Suggestion("idea", "it begins as an idea does")
    if line.endswith("?"):
        return Suggestion("research", "it is a question")
    if _HOW.match(line):
        return Suggestion("runbook", "it says how something is done")
    if _DECIDED.match(line):
        return Suggestion("decision", "it says what was decided")
    ends = _PRIORITY.search(title) is not None or _is_due(title, line, today)
    if _is_to_do(title, line, ends):
        return Suggestion("task", "it begins with something to do")
    if ends:
        return Suggestion("task", "it ends in a day or a priority")
    if _ERROR.match(line) or (line.isascii() and _FAILED.match(line) and not _OVER.search(line)):
        return Suggestion("problem", "it says that something failed")
    return None


def _is_to_do(title: str, line: str, ends: bool) -> bool:
    first = _FIRST.match(line)
    if first is None or len(line) == first.end() or _THING.match(line):
        return False
    if first[0] in _DEEDS:
        return True
    if first[0] not in _EITHER or _STATES.search(line, first.end()):
        return False
    return ends or _OBJECT.match(line) is not None or _NAMED.match(title) is not None


def _is_due(title: str, line: str, today: date) -> bool:
    """Whether a day at the line's end is one to do it by: `Numbers for Bo fri`. Of a date (`Meeting
    notes 28 Dec`), and of `today`, only a line that begins with something to do says that."""
    day = day_at_end(title, today)
    if day is None or day[1] < today or _STATES.search(line, line.find(" ")):
        return False
    before, words = title[: day[0]].rstrip().casefold(), title[day[0] :].strip()
    if (first := _FIRST.match(line)) is not None and first[0] in _DEEDS | _EITHER:
        return _THING.match(line) is None
    return words != "today" and _LABEL.match(words) is not None and _WHEN.search(before) is None


def named_in(text: str, names: Iterable[Mapping[str, str]]) -> Mapping[str, str] | None:
    """The one of `names` that the text says, whole words in any case; the longest of several, and
    none when two of them are as long."""
    text = " ".join(text.casefold().split())
    found: list[Mapping[str, str]] = []
    for one in names:
        name = " ".join(one["name"].casefold().split())
        if len(name) < 3 or not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            continue
        if found and len(name) < len(found[0]["name"]):
            continue
        if found and len(name) > len(found[0]["name"]):
            found = []
        found.append(one)
    return found[0] if len(found) == 1 else None
