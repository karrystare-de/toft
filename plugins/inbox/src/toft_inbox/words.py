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

_TO_DO = frozenset(
    word
    for line in (
        "add answer arrange ask book bring buy call cancel change check clean close compare",
        "confirm create delete email file fill find finish fix follow get give install invite",
        "look mail make measure merge message migrate move order organise organize pay phone",
        "pick plan prepare print put read remind remove rename renew repair replace reply",
        "report request restart return review run schedule send set sign sort split start stop",
        "submit switch talk tell test tidy todo try update upgrade upload verify wait write",
    )
    for word in line.split()
)
_FIRST = re.compile(r"[^\W\d_]+")
# the first that fits is what is suggested: how a line looks, what it is filed as, and why
_LOOKS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"how to\b|steps to\b"), "runbook", "it says how something is done"),
    (re.compile(r"(?:we |i )?decided\b|decision\b"), "decision", "it says what was decided"),
    (re.compile(r"what if\b|idea\b"), "idea", "it begins as an idea does"),
    (
        re.compile(r".*\b(?:ora-\d+|errors?|fails?|failed|failing|broken|crash(?:es|ed)?)\b"),
        "problem",
        "it says that something failed",
    ),
    (re.compile(r".*\?\Z"), "research", "it is a question"),
)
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
    if _PRIORITY.search(title) or day_at_end(title, today) is not None:
        return Suggestion("task", "it ends in a day or a priority")
    for looks, as_, why in _LOOKS[:3]:
        if looks.match(line):
            return Suggestion(as_, why)
    first = _FIRST.match(line)
    if first is not None and first[0] in _TO_DO and len(line) > first.end():
        return Suggestion("task", "it begins with something to do")
    for looks, as_, why in _LOOKS[3:]:
        if looks.match(line):
            return Suggestion(as_, why)
    return None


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
