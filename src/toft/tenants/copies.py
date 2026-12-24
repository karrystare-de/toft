"""The copies on their way to personal, as one call of promote holds them: what the owner changed in
each, and what the scan found in it.

**What is told of a thing has its credentials covered first**: the names, the texts, what each
copy leaves behind. The originals are always scanned with the copies, one that is left out too:
a credential seen for what it is in one of them is then found in any other."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HandlerContext
from toft.tenants.scan import STAND_IN, Finding, FindingKind, Scanned, Scanner, Text, cover
from toft.tenants.written import Call, Kind, Names, NotACopy, Part, Thing, linked_note

MOST_TEXT = 30_000_000  # characters of one call: a minute or two of scanning
# how each kind of finding is counted: (one, several)
FOUND = {
    FindingKind.CREDENTIAL: ("credential", "credentials"),
    FindingKind.EMAIL: ("email address", "email addresses"),
    FindingKind.IP: ("IP address", "IP addresses"),
    FindingKind.HOST: ("hostname", "hostnames"),
    FindingKind.WORD: ("word of the list", "words of the list"),
    FindingKind.TENANT: ("name of the tenant", "names of the tenant"),
}


@dataclass(frozen=True, kw_only=True)
class Changes:
    """The owner's changes to one copy. `seen`: the original as it was when they looked at it.
    `out`: it stays, and is read for what it tells of the others."""

    name: str | None = None
    parts: Mapping[str, str] = field(default_factory=dict)
    seen: str | None = None
    out: bool = False


@dataclass
class Copy:
    """A thing on its way to personal. `texts` are the copy's, by part, and `name` its name:
    both with their credentials covered, once they are scanned."""

    line: Mapping[str, Any]  # its artifact, as `artifacts.find` tells of it
    kind: Kind
    changes: Changes
    thing: Thing | None = None
    problem: str | None = None  # why it can't be copied, whatever is in it
    shown: str = ""  # the original's name
    name: str = ""
    name_problem: str | None = None
    texts: dict[str, str] = field(default_factory=dict)
    scanned: dict[str, Scanned] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    made: str | None = None  # the id it has in personal

    @property
    def id(self) -> str:
        return str(self.line["id"])

    @property
    def label(self) -> str:
        return f"{self.kind.type}:{self.shown}"

    @property
    def findings(self) -> int:
        return sum(one.count for one in self.scanned.values())

    @property
    def holds_credential(self) -> bool:
        return any(one.counts[FindingKind.CREDENTIAL] for one in self.scanned.values())

    @property
    def problems(self) -> list[str]:
        return [why for why in (self.name_problem, self.problem) if why is not None]

    @property
    def open(self) -> int:
        """How much keeps it from being copied."""
        return self.findings + len(self.problems)

    @property
    def seen(self) -> str:
        """The original, in a few letters: another one when anything of it changes."""
        if self.thing is None:
            return ""
        parts = {name: part.text for name, part in self.thing.parts.items()}
        told = [self.thing.name, self.thing.kind, parts, self.thing.held]
        return hashlib.sha256(json.dumps(told, default=str).encode()).hexdigest()[:16]

    def calls(self, name: str) -> list[Call]:
        """What makes the copy in personal, called `name`."""
        assert self.thing is not None  # else it has a problem, and is not made
        return self.kind.calls(self.thing, name, self.texts)

    def asked(self, name: str, come: Names) -> Call:
        """What personal is asked of the copy, called `name`, before anything is made; `come` names
        the copies that would be there by then."""
        assert self.thing is not None
        return self.kind.asked(self.thing, name, self.texts, come)


def read(context: HandlerContext, one: Copy) -> None:
    """The original; one that can't be read is a problem of its own, and stops no other."""
    try:
        thing = one.kind.read(context, one.line)
        linked = linked_note(context, one.id)
        notes = (*thing.notes, linked) if linked else thing.notes
        one.thing = dataclasses.replace(thing, notes=notes)
    except NotACopy as exc:
        one.problem = f"It can't be read: {exc}"
    except HandlerError as exc:
        one.problem = f"It can't be read ({exc.code}): {exc.message}"


