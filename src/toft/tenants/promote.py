"""Promote: copies of what the owner wrote in a tenant, for personal, after a scan.

One call does it all: it reads each thing, puts the owner's changes in the copies, scans them,
and says what it found. With `confirm`, and only when no finding is open, it makes the copies.
It is the same reading and the same scan each time, so a copy is made of just what was scanned
in that call, whatever an earlier one saw.

**The owner's changes** are to the copies alone: another name (`rename`), a text put in place of
another in all of them (`replace`), or a part's whole text (`copies`). They come with the call,
which keeps none. A part whose text is given is that text, whatever the original says by now.

**What is told of a thing has its credentials covered first**: the names, the texts, what each
copy leaves behind. The originals are always scanned with the copies, one that is left out too:
a credential seen for what it is in one of them is then found in any other.

**The copies are made one after the other**, each by personal's own operations. The first that
fails stops the rest, and the call says which are made. A name personal has is refused, so the
same call again never makes a second copy."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import islice
from typing import Any

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.mentions import readings
from toft.core.names import same_name_key
from toft.core.personal import PERSONAL, PREFIX, personal_part
from toft.core.tenant import toft_home
from toft.dispatch import HandlerContext, Outcome
from toft.tenants import settings
from toft.tenants.links import in_personal
from toft.tenants.scan import (
    MOST_FINDINGS,
    STAND_IN,
    Finding,
    FindingKind,
    Scanned,
    Scanner,
    Text,
    cover,
)
from toft.tenants.written import (
    KINDS,
    Kind,
    Named,
    NotACopy,
    Part,
    Thing,
    counted,
    linked_note,
)

MOST_TEXT = 30_000_000  # characters of one call: a minute or two of scanning
_LINKS_SHOWN = 10  # in a note
_EVERY = 1_000_000  # artifacts.find's limit: more than a level has
WHAT_QUALIFIES = (
    "Promote takes what you wrote: document:TITLE, query:NAME, pipeline:NAME, preset:NAME and "
    "project:SCOPE (its committed files). See them: toft artifacts find --type document (or "
    "query, pipeline, preset, project)"
)
# how the report counts each kind of finding: (one, several)
_FOUND = {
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


class Promote:
    """One call of `tenant.promote`."""

    def __init__(self, context: HandlerContext) -> None:
        assert context.tenant is not None  # the operation needs one
        self.context, self.tenant = context, context.tenant.name
        kept = settings.show(toft_home(), self.tenant)
        own = dict.fromkeys(filter(None, (self.tenant, kept["display_name"])))
        self.scanner = Scanner(list(own), kept["promote_words"])
        self.word_count = len(kept["promote_words"])
        self.warnings: list[Issue] = []

    def run(
        self,
        items: Sequence[str],
        *,
        rename: Mapping[str, str],
        replace: Mapping[str, str],
        copies: Mapping[str, Any],
        texts: bool,
        confirm: bool,
    ) -> Outcome:
        found = self._found(items)
        changes = _changes(items, found, rename, copies)
        going = [
            Copy(line, KINDS[line["type"]], changes.get(line["id"], Changes()))
            for line in {line["id"]: line for line in found}.values()
        ]
        for one in going:
            self._read(one)
        _refuse_unknown_parts(going)
        _refuse_too_much(going)
        self._scan(going, replace)
        theirs = self._personal_has()
        self._look_at_names(going, theirs)
        live = [one for one in going if not one.changes.out]
        for one in live:
            self._note_named(one, live, theirs)
        self._note_links(live)
        self._say_what_is_not_looked_for()
        errors: tuple[Issue, ...] = ()
        if confirm:
            errors = _not_yet(live)
            if not errors:
                errors = self._copy(live)
        copied = sum(one.made is not None for one in live)
        status = Status.SUCCESS
        if errors:
            status = Status.PARTIAL if copied else Status.FAILED
        return Outcome(
            status=status,
            report=_report(going, copied, texts=texts),
            warnings=tuple(self.warnings),
            errors=errors,
        )

    # -- which things ------------------------------------------------------------------------

    def _found(self, items: Sequence[str]) -> list[Mapping[str, Any]]:
        """The artifact each of `items` names, in their order."""
        if not items:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "nothing is named to promote",
                WHAT_QUALIFIES,
            )
        written = [
            line
            for type_ in KINDS
            for line in self._artifacts(type=type_, status="active", level="tenant")
        ]
        return [self._one(item, n, written) for n, item in enumerate(items, start=1)]

    def _one(self, item: str, n: int, written: list[Mapping[str, Any]]) -> Mapping[str, Any]:
        if item.startswith(PREFIX):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NOT_PROMOTED",
                f"item {n} is personal's already",
                f"Promote copies what is in {self.tenant} to personal. {WHAT_QUALIFIES}",
            )
        type_, colon, name = item.partition(":")
        named = [
            line for line in written if line["id"] == item.upper() or _same(line["name"], item)
        ]
        if colon and type_ in KINDS:
            named = [
                line for line in written if line["type"] == type_ and _same(line["name"], name)
            ] or named
        if len(named) == 1:
            return named[0]
        if named:
            types = ", ".join(sorted(f"{line['type']}:" for line in named))
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "PROMOTE_AMBIGUOUS",
                f"item {n} names {len(named)} things",
                f"Say which it is, with its type before the name: {types}",
            )
        raise self._no_such(item, n)

    def _no_such(self, item: str, n: int) -> HandlerError:
        """Why `item` names nothing that can be promoted: it is no text of the owner's, or there
        is none."""
        type_, colon, name = item.partition(":")
        for line in self._artifacts(status="all", level="tenant"):
            same = line["id"] == item.upper() or _same(line["name"], item)
            if colon and line["type"] == type_:
                same = same or _same(line["name"], name)
            if same and line["type"] in KINDS:
                return HandlerError(
                    ErrorCategory.CONFLICT,
                    "NOT_PROMOTED",
                    f"item {n} is {line['status']}, and only what is active is promoted",
                    f"Make it active again first: toft artifacts set_status {line['id']} active",
                )
            in_scope = colon and type_ not in KINDS and line["type"] in _SCOPES
            if same or (in_scope and line["name"] == type_):
                what = f"a {_word(line['type'])}" if same else "a file in a scope"
                return _data(n, what)
        if colon and type_ not in KINDS and type_.replace("-", "_") in _DATA:
            return _data(n, f"a {_word(type_.replace('-', '_'))}")
        if is_id(item.upper()) and self.context.read("runs.show", check=False, run_id=item).ok:
            return _data(n, "a run")
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "PROMOTE_NOT_FOUND",
            f"item {n} names nothing you wrote in {self.tenant}",
            WHAT_QUALIFIES,
        )

    def _artifacts(self, **which: Any) -> list[Mapping[str, Any]]:
        found = self.context.read("artifacts.find", limit=_EVERY, **which)
        self.warnings += found.warnings
        return list(found.report["artifacts"])

    # -- the copies, scanned --------------------------------------------------------------------

    def _read(self, one: Copy) -> None:
        """The original; one that can't be read is a problem of its own, and stops no other."""
        try:
            thing = one.kind.read(self.context, one.line)
            linked = linked_note(self.context, one.id)
            notes = (*thing.notes, linked) if linked else thing.notes
            one.thing = dataclasses.replace(thing, notes=notes)
        except NotACopy as exc:
            one.problem = f"It can't be read: {exc}"
        except HandlerError as exc:
            one.problem = f"It can't be read ({exc.code}): {exc.message}"

    def _scan(self, going: list[Copy], replace: Mapping[str, str]) -> None:
        """Put the owner's changes in the copies and scan them, with the originals."""
        for one in going:
            parts = one.thing.parts if one.thing is not None else {}
            one.texts = {name: part.text for name, part in parts.items()} | dict(one.changes.parts)
            one.name = one.line["name"] if one.changes.name is None else one.changes.name.strip()
        first = _Batch(going)
        first.scan(self.scanner)
        if replace:
            for n, (old, new) in enumerate(replace.items(), 1):
                self._replace(going, n, old, new)
            _Batch(going).scan(self.scanner)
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

    def _replace(self, going: list[Copy], n: int, old: str, new: str) -> None:
        """Put `new` in place of `old`, the `n`th to replace, in every copy."""
        if old and any(old in text for one in going for text in (one.name, *one.texts.values())):
            for one in going:
                one.name = one.name.replace(old, new)
                one.texts = {part: text.replace(old, new) for part, text in one.texts.items()}
            return
        self.warnings.append(
            Issue(
                "REPLACED_NOTHING",
                f"replacement {n} is in none of the copies, so nothing was put in its place",
                "Give the text as `matched` has it, capitals too. A credential is covered in the "
                f"copies: replace what covers it (--replace '{cover('password')}={STAND_IN}').",
            )
        )

    def _say_what_is_not_looked_for(self) -> None:
        if not self.word_count:
            self.warnings.append(
                Issue(
                    "NO_PROMOTE_WORDS",
                    f"{self.tenant} has no words to look for yet: only its own name is",
                    "Give it its companies, systems, hosts and codes: toft tenant "
                    f"set-promote-words {self.tenant} WORD WORD",
                )
            )
        if self.scanner.short:
            self.warnings.append(
                Issue(
                    "SHORT_TENANT_NAME",
                    f"the name {', '.join(self.scanner.short)} is so short that it is looked for "
                    "only as a word of its own, not inside longer ones",
                    "Read each copy once for a longer word that holds it, or add those words to "
                    f"the list: toft tenant set-promote-words {self.tenant} WORD WORD",
                )
            )

    # -- names in personal -----------------------------------------------------------------------

    def _personal_has(self) -> dict[str, dict[str, str]]:
        """The names of personal's active artifacts, by type and by what makes two the same."""
        theirs: dict[str, dict[str, str]] = {}
        for line in self._artifacts(name=PREFIX, status="active"):
            name = personal_part(line["name"]) or line["name"]
            theirs.setdefault(line["type"], {})[same_name_key(name)] = name
        return theirs

    def _look_at_names(self, going: list[Copy], theirs: dict[str, dict[str, str]]) -> None:
        live = [one for one in going if not one.changes.out]
        given = Counter((one.kind.type, same_name_key(one.name)) for one in live)
        for one in live:
            one.name_problem = one.name_problem or self._bad_name(one, given, theirs)

    def _bad_name(
        self, one: Copy, given: Counter[tuple[str, str]], theirs: dict[str, dict[str, str]]
    ) -> str | None:
        if not one.name:
            return "It needs a name."
        if bad := one.kind.bad_name(one.name):
            return bad
        key = same_name_key(one.name)
        what = one.kind.type
        if key in theirs.get(what, {}):
            return f"Personal has a {what} of this name already. Give the copy another one."
        if what == "project" and _overlaps(key, theirs):
            return (
                "Personal has a scope there already, and none lies inside another. Give the copy "
                "another name."
            )
        if given[(what, key)] > 1:
            return "Two of what you picked would have this name. Give one another."
        return None

    def _note_named(self, one: Copy, live: list[Copy], theirs: dict[str, dict[str, str]]) -> None:
        """Say of each thing the copy names whether personal has one."""
        if one.thing is None or one.problem is not None:
            return
        for named in one.kind.names(self.context, one.thing, one.texts):
            if not named.name.startswith(PREFIX):
                one.notes.append(_note_of(named, live, theirs))

    def _note_links(self, live: list[Copy]) -> None:
        """Say which `[[links]]` of the copies will name nothing in personal."""
        links = {one.id: one.kind.links(one.texts) for one in live}
        asked = {id_: list(map(in_personal, names)) for id_, names in links.items() if names}
        if not asked:
            return
        said = self.context.read("artifacts.mentioned", texts=asked).report["texts"]
        means = {one["id"]: one["means"] for one in said}
        come: dict[str, set[str]] = {}
        for one in live:
            come.setdefault(same_name_key(one.name), set()).add(one.kind.type)
        for one in live:
            gone = [
                f"[[{target}]]"
                for target in links[one.id]
                if means.get(one.id, {}).get(in_personal(target)) is None
                and not _comes(target, come)
            ]
            if gone:
                which = "this link names" if len(gone) == 1 else "these links name"
                more = f" and {len(gone) - _LINKS_SHOWN:,} more" if len(gone) > _LINKS_SHOWN else ""
                shown = ", ".join(gone[:_LINKS_SHOWN])
                one.notes.append(f"Personal has nothing that {which}: {shown}{more}.")

    # -- making them -----------------------------------------------------------------------------

    def _copy(self, live: list[Copy]) -> tuple[Issue, ...]:
        for one in live:
            assert one.thing is not None  # else it has a problem, and nothing is copied
            making = _Making(self.context, one)
            try:
                one.kind.copy(making, one.thing, one.name, one.texts)
            except HandlerError as exc:
                return (_stopped(live, one, exc),)
            finally:
                self.warnings += making.warnings
        return ()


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


