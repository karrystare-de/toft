"""Which messages and which attachments a call asks for (light: nothing is asked of a server).

toft matches a `query` itself, in the messages' subjects and senders, so it means the same on
every Exchange and holds nothing a server could read as its own search language:

- `invoice march`: each word is in the subject or the sender, in any case;
- `subject:"march 2026"`, `from:acme`: it is in that one;
- `"march 2026"`: the words side by side.

A message's *label* names it in a call and in its files' names: the day it came (in UTC) and
eight letters or digits made of its id, `20261204-3fa9c1d2`.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase

from toft.core.ages import parse_moment
from toft.dispatch.files import is_pattern
from toft_mail import errors
from toft_mail.mailbox import Message

MAX_QUERY = 1_000  # characters
MAX_MESSAGES = 1_000  # labels one call may name
MAX_PATTERN = 255
_TERM = re.compile(r'(?:(\w+):)?(?:"([^"]*)"|([^\s"]+))')
_LABEL = re.compile(r"([0-9]{4})([0-9]{2})([0-9]{2})-[0-9a-f]{8}")
# what Outlook's own search has and this has not: a word like `RE:` is only a word
_ELSEWHERE = {
    "attachment": "`attachment` (--attachment '*.pdf') keeps the attachments of that name.",
    "attachments": "`attachment` (--attachment '*.pdf') keeps the attachments of that name.",
    "received": "`since` (--since 2026-12-01) keeps the messages that came from then on.",
    "to": "A message is found by its subject and its sender only.",
    "cc": "A message is found by its subject and its sender only.",
    "body": "A message is found by its subject and its sender only.",
}


@dataclass(frozen=True)
class Term:
    text: str  # as compared: casefolded
    where: str  # "subject", "from", or "" for either


@dataclass(frozen=True)
class Query:
    terms: tuple[Term, ...]

    def matches(self, message: Message) -> bool:
        texts = {"subject": message.subject.casefold(), "from": message.sender.casefold()}
        return all(
            any(term.text in text for where, text in texts.items() if term.where in ("", where))
            for term in self.terms
        )


def parse_query(text: str | None) -> Query | None:
    """`query` read, None for none; INVALID_PARAMS for one with nothing to look for."""
    if text is None:
        return None
    if len(text) > MAX_QUERY:
        raise errors.invalid(
            f"`query` is longer than {MAX_QUERY:_} characters",
            "Give the words that matter: --query 'subject:invoice from:acme'.",
        )
    terms = []
    for field, quoted, plain in _TERM.findall(text):
        known, word = field.casefold(), quoted or plain
        if known in _ELSEWHERE:
            raise errors.invalid(f"`query` has no `{known}:`", _ELSEWHERE[known])
        if known not in ("subject", "from"):
            word, known = f"{field}:{word}" if field else word, ""
        if word:
            terms.append(Term(word.casefold(), known))
    if not terms:
        raise errors.invalid(
            "`query` holds nothing to look for",
            "Give words of the subject or the sender, e.g. --query 'invoice acme', or leave it "
            "out.",
        )
    return Query(tuple(terms))


def parse_since(text: str | None) -> datetime | None:
    return None if text is None else parse_moment(text, "since")


# -- labels --------------------------------------------------------------------------------------


def label_of(message: Message) -> str:
    day = message.received.astimezone(UTC)
    said = hashlib.sha256(message.key.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    return f"{day.year:04}{day.month:02}{day.day:02}-{said}"


@dataclass(frozen=True)
class Day:
    """A day whose messages a call names, and their labels."""

    start: datetime
    labels: frozenset[str]

    @property
    def end(self) -> datetime:
        return self.start + timedelta(days=1)


def named_days(messages: Sequence[str]) -> tuple[Day, ...]:
    """The days the labels in `messages` say, the newest first; INVALID_PARAMS for text that is
    no label."""
    if len(messages) > MAX_MESSAGES:
        raise errors.invalid(
            f"`messages` names more than {MAX_MESSAGES:_} messages",
            "Say which by --since and --query, or name them in several calls.",
        )
    days: dict[datetime, set[str]] = {}
    for at, label in enumerate(messages, 1):
        found = _LABEL.fullmatch(label)
        try:
            start = datetime(*map(int, found.groups()), tzinfo=UTC) if found else None
        except ValueError:  # the 31st of February
            start = None
        if start is None or start.year == 9999:
            raise errors.invalid(
                f"`messages` {at} is no message's label",
                "Copy it from toft mail list's `message` column: a day, then eight "
                "letters or digits: 20261204-3fa9c1d2.",
            )
        days.setdefault(start, set()).add(label)
    return tuple(Day(d, frozenset(days[d])) for d in sorted(days, reverse=True))


# -- attachments ---------------------------------------------------------------------------------


def validate_attachment(pattern: str | None) -> None:
    """INVALID_PARAMS for an `attachment` no attachment's name can match."""
    if pattern is None:
        return
    if not pattern.strip() or len(pattern) > MAX_PATTERN:
        raise errors.invalid(
            "`attachment` is empty, or longer than a file's name can be",
            "Give a name or a pattern, e.g. --attachment '*.csv', or leave it out.",
        )


def name_to_ask(name: str) -> str:
    """An `attachment` that `name` is or matches, as it can be typed; empty for a name of
    nothing."""
    if name.strip() and name.isprintable() and len(name) <= MAX_PATTERN:
        return name
    typed = "".join(c.replace("[", "[[]") if c.isprintable() else "?" for c in name[:50])
    return typed + "*" * (len(name) > 50) if name.strip() else ""


def name_matches(name: str, pattern: str) -> bool:
    """Whether an attachment's `name` is or matches `pattern`, in any case: people type names,
    and Outlook shows `Report.PDF` as it came."""
    name, pattern = name.casefold(), pattern.casefold()
    return name == pattern or (is_pattern(pattern) and fnmatchcase(name, pattern))
