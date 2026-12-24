"""What the owner writes, one class for each kind of it that is copied between a tenant and
personal: a document, a saved query, a saved pipeline, a preset, a project's source. Promote takes
them up to personal, and Use here (`toft.tenants.using`) takes personal's down to a tenant, but for
a project.

Each says how a thing is read (`read`: its texts, part by part, and what a copy leaves behind),
what a changed text of a part makes of the copy (`checked`), and which of the other level's own
operations make the copy (`calls`), which say themselves what they refuse. All of it is by dispatch:
nothing here opens a catalog.

**The way down** (`read(..., down=True)`) is the same copy but for what a name in it means. A
document's links stay links to personal's things, which a tenant reads. What a pipeline or a preset
names is the tenant's own from then on, so `personal:` goes from before it.

The run of each reading stays in the tenant's history as a part of the promote, so that says which
things it was about, by their ids and names.

**A part is a text the scan reads and the owner may edit.** Everything of a thing that reaches
personal is in one, but for what toft itself wrote: a kind, an engine, an operation's name. So
what was scanned is what is copied."""

from __future__ import annotations

import contextlib
import json
import re
import tomllib
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

from toft.core.descriptions import checked_tags, description
from toft.core.errors import HandlerError
from toft.core.names import name_problem, same_name_key
from toft.core.params import describe
from toft.core.personal import PREFIX, own_part, personal_part
from toft.dispatch import HandlerContext
from toft.dispatch.asking import operation_named
from toft.tenants.links import linked_back, links_of, unlinked
from toft.tenants.notebooks import without_outputs
from toft.tenants.rewritten import Place

ABOUT = "about"  # the part with a thing's tags and what it is for
CHECKLIST = "checklist"  # a design's part with the lines that were added to its review checklist
PYPROJECT = "pyproject.toml"
FILES = "file names"  # a project's part with the path of each file, one a line
OWN_PARTS = frozenset({ABOUT, FILES})

# where a bare word is a variable, not text: a credential there is in quotes
_CODE = frozenset(
    ("bash", "bat", "c", "cmd", "cpp", "cs", "go", "h", "hpp", "ipynb", "java", "jl", "js", "jsx")
    + ("kt", "lua", "m", "php", "pl", "plsql", "ps1", "psm1", "py", "pyi", "pyx", "r", "rb", "rs")
    + ("scala", "sh", "sql", "swift", "tcl", "ts", "tsx", "vb", "vue", "zsh")
)


class NotACopy(ValueError):
    """A changed text makes no copy: why, in words for the owner that hold none of the text."""


@dataclass(frozen=True)
class Part:
    """One text of a thing. `code`: a bare word in it is a variable. `own` gives the places in it
    that toft wrote (a field's name): nobody can change them, so the scan passes them by."""

    text: str
    code: bool = False
    own: Callable[[str], Iterable[Place]] | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Named:
    """Something a thing names that is not copied with it: `lake_table` `raw.orders`."""

    type: str
    name: str


@dataclass(frozen=True, kw_only=True)
class Thing:
    """Something the owner wrote, as its level has it now. `revision`: the one that was read, as
    `Kind.newest` names it."""

    id: str
    type: str
    kind: str | None  # a document's
    name: str
    revision: str = ""
    parts: Mapping[str, Part]
    held: Mapping[str, Any] = field(default_factory=dict)  # what toft wrote of it, for the copy
    notes: tuple[str, ...] = ()  # what the copy leaves behind


type Texts = Mapping[str, str]  # a copy's texts, by part
type Names = Collection[tuple[str, str]]  # of the copies: each one's type, and `same_name_key`


@dataclass(frozen=True, kw_only=True)
class Call:
    """One of personal's operations for a copy. The first of a copy's makes it, and its report has
    the copy's `id`; each other one is about it, and takes that id as its param `about`. `by_hand`:
    what to type after `toft` when it failed, with the copy's `{id}`."""

    operation: str
    params: Mapping[str, Any]
    value: Any = None
    about: str = "id"
    by_hand: str = "artifacts get {id}"