class _Making:
    """One copy, as it is made in personal. Once it is there, what is still to be said of it (its
    tags) may fail: that is a warning, and the copy stays."""

    def __init__(self, context: HandlerContext, one: Copy) -> None:
        self.context, self.one = context, one
        self.warnings: list[Issue] = []

    def __call__(self, operation: str, value: Any = None, /, **params: Any) -> ExecutionResult:
        first = self.one.made is None
        done = self.context.dispatch_in(PERSONAL, operation, value, check=first, **params)
        if first:
            self.one.made = str(done.report["id"])
        elif not done.ok:
            why = done.errors[0]
            self.warnings.append(
                Issue(
                    "COPY_NOT_WHOLE",
                    f"the copy {self.one.made} is made, but {operation} failed for it "
                    f"({why.code}): {why.message}",
                    f"Do it by hand in personal: toft --tenant {PERSONAL} artifacts get "
                    f"{self.one.made}",
                )
            )
        return done


# -- the owner's changes ---------------------------------------------------------------------------

_CHANGES = {"name": str, "parts": Mapping, "seen": str, "leave_out": bool}


def _changes(
    items: Sequence[str],
    found: Sequence[Mapping[str, Any]],
    rename: Mapping[str, str],
    copies: Mapping[str, Any],
) -> dict[str, Changes]:
    """What is changed in each copy, by its original's id. Each is named as `items` names it, or
    by its id."""
    ids = {item: str(line["id"]) for item, line in zip(items, found, strict=True)}
    ids |= {str(line["id"]): str(line["id"]) for line in found}
    of: dict[str, dict[str, Any]] = {}
    for n, (key, name) in enumerate(rename.items(), start=1):
        if key not in ids:
            raise _bad_changes("rename", n, "names nothing that `items` does")
        of.setdefault(ids[key], {})["name"] = name
    for n, (key, given) in enumerate(copies.items(), start=1):
        if key not in ids:
            raise _bad_changes("copies", n, "names nothing that `items` does")
        if not isinstance(given, Mapping) or not set(given) <= set(_CHANGES):
            raise _bad_changes("copies", n, f"takes only {', '.join(_CHANGES)}")
        for name, value in given.items():
            if not isinstance(value, _CHANGES[name]):
                raise _bad_changes("copies", n, f"has a `{name}` of another type")
        parts = given.get("parts", {})
        if not all(isinstance(text, str) for pair in parts.items() for text in pair):
            raise _bad_changes("copies", n, "has a part that is no text")
        of.setdefault(ids[key], {}).update(given)
    return {
        id_: Changes(
            name=one.get("name"),
            parts=one.get("parts", {}),
            seen=one.get("seen"),
            out=one.get("leave_out", False),
        )
        for id_, one in of.items()
    }


