"""Use here: a tenant's own copy of something of personal's (`toft use personal:NAME`).

A tenant reads personal's queries, pipelines, presets and documents, and runs none of them: what
its runs use is its own, so a change in personal changes nothing here. This takes the copy. It is
promote the other way (`toft.tenants.written` reads a thing and says which operations make the copy,
`toft.tenants.making` makes it), but for the scan: personal has nothing that a tenant may not see.

**The copy** is of the newest saved revision, with its tags and its description, and is the
tenant's from then on. Its link `derived_from` says which of personal's things it was made of, and
at which revision (`original_of`). Nothing keeps the two in step.

**What the copy names** (a profile, a table, another query) is the tenant's own from then on, and is
not copied: a dry run and the call both say what of it the tenant doesn't have.

**A revision that the original keeps to** (`rev=2`, `raw.orders@7`) is a number of personal's and
means nothing in the tenant: no copy has one, and it runs the tenant's newest. Both say so when that
may be another text than the original's.

**A name that is taken** gives no copy: the call says so, with a free one. A thing may be used here
twice, under two names, and the call says which copies there are."""

from __future__ import annotations

import contextlib
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError, add_hint, close_names, did_you_mean
from toft.core.ids import is_id, new_id
from toft.core.names import free_names, same_name_key
from toft.core.personal import OUTDATED, PERSONAL, PREFIX, own_part, personal_part
from toft.core.shell import quoted, word
from toft.core.titles import TITLE_MAX
from toft.dispatch import HandlerContext, NameSource
from toft.dispatch.asking import operation_named
from toft.dispatch.fetch import LAKE_TABLE
from toft.dispatch.given_names import GivenName
from toft.dispatch.handler import without_child_run
from toft.tenants.making import made, refusal
from toft.tenants.picked import Line, bare_word_for
from toft.tenants.written import (
    KINDS,
    Call,
    Kind,
    NotACopy,
    Template,
    Thing,
    counted,
    linked_note,
)

TEMPLATE = Template()
OF_TYPE: Mapping[str, Kind] = {
    **{type_: kind for type_, kind in KINDS.items() if type_ != "project"},
    TEMPLATE.type: TEMPLATE,
}
USED = tuple(OF_TYPE)
WHAT_IS_USED = (
    "Use here copies a query, a pipeline, a preset, a document or a document's template of "
    "personal's. See them: toft artifacts find --level personal"
)
# a table's rows, for one here: a tenant's runs and jobs use only its own lakes
_TABLE_COPY = (
    "Take a copy of the table into a lake here, in a notebook with s = toft.init(): "
    "s.dataset.write('LAKE.TABLE', value=s.personal.dataset.fetch_all(table='{table}'))."
)
FROM = "derived_from"  # the link of a copy to its original
_NAME_MAX = 100  # characters in the name of what is no document
_SHOWN = 10  # names in a warning
NEEDED = {"type": str, "name": str, "here": bool, "get": str}
PIN = {"type": str, "name": str, "revision": str, "how": str, "command": str}
EARLIER = {"id": str, "name": str, "status": str, "revision": str}


@dataclass(frozen=True, kw_only=True)
class Needed:
    """Something the copy names: whether the tenant has it (None: nobody can say), and the command
    that gets it."""

    type: str
    name: str
    here: bool | None
    get: str | None = None

    def report(self) -> dict[str, Any]:
        return {"type": self.type, "name": self.name, "here": self.here, "get": self.get}


@dataclass(frozen=True, kw_only=True)
class Pin:
    """A revision of personal's that the original keeps to and the copy does not (`of`, with no name
    when the original has none), how to keep to one of the tenant's own, and the command that shows
    what there is to keep to."""

    of: GivenName
    how: str
    command: str | None

    @property
    def said(self) -> str:
        word = "rev" if self.of.type in ("query", "pipeline") else "version"
        what = f"the {bare_word_for(self.of.type)} {self.of.name}"
        if not self.of.name:
            what = f"a {bare_word_for(self.of.type)} that it does not name"
        return f"{word} {self.of.revision} of {what}"

    def report(self) -> dict[str, Any]:
        of = {"type": self.of.type, "name": self.of.name, "revision": self.of.revision}
        return {**of, "how": self.how, "command": self.command}


