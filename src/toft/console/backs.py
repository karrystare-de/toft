"""What takes back a change of an operation whose module keeps nothing of what it replaced.

`<module>.undo` takes back what its module kept, and is asked of that module (`screens/undoing.py`).
Of an operation in `BACKS` nothing is kept: another one takes it back, as `docs.restore` does
`docs.delete`. So the console itself keeps what the thing was just before the call, and what it was
just after (`Backs.call`), for an hour and while it runs. It takes the change back only while the
thing is as the call left it, by what tells it from another of its name: else that is
CHANGED_SINCE, and nothing is changed. Recent alone is not held to that (`Back.whatever`): pages are
opened all the time, and what was forgotten comes back behind those. What the thing was after is
read again then, and never taken from what was typed: the operation may have written it in another
way.

What it was may be something that this toft can't put back, as a later toft wrote it: a colour, a
kind, a view's filter. Then nothing takes the change back, and no page says that something does.

An undo leaves the thing as the change before it left it, so that one can be undone next
(`Backs.taken_back`). Nothing kept here is said, logged or stored."""

from __future__ import annotations

import hashlib
import json
import threading
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import batched
from typing import Any

from toft.console.changing import FLAGS, is_change
from toft.console.levels import Reads
from toft.contracts import ExecutionResult, Status
from toft.core import ages
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import mentions_in
from toft.core.tenant import TenantColour
from toft.core.titles import checked_title
from toft.dispatch import ModuleSpec

KEPT_S = 60 * 60  # as long as a module keeps what a change replaced
KEPT_MOST = 500  # changes, of every level together
AT_ONCE = 100  # links of a text that are looked up at once

ENDED_WELL = (Status.SUCCESS, Status.PARTIAL)  # how a run that changed something ended

HOW = ("from_version", "take_over", "mode")  # the params that say whether a call can go back
SAYS = (*FLAGS, "version", "trash_id")  # and what of its report says so, or how

type Read = Callable[..., Mapping[str, Any]]  # the report of a read: `read(operation, **params)`
type Call = tuple[str, dict[str, Any]]  # an operation, and its params
type Named = Callable[[Mapping[str, Any]], str | None]  # a name, of a call's params or its report


@dataclass(frozen=True)
class Thing:
    """What a change is of, as it is at one moment. `at`: how it is found, by its id when it has
    one. `facts`: what tells it from another of that name, first (`id`), and what a change leaves
    of it. `more`: what a call that takes it back needs, and nothing compares."""

    at: str
    facts: Mapping[str, Any]
    more: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Did:
    """A call that was made: of its params how it was asked (`HOW`), of its report what it says of
    the change (`SAYS`), and the thing before it (None: there was none) and after it (None:
    there is none now)."""

    operation: str
    params: Mapping[str, Any]
    report: Mapping[str, Any]
    was: Thing | None
    left: Thing | None

    def before(self) -> Thing:
        assert self.was is not None, f"{self.operation} is of something that was there"
        return self.was

    def after(self) -> Thing:
        assert self.left is not None, f"{self.operation} leaves something"
        return self.left

    @property
    def changed(self) -> list[str]:
        """The facts of the thing that the call changed."""
        was, left = _facts(self.was), _facts(self.left)
        return [name for name in {**was, **left} if was.get(name) != left.get(name)]


def _changed(fact: str, left: Thing, now: Thing) -> str:
    return f"its {SAID.get(fact, fact)} was changed since"


SAID = {"restore_by": "place in the trash", "latest": "latest revision", "saved_at": "call",
        "params": "call", "bytes": "copy", "files": "copy",
        "archived_at": "status", "held": "content", "unreadable": "contract"}  # fmt: skip


@dataclass(frozen=True)
class Back:
    """How one operation is taken back. `find`: reads the thing. `calls`: what takes it back; None
    when nothing does. `given`: the param that names it before the call, when it is of one that
    is there, or what makes that name of the params; `says`: the key of the report that names it
    after, when that may be another, or what makes that name of the report.
    `only`: the param without which it is not taken back, so nothing is read for it. `whole`: only
    while nothing at all of it changed, as the thing goes then: else while what the call changed
    is as it left it. `whatever`: also when it changed since, and what came since stays. `since`:
    what to say of a fact that is not as the call left it. `waits`: the call may take long, so a
    page does not wait for it in one request."""

    find: Callable[[Read, str], Thing]
    calls: Callable[[Did], Sequence[Call] | None]
    given: str | Named | None = None
    says: str | Named | None = None
    only: str | None = None
    whole: bool = False
    whatever: bool = False
    since: Callable[[str, Thing, Thing], str] = _changed
    waits: bool = False

    def named(self, params: Mapping[str, Any]) -> str | None:
        """What the call is of, as its params name it."""
        return _name_in(params, self.given)

    def named_after(self, params: Mapping[str, Any], report: Mapping[str, Any]) -> str | None:
        return _name_in(report, self.says) or self.named(params)