def _bad_changes(param: str, n: int, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        f"`{param}`: entry {n} {why}",
        "Name each thing as `items` does, or by its id: rename={'query:orders': 'orders_daily'}, "
        "or copies={'query:orders': {'name': 'orders_daily', 'parts': {'SQL': 'SELECT 1'}}}. "
        "texts=True gives the parts a thing has, with their texts.",
    )


def _refuse_unknown_parts(going: list[Copy]) -> None:
    for n, one in enumerate(going, start=1):
        if one.thing is not None and not set(one.changes.parts) <= set(one.thing.parts):
            raise _bad_changes("copies", n, "gives a text for a part that the thing does not have")


def _refuse_too_much(going: list[Copy]) -> None:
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


# -- what is said --------------------------------------------------------------------------------

# types that hold data, a run's, or the plan of the work there: what no promote takes
_SCOPES = frozenset({"scope", "lake", "project"})
_DATA = {
    "scope": "folder of files",
    "folder": "folder of files",
    "file": "file in a scope",
    "lake": "lake",
    "lake_table": "lake table",
    "table": "lake table",
    "run": "run",
    "profile": "profile, which holds a login",
    "runtime": "runtime",
    "notebook": "notebook of a session",
    "task": "task",
}


def _word(type_: str) -> str:
    return _DATA.get(type_, type_.replace("_", " "))