class Kind:
    """A kind of thing. `type` is its artifact type, `many` what several are called, and `makes`
    the operation that makes one."""

    type: ClassVar[str]
    many: ClassVar[str]
    makes: ClassVar[str]
    last: ClassVar[bool] = False  # copied after the others, as `makes` looks for what it names

    def read(
        self, context: HandlerContext, line: Mapping[str, Any], *, down: bool = False
    ) -> Thing:
        """The thing that `line` of `artifacts.find` tells of, for a copy in personal, or with
        `down` one of personal's for a copy in a tenant."""
        raise NotImplementedError

    def newest(self, context: HandlerContext, line: Mapping[str, Any]) -> str:
        """The newest revision of the thing, by a read that leaves no run: a number, or of what
        keeps none the time it was saved."""
        raise NotImplementedError

    def checked(self, thing: Thing, texts: Texts) -> None:
        """Refuse texts that make no copy (`NotACopy`)."""
        _about(texts.get(ABOUT, ""))

    def names(self, context: HandlerContext, thing: Thing, texts: Texts) -> Iterable[Named]:
        """What the copy names of its tenant's, and does not bring along."""
        return ()

    def links(self, texts: Texts) -> list[str]:
        """The `[[names]]` in the copy, which personal reads as its own."""
        return []

    def calls(self, thing: Thing, name: str, texts: Texts) -> list[Call]:
        """What makes the copy, called `name`: `makes` first."""
        raise NotImplementedError

    def asked(self, thing: Thing, name: str, texts: Texts, come: Names) -> Call:
        """What personal is asked of the copy before there is any: the call that makes it, but for
        what it names of the other copies (`come`), which personal doesn't have yet."""
        return self.calls(thing, name, texts)[0]


class Document(Kind):
    type, many, makes = "document", "documents", "docs.new"

    def newest(self, context: HandlerContext, line: Mapping[str, Any]) -> str:
        return str(context.read("docs.show", doc=line["id"]).report["latest"])

    def read(
        self, context: HandlerContext, line: Mapping[str, Any], *, down: bool = False
    ) -> Thing:
        shown = context.dispatch("docs.show", doc=line["id"]).report
        notes = []
        if shown["draft"]:
            notes.append(f"What was typed since version {shown['latest']} is not saved, and stays.")
            shown = context.read("docs.show", doc=line["id"], from_version=shown["latest"]).report
        fields = {}
        if shown["fields"]:
            kinds = context.read("docs.kinds").report["kinds"]
            usual = next((k["fields"] for k in kinds if k["name"] == shown["kind"]), [])
            usual = {one["name"]: one["default"] for one in usual}
            fields = {k: v for k, v in shown["fields"].items() if usual.get(k) != v}
        held: dict[str, Any] = {"fields": fields}
        parts = {}
        if shown["kind"] == "design":
            design = _design(context, line["id"])
            held |= {"template": design.template, "checklist": design.templates}
            parts = {CHECKLIST: Part(design.own)} if design.own else {}
            notes += design.notes
        text, of_links = _linked_down(shown["text"]) if down else _linked_up(shown["text"])
        notes += of_links
        return Thing(
            id=line["id"],
            type=self.type,
            kind=shown["kind"],
            name=own_part(line["name"]),
            revision=str(shown["latest"]),
            parts={"text": Part(text), **parts, **_about_part(line)},
            held=held,
            notes=tuple(notes),
        )

    def calls(self, thing: Thing, name: str, texts: Texts) -> list[Call]:
        tags, said = _about(texts.get(ABOUT, ""))
        new = {
            "title": name,
            "kind": thing.kind,
            "text": texts["text"],
            "tags": tags or None,
            "description": said,
        }
        if "template" in thing.held:
            lines = thing.held["checklist"] + texts.get(CHECKLIST, "")
            new |= {"template": thing.held["template"], "checklist": lines}
        made, fields = Call(operation=self.makes, params=new), thing.held["fields"]
        if not fields:
            return [made]
        return [made, Call(operation="docs.set_fields", params={"fields": fields}, about="doc")]

    def links(self, texts: Texts) -> list[str]:
        return links_of(texts.get("text", ""))