def _name_in(said: Mapping[str, Any], by: str | Named | None) -> str | None:
    name = by(said) if callable(by) else said.get(by) if by is not None else None
    return name if isinstance(name, str) else None


def reads_in(session: Reads) -> Read:
    """How a thing is read in a session: recorded as no run, its error raised."""

    def read(operation: str, /, **params: Any) -> Mapping[str, Any]:
        return session.read(operation, from_cli=False, **params).raise_for_error().report

    return read


# -- what a thing is, by the read of its module ----------------------------------------------------


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _document(read: Read, at: str) -> Thing:
    now = read("docs.show", doc=at)
    facts = {key: now[key] for key in ("id", "title", "kind", "status", "restore_by")}
    facts |= {key: now[key] for key in ("tags", "description")}
    held = {**now["fields"], **now["own_fields"]}
    facts |= {f"field {name}": value for name, value in held.items()}
    facts["text"] = _digest(now["text"] or "")
    # it is shown as a note when this toft doesn't know its kind
    kept_as = read("artifacts.get", id=now["id"])["kind"] or now["kind"]
    return Thing(now["id"], facts, {"own": tuple(now["own_fields"]), "kind": kept_as})


def _file(read: Read, at: str) -> Thing:
    now = read("docs.library_show", file=at)
    facts = {key: now[key] for key in ("id", "title", "status", "restore_by", "source")}
    facts |= {key: now[key] for key in ("tags", "description")}
    uses = read("docs.library_uses", files=[now["id"]])["uses"].get(now["id"], [])
    shown_by = sorted({one["id"] for one in uses if one["shows"]})
    return Thing(now["id"], facts, {"shown_by": shown_by})


def _query(read: Read, at: str) -> Thing:
    now = read("query.show", name=at, brief=True)
    facts = {key: now[key] for key in ("id", "name", "engine", "latest")}
    return Thing(now["name"], facts, {"draft": now["id"]})


def _view(read: Read, at: str) -> Thing:
    """A saved view, which has no id: what it shows is what it is."""
    saved = read("artifacts.saved")
    name = unicodedata.normalize("NFC", at).strip()  # as artifacts keeps one
    for view in saved["views"]:
        if view["name"] == name:
            facts = {key: value for key, value in view.items() if key != "valid"}
            return Thing(name, facts, {"valid": view["valid"]})
    raise _gone("the view")


def _pins(read: Read, at: str) -> Thing:
    """The pins of the level, by what each is of: whether it is there, and its own name. All of
    them, as a call may name a thing by the address of its page, and its pin has its id."""
    pins = _pins_now(read)
    names = {key: pin["own_name"] or "" for key, pin in pins.items()}
    return Thing(at, {"id": at, **names}, pins)


def _place(read: Read, at: str) -> Thing:
    """The pin that a move is of: the others may be pinned and taken off meanwhile."""
    pin = _pins_now(read).get(at)
    if pin is None:
        raise _gone("the pin")
    return Thing(at, {"id": at, "place": pin["place"]}, pin)


def _pins_now(read: Read) -> dict[str, Mapping[str, Any]]:
    """Each by the id of its thing, or by the address of its page."""
    return {_pin_in(pin): pin for pin in read("artifacts.pages", limit=1)["pins"]}


def _pin_in(said: Mapping[str, Any]) -> str:
    return said.get("id") or said.get("page") or ""


def _recent(read: Read, at: str) -> Thing:
    """What was opened last, each on each of its days."""
    visits = read("artifacts.visits")["visits"]
    facts = {f"{_pin_in(one)} {one['day']}": one["at"] for one in visits}
    return Thing(at, {"id": at, **facts}, {"visits": visits})


def _note(read: Read, at: str) -> Thing:
    now = read("dataset.show", table=at)
    return Thing(at, {"id": now["artifact_id"], "note": now["note"] or ""})


def _contract(read: Read, at: str) -> Thing:
    now = read("dataset.show", table=at)
    contract = now["contract"] or {}
    facts = {"id": now["artifact_id"], "contract": contract.get("id")}
    facts["unreadable"] = contract.get("unreadable", False)  # and then its id is not told
    return Thing(at, facts, {"rules": contract.get("rules")})


def _preset(read: Read, at: str) -> Thing:
    now = read("runs.preset_show", name=at)
    facts = {key: now[key] for key in ("id", "name", "operation", "params", "description")}
    # `asks_for` is there when its operation takes the call, `wrong` has the values it does not take
    valid = "asks_for" in now and not now["wrong"]
    return Thing(at, facts | {"saved_at": now["saved_at"]}, {"valid": valid})