@dataclass(frozen=True, kw_only=True)
class Earlier:
    """A copy of the same thing that the tenant took before."""

    id: str
    name: str
    status: str
    revision: str

    def report(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "revision": self.revision,
        }


class Using:
    """One call of `tenant.use_here`, in the tenant that takes the copy."""

    def __init__(self, context: HandlerContext) -> None:
        assert context.tenant is not None  # the operation needs one
        self.context, self.tenant = context, context.tenant.name
        self.warnings: list[Issue] = []
        self._lists: dict[str, frozenset[str] | None] = {}

    def run(self, ref: str, type_: str | None, to: str | None, *, dry_run: bool) -> dict[str, Any]:
        line = self._found(ref, type_)
        kind = OF_TYPE[line["type"]]
        thing = self._read(kind, line)
        if to is not None and kind is TEMPLATE and same_name_key(to) != same_name_key(thing.name):
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "a template is called as its kind of document is, so its copy has no other name",
                "Leave `to` out.",
            )
        name = thing.name if to is None else to.strip()
        self._unsaid(kind.type, thing.name, name)
        earlier = self._earlier(thing)
        taken = self._called(kind.type, name) is not None
        free = self._free(kind.type, name) if taken else None
        clash = self._taken(kind, thing, name, free, earlier) if taken else None
        if clash is not None and not dry_run:
            raise clash
        named = kind.names(self.context, thing, texts_of(thing))
        needed = list(dict.fromkeys(self._needed(one) for one in named))
        pins = [self._pin(kind, one) for one in thing.pins if not self._same_text(one)]
        report = {
            "type": kind.type,
            "name": name,
            "id": None,
            "original": f"{PREFIX}{thing.name}",
            "from": thing.id,
            "revision": thing.revision,
            "names": [one.report() for one in needed],
            "pins": [one.report() for one in pins],
            "notes": [{"note": note} for note in self._notes(thing)],
            "earlier": [one.report() for one in earlier],
        }
        if dry_run:
            asked = f"copy-{new_id().lower()}" if taken else name
            problem = self._problem(kind.calls(thing, asked, texts_of(thing))[0])
            report |= {"dry_run": True, "taken": taken, "free": free, "problem": problem}
            report["ambiguous"] = self._ambiguous(thing.name)
            if clash is not None:
                self.warnings.append(Issue(clash.code, clash.message, clash.hint))
            if problem is not None:
                self.warnings.append(
                    Issue("COPY_REFUSED", f"{self.tenant} would not take it: {problem}")
                )
        else:
            report["id"] = self._make(kind, thing, name, needed, earlier)
        self._say(needed, pins, earlier, dry_run=dry_run)
        return report

    # -- the original --------------------------------------------------------------------------

    def _found(self, ref: str, type_: str | None) -> Line:
        """The artifact of personal's that `ref` names, one that can be copied."""
        named = personal_part(ref.strip())
        if not named:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "USE_NOT_PERSONAL",
                "that names nothing of personal's: its names start with personal:",
                f"Write toft use {PREFIX}NAME. {WHAT_IS_USED}",
            )
        lines = self._theirs(named)
        usable = [one for one in lines if one["type"] in USED]
        found = [one for one in usable if type_ in (None, one["type"])]
        active = [one for one in found if one["status"] == "active"]
        if len(active) == 1:
            return active[0]
        if active:
            types = sorted(one["type"] for one in active)
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "USE_AMBIGUOUS",
                f"personal has {len(active)} things of that name: a {' and a '.join(types)}",
                f"Say which: --type {' or --type '.join(types)}.",
            )
        if found:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "USE_NOT_ACTIVE",
                f"personal's {found[0]['type']} of that name is {found[0]['status']}, and only "
                "what is active is copied",
                f"Make it active again first: toft --tenant {PERSONAL} artifacts set_status "
                f"{own_part(found[0]['id'])} active",
            )
        raise self._no_such(named, type_, lines, usable)

    def _theirs(self, named: str) -> list[Line]:
        """Personal's artifacts of this name, or the one with this id, whatever their status."""
        if is_id(named.upper()):
            one = self.context.read("artifacts.get", check=False, id=f"{PREFIX}{named.upper()}")
            if one.ok:
                about = one.report
                return [{**about, "tags": ", ".join(about["tags"])}]
        return self._artifacts(name=f"{PREFIX}{named}", exact=True, status="all")

    def _no_such(
        self, named: str, type_: str | None, lines: Iterable[Line], usable: Collection[Line]
    ) -> HandlerError:
        """Why nothing of that name can be copied."""
        if usable:  # of another type than was said
            types = sorted({one["type"] for one in usable})
            return HandlerError(
                ErrorCategory.NOT_FOUND,
                "USE_NOT_FOUND",
                f"personal has no {type_} of that name, but a {' and a '.join(types)}",
                f"Take that: --type {types[0]}.",
            )
        for line in lines:
            return _not_copied(line["type"], own_part(line["name"]))
        if self._listed("lookup", f"{PREFIX}{named}"):
            return _not_copied("lookup")
        if self._listed("kit", named):
            return _not_copied("kit")
        every = [
            one["name"]
            for one in self._artifacts(name=PREFIX, status="active")
            if one["type"] in USED and type_ in (None, one["type"])
        ]
        for one in close_names(f"{PREFIX}{named}", every, most=1):  # it may be a title
            self.context.mark_secret(own_part(one))
        near = did_you_mean(f"{PREFIX}{named}", every)
        return HandlerError(
            ErrorCategory.NOT_FOUND,
            "USE_NOT_FOUND",
            f"personal has no {type_ or 'query, pipeline, preset, document or template'} of that "
            "name",
            f"{near} {WHAT_IS_USED}".lstrip(),
        )

    def _read(self, kind: Kind, line: Line) -> Thing:
        try:
            return kind.read(self.context, line, down=True)
        except NotACopy as exc:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "USE_UNREADABLE",
                f"personal's {kind.type} can't be copied as it is: {exc}",
                f"Save it again in personal first, then use it here: toft --tenant {PERSONAL} "
                f"artifacts get {own_part(line['id'])}",
            ) from None

    def _notes(self, thing: Thing) -> list[str]:
        """What the copy leaves behind."""
        linked = linked_note(self.context, thing.id)
        return [*thing.notes, *([linked] if linked is not None else [])]

    # -- the name ------------------------------------------------------------------------------

    def _called(self, type_: str, name: str) -> Line | None:
        """The tenant's active artifact of this type and name."""
        if not name or personal_part(name) is not None:
            return None
        found = self._artifacts(type=type_, name=name, exact=True, status="active", level="tenant")
        return found[0] if found else None

    def _free(self, type_: str, name: str) -> str | None:
        if type_ == TEMPLATE.type:  # there is one of each
            return None
        title = type_ == "document"
        free = free_names(
            name,
            lambda one: self._called(type_, one) is not None,
            1,
            between=" " if title else "-",
            longest=TITLE_MAX if title else _NAME_MAX,
        )
        self._unsaid(type_, *free)
        return free[0] if free else None

    def _taken(
        self, kind: Kind, thing: Thing, name: str, free: str | None, earlier: Collection[Earlier]
    ) -> HandlerError:
        key = same_name_key(name)
        own = any(one.status == "active" and same_name_key(one.name) == key for one in earlier)
        whose = ", the copy of this one that was made before" if own else ""
        there = self._called(kind.type, name)
        if kind is TEMPLATE:
            return HandlerError(
                ErrorCategory.CONFLICT,
                "USE_NAME_TAKEN",
                f"{self.tenant} has a template of its own for that kind of document already{whose}",
                "Go back to the built-in one first, then use personal's: toft docs template-reset "
                f"{thing.held['template'].replace(' ', '-')}. Every version of yours is kept.",
            )
        left = ""
        if there is not None and not self._made_of(there["id"]):
            left = (
                f". Is it a copy that was cut short? It has no link then: archive it (toft "
                f"artifacts set_status {there['id']} archived) and use this one again"
            )
        return HandlerError(
            ErrorCategory.CONFLICT,
            "USE_NAME_TAKEN",
            f"{self.tenant} has a {kind.type} of that name already{whose}",
            f"Give the copy another name: {self._command(thing.type, thing.name)} "
            f"--to {word(free) if free else 'NAME'}{left}",
        )

    def _made_of(self, id_: str) -> bool:
        """Whether a link of the tenant's `id_` says what it was made of."""
        links = self.context.read("artifacts.related", id=id_, direction="out").report["links"]
        return any(one["type"] == FROM for one in links)

    def _command(self, type_: str, name: str) -> str:
        """The command that uses personal's `name` here."""
        ref = f"{PREFIX}{name}"
        say = f" --type {type_}" if self._ambiguous(name) else ""
        return f"toft use {ref if word(name) == name else quoted(ref)}{say}"

    def _ambiguous(self, name: str) -> bool:
        """Whether personal has several things of this name, so that a type goes with it."""
        found = self._artifacts(name=f"{PREFIX}{name}", exact=True, status="active")
        return len({one["type"] for one in found if one["type"] in USED}) > 1

    # -- what the copy names -------------------------------------------------------------------

    def _needed(self, named: GivenName) -> Needed:
        here = self._listed(named.type, named.name)
        if here is False and named.made:  # the first run makes it, but not the lake it is in
            return self._needed(GivenName("lake", named.name.partition(".")[0]))
        get = None
        if here is False:
            get = self._how_to_get(named)
        return Needed(type=named.type, name=named.name, here=here, get=get)

    def _how_to_get(self, named: GivenName) -> str | None:
        if named.type == "profile":
            return f"toft vault add {named.name} --platform PLATFORM"  # no login leaves its level
        if named.type == "runtime":
            return f"toft runtimes create {named.name}"  # each level builds its own
        if named.type == "lake":
            return f"toft storage create {named.name} --kind lake"
        if not self._listed(named.type, f"{PREFIX}{named.name}"):
            return None
        if named.type in USED:
            return self._command(named.type, named.name)
        return f"toft lookups copy {PREFIX}{named.name}" if named.type == "lookup" else None

    def _listed(self, type_: str, name: str) -> bool | None:
        """Whether there is one of this type and name, as its module lists them for completion;
        None when no module says."""
        specs = self.context.dispatcher.modules()
        source = next((spec.names[type_] for spec in specs if type_ in spec.names), None)
        if source is None:
            return None
        # an artifact is asked for by its name: a list for completion leaves some of a type out
        if (artifact := {**source.params, **source.where}.get("type")) is not None:
            return bool(self._artifacts(type=artifact, name=name, exact=True))
        if type_ not in self._lists:
            self._lists[type_] = self._list(source)
        names = self._lists[type_]
        return None if names is None else same_name_key(name) in names

    def _list(self, source: NameSource) -> frozenset[str] | None:
        """The names there are of a type, each as two of them are compared."""
        params = dict(source.params)
        quiet = operation_named(self.context, source.operation).handler.reads_only
        ask = self.context.read if quiet else self.context.dispatch
        found = ask(source.operation, check=False, **params)
        if not found.ok:
            return None
        rows = [
            row
            for row in found.report.get(source.key) or ()
            if all(row.get(k) == v for k, v in source.where.items())
        ]
        return frozenset(same_name_key(str(row[source.field])) for row in rows)

    # -- a revision that the original keeps to -------------------------------------------------

    def _same_text(self, pin: GivenName) -> bool:
        """Whether what the copy runs is what the original keeps to: personal's newest, or the one
        that the tenant's of this name was copied from. No tenant can read a lake table's versions
        in personal, so one that is kept to is always said."""
        if pin.type not in USED or not pin.name:
            return False
        theirs = self._artifacts(
            type=pin.type, name=f"{PREFIX}{pin.name}", exact=True, status="active"
        )
        if not theirs:
            return False
        with contextlib.suppress(HandlerError):  # one that can't be read is not said to be the same
            if OF_TYPE[pin.type].newest(self.context, theirs[0]) == pin.revision:
                return True
        ours = self._called(pin.type, pin.name)
        made_of = original_of(self.context, ours["id"]) if ours is not None else None
        return made_of is not None and (made_of["id"], made_of["revision"]) == (
            theirs[0]["id"],
            pin.revision,
        )

    def _pin(self, kind: Kind, of: GivenName) -> Pin:
        """How the copy, one of `kind`, keeps to a revision again."""
        name, own = word(of.name), f"of {self.tenant}'s own"
        if of.type == LAKE_TABLE:
            how = f"To keep to a version again, write {of.name}@N in the copy, one {own}"
            return Pin(of=of, how=how, command=f"toft dataset history {name}")
        if kind.type == "pipeline":  # which keeps to the revision a query has as it is saved
            how = f"To run that text here, save it as {of.name}, then the pipeline again"
            see = f"toft {of.type} show {PREFIX}{name} --rev {of.revision}"
            return Pin(of=of, how=how, command=see)
        what = "version" if of.type == "document" else "revision"
        how = f"To keep to a {what} again, save the preset again with one {own}"
        return Pin(of=of, how=how, command=f"toft {of.type} show {name}" if of.name else None)

    # -- the copy ------------------------------------------------------------------------------

    def _problem(self, call: Call) -> str | None:
        """What the tenant's own operation refuses of the copy, under a name that is free."""
        params = {**call.params, "dry_run": True}
        done = self.context.dispatch(call.operation, call.value, check=False, **params)
        return None if done.ok else refusal(done.errors[0])

    def _make(
        self,
        kind: Kind,
        thing: Thing,
        name: str,
        needed: Iterable[Needed],
        earlier: Collection[Earlier],
    ) -> str:
        """Make the copy, then its link to the original, then what else is said of it."""
        first, *rest = kind.calls(thing, name, texts_of(thing))
        link = Call(
            operation="artifacts.link",
            params={"type": FROM, "target": thing.id, "revision": thing.revision},
            about="source",
            by_hand=f"artifacts link {{id}} {FROM} {thing.id}",
        )
        try:
            id_, told = made(self.context, [first, link, *rest], self.tenant)
        except HandlerError as exc:
            if exc.code.endswith("_EXISTS") and self._called(kind.type, name) is not None:
                free = self._free(kind.type, name)  # another call took the name just now
                raise self._taken(kind, thing, name, free, earlier) from None
            for one in needed:
                if one.type in USED and one.get is not None:
                    add_hint(exc, f"Take what it names first: {one.get}.")
            raise
        self.warnings += told
        return id_

    def _earlier(self, thing: Thing) -> list[Earlier]:
        """The tenant's copies of the thing, the newest first."""
        links = self.context.read("artifacts.related", id=thing.id, direction="in").report["links"]
        return [
            Earlier(id=one["id"], name=one["name"], status=one["status"], revision=one["revision"])
            for one in reversed(links)
            if one["type"] == FROM and one["revision"] and personal_part(one["id"]) is None
        ]

    # -- what is said of it --------------------------------------------------------------------

    def _say(
        self, needed: list[Needed], pins: list[Pin], earlier: list[Earlier], *, dry_run: bool
    ) -> None:
        if missing := [one for one in needed if one.here is False]:
            said = ", ".join(f"the {bare_word_for(m.type)} {m.name}" for m in missing[:_SHOWN])
            more = f" and {len(missing) - _SHOWN} more" if len(missing) > _SHOWN else ""
            gets = "; ".join(dict.fromkeys(m.get for m in missing if m.get is not None))
            self.warnings.append(
                Issue(
                    "COPY_NAMES_MISSING",
                    f"the copy names what {self.tenant} doesn't have: {said}{more}",
                    f"Nothing of it comes along. Get it here: {gets}"
                    if gets
                    else "Nothing of it comes along: make it here, or name one of your own in the "
                    "copy, before it runs.",
                )
            )
        if pins:
            said = ", ".join(one.said for one in pins[:_SHOWN])
            more = f" and {len(pins) - _SHOWN} more" if len(pins) > _SHOWN else ""
            ways = dict.fromkeys(
                one.how if one.command is None else f"{one.how}: {one.command}"
                for one in pins[:_SHOWN]
            )
            self.warnings.append(
                Issue(
                    "COPY_NOT_PINNED",
                    f"in personal the original keeps to {said}{more}: the copy runs the "
                    f"newest of {self.tenant}'s own, which may differ",
                    f"{'. '.join(ways)}.",
                )
            )
        if earlier:
            ids = ", ".join(one.id for one in earlier[:_SHOWN])
            self.warnings.append(
                Issue(
                    "USED_BEFORE",
                    f"{self.tenant} has {counted(len(earlier), 'copy', 'copies')} of it "
                    f"{'already' if dry_run else 'from before'}: {ids}",
                    "Each is a thing of its own, and none is changed.",
                )
            )

    def _unsaid(self, type_: str, *names: str) -> None:
        """Keep a document's title out of run history, as the docs plugin does."""
        if type_ == "document":
            for name in filter(None, names):
                self.context.mark_secret(name)

    def _artifacts(self, **which: Any) -> list[Line]:
        found = self.context.read("artifacts.find", limit=1_000_000, **which)
        for why in found.warnings:
            if why.code == OUTDATED:  # personal is left out, and it is what this is about
                raise HandlerError(ErrorCategory.UNSUPPORTED, OUTDATED, why.message, why.hint)
        return list(found.report["artifacts"])


