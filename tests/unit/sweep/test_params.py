"""What every operation says to params that are wrong, and does without those that are left out.

A child-only operation is left out: only a module calls it (`CHILD_ONLY`). A kit that is not ready
to be called from toft says so, and how to run it."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from toft.cli.flags import flag
from toft.cli.render import flagify, json_text
from toft.contracts import ExecutionResult
from toft.core.errors import HandlerError
from toft.core.params import FieldInfo, describe, problems_in, type_text
from toft.dispatch import OperationInfo
from toft.modules import MODULES
from toft.session import TenantCommands, operations

from .calls import shown
from .level import PLANTED

CALLED = [o for o in operations() if not o.child_only]
SHOWN = [(o, f) for o in shown() for f in describe(o.params_cls)]
UNKNOWN = "zqxzqx"
KIT_NOT_READY = "KIT_NOT_READY"

# what an operation that may change something does when it is called bare, or why it is refused
REFUSED = "it is refused: it needs one of several params"
NEW = "it makes a new one, and nothing goes"
OLD = "it takes away only what is old or unused by its settings, and says what"
BARE = {
    "artifacts.views": "it lists them",
    "backup.create": NEW,
    "backup.prune": "it asks first (S2), and keeps what the settings keep",
    "dataset.fetch_all": REFUSED,
    "dataset.fetch_many": REFUSED,
    "dataset.fetch_one": REFUSED,
    "day.seen": "it marks none: it is refused when some failed, and says so when none did",
    "day.week_finish": "it is refused while anything is left to decide, and day.undo takes it back",
    "docs.daily": NEW,
    "docs.daily_carry": "docs.undo takes it back for an hour",
    "docs.gc": OLD,
    "files.fetch_all": REFUSED,
    "files.fetch_many": REFUSED,
    "files.fetch_one": REFUSED,
    "inbox.capture": REFUSED,
    "lookups.list": "it lists them",
    "notebook.open": "it starts JupyterLab, which notebook.stop ends",
    "notebook.start": "it starts JupyterLab, which notebook.stop ends",
    "notebook.stop": "JupyterLab ends itself, and keeps what is saved",
    "pipeline.run": REFUSED,
    "runs.gc": "it takes away only runs of 90 days ago that nothing needs, and asks first",
    "runtimes.download": "it fetches packages for later",
    "runtimes.gc": OLD,
    "runtimes.list": "it lists them",
    "runtimes.plugins": "it lists them",
    "storage.gc": OLD,
    "storage.search": "it lists what there is",
    "toolkit.bundle": REFUSED,
    "toolkit.cache": "it says what the cache holds",
    "vault.import": REFUSED,
}
LOSES = {"overwrite", "replace", "delete", "merge", "move"}

NAMES_IT = "it is the name of what is made, or a new name"
SEARCHED = "words to look for, and no whole name"
SERVER = "only the server knows its names, and Tab asks no server"
WHOLE_ID = "a whole id that another answer gave, for a script"
NUMBERED = "a number, which another answer lists"
DOCUMENT = "it is no name: the whole of it is given"
LISTED = "the same operation without it lists them"
# the params of an operation that look as if they named a thing, and are not completed
NOT_COMPLETED = {
    "artifacts.counts.kind": LISTED, "artifacts.find.kind": LISTED,
    "artifacts.graph.kind": LISTED, "artifacts.search.kind": LISTED,
    "artifacts.counts.without_kind": LISTED, "artifacts.find.without_kind": LISTED,
    "artifacts.graph.without_kind": LISTED, "artifacts.search.without_kind": LISTED,
    "artifacts.get.name": "with a type, for a name that two types share: ID completes",
    "artifacts.counts.name": SEARCHED, "artifacts.find.name": SEARCHED,
    "db.load_columns.table": NUMBERED, "db.names.table": NUMBERED,
    "docs.diff.a": NUMBERED, "docs.diff.b": NUMBERED,
    "docs.draft.id": WHOLE_ID,
    "docs.library_add.source": "a free text", "docs.library_set_source.source": "a free text",
    "docs.library_rename.to": NAMES_IT, "docs.library_restore.as_": NAMES_IT,
    "docs.name_version.name": NAMES_IT, "docs.rename.to": NAMES_IT,
    "parcel.export.name": NAMES_IT,
    "parcel.take.names": "of what is in a file, which is opened with its password",
    "docs.restore.as_": NAMES_IT, "docs.save.name": NAMES_IT,
    "docs.start_project.name": NAMES_IT,
    "httpapi.download.path": SERVER, "httpapi.fetch_all.path": SERVER,
    "httpapi.fetch_many.path": SERVER, "httpapi.fetch_one.path": SERVER,
    "lookups.copy.to": NAMES_IT, "lookups.list.tag": LISTED,
    "lookups.set.tags": "a lookup's own tags, which lookups.list shows",
    "mail.download.query": SEARCHED, "mail.fetch_all.query": SEARCHED,
    "mail.fetch_many.query": SEARCHED, "mail.fetch_one.query": SEARCHED,
    "mail.list.query": SEARCHED,
    "pipeline.new.name": NAMES_IT, "pipeline.rename.to": NAMES_IT,
    "pipeline.run.document": DOCUMENT, "pipeline.save.document": DOCUMENT,
    "pipeline.run.id": WHOLE_ID,
    "query.diff.a": NUMBERED, "query.diff.b": NUMBERED, "query.draft.rev": NUMBERED,
    "query.draft.name": NAMES_IT, "query.rename.to": NAMES_IT,
    "query.fetch_all.rev": NUMBERED, "query.fetch_many.rev": NUMBERED,
    "query.fetch_one.rev": NUMBERED, "query.show.rev": NUMBERED,
    "dataset.write_query.rev": NUMBERED,
    "query.fetch_all.id": WHOLE_ID, "query.fetch_many.id": WHOLE_ID,
    "query.fetch_one.id": WHOLE_ID, "query.search.ids": WHOLE_ID,
    "runtimes.create.name": NAMES_IT,
    "storage.browse.name": SEARCHED, "storage.search.name": SEARCHED,
    "storage.create.scope": NAMES_IT, "storage.create.project": DOCUMENT,
    "storage.mark.kind": "it is always refused, with why", "storage.restore.as_": NAMES_IT,
    "tenant.create.name": NAMES_IT, "tenant.undo_settings.run_id": WHOLE_ID,
    "tenant.use_here.to": NAMES_IT,
    "toolkit.list.tag": LISTED, "toolkit.show.file": LISTED,
    "transfer.download.dir": SERVER, "transfer.download.name": SERVER,
    "transfer.fetch_all.dir": SERVER, "transfer.fetch_all.name": SERVER,
    "transfer.fetch_many.dir": SERVER, "transfer.fetch_many.name": SERVER,
    "transfer.fetch_one.dir": SERVER, "transfer.fetch_one.name": SERVER,
    "transfer.list.dir": SERVER, "transfer.list.name": SERVER,
    "vault.add.name": NAMES_IT, "vault.archive.id": WHOLE_ID,
    "vault.edit.settings": "the line has no platform; toft vault platforms names them",
    "work.initiative_create.name": NAMES_IT, "work.initiative_update.name": NAMES_IT,
    "work.initiatives.name": SEARCHED, "work.search.ids": WHOLE_ID,
}  # fmt: skip


@pytest.mark.parametrize("module", sorted({o.module for o in CALLED}))
def test_a_wrong_param_is_named_with_what_to_do(module, empty_place):
    ours = [o for o in CALLED if o.module == module]
    wrong: list[str] = []
    at = empty_place(next(o.name for o in shown() if o.module == module))
    with at.session() as s, TenantCommands() as commands:
        for o in ours:
            runs = s if o.needs_tenant else commands
            wrong += [f"{o.name}: {why}" for why in faults(o, runs.dispatch)]
    kept = [f for f in at.level.changed() if PLANTED.encode() in f.read_bytes()]
    assert not wrong, "\n".join(wrong)
    assert not kept


@pytest.mark.parametrize("operation", [o.name for o in shown()])
def test_a_typed_value_of_another_kind_is_told_with_a_flag_there_is(operation):
    """The hint says how to type it: a param that has no flag is the word itself."""
    info = next(o for o in shown() if o.name == operation)
    fields = describe(info.params_cls)
    flags = {flag(f) for f in fields}
    for f in fields:
        found = problems_in(info.params_cls, {f.name: "x: {"}, from_cli=True)
        hint = next((flagify(p.fix, fields) for p in found if p.field == f.name), "")
        named = {*re.findall(r"(?<![\w-])--[a-z][\w-]*", hint)}
        assert named <= flags, f"{f.name}: {hint}"


def faults(o: OperationInfo, dispatch: Callable[..., ExecutionResult]) -> Iterator[str]:
    try:
        fields = describe(o.params_cls)
    except HandlerError as unready:
        (told,) = dispatch(o.name).errors
        if not o.late or (told.code, unready.code) != (KIT_NOT_READY,) * 2 or not told.hint:
            yield f"{told.code}: {told.message} ({told.hint})"
        return
    names = {f.name for f in fields}

    def refused(said: str, hint: str, params: dict[str, Any]) -> Iterator[str]:
        result = dispatch(o.name, **params)
        if PLANTED in json_text(result.to_dict()):
            yield f"{list(params)} repeats what was typed"
        first = next(iter(result.errors), None)
        if first is None or first.code != "INVALID_PARAMS":
            yield f"{list(params)} is not refused as wrong params: {first}"
        elif said not in first.message or not first.hint or hint not in first.hint:
            yield f"{list(params)}: {first.message} ({first.hint})"

    yield from refused(UNKNOWN, "", {UNKNOWN: PLANTED})
    if needed := [f for f in fields if f.required]:
        yield from refused(needed[0].name, "", {})
    for f in fields:
        typo = f.name[:-1] + "q" if len(f.name) > 3 else f.name + "q"
        if typo not in names:
            yield from refused(typo, "Did you mean", {typo: PLANTED})
        yield from refused(f"`{f.name}`", "", {f.name: object()})


def may_change() -> set[str]:
    """The operations that a person runs and that don't promise to change nothing."""
    reads = {h.name for m in MODULES for h in m.handlers if h.reads_only}
    return {o.name for o in shown()} - reads