def _tenant(read: Read, at: str) -> Thing:
    now = read("tenant.show", name=at)
    facts = {key: now[key] for key in ("status", "archived_at")}
    return Thing(at, {"id": f"{now['name']} {now['created_at']}", **facts})


HAVE = "who has "  # before a colour: the names of the tenants that have it


def _colours(read: Read, at: str) -> Thing:
    """A tenant by who has each colour, as a change of one swaps it with another tenant's: it is
    as it was left while both colours are with the tenants that had them then."""
    listed = read("tenant.list")["tenants"]
    mine = next((tenant for tenant in listed if tenant["name"] == at), None)
    if mine is None:
        raise _gone("the tenant")
    facts: dict[str, Any] = {"id": f"{at} {mine['created_at']}"}
    for tenant in listed:
        if tenant["colour"]:
            facts.setdefault(f"{HAVE}{tenant['colour']}", []).append(tenant["name"])
    return Thing(at, facts, {"colour": mine["colour"]})


def _colours_since(fact: str, left: Thing, now: Thing) -> str:
    """Whose colour it is that changed: the tenant's own, or one of those that have `fact`."""
    if now.more["colour"] != left.more["colour"]:
        return "its colour was changed since"
    colour, had = fact.removeprefix(HAVE), left.facts.get(fact, ())
    if any(name not in had for name in now.facts.get(fact, ())):
        return f"another tenant got {colour} since"
    return f"a tenant that had {colour} got another colour since"


def _backup(read: Read, at: str) -> Thing:
    for backup in read("backup.list")["backups"]:
        if backup["name"] == at:
            facts = {key: backup[key] for key in ("bytes", "files")}
            return Thing(at, {"id": f"{at} {backup['made_at']}", **facts})
    raise _gone("the backup")


IN = "\0"  # between a scope and a path in it, as neither can have it


def _stored_at(report: Mapping[str, Any]) -> str:
    """Where `storage.restore` put an entry of the trash."""
    return f"{report['scope']}{IN}{report['path'] or ''}"


def _stored(read: Read, at: str) -> Thing:
    """A scope, or what is at a path in one, and all that it holds, however deep: that goes to the
    trash with it. When it holds more than one look takes in, nobody can say what is new there, so
    it is not taken back."""
    scope, _, path = at.partition(IN)
    now = read("storage.contents", scope=scope, path=path)
    if now["more"]:
        most = f"{now['looked_through']:,}"
        raise changed_since(
            f"it holds more than {most} files and folders, too many to look through"
        )
    return Thing(at, {"id": f"{now['scope_id']} {path} {now['kind']}", "held": now["held"]})


def _stored_since(fact: str, left: Thing, now: Thing) -> str:
    was, now_is = left.facts.get(fact), now.facts.get(fact)
    if isinstance(was, Mapping) and isinstance(now_is, Mapping):
        return _what_is_new(was, now_is)
    return _changed(fact, left, now)


NAMED = 3  # paths that a refusal names of each kind


def _what_is_new(was: Mapping[str, Any], now: Mapping[str, Any]) -> str:
    """How what a place holds differs from what it held: `new in it: a.csv, b.csv; changed in it:
    c.csv`. A place that is one file holds itself."""
    if "" in was:
        return f"its {SAID['held']} was changed since"
    kinds = {
        "new in it": [path for path in now if path not in was],
        "changed in it": [path for path in now if path in was and was[path] != now[path]],
        "gone from it": [path for path in was if path not in now],
    }
    return "; ".join(f"{said}: {_first(paths)}" for said, paths in kinds.items() if paths)


def _first(paths: list[str]) -> str:
    shown = ", ".join(sorted(paths)[:NAMED])
    return shown if len(paths) <= NAMED else f"{shown} and {len(paths) - NAMED} more"


def _table(read: Read, at: str) -> Thing:
    """A lake table. Its mark is another once it was written to, or its note or contract changed."""
    now = read("dataset.show", table=at)
    return Thing(now["table"], {"id": now["artifact_id"], "held": now["mark"]})


def _pipeline(read: Read, at: str) -> Thing:
    now = read("pipeline.show", name=at)
    return Thing(now["name"], {key: now[key] for key in ("id", "name", "latest")})


def _template(read: Read, at: str) -> Thing:
    """A template of the level's own, by its artifact's name: `decision template`."""
    now = read("docs.template_show", template=at.rpartition(" ")[0])
    return Thing(at, {key: now[key] for key in ("id", "version")})


COPIED = {
    "query": _query, "pipeline": _pipeline, "preset": _preset, "template": _template,
}  # fmt: skip  # each found by its name