def original_of(context: HandlerContext, id_: str) -> dict[str, Any] | None:
    """What the tenant's artifact `id_` was copied from, or None when it is no copy: the original's
    name now and its status, the revision that was copied, its newest one, and whether they differ
    (`changed`). An original that is put away or gone has no newest one that is asked for. `why`:
    what of that can't be read now, and what to do; the copy is as it was."""
    related = context.read("artifacts.related", id=id_, direction="out")
    links = related.report["links"]
    link = next((one for one in links if one["type"] == FROM and one["revision"]), None)
    if link is None or personal_part(link["id"]) is None or link["end_type"] not in (*USED, "-"):
        return None
    gone = link["end_type"] == "-"
    newest, why = None, None
    if gone:  # or in an artifacts catalog that can't be read: the read says so
        why = next((_sentence(one) for one in related.warnings if one.code == OUTDATED), None)
    elif link["status"] == "active":
        try:
            newest = OF_TYPE[link["end_type"]].newest(context, link)
        except HandlerError as exc:  # it is not said to have changed, or not to
            why = _sentence(exc)
    return {
        "id": link["id"],
        "type": None if gone else link["end_type"],
        "kind": link["kind"],
        "name": link["name"] or None,
        "status": link["status"],
        "revision": link["revision"],
        "newest": newest,
        "changed": newest not in (None, link["revision"]),
        "why": why,
    }


def _sentence(why: Issue | HandlerError) -> str:
    said = f"{why.message[:1].upper()}{why.message[1:]}."
    return f"{said} {without_child_run(why.hint)}" if why.hint else said


def texts_of(thing: Thing) -> Mapping[str, str]:
    return {part: one.text for part, one in thing.parts.items()}


def _not_copied(type_: str, name: str = "") -> HandlerError:
    """Why something of personal's of another type is not copied, and what to do. `name`: a lake's
    or a table's, for the call that copies a table."""
    how = {
        "lookup": "A lookup has its own copy: toft lookups copy personal:NAME.",
        "kit": "A kit is the toolkit's, and the same in every tenant: toft toolkit list.",
        "profile": "Add one here: toft vault add NAME --platform PLATFORM.",
        "lake": _TABLE_COPY.format(table=f"{name}.TABLE"),
        "lake_table": _TABLE_COPY.format(table=name),
    }.get(type_, "It stays there, and a tenant reads it where it is, as personal:NAME.")
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "USE_NOT_COPIED",
        f"that is a {bare_word_for(type_)}, which is not copied to a tenant this way",
        f"{how} {WHAT_IS_USED}",
    )