class Query(Kind):
    type, many, makes = "query", "queries", "query.save"

    def newest(self, context: HandlerContext, line: Mapping[str, Any]) -> str:
        return str(context.read("query.show", name=line["name"], limit=1).report["latest"])

    def read(
        self, context: HandlerContext, line: Mapping[str, Any], *, down: bool = False
    ) -> Thing:
        shown = context.dispatch("query.show", name=line["name"], limit=1)
        report = shown.report
        if report["sql"] is None:  # its file was changed by hand: the warning says so
            raise NotACopy(shown.warnings[0].message)
        return Thing(
            id=line["id"],
            type=self.type,
            kind=None,
            name=own_part(line["name"]),
            revision=str(report["rev"]),
            parts={"SQL": Part(report["sql"], code=True), **_about_part(line)},
            held={"engine": report["engine"]},
        )

    def calls(self, thing: Thing, name: str, texts: Texts) -> list[Call]:
        tags, said = _about(texts.get(ABOUT, ""))
        new = {
            "name": name,
            "sql": texts["SQL"],
            "engine": thing.held["engine"],
            "description": said,
            "after": 0,  # only as a new one
        }
        return [Call(operation=self.makes, params=new), *_tagged(tags)]


class Pipeline(Kind):
    type, many, makes = "pipeline", "pipelines", "pipeline.save"
    last = True

    def newest(self, context: HandlerContext, line: Mapping[str, Any]) -> str:
        return str(context.read("pipeline.load", name=line["name"]).report["latest"])

    def read(
        self, context: HandlerContext, line: Mapping[str, Any], *, down: bool = False
    ) -> Thing:
        loaded = context.dispatch("pipeline.load", name=line["name"]).report
        document = dict(loaded["document"])
        del document["name"]  # the copy's own
        for args in _step_args(document):
            if SAVED_QUERY in args:  # which revision it runs is the copy's level to say, of its own
                for pin in _PINS:
                    args.pop(pin, None)
            if down:
                args |= {arg: _own(args[arg]) for arg in _STEP_NAMES if arg in args}
        steps = as_json(document)
        return Thing(
            id=line["id"],
            type=self.type,
            kind=None,
            name=own_part(line["name"]),
            revision=str(loaded["rev"]),
            parts={
                "steps": Part(_own_lookups(steps) if down else steps, own=_pipeline_words),
                **_about_part(line),
            },
        )

    def checked(self, thing: Thing, texts: Texts) -> None:
        super().checked(thing, texts)
        if "name" in _json_object(texts["steps"], "steps"):
            raise NotACopy("Its name is not one of the steps' fields: give it as the copy's name.")

    def names(self, context: HandlerContext, thing: Thing, texts: Texts) -> Iterable[Named]:
        document = _json_object(texts["steps"], "steps")
        named = (
            Named(type_, args[arg])
            for arg, type_ in _STEP_NAMES.items()
            for args in _step_args(document)
            if isinstance(args.get(arg), str) and args[arg]
        )
        return dict.fromkeys((*named, *_lookups(texts["steps"])))

    def asked(self, thing: Thing, name: str, texts: Texts, come: Names) -> Call:
        call = super().asked(thing, name, texts, come)
        for args in _step_args(call.params["document"]):
            query = args.get(SAVED_QUERY)
            if isinstance(query, str) and ("query", same_name_key(query)) in come:
                del args[SAVED_QUERY]
                args["query"] = "SELECT 1"
        return call

    def calls(self, thing: Thing, name: str, texts: Texts) -> list[Call]:
        tags, said = _about(texts.get(ABOUT, ""))
        document = {**_json_object(texts["steps"], "steps"), "name": name}
        new = {"document": document, "if_exists": "fail"}
        told = [Call(operation="artifacts.describe", params={"text": said})] if said else []
        return [Call(operation=self.makes, params=new), *told, *_tagged(tags)]