def _copy(read: Read, at: str) -> Thing:
    """What was copied from personal, whatever it is, by its id."""
    its = read("artifacts.get", id=at)
    find = COPIED.get(its["type"])
    now = _document(read, at) if find is None else find(read, its["name"])
    return Thing(at, now.facts, now.more)


def _gone(what: str) -> HandlerError:
    return HandlerError(ErrorCategory.NOT_FOUND, "THING_NOT_FOUND", f"{what} is gone", None)


# -- what takes each back --------------------------------------------------------------------------


def _by(operation: str, param: str) -> Callable[[Did], list[Call]]:
    """The one operation that does the opposite."""
    return lambda did: [(operation, {param: did.after().at})]


def _moved(params: Mapping[str, Any], report: Mapping[str, Any]) -> bool:
    """Whether a file was moved in: where it was, there is none to go on with."""
    return bool(report.get("moved")) or params.get("mode") == "move"


def _unadd(operation: str, param: str) -> Callable[[Did], list[Call] | None]:
    def calls(did: Did) -> list[Call] | None:
        if _moved(did.params, did.report) or not did.report.get("added", True):
            return None
        return [(operation, {param: did.after().at})]

    return calls


def _fields_of(thing: Thing) -> dict[str, str]:
    held = thing.facts.items()
    return {name.removeprefix("field "): v for name, v in held if name.startswith("field ")}


def _kind_back(did: Did) -> list[Call] | None:
    """The text it had, when that was made anew with the kind, as its template may say something
    else by now; the kind, then what its fields were that went with that. Those of the level's own
    template are kept by the kind, and are there again with it."""
    was = did.before()
    if was.more["kind"] != was.facts["kind"]:
        return None
    calls: list[Call] = []
    if did.report.get("new"):  # what it had is a version, also when it was typed
        before = did.report["version"] - 1
        calls.append(("docs.save", {"doc": was.at, "from_version": before}))
    calls.append(("docs.set_kind", {"doc": was.at, "kind": was.facts["kind"]}))
    held = {name: v for name, v in _fields_of(was).items() if name not in was.more["own"]}
    if lost := {name: v for name, v in held.items() if f"field {name}" in did.changed}:
        calls.append(("docs.set_fields", {"doc": was.at, "fields": lost}))
    return calls


def _fields_back(did: Did) -> list[Call]:
    names = [name.removeprefix("field ") for name in did.changed if name.startswith("field ")]
    was = _fields_of(did.before())
    fields = {name: was.get(name) or "" for name in names}
    return [("docs.set_fields", {"doc": did.after().at, "fields": fields, "earlier": True})]


def _version_back(did: Did) -> list[Call] | None:
    """The text of the version before it. A text that was typed is no change to go back through:
    the editor has its own undo, and every version is kept."""
    if did.params.get("from_version") is None or not did.report.get("new"):
        return None
    before = did.report["version"] - 1  # what was typed was kept as a version first
    return [("docs.save", {"doc": did.after().at, "from_version": before})]


def _sections_back(did: Did) -> list[Call] | None:
    """The text before they were put in, which the version before has whole."""
    if not did.report.get("changed"):
        return None
    before = did.report["version"] - 1
    return [("docs.save", {"doc": did.after().at, "from_version": before})]


def _title_back(operation: str, param: str) -> Callable[[Did], list[Call] | None]:
    """The title it had. Not of one that took its title over: under its old one it would leave
    the documents that showed the other with this one."""

    def calls(did: Did) -> list[Call] | None:
        if did.params.get("take_over") or not _is_title(did.before().facts["title"]):
            return None
        return [(operation, {param: did.after().at, "to": did.before().facts["title"]})]

    return calls


def _is_title(title: str) -> bool:
    """Whether this toft gives a thing that title."""
    try:
        checked_title(title, "to", "")
    except HandlerError:
        return False
    return True


def _source_back(did: Did) -> list[Call]:
    source = did.before().facts["source"] or ""
    return [("docs.library_set_source", {"file": did.after().at, "source": source})]


def _query_back(did: Did) -> list[Call]:
    """The revision that was the latest is it again, and one that the save made stays beside it. A
    new query is archived."""
    left = did.after()
    if did.was is None:
        return _put_away(did)
    was = did.was.facts
    given = {"name": left.at, "engine": was["engine"], "of": was["id"]}
    return [(REVISION, {**given, "rev": was["latest"], "after": left.facts["latest"]})]


REVISION = "query.save"  # its `rev` stands for the text of that revision (`Backs.calls`)