def test_what_is_left_out_loses_nothing():
    for o, f in SHOWN:
        assert f.default not in [value for value, _ in f.asks_first], f"{o.name}.{f.name}"
        if f.choices and not isinstance(f.default, (dict, list)):
            assert f.default not in LOSES, f"{o.name}.{f.name}"


def test_an_operation_called_bare_is_here_with_what_it_does():
    """One that ends in `.doctor` mends only when it is told to: its `repair` is no default."""
    bare = {o.name for o in shown() if not any(f.required for f in describe(o.params_cls))}
    assert BARE.keys() == {n for n in bare & may_change() if not n.endswith(".doctor")}
    repair = {o.name: f.default for o, f in SHOWN if f.name == "repair"}
    assert repair and not any(repair.values())


@pytest.mark.parametrize("operation", [o for o, why in BARE.items() if why is REFUSED])
def test_what_needs_one_of_several_says_which(operation, empty_place):
    at = empty_place(operation)
    refused = at.call(operation)
    assert refused.errors and refused.errors[0].hint
    made = [f for f in at.level.changed() if not f.name.endswith((".sqlite", "-wal", "-shm"))]
    assert not made


COMPLETED = {f.name for _, f in SHOWN if f.complete}  # the params that some operation completes
SOURCES = {name for m in MODULES for name in m.names}