class Preset(Kind):
    type, many, makes = "preset", "presets", "runs.preset_save"

    def newest(self, context: HandlerContext, line: Mapping[str, Any]) -> str:
        return str(context.read("runs.preset_show", name=line["name"]).report["saved_at"])

    def read(
        self, context: HandlerContext, line: Mapping[str, Any], *, down: bool = False
    ) -> Thing:
        shown = context.read("runs.preset_show", name=line["name"])
        params, operation = shown.report["params"], shown.report["operation"]
        if params is None:  # its save stopped halfway: the warning says so
            raise NotACopy(shown.warnings[0].message)
        if down:
            params = {**params, **_own_params(context, operation, params)}
        kept = as_json(params)
        return Thing(
            id=line["id"],
            type=self.type,
            kind=None,
            name=own_part(line["name"]),
            revision=str(shown.report["saved_at"]),
            parts={
                "params": Part(_own_lookups(kept) if down else kept, own=_param_names),
                **_about_part(line),
            },
            held={"operation": operation},
        )

    def checked(self, thing: Thing, texts: Texts) -> None:
        super().checked(thing, texts)
        _json_object(texts["params"], "params")

    def names(self, context: HandlerContext, thing: Thing, texts: Texts) -> Iterable[Named]:
        params = _json_object(texts["params"], "params")
        return [*_named_by(context, thing.held["operation"], params), *_lookups(texts["params"])]

    def calls(self, thing: Thing, name: str, texts: Texts) -> list[Call]:
        tags, said = _about(texts.get(ABOUT, ""))
        new = {
            "name": name,
            "operation": thing.held["operation"],
            "params": _json_object(texts["params"], "params"),
            "description": said,
        }
        return [Call(operation=self.makes, params=new), *_tagged(tags)]


class Project(Kind):
    type, many, makes = "project", "projects", "storage.create"

    def read(
        self, context: HandlerContext, line: Mapping[str, Any], *, down: bool = False
    ) -> Thing:
        assert not down  # a project's source is not taken back: its files are read where they are
        read = context.dispatch("storage.source", scope=line["name"])
        level = context.read("storage.show", scope=line["name"]).report["classification"]
        files, stripped = {}, 0
        left = [(one["path"], one["why"]) for one in read.report["left_out"]]
        for path, text in read.value.items():
            if path.casefold().endswith(".ipynb"):
                clean = without_outputs(text)
                if clean is None:
                    left.append((path, "no notebook that can be read, so its outputs can't go"))
                    continue
                stripped += clean != text
                text = clean
            files[path] = text
        return Thing(
            id=line["id"],
            type=self.type,
            kind=None,
            name=line["name"],
            parts={
                **{_part_of(path): Part(text, _is_code(path)) for path, text in files.items()},
                FILES: Part("".join(f"{path}\n" for path in files)),
                **_about_part(line),
            },
            held={"paths": tuple(files), "classification": level},
            notes=tuple(_stays(left, read.report, stripped)),
        )

    def checked(self, thing: Thing, texts: Texts) -> None:
        super().checked(thing, texts)
        _paths(thing, texts)

    def names(self, context: HandlerContext, thing: Thing, texts: Texts) -> Iterable[Named]:
        return _secrets(texts.get(PYPROJECT, ""))

    def calls(self, thing: Thing, name: str, texts: Texts) -> list[Call]:
        tags, said = _about(texts.get(ABOUT, ""))
        files = {
            new: texts[_part_of(old)]
            for old, new in zip(thing.held["paths"], _paths(thing, texts), strict=True)
        }
        new = {
            "scope": name,
            "kind": "project",
            "purpose": said,
            "classification": thing.held["classification"],
        }
        return [Call(operation=self.makes, params=new, value=files), *_tagged(tags)]


KINDS: Mapping[str, Kind] = {
    kind.type: kind for kind in (Document(), Query(), Pipeline(), Preset(), Project())
}


def counted(number: int, one: str, many: str | None = None) -> str:
    """`1 link`, `2 links`."""
    return f"{number:,} {one if number == 1 else many or one + 's'}"