def _view_back(did: Did) -> list[Call] | None:
    """The view as it was: there, or not there; pinned, or not."""
    if did.was is None:
        return [(VIEWS, {"action": "delete", "name": did.after().at})]
    was, name = did.was.facts, (did.left or did.was).at
    calls: list[Call] = []
    if any(key != "pinned" for key in did.changed):
        if not did.was.more["valid"]:
            return None
        shows = {key: was[key] for key in ("filter", "columns", "sort")}
        calls.append((VIEWS, {"action": "save", "name": name, **shows}))
    if was["pinned"] != (did.left is not None and did.left.facts["pinned"]):
        calls.append((VIEWS, {"action": "pin" if was["pinned"] else "unpin", "name": name}))
    return calls


def _the_pin(did: Did) -> Mapping[str, Any] | None:
    """The one that the call pinned, took off or named, as it was before or is now. None when
    another process changed a second one at that moment."""
    if len(did.changed) != 1:
        return None
    (key,) = did.changed
    return did.before().more.get(key) or did.after().more[key]


def _of(pin: Mapping[str, Any]) -> dict[str, Any]:
    """The param that names it."""
    return {"id": pin["id"]} if pin["id"] else {"page": pin["page"]}


def _unpinned(did: Did) -> list[Call] | None:
    pin = _the_pin(did)
    return None if pin is None else [(VIEWS, {"action": "unpin", **_of(pin)})]


def _pinned_again(did: Did) -> list[Call] | None:
    """At its place and by its name. What is gone for good can't be pinned again."""
    pin = _the_pin(did)
    if pin is None or pin["gone"]:
        return None
    how = {"name": pin["own_name"], "place": pin["place"]}
    title = {"title": pin["title"]} if pin["page"] else {}
    return [(VIEWS, {"action": "pin", **_of(pin), **title, **how})]


def _pin_name_back(did: Did) -> list[Call] | None:
    pin = _the_pin(did)
    if pin is None:
        return None
    return [(VIEWS, {"action": "rename", **_of(pin), "name": pin["own_name"]})]


def _place_back(did: Did) -> list[Call] | None:
    if did.was is None:
        return None
    pin = did.was.more
    return [(VIEWS, {"action": "move", **_of(pin), "place": pin["place"]})]


def _pins_since(*_: Any) -> str:
    return "the pins were changed since"


def _visits_back(did: Did) -> list[Call]:
    return [("artifacts.visit_again", {"visits": list(did.before().more["visits"])})]


def _note_back(did: Did) -> list[Call]:
    was, left = did.before(), did.after()
    return [("dataset.annotate", {"table": left.at, "note": was.facts["note"],
                                  "was": left.facts["note"]})]  # fmt: skip


def _contract_back(did: Did) -> list[Call] | None:
    was, left = did.before(), did.after()
    given = {"table": left.at, "replaces": left.facts["contract"] or ""}
    if was.facts["unreadable"]:  # a later toft kept it
        return None
    if was.facts["contract"] is None:
        return [("dataset.contract", {**given, "clear": True})]
    rules = was.more["rules"]
    # one from before may have a rule that a new contract may not
    return [("dataset.contract", {**given, "rules": json.dumps(rules), "put_back": True})]


PUT_AWAY = "artifacts.set_status"


def _put_away(did: Did) -> list[Call]:
    return [(PUT_AWAY, {"id": did.after().facts["id"], "status": "archived"})]


def _preset_back(did: Did) -> list[Call] | None:
    """A new one is archived; one that took another call's place gives it back."""
    if did.was is None:
        return _put_away(did)
    if not did.was.more["valid"]:
        return None
    was = {key: did.was.facts[key] for key in ("name", "operation", "params")}
    description = did.was.facts["description"] or ""
    how = {"description": description, "if_exists": "overwrite"}
    return [("runs.preset_save", {**was, **how})]


def _made(did: Did) -> list[Call] | None:
    """The log of a day, or the notes of a meeting, when they were not there."""
    return [("docs.delete", {"doc": did.after().at})] if did.report.get("made") else None


def _to_trash(did: Did) -> list[Call]:
    """An entry that came back from the trash goes there again."""
    scope, _, path = did.after().at.partition(IN)
    return [("storage.trash", {"scope": scope} | ({"path": path} if path else {}))]


def _notebook_at(report: Mapping[str, Any]) -> str:
    """Where `pipeline.new` made a notebook: the notebook module's own scope."""
    return f"notebooks{IN}{report['notebook']}"


def _notebook_to_trash(did: Did) -> list[Call]:
    return [("notebook.trash", {"notebook": did.after().at.partition(IN)[2]})]


def _undropped(did: Did) -> list[Call]:
    return [("dataset.restore", {"trash_id": did.report["trash_id"]})]


def _colour_back(did: Did) -> list[Call] | None:
    """The colour it had, from the very tenant that got it: another may have had it all along."""
    was, left = did.before(), did.after()
    if was.more["colour"] not in TenantColour:
        return None
    fact = f"{HAVE}{was.more['colour']}"
    got = [name for name in left.facts.get(fact, ()) if name not in was.facts[fact]]
    given = {"name": left.at, "colour": was.more["colour"], "swap_with": next(iter(got), None)}
    return [("tenant.set_colour", given)]