def _data(n: int, what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NOT_PROMOTED",
        f"item {n} is {what}: that never leaves its tenant",
        WHAT_QUALIFIES,
    )


def _same(name: str, given: str) -> bool:
    return same_name_key(name) == same_name_key(given.strip())


def _overlaps(key: str, theirs: Mapping[str, Mapping[str, str]]) -> bool:
    return any(
        key == other or key.startswith(f"{other}/") or other.startswith(f"{key}/")
        for type_ in _SCOPES
        for other in theirs.get(type_, {})
    )


def _comes(target: str, come: Mapping[str, Collection[str]]) -> bool:
    """Whether a link names one of the copies (`come`: the types there are, by name)."""
    return any(
        one.type is None or one.type in types
        for one in readings(target)
        if (types := come.get(same_name_key(one.name)))
    )


def _is_credential(finding: Finding) -> bool:
    return finding.kind is FindingKind.CREDENTIAL


def _found_in_name(findings: Iterable[Finding]) -> str | None:
    one = next(iter(findings), None)
    if one is None:
        return None
    if _is_credential(one):
        return f"The name holds a {one.matched}, covered here. Give it another one."
    why = (
        "that is the tenant's name"
        if one.kind is FindingKind.TENANT
        else f"that is a {_FOUND[one.kind][0]}"
    )
    return f"The name says “{one.matched}”: {why}. Give it another one."


