"""What the params of every operation say that they name (`toft.dispatch.given_names`): a preset
that is copied to another level (promote, Use here) goes by it, so a field that says nothing is
one the copy is silent about. One that is new is added here, or says what it names."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from toft.core.errors import HandlerError
from toft.core.params import FieldInfo, describe
from toft.dispatch import Handler
from toft.modules import MODULES
from toft.tenants.written import OF_A_LEVEL

# what a param completes that is no thing of a level a call could lack elsewhere
NO_THING = {
    "artifact_kind": "a word of a type",
    "artifact_type": "every level has the types",
    "backup": "a backup is of the whole home",
    "context_personal": "one of personal's to pick, which no preset keeps",
    "db_object": "a name that a database keeps, in the profile that is named beside it",
    "design_personal": "one of personal's to pick, which no preset keeps",
    "dir_entry": "a file, in the scope that is named beside it",
    "document_kind": "a level's setting, which a document's own module refuses",
    "document_template": "every level has the templates",
    "dropped_table": "a place in the trash, by a number of its own",
    "environment": "a word of a profile's, and a profile of another level has its own",
    "failed_run": "a run is in the history of its level alone",
    "feature": "toft's own",
    "file": "a file, in the scope that is named beside it",
    "in_environment_in_runs": "a filter over the history of its level alone",
    "kept_zip": "toft keeps one for seven days, in its level alone",
    "link_type": "every level has them",
    "module_in_runs": "a filter over the history of its level alone",
    "operation": "toft's own",
    "personal_thing": "one of personal's, which is copied and not named",
    "pipeline_revision": "a revision, which `revision_of` tells",
    "pipeline_variable": "of the pipeline that is named beside it",
    "platform": "toft's own",
    "plugin": "toft's own",
    "restorable": "an entry of the trash of its level alone, by an id of its own",
    "run": "a run is in the history of its level alone",
    "runtime_in_runs": "a filter over the history of its level alone",
    "scope_path": "a file, in the scope that is named beside it",
    "session": "a session is of its level alone",
    "setting": "a platform's own word",
    "tag": "a word, which a level needn't have to take it",
    "task": "a project's, in the scope that is named beside it",
    "tenant": "a level itself",
    "trashed": "an entry of the trash of its level alone, by an id of its own",
    "view": "a level's own way to look at its list, which no preset names",
    "waiting": "a capture that waits in the Inbox of its level alone",
}
REVISED = frozenset({"query", "pipeline", "document"})
# numbers beside a thing with revisions that are none of it: how much is shown or read, a line, and
# what a text was made from, by which a save refuses to write over another
NO_REVISION = {
    *("context", "limit", "line", "max_rows", "rows", "size"),
    *("after", "base", "number", "unless_edit"),
}


def every_field() -> Iterator[tuple[type[Handler], FieldInfo, list[FieldInfo]]]:
    for module in MODULES:
        for handler in module.handlers:
            try:
                fields = describe(handler.params_cls)
            except HandlerError:  # a kit of the checkout that is not ready to be called
                continue
            yield from ((handler, one, fields) for one in fields)


def test_every_type_of_a_name_is_told_of_or_is_no_thing_of_a_level():
    types = {one.complete for _, one, _ in every_field() if one.complete is not None}
    assert types - OF_A_LEVEL == NO_THING.keys()
    assert not OF_A_LEVEL & NO_THING.keys()
    listed = {name for module in MODULES for name in module.names}
    assert listed >= OF_A_LEVEL  # so a copy can say whether its level has one


def test_every_number_of_a_revision_says_of_what():
    unsaid = [
        f"{handler.name}.{one.name}"
        for handler, one, fields in every_field()
        if one.type in (int, int | None) and one.name not in NO_REVISION
        if one.revision_of is None and any(other.complete in REVISED for other in fields)
    ]
    assert unsaid == []


def test_what_a_revision_is_of_is_a_field_that_names_something():
    of = [
        (handler, one, {other.name: other.complete for other in fields})
        for handler, one, fields in every_field()
        if one.revision_of is not None
    ]
    assert {"query.fetch_all", "pipeline.run", "docs.show"} <= {handler.name for handler, *_ in of}
    for handler, one, types in of:
        assert types[one.revision_of] in REVISED, f"{handler.name}.{one.name}"


@pytest.mark.parametrize("operation", ["fetch_all", "download"])
def test_an_api_s_request_says_that_it_reads_lookups(operation):
    fields = [
        one.name
        for handler, one, _ in every_field()
        if handler.name == f"httpapi.{operation}" and one.lookups
    ]
    assert fields == ["path", "params", "body"]