def _name_back(did: Did) -> list[Call]:
    return [("query.rename", {"name": did.after().at, "to": did.before().at})]


def _all_pins(_: Mapping[str, Any]) -> str:
    return "the pins"


def _all_recent(_: Mapping[str, Any]) -> str:
    return "Recent"


VIEWS = "artifacts.views"  # a saved view; and each thing that it does to the pins and to Recent
BACKS: dict[str, Back] = {  # by the operation, or by what it does (`row_of`)
    "docs.new": Back(_document, _by("docs.delete", "doc"), says="id", whole=True),
    "docs.add": Back(_document, _unadd("docs.delete", "doc"), says="id", whole=True),
    "docs.daily": Back(_document, _made, says="id", whole=True),
    "docs.rename": Back(_document, _title_back("docs.rename", "doc"), "doc", "id"),
    "docs.set_kind": Back(_document, _kind_back, "doc", "id"),
    "docs.set_fields": Back(_document, _fields_back, "doc", "id"),
    "docs.archive": Back(_document, _by("docs.unarchive", "doc"), "doc", "id"),
    "docs.unarchive": Back(_document, _by("docs.archive", "doc"), "doc", "id"),
    "docs.delete": Back(_document, _by("docs.restore", "doc"), "doc", "id"),
    "docs.restore": Back(_document, _by("docs.delete", "doc"), "doc", "id", whole=True),
    "docs.add_sections": Back(_document, _sections_back, "doc", "id"),
    "docs.save": Back(_document, _version_back, "doc", "id", only="from_version"),
    "docs.library_add": Back(_file, _unadd("docs.library_delete", "file"), says="id", whole=True),
    "docs.library_put": Back(_file, _unadd("docs.library_delete", "file"), says="id", whole=True),
    "docs.library_rename": Back(_file, _title_back("docs.library_rename", "file"), "file", "id"),
    "docs.library_set_source": Back(_file, _source_back, "file", "id"),
    "docs.library_delete": Back(_file, _by("docs.library_restore", "file"), "file", "id"),
    "docs.library_restore": Back(
        _file, _by("docs.library_delete", "file"), "file", "id", whole=True
    ),
    "pipeline.new": Back(_stored, _notebook_to_trash, says=_notebook_at, whole=True),
    "schedule.notes": Back(_document, _made, says="document", whole=True),
    "query.rename": Back(_query, _name_back, "name", "name"),
    "query.save": Back(_query, _query_back, "name", "name"),
    VIEWS: Back(_view, _view_back, "name"),
    f"{VIEWS} pin": Back(_pins, _unpinned, _all_pins, since=_pins_since),
    f"{VIEWS} unpin": Back(_pins, _pinned_again, _all_pins, since=_pins_since),
    f"{VIEWS} rename": Back(_pins, _pin_name_back, _all_pins, since=_pins_since),
    f"{VIEWS} move": Back(_place, _place_back, _pin_in, _pin_in, since=_pins_since),
    f"{VIEWS} forget": Back(_recent, _visits_back, _all_recent, whatever=True),
    "dataset.annotate": Back(_note, _note_back, "table"),
    "dataset.contract": Back(_contract, _contract_back, "table", waits=True),
    "dataset.drop": Back(_table, _undropped, "table"),
    "dataset.restore": Back(_table, _by("dataset.drop", "table"), says="table", whole=True),
    "storage.restore": Back(_stored, _to_trash, says=_stored_at, whole=True, since=_stored_since),
    "runs.preset_save": Back(_preset, _preset_back, "name", "name"),
    "tenant.archive": Back(_tenant, _by("tenant.unarchive", "name"), "name"),
    "tenant.unarchive": Back(_tenant, _by("tenant.archive", "name"), "name"),
    "tenant.set_colour": Back(_colours, _colour_back, "name", since=_colours_since),
    "tenant.use_here": Back(_copy, _put_away, says="id", whole=True),
    "backup.create": Back(
        _backup, _by("backup.delete", "name"), says="name", whole=True, waits=True
    ),
}


def row_of(operation: str, params: Mapping[str, Any]) -> str:
    """Which of `BACKS` is for that call. `artifacts.views` is of a pin when it names a thing or a
    page, and of a saved view when it names neither."""
    action = params.get("action")
    is_of_no_view = action == "forget" or params.get("id") or params.get("page")
    return f"{operation} {action}" if operation == VIEWS and is_of_no_view else operation


# -- what the console keeps ------------------------------------------------------------------------


