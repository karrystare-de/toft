"""Whatever an operation takes the name of: Tab offers the names there are, a name that nothing
has is refused with what to do about it and the exit code of what isn't there, and one with a letter
too many gets the name that is meant."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import groupby
from typing import Any

import pytest

from toft.cli.complete import LazyRunner, NameFinder
from toft.cli.render import exit_code
from toft.contracts import ExecutionResult
from toft.core.ids import is_id
from toft.core.params import FieldInfo, describe, list_type, type_text
from toft.dispatch import OperationInfo
from toft.modules import MODULES
from toft.session import TenantCommands, operations

from .calls import CALLS, VALUES, call_of, fill, needs_more, shown
from .level import Place
from .test_params import may_change

# the params whose names nothing has here, so that Tab offers none, and where that is tested
NOTHING_TO_OFFER = {
    "docs.start_project.bring": "the design uses nothing of personal: docs' test_start_project.py",
    "pipeline.new.file": "it goes with a scope: pipeline's test_new.py",
    "pipeline.run.vars": "the pipeline has no variable: pipeline's test_vars.py",
    "storage.context.bring": "the project uses nothing of personal: storage's test_context.py",
    "storage.context.take_out": "the same",
}
NOTHING_HAS = "zqxzq"
MAKES = "it makes what it names, when nothing has the name"
FILTERS = "a filter, that nothing passes"
GONE = "a tag that it does not have is gone already"
FREE = "a path that is not there yet"
ACCEPTS = (MAKES, FILTERS, GONE, FREE)
# the params where a letter too many is no mistake, or one that is told another way
NOT_CLOSE = {
    "artifacts.counts.tags": FILTERS, "artifacts.find.tags": FILTERS,
    "artifacts.graph.kinds": FILTERS, "artifacts.graph.tags": FILTERS,
    "artifacts.search.tags": FILTERS, "vault.list.tag": FILTERS, "docs.library_list.tags": FILTERS,
    "docs.list.tags": FILTERS, "docs.search.tags": FILTERS, 
    "artifacts.untag.tags": GONE,
    "artifacts.untag_many.tags": GONE,
    "artifacts.tag.tags": MAKES, "artifacts.tag_many.tags": MAKES, "docs.add.tags": MAKES,
    "docs.library_add.tags": MAKES, "docs.new.tags": MAKES, "inbox.sort.tags": MAKES,
    "work.add.tags": MAKES, "work.create.tags": MAKES, "dataset.write.table": MAKES,
    "pipeline.new.table": MAKES, "lookups.set.name": MAKES,
    "query.save.name": MAKES, "runs.preset_save.name": MAKES, "vault.add.tag": MAKES,
    "vault.edit.tag": MAKES, "storage.copy_in.path": MAKES, "storage.mkdir.path": MAKES,
    "storage.write_file.path": MAKES, "storage.path.relative": FREE,
    "docs.design_list.project": "the projects that implement a design are listed in its place",
    "files.unpack.name": "its ending is refused first",
    "runtimes.uninstall.features": "what the runtime has is listed in its place",
    "runtimes.uninstall.kit": "the same",
    "work.initiative_link.things": "how to find it is said in its place",
    "work.initiative_unlink.things": "the same",
    "inbox.capture.about": "the text is kept, and a warning says that it was not linked",
    "runs.list.session": FILTERS, "runs.counts.artifact": "a whole id",
    "runs.list.artifact": "a whole id",
}  # fmt: skip
# what else goes with a param, for its name to be looked up
GOES_WITH = {
    "artifacts.set_status.superseded_by": {"status": "superseded"},
    "artifacts.link.source_type": {"source": "raw"},
    "artifacts.get.type": {"id": None, "name": "raw"},
    "artifacts.views.id": {"action": "pin"},
    "artifacts.views.name": {"action": "pin"},
    "dataset.check.rules_scope": {"rules_file": "a.toml"},
    "db.download.objects": {"sql": None, "format": "sql", "to_name": None},
    "dataset.contract.rules_scope": {"rules": None, "rules_file": "a.toml"},
    "dataset.write_query.saved_query": {"sql": None},
    "storage.trash.path": {"scope": "raw"},
    "pipeline.new.scope": {"query": None, "profile": None, "file": "orders.csv"},
}
WORD = "a word or a kind, and nothing that a run touches"
IN_A_FOLDER = "a file or a folder in a scope, which is no artifact"
GONE_FROM_HERE = "it is in the trash, and is no artifact any more"
OTHER_LEVEL = "a thing of another level, or a level itself"
# the kinds of names that neither `@last` nor `@last-run` fills
NO_SHORTCUT = {
    **dict.fromkeys(("artifact_kind", "artifact_type", "document_kind", "environment"), WORD),
    **dict.fromkeys(("feature", "kit", "link_type", "operation", "platform", "plugin"), WORD),
    **dict.fromkeys(("db_object", "tag", "task", "view"), WORD),
    **dict.fromkeys(("module_in_runs", "in_environment_in_runs", "runtime_in_runs"), WORD),
    **dict.fromkeys(("dir_entry", "file", "scope_path"), IN_A_FOLDER),
    **dict.fromkeys(("dropped_table", "restorable", "trashed"), GONE_FROM_HERE),
    **dict.fromkeys(("context_personal", "design_personal", "personal_thing"), OTHER_LEVEL),
    "tenant": OTHER_LEVEL,
    "backup": "toft's folder of backups is no level's",
    "document_template": "a level has a few, each by its title",
    "kept_zip": "toft keeps it for seven days, and it is no artifact",
    "lake": "it narrows a list, and a level has one or two",
    "lookup": "it is kept beside the artifacts, and is none",
    "pipeline_revision": "the latest is taken when none is given",
    "pipeline_variable": "NAME=VALUE",
    "session": "toft.init takes `@last` as a token of its own",
    "setting": "KEY=VALUE, a platform's own word",
    "waiting": "the Inbox gives each its id",
}
# what isn't there exits 3; these say something else of the name, and exit as that does
NO_SUCH_WORD = ("KIND_UNKNOWN", "TEMPLATE_UNKNOWN", "PROFILE_PLATFORM_UNOWNED")
WRONG_FORM = ("INVALID_NAME", "INVALID_PARAMS", "NOT_AN_ARCHIVE", "USE_NOT_PERSONAL")
THERE_ALREADY = ("DOCUMENT_EXISTS", "FILE_EXISTS", "PROFILE_EXISTS")  # the first of the two made it
EXITS = dict.fromkeys((*NO_SUCH_WORD, *WRONG_FORM), 2) | dict.fromkeys(THERE_ALREADY, 1)
CHANGES = may_change()
NAMES = [
    (o, f)
    for o in shown()
    for f in describe(o.params_cls)
    if f.complete and not o.needs_terminal  # it opens an editor
]


def test_each_call_and_each_reason_is_of_an_operation_there_is():
    there = {f"{o.name}.{f.name}" for o in operations() if not o.late for f in _fields(o)}
    assert not {*NOTHING_TO_OFFER, *NOT_CLOSE, *GOES_WITH} - there
    assert not CALLS.keys() - {o.name for o in operations()}
    assert not [o.name for o in shown() if not isinstance(call_of(o.name), dict)]


def test_each_kind_of_name_is_filled_by_a_shortcut_or_is_here_with_why():
    filled = {kind for m in MODULES for word in m.shortcuts.values() for kind in word.types}
    assert NO_SHORTCUT.keys() == {f.complete for _, f in NAMES} - filled


def _fields(info: OperationInfo) -> list[FieldInfo]:
    return describe(info.params_cls)


@pytest.mark.parametrize("module", sorted({o.module for o, _ in NAMES}))
def test_a_name_is_offered_and_one_that_is_not_there_is_told(module, place):
    """One session goes from operation to operation until a call changes something: most are
    refused, and the level need not be put back."""
    wrong: list[str] = []
    left = [
        (info, [f for _, f in named])
        for info, named in groupby(NAMES, key=lambda one: one[0])
        if info.module == module
    ]
    while left:
        at = place(left[0][0].name)
        taken: list[str] = []  # the operations that took a name
        with at.session() as s, TenantCommands() as commands:
            finder = NameFinder(MODULES, operations(), in_tenant=LazyRunner(given=s))
            while left and not CHANGES & {*taken}:
                info, fields = left[0]
                if info.name != at.operation:
                    if needs_more(info.name) or needs_more(at.operation):
                        break
                    at = place(info.name)
                del left[0]
                runs = s if info.needs_tenant else commands
                for f in fields:
                    found = faults(at, f, runs, finder, taken)
                    wrong += [f"{info.name}.{f.name}: {why}" for why in found]
        at.closed()
    assert not wrong, "\n".join(wrong)


def test_tab_offers_the_tags_somebody_gave_and_none_of_toft_s_own(place):
    at = place("artifacts.tag")
    at.call("artifacts.tag", id="sales.orders", tags=["oracle/scn"]).raise_for_error()
    with at.session() as s:
        table = s.dispatch("artifacts.get", id="sales.orders").report
        assert any(tag.startswith("lake-") for tag in table["tags"])
        finder = NameFinder(MODULES, operations(), in_tenant=LazyRunner(given=s))
        assert finder.names("tag") == ["oracle", "oracle/scn", "star"]
        assert finder.names("environment") == ["prod"]  # and no "None", of those that have none


def faults(
    at: Place, f: FieldInfo, runs: Any, finder: NameFinder, taken: list[str]
) -> Iterator[str]:
    key = f"{at.operation}.{f.name}"
    given = {**at.params, **fill(GOES_WITH.get(key, {}), at.ids)}
    given = {name: value for name, value in given.items() if value is not None}
    offered = finder.names(f.complete, given)
    if not offered and key not in NOTHING_TO_OFFER:
        yield f"Tab offers no {f.complete}"
    if offered and key in NOTHING_TO_OFFER:
        yield "it is in NOTHING_TO_OFFER, and Tab offers some"

    if "Mapping" in type_text(f.type):
        return  # NAME=VALUE, which its own tests type wrong

    why = NOT_CLOSE.get(key, MAKES if f.makes else None)

    def told(name: Any) -> ExecutionResult:
        value = [name] if list_type(f.type) is not None else name
        return runs.dispatch(at.operation, VALUES.get(at.operation), **{**given, f.name: value})

    for name in _absent(f, given.get(f.name), offered):
        result = told(name)
        taken += [at.operation] * result.ok
        if result.ok and not result.warnings and why not in ACCEPTS:
            yield f"{name!r} is taken, and why is {why!r}"
        if not result.ok and exit_code(result) != EXITS.get(code := result.errors[0].code, 3):
            yield f"{name!r} exits {exit_code(result)}: {code}"
        for issue in (*result.errors, *result.warnings):
            if not issue.hint:
                yield f"{name!r}: {issue.code} says not what to do"
        said = "\n".join(f"{e.message} {e.hint}" for e in (*result.errors, *result.warnings))
        meant = isinstance(name, str) and name != NOTHING_HAS and not is_id(name[:-1])
        if meant and offered and ("Did you mean" in said) == (why is not None):
            yield f"{name!r}: {said or 'nothing is said'}, and why is {why!r}"


def _absent(f: FieldInfo, now: Any, offered: list[str]) -> list[Any]:
    """Two names that nothing has: one with a letter too many, and one like no other. A number,
    for what is numbered."""
    if "int" in type_text(f.type):
        return [9_999]
    now = now[0] if isinstance(now, list) and now else now
    folders = ["in"] if f.complete == "scope_path" else []
    known = [n for n in (*folders, now, *offered) if isinstance(n, str) and n]
    titled = next((n for n in known if not is_id(n)), next(iter(known), "none"))
    return [titled + titled[-1], NOTHING_HAS]