def _note_of(named: Named, live: list[Copy], theirs: Mapping[str, Mapping[str, str]]) -> str:
    what, key = _word(named.type).partition(",")[0], same_name_key(named.name)
    said = f"It names the {what} {named.name}"
    for one in live:
        if one.kind.type == named.type and same_name_key(one.line["name"]) == key:
            if same_name_key(one.name) == key:
                return f"{said}, which comes along."
            return f"{said}, which comes along as {one.name}: change the name in this copy too."
    if named.type == "profile":
        return (
            f"{said}. Profiles never go along: add one of the name you give it to personal's "
            f"vault (toft --tenant {PERSONAL} vault create)."
        )
    if key in theirs.get(named.type, {}):
        return f"{said}, which stays. Personal has one of that name, and the copy will use it."
    return (
        f"{said}, which stays. Personal has none of that name, so the copy won't run until it has."
    )


def _not_yet(live: list[Copy]) -> tuple[Issue, ...]:
    """Why nothing is copied: what is open, or changed since the owner looked."""
    if not live:
        return (
            Issue(
                "NOTHING_TO_PROMOTE",
                "every thing is left out, so there is nothing to copy",
                "Take one along again: pass it without `leave_out`.",
            ),
        )
    if found := [one for one in live if one.open]:
        findings = sum(one.findings for one in found)
        names = sum(one.name_problem is not None for one in found)
        broken = sum(one.problem is not None for one in found)
        said = [
            *([counted(findings, "finding")] if findings else []),
            *([f"{counted(names, 'name')} to change"] if names else []),
            *([counted(broken, "copy that can't be made", "copies that can't be made")]
              if broken else []),
        ]  # fmt: skip
        covered = next((f.shown for _, _, f in _first(found) if _is_credential(f)), None)
        covered = f"; for a credential --replace '{covered}={STAND_IN}'" if covered else ""
        return (
            Issue(
                "PROMOTE_FINDINGS_OPEN",
                f"nothing is copied: {', '.join(said)} in {len(found)} of "
                f"{counted(len(live), 'thing')}",
                "Edit the copy, or drop the thing. See what was found: the same call without "
                f"confirm. Then put something else in every copy (--replace OLD=NEW{covered}), "
                "give one another name (--rename THING=NAME), or leave the thing out of the call.",
            ),
        )
    if any(one.changes.seen not in (None, one.seen) for one in live):
        return (
            Issue(
                "PROMOTE_CHANGED",
                "nothing is copied: something changed since you looked at it",
                "Look again, without confirm: what you confirm is what you have seen.",
            ),
        )
    return ()