def linked_note(context: HandlerContext, id_: str) -> str | None:
    """What the artifact `id_` is linked with, either way, by type: a document's tasks, say. No link
    is copied, and what is at its other end only when it was picked too."""
    links = context.read("artifacts.related", id=id_).report["links"]
    if personal_part(id_) is not None:  # one of personal's, which the tenant's copies link to
        links = [one for one in links if personal_part(one["id"]) is not None]
    # a link a text's module wrote is one of the text's own `[[names]]`, which `Unlinked` tells of
    links = [one for one in links if one["type"] != "mentions" or one["written_by"] == "owner"]
    others = {(one["end_type"], one["id"]) for one in links if one["end_type"] != "-"}
    if not others:
        return None
    said = ", ".join(
        counted(n, type_.replace("_", " "), KINDS[type_].many if type_ in KINDS else None)
        for type_, n in sorted(Counter(type_ for type_, _ in others).items())
    )
    return f"It is linked with {said}. No link is copied, and nothing linked comes along by itself."


# -- a document's links ----------------------------------------------------------------------------


def _linked_up(text: str) -> tuple[str, list[str]]:
    """A tenant's text for personal, and what is to be said of its links."""
    own, notes = unlinked(text), []
    if own.links:
        notes.append(
            f"{counted(own.links, 'link')} to the tenant's own things "
            f"{'becomes' if own.links == 1 else 'become'} plain text. Links to personal's stay."
        )
    if own.shown:
        notes.append(
            f"It shows {counted(own.shown, 'thing')} of the tenant's, which "
            f"{'stays' if own.shown == 1 else 'stay'}: the name is left in the text."
        )
    return own.text, notes


def _linked_down(text: str) -> tuple[str, list[str]]:
    """Personal's text for a tenant, and what is to be said of its links."""
    own, links = linked_back(text)
    if not links:
        return own, []
    said = f"{counted(links, 'link')} in it {'goes' if links == 1 else 'go'}"
    return own, [f"{said} to personal's own things, as in the original."]


# -- a design's review checklist -----------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class _Design:
    """What a design has beside its text, for a copy: its template, that one's lines with their
    ticks, and every other line, both as `docs.new` takes a checklist."""

    template: str
    templates: str
    own: str
    notes: tuple[str, ...]


def _design(context: HandlerContext, id_: str) -> _Design:
    shown = context.read("docs.design_show", doc=id_).report
    templates = context.read("docs.templates").report["templates"]
    template = next(one for one in templates if one["name"] == shown["template"])
    # toft wrote these lines. Any other goes into a part, to be scanned: also one of a template
    # as an older toft had it
    known = {(one["topic"], one["text"]) for one in template["checklist"]}
    its = [one for one in shown["checklist"] if (one["topic"], one["text"]) in known]
    others = [one for one in shown["checklist"] if (one["topic"], one["text"]) not in known]
    baseline = (
        f"Its template, its ticks and its own checklist lines come along. Its baseline, version "
        f"{shown['baseline']}, stays: only the last version of a document is copied.",
    )
    return _Design(
        template=template["name"],
        templates=_task_list(its),
        own=_task_list(others),
        notes=baseline if shown["baseline"] is not None else (),
    )


def _task_list(lines: Iterable[Mapping[str, Any]]) -> str:
    """Lines of a checklist as a task list, those of a topic under its heading."""
    out, topic = [], None
    for one in lines:
        if one["topic"] != topic:
            topic = one["topic"]
            out.append(f"## {topic}\n")
        out.append(f"- [{'x' if one['ticked_at'] else ' '}] {one['text']}\n")
    return "".join(out)


# -- tags, and what a thing is for ---------------------------------------------------------------

_TAGS = "tags:"


def _about_part(line: Mapping[str, Any]) -> dict[str, Part]:
    """The part with the tags and the description of the artifact, when it has any."""
    said, tags = line["description"] or "", line["tags"] or ""
    if not said and not tags:
        return {}
    if not tags and not said.casefold().startswith(_TAGS):
        return {ABOUT: Part(said)}
    return {ABOUT: Part(f"{_TAGS} {tags}\n{said}", own=lambda _: [(0, len(_TAGS))])}