@dataclass
class Kept:
    """A run that the console made. `row`: which of `BACKS` it is. `did`: what its undo needs, if it
    has one here. `undoes`: the runs it took back, when it is an undo; `()` for what the console
    did by itself."""

    at: float
    level: str | None  # None: the tenants themselves
    operation: str
    row: str = ""
    did: Did | None = None
    undoes: tuple[str, ...] | None = None
    taken_back: bool = False

    @property
    def same(self) -> bool:
        """Whether it left the thing as it was."""
        return self.did is not None and not self.did.changed


class Backs:
    """What the console keeps of the changes it made, by their runs. `specs`: its modules, which say
    what a change is."""

    def __init__(
        self, specs: Sequence[ModuleSpec], now: Callable[[], float] = time.monotonic
    ) -> None:
        self._specs, self._now = specs, now
        self._lock = threading.Lock()
        self._kept: OrderedDict[str, Kept] = OrderedDict()

    def call(
        self,
        level: str | None,
        operation: str,
        params: Mapping[str, Any],
        read: Read,
        make: Callable[[], ExecutionResult],
        undoes: tuple[str, ...] | None = None,
    ) -> ExecutionResult:
        """Make a change (`make`), and keep what takes it back. The thing is read before and after
        it in the session that makes it. `undoes`: the runs that it takes back itself."""
        row = row_of(operation, params)
        back = BACKS.get(row)
        if back is not None and back.only is not None and params.get(back.only) is None:
            back = None
        was = _found(back.find, read, back.named(params)) if back is not None else None
        result = make()
        if result.status not in ENDED_WELL:
            return result
        kept = Kept(self._now(), level, operation, row, undoes=undoes)
        if back is not None and not isinstance(was, HandlerError):
            left = _found(back.find, read, back.named_after(params, result.report))
            # what was not found before nor after is not known to be as it was
            if not isinstance(left, HandlerError) and (was is not None or left is not None):
                how = {name: params[name] for name in HOW if name in params}
                said = {name: result.report[name] for name in SAYS if name in result.report}
                kept.did = Did(operation, how, said, was, left)
        if kept.did is not None or undoes is not None:
            self._keep(result.run_id, kept)
        return result

    def is_change(
        self, operation: str, params: Mapping[str, Any], report: Mapping[str, Any]
    ) -> bool:
        """Whether a call that ended well changed something, by what its module says of it."""
        return is_change(operation, params, report, self._specs)

    def change_of(
        self,
        level: str | None,
        operation: str,
        params: Mapping[str, Any],
        result: ExecutionResult,
    ) -> dict[str, Any] | None:
        """What a page is told of the change that a call made, for Ctrl+Z: its run, and whether
        something takes it back. None when it changed nothing."""
        report, run_id = result.report, result.run_id
        if result.status not in ENDED_WELL or not self.is_change(operation, params, report):
            return None
        kept = self.of(run_id)
        if kept is not None and (kept.same or kept.undoes is not None):
            return None
        in_trash = operation not in BACKS and report.get("trash_id")  # a restore's has one too
        back = bool(report.get("undo") or in_trash) or self.can(run_id)
        at = stamp(ages.now())
        return {
            "run_id": run_id, "level": level, "operation": operation, "at": at, "undoable": back,
        }  # fmt: skip

    def by_itself(self, level: str, run_id: str) -> None:
        """The console made this run and nobody asked for it: it is no change to go back through."""
        self._keep(run_id, Kept(self._now(), level, "", undoes=()))

    def _keep(self, run_id: str, kept: Kept) -> None:
        with self._lock:
            self._kept[run_id] = kept
        self.drop_old()

    def drop_old(self) -> None:
        """Nothing is left of what was kept for its hour, nor of more than `KEPT_MOST`: as one is
        kept, and with each request."""
        with self._lock:
            old = self._now() - KEPT_S
            while self._kept and (
                len(self._kept) > KEPT_MOST or next(iter(self._kept.values())).at < old
            ):
                self._kept.popitem(last=False)

    def of(self, run_id: str) -> Kept | None:
        """What is kept of the run, for its hour."""
        with self._lock:
            kept = self._kept.get(run_id)
        return kept if kept is not None and kept.at > self._now() - KEPT_S else None

    def can(self, run_id: str) -> bool:
        """Whether the console itself can take the run back, as long as nothing changed since."""
        kept = self.of(run_id)
        return kept is not None and not kept.taken_back and bool(self._calls(kept))

    def undone(self, run_id: str) -> bool:
        """Whether the console took the run back, whoever keeps what it replaced. An undo that was
        undone took nothing back in the end."""
        with self._lock:
            undos = [(by, one.undoes) for by, one in reversed(self._kept.items()) if one.undoes]
        gone: set[str] = set()
        for by, undoes in undos:
            if by not in gone:
                gone.update(undoes)
        return run_id in gone

    def took(self, run_id: str) -> Sequence[Call]:
        """What the console took the run back with; nothing when its module did."""
        kept = self.of(run_id)
        return self._calls(kept) if kept is not None else ()

    @staticmethod
    def _calls(kept: Kept) -> Sequence[Call]:
        if kept.did is None or kept.same:
            return ()
        return BACKS[kept.row].calls(kept.did) or ()

    def waits(self, run_id: str) -> bool:
        kept = self.of(run_id)
        return kept is not None and BACKS[kept.row].waits

    def calls(self, run_id: str, read: Read) -> list[Call]:
        """What takes the run back, once the thing still is as it left it: else CHANGED_SINCE."""
        kept = self.of(run_id)
        assert kept is not None and kept.did is not None, "asked of one that `can`"
        did, back = kept.did, BACKS[kept.row]
        now = _found(back.find, read, did.left.at if did.left else did.before().at)
        if isinstance(now, HandlerError):
            raise now
        refuse_changed(did, now, back)
        if back.whole and _is_shown_since(did, now, read):
            raise changed_since("a document shows it now")
        calls = self._calls(kept)
        if any(call == PUT_AWAY for call, _ in calls) and _is_typed_in(now, read):
            raise changed_since("an edit of it was typed since, and is not saved")
        return [_with_text(call, read) for call in calls]

    def taken_back(self, run_id: str, read: Read) -> None:
        """The run was taken back. The thing is now as the change before it had left it, so that
        one finds it as it left it, whatever the undo itself wrote anew (a version, a time)."""
        kept = self.of(run_id)
        if kept is None or (did := kept.did) is None:
            return
        kept.taken_back = True
        back = BACKS[kept.row]
        now = _found(back.find, read, (did.was or did.after()).at)
        if isinstance(now, HandlerError):
            return
        with self._lock:
            for one in self._kept.values():
                its = one.did
                if its is None or BACKS[one.row].find is not back.find or one is kept:
                    continue
                if _facts(its.left) == _facts(did.was) and _facts(did.was):
                    one.did = replace(its, left=now)