def _stopped(live: list[Copy], failed: Copy, exc: HandlerError) -> Issue:
    made = [one for one in live if one.made is not None]
    left = len(live) - len(made)
    rest = (
        f"The {counted(len(made), 'copy', 'copies')} made before it stay in personal: promote the "
        f"{counted(left, 'other one', 'other ones')} again."
        if made
        else "Promote again once that is done."
    )
    n = live.index(failed) + 1
    return Issue(
        exc.code,
        f"{len(made)} of {counted(len(live), 'copy', 'copies')} made: number {n} failed: "
        f"{exc.message}",
        f"{exc.hint or ''} {rest}".strip(),
        exc.category,
    )


THINGS = {"thing": str, "to": str, "findings": int, "problem": str, "copy": str, "id": str}
FINDINGS = {
    "thing": str,
    "part": str,
    "line": int,
    "kind": str,
    "matched": str,
    "around": str,
}
NOTES = {"thing": str, "note": str}


def _report(going: list[Copy], copied: int, *, texts: bool) -> dict[str, Any]:
    live = [one for one in going if not one.changes.out]
    types = Counter(one.kind.type for one in live)
    kinds: Counter[FindingKind] = Counter()
    for scanned in (s for one in live for s in one.scanned.values()):
        kinds.update(scanned.counts)
    report: dict[str, Any] = {
        "picked": _listed(counted(n, type_, KINDS[type_].many) for type_, n in types.items()),
        "found": _listed(counted(kinds[k], *_FOUND[k]) for k in FindingKind if kinds[k]),
        "open": sum(one.open for one in live),
        "copied": copied,
        "things": [
            {
                "thing": one.label,
                "to": one.name,
                "findings": one.findings,
                "problem": next(iter(one.problems), None),
                "copy": one.made,
                "id": one.id,
            }
            for one in live
        ],
        "findings": [
            {
                "thing": one.label,
                "part": part,
                "line": found.line,
                "kind": found.kind.value,
                "matched": found.shown,
                "around": found.around,
            }
            for one, part, found in _first(live)
        ],
        "notes": [
            {"thing": one.label, "note": said}
            for one in live
            for said in (*one.problems, *one.notes)
        ],
    }
    if texts:
        report["copies"] = _copies(going)
    return report


def _listed(said: Iterable[str]) -> str:
    return ", ".join(said) or "nothing"


def _first(going: list[Copy]) -> Iterator[tuple[Copy, str, Finding]]:
    """What was found in the copies, the first ones of very many."""
    every = (
        (one, part, found)
        for one in going
        for part, scanned in one.scanned.items()
        for found in scanned.findings
    )
    return islice(every, MOST_FINDINGS)


def _copies(going: list[Copy]) -> dict[str, Any]:
    """Each copy by its original's id, as `copies` takes it back, with all that is told of it:
    those left out too. The places of a finding are in the text of its part."""
    found: dict[str, list[dict[str, Any]]] = {}
    for one, part, one_found in _first(going):
        told = {"part": part, "kind": one_found.kind.value, "line": one_found.line}
        places = {k: getattr(one_found, k) for k in ("start", "end", "first", "last")}
        found.setdefault(one.id, []).append(told | places)
    return {
        one.id: {
            "type": one.kind.type,
            "kind": one.thing.kind if one.thing is not None else None,
            "original": one.shown,
            "name": one.name,
            "name_problem": one.name_problem,
            "problem": one.problem,
            "leave_out": one.changes.out,
            "seen": one.seen,
            "count": one.findings,
            "findings": found.get(one.id, []),
            "notes": list(one.notes),
            "parts": dict(one.texts),
        }
        for one in going
    }