def scan(scanner: Scanner, going: list[Copy], replace: Mapping[str, str]) -> Iterator[Issue]:
    """Put the owner's changes in the copies and scan them, with the originals. Gives a warning
    for each text to replace that is nowhere."""
    for one in going:
        parts = one.thing.parts if one.thing is not None else {}
        one.texts = {name: part.text for name, part in parts.items()} | dict(one.changes.parts)
        one.name = one.line["name"] if one.changes.name is None else one.changes.name.strip()
    first = _Batch(going)
    first.scan(scanner)
    if replace:
        for n, (old, new) in enumerate(replace.items(), 1):
            if not _replaced(going, old, new):
                yield _replaced_nothing(n)
        _Batch(going).scan(scanner)
    for one in going:
        if one.thing is None:
            continue
        if one.changes.parts and one.changes.seen not in (None, one.seen):
            one.notes.insert(
                0, "The original changed after you did: the copy has the text you gave it."
            )
        try:
            one.kind.checked(one.thing, one.texts)
        except NotACopy as exc:
            one.problem = str(exc)


def _replaced(going: list[Copy], old: str, new: str) -> bool:
    """Put `new` in place of `old` in every copy; False when none has it."""
    if not old or all(old not in text for one in going for text in (one.name, *one.texts.values())):
        return False
    for one in going:
        one.name = one.name.replace(old, new)
        one.texts = {part: text.replace(old, new) for part, text in one.texts.items()}
    return True


def _replaced_nothing(n: int) -> Issue:
    return Issue(
        "REPLACED_NOTHING",
        f"replacement {n} is in none of the copies, so nothing was put in its place",
        "Give the text as `matched` has it, capitals too. A credential is covered in the "
        f"copies: replace what covers it (--replace '{cover('password')}={STAND_IN}').",
    )


class _Batch:
    """The texts of all copies and originals, scanned together."""

    def __init__(self, going: list[Copy]) -> None:
        self.going = going
        self.texts: list[Text] = []
        self.at: list[tuple[Copy, str, str]] = []  # whose, of what, and which part
        for one in going:
            self._add(one, "shown", "", Text(one.line["name"]))
            self._add(one, "name", "", Text(one.name))
            parts = one.thing.parts if one.thing is not None else {}
            for part, text in one.texts.items():
                self._add(one, "copy", part, _text(parts[part], text))
                if text != parts[part].text:
                    self._add(one, "original", part, _text(parts[part], parts[part].text))
            for n, note in enumerate(one.thing.notes if one.thing is not None else ()):
                self._add(one, "note", str(n), Text(note))

    def _add(self, one: Copy, what: str, part: str, text: Text) -> None:
        self.texts.append(text)
        self.at.append((one, what, part))

    def scan(self, scanner: Scanner) -> None:
        for one in self.going:
            one.notes, one.scanned, one.name_problem = [], {}, None
        for (one, what, part), scanned in zip(self.at, scanner.scan(self.texts), strict=True):
            match what:
                case "shown":
                    one.shown = scanned.text
                case "name":
                    one.name = scanned.text
                    one.name_problem = _found_in_name(scanned.findings)
                case "copy":
                    one.texts[part] = scanned.text
                    one.scanned[part] = scanned
                case "note":
                    one.notes.append(scanned.text)
        for one in self.going:
            one.notes += _unread(one.scanned)


def _unread(scanned: Mapping[str, Scanned]) -> Iterator[str]:
    """What the parts of a copy hold that the owner has to look at, as no scan reads it."""
    where: dict[str, list[str]] = {}
    for part, one in scanned.items():
        for what in one.unread:
            where.setdefault(what, []).append(part)
    for what, (first, *more) in where.items():
        holds = f" and {len(more):,} more hold" if more else " holds"
        yield f"Its {first}{holds} {what}, which the scan can't read: look at it."


def _text(part: Part, text: str) -> Text:
    return Text(text, part.code, part.own)


def is_credential(finding: Finding) -> bool:
    return finding.kind is FindingKind.CREDENTIAL


def _found_in_name(findings: Iterable[Finding]) -> str | None:
    one = next(iter(findings), None)
    if one is None:
        return None
    if is_credential(one):
        return f"The name holds a {one.matched}, covered here. Give it another one."
    why = (
        "that is the tenant's name"
        if one.kind is FindingKind.TENANT
        else f"that is a {FOUND[one.kind][0]}"
    )
    return f"The name says “{one.matched}”: {why}. Give it another one."


def refuse_too_much(going: list[Copy]) -> None:
    size = sum(
        len(part.text)
        for one in going
        if one.thing is not None
        for part in one.thing.parts.values()
    ) + sum(len(text) for one in going for text in one.changes.parts.values())
    if size > MOST_TEXT:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "PROMOTE_TOO_MUCH",
            f"these things have {size:,} characters, more than one call looks through "
            f"({MOST_TEXT:,})",
            "Promote fewer of them at a time.",
        )