def refuse_changed(did: Did, now: Thing | None, back: Back) -> None:
    """CHANGED_SINCE once the thing is another one, or something later changed what the call
    left: anything of it, when it goes (`whole`)."""
    if back.whatever:
        return
    left, found = _facts(did.left), _facts(now)
    if left.get("id") != found.get("id") or bool(left) != bool(found):
        raise changed_since("another one has its name now, or it is gone" if left else
                            "there is one of its name again")  # fmt: skip
    names = {**left, **found} if back.whole else ["status", *did.changed]
    for name in names:
        if now is not None and left.get(name) != found.get(name):
            raise changed_since(back.since(name, did.after(), now))


def _is_shown_since(did: Did, now: Thing | None, read: Read) -> bool:
    """Whether a document shows the file that did not when it was left. The links of a text are
    those of its last version: what is written now may have it no more."""
    if now is None or did.left is None:
        return False
    used = set(now.more.get("shown_by", ())) - set(did.left.more.get("shown_by", ()))
    return any(_shows(read, doc, now.at) for doc in sorted(used))


def _shows(read: Read, doc: str, file: str) -> bool:
    text = read("docs.show", doc=doc)["text"] or ""
    links = list(dict.fromkeys(one.link for one in mentions_in(text) if one.shows))
    for some in batched(links, AT_ONCE):
        shown = read("docs.library_shown", doc=doc, links=list(some))["shown"]
        if any(one is not None and one["id"] == file for one in shown.values()):
            return True
    return False


def _is_typed_in(now: Thing | None, read: Read) -> bool:
    """Whether a query has an edit that is not saved: put away, it would go from under it."""
    if now is None or "draft" not in now.more:
        return False
    return read("query.typed", of=now.more["draft"])["sql"] is not None


def changed_since(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CHANGED_SINCE",
        f"it can't be undone any more: {why}",
        "Look at it, and change it as you want it now.",
    )


def _facts(thing: Thing | None) -> Mapping[str, Any]:
    return {} if thing is None else thing.facts


def _found(find: Callable[[Read, str], Thing], read: Read, at: Any) -> Thing | HandlerError | None:
    """The thing, None when there is none, or why it can't be read."""
    if not isinstance(at, str) or not at:
        return None
    try:
        return find(read, at)
    except HandlerError as exc:
        return None if exc.category == ErrorCategory.NOT_FOUND else exc


def _with_text(call: Call, read: Read) -> Call:
    """The call, with the text of the revision that its `rev` stands for."""
    operation, params = call
    if operation != REVISION:
        return call
    given = dict(params)
    given["sql"] = read("query.show", name=given["name"], rev=given.pop("rev"), brief=True)["sql"]
    return operation, given