def looks_like_a_name(f: FieldInfo) -> bool:
    """A text or a number called as one that is completed elsewhere, or as a kind of thing whose
    names a module lists."""
    if f.choices or f.secret or not re.search(r"\b(str|int)\b", type_text(f.type)):
        return False
    return f.name in COMPLETED or f.name in SOURCES or f.name.removesuffix("s") in SOURCES


def test_a_param_that_names_a_thing_is_completed_or_is_here_with_why():
    bare = {f"{o.name}.{f.name}" for o, f in SHOWN if not f.complete and looks_like_a_name(f)}
    assert NOT_COMPLETED.keys() == bare


def test_each_sql_text_can_come_from_stdin():
    """A shell changes the quotes of a long query: `--sql - < q.sql` changes nothing."""
    typed = [f for _, f in SHOWN if f.name == "sql" and f.type is not bool]
    assert len(typed) >= 10 and all(f.piped for f in typed)


def test_each_type_that_is_completed_has_names_to_offer():
    """`operation` is the command line's own (`toft.cli.complete`)."""
    assert {f.complete for _, f in SHOWN if f.complete} <= {*SOURCES, "operation"}


def test_every_param_says_what_it_is():
    assert not [f"{o.name}.{f.name}" for o, f in SHOWN if not f.help]