def _about(text: str) -> tuple[list[str], str | None]:
    """The tags and the description a text of that part says."""
    first, _, rest = text.partition("\n")
    tags: list[str] = []
    if first.casefold().startswith(_TAGS):
        tags = [tag for tag in first[len(_TAGS) :].split(",") if tag.strip()]
        text = rest
    try:
        return checked_tags(tags) if tags else [], description(text)
    except HandlerError as exc:  # its hint is for a command
        raise NotACopy(f"In `{ABOUT}`, {exc.message}.") from None


def _tagged(tags: list[str]) -> list[Call]:
    return [Call(operation="artifacts.tag", params={"tags": tags})] if tags else []


# -- a pipeline's document, and a preset's params ------------------------------------------------

_TOP = ("schema_version", "description", "vars", "steps", "runtime")
_STEP = ("id", "op", "inputs", "args")
# the field at the start of a line of `as_json`, by how far the line is indented
_FIELD = re.compile(r'^(?P<in>(?:  )+)"(?P<name>[^"\\\n]*)"(?=: )', re.MULTILINE)
_VALUE = re.compile(r': "([^"\\\n]*)"')


def as_json(value: Any) -> str:
    """JSON as the owner reads and edits it: one field a line."""
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def _json_object(text: str, part: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except (ValueError, RecursionError) as exc:
        where = f", at line {exc.lineno}" if isinstance(exc, json.JSONDecodeError) else ""
        raise NotACopy(f"Its {part} are no JSON any more{where}.") from None
    if not isinstance(value, dict):
        raise NotACopy(f"Its {part} are no JSON object any more.")
    return value


def _pipeline_words(text: str) -> Iterator[Place]:
    """What toft wrote in a pipeline's document: its fields, a step's, an op's args, the ops."""
    for m in _FIELD.finditer(text):
        depth, name = len(m["in"]) // 2, m["name"]
        if (depth == 1 and name in _TOP) or (depth == 3 and name in _STEP) or depth == 4:
            yield m.span("name")
        if depth == 3 and name == "op" and (op := _VALUE.match(text, m.end())):
            yield op.span(1)


def _param_names(text: str) -> Iterator[Place]:
    """The names of an operation's params."""
    for m in _FIELD.finditer(text):
        if len(m["in"]) == 2:
            yield m.span("name")


SAVED_QUERY = "saved_query"
_PINS = ("rev", "sha256")  # what a save writes beside it
# the args of a pipeline's step that name something, whatever its op
_STEP_NAMES = {
    "table": "lake_table",
    "scope": "scope",
    "profile": "profile",
    SAVED_QUERY: "query",
}
_LOOKUP = re.compile(r"\{\{\s*lookup:([^{}]*)\}\}")  # in what an API is asked
_ITS_LOOKUP = re.compile(rf"(\{{\{{\s*lookup:\s*){PREFIX}")


def _own(value: Any) -> Any:
    """What names something of personal's, or a list of such names, as the level's own."""
    if isinstance(value, list):
        return [_own(one) for one in value]
    return own_part(value) if isinstance(value, str) else value


def _own_lookups(text: str) -> str:
    return _ITS_LOOKUP.sub(r"\1", text)


def _step_args(document: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    """The args of each step of a pipeline's document, to read or to change."""
    steps = document.get("steps")
    for step in steps if isinstance(steps, list) else ():
        args = step.get("args") if isinstance(step, dict) else None
        if isinstance(args, dict):
            yield args


def _lookups(text: str) -> Iterator[Named]:
    return (Named("lookup", name) for m in _LOOKUP.finditer(text) if (name := m[1].strip()))


# what a param completes, of those that name something a copy does not bring along
_COMPLETES = frozenset(
    {"profile", "query", "pipeline", "preset", "lake_table", "lake", "scope", "project"}
    | {"lookup", "document", "artifact", "kit"}
)


def _named_by(context: HandlerContext, operation: str, params: Mapping[str, Any]) -> list[Named]:
    """What a call's params name: its profile, its query, a scope it writes to."""
    try:
        info = operation_named(context, operation)
    except HandlerError:  # a plugin's that is gone: preset_show warned of it
        return []
    found: dict[Named, None] = {}
    for one in describe(info.params_cls):
        value = params.get(one.name)
        if one.complete in _COMPLETES:
            for name in value if isinstance(value, list) else [value]:
                if isinstance(name, str) and name:
                    found.setdefault(Named(one.complete, name))
    return list(found)


def _own_params(
    context: HandlerContext, operation: str, params: Mapping[str, Any]
) -> dict[str, Any]:
    """Those of a call's params that name something, as the level's own."""
    try:
        info = operation_named(context, operation)
    except HandlerError:  # a plugin's that is gone: its preset can't be saved again
        return {}
    named = [one.name for one in describe(info.params_cls) if one.complete in _COMPLETES]
    return {name: _own(params[name]) for name in named if name in params}


# -- a project's files --------------------------------------------------------------------------


def _part_of(path: str) -> str:
    """The part a file is; one called like a part of toft's own is told apart."""
    return f"./{path}" if path in OWN_PARTS else path


def _secrets(pyproject: str) -> Iterator[Named]:
    """The vault profiles a project's `[tool.toft.secrets]` names."""
    here: Any = {}
    with contextlib.suppress(tomllib.TOMLDecodeError):  # a table of what can't be read
        here = tomllib.loads(pyproject)
    for table in ("tool", "toft", "secrets"):
        here = here.get(table) if isinstance(here, dict) else None
    named = here.values() if isinstance(here, dict) else ()
    for profile in dict.fromkeys(one for one in named if isinstance(one, str)):
        yield Named("profile", profile)


def _is_code(path: str) -> bool:
    return path.rpartition(".")[2].casefold() in _CODE


def _paths(thing: Thing, texts: Texts) -> list[str]:
    """The path of each file in the copy, in the order of the originals'."""
    paths = texts[FILES].splitlines()
    if len(paths) != len(thing.held["paths"]):
        raise NotACopy(
            f"The {FILES} have to be {len(thing.held['paths'])}, one a line in the same order: "
            f"there are {len(paths)}."
        )
    keys: dict[str, int] = {}
    for n, path in enumerate(paths, start=1):
        parts = path.split("/")
        if why := next(filter(None, map(name_problem, parts)), None):
            raise NotACopy(f"The path in line {n} of the {FILES} has a name that {why}.")
        if any(part.casefold() == ".git" for part in parts):
            raise NotACopy(f"The path in line {n} of the {FILES} lies in a `.git` folder.")
        if (first := keys.setdefault(same_name_key(path), n)) != n:
            raise NotACopy(f"Lines {first} and {n} of the {FILES} name one file.")
    for path in paths:
        while path := path.rpartition("/")[0]:
            if (n := keys.get(same_name_key(path))) is not None:
                raise NotACopy(f"The file in line {n} of the {FILES} is where a folder is.")
    return paths


SHOWN_LEFT = 20  # files a note names


def _stays(left: list[tuple[str, str]], report: Mapping[str, Any], stripped: int) -> Iterator[str]:
    yield "Its git history stays: the copy starts with one commit."
    if programs := report["executable"]:
        more = f" and {len(programs) - SHOWN_LEFT:,} more" if len(programs) > SHOWN_LEFT else ""
        yield (
            f"git marks {', '.join(programs[:SHOWN_LEFT])}{more} as executable, and not the copy: "
            "mark it there again (git add --chmod=+x)."
        )
    if uncommitted := report["uncommitted"]:
        yield (
            f"{counted(uncommitted, 'file has', 'files have')} changes that are not committed: "
            "the last commit is what is copied."
        )
    if stripped:
        yield f"What {counted(stripped, 'notebook')} put out stays: the cells go along."
    for path, why in left[:SHOWN_LEFT]:
        yield f"{path} stays: {why}."
    if len(left) > SHOWN_LEFT:
        yield f"{counted(len(left) - SHOWN_LEFT, 'more file')} of that sort stay."
