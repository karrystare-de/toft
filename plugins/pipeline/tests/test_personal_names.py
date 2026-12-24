"""A tenant's pipeline uses nothing of personal's: a `personal:` name in it is refused by its form
alone, wherever it stands, with what takes a copy. A dry run says what a real run says."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from toft.testing import add_profile, inline_session

from .conftest import ok, refused
from .running import chain
from .test_run_as_a_job import past, write
from .test_steps_sources import ids, save, source

SQL = "SELECT id FROM orders"
BY_PERSONAL = {
    "a query": source("source", profile="local", saved_query="personal:theirs"),
    "a query's profile": source("source", profile="personal:home", query=SQL),
    "an API's profile": source("api", profile="personal:home", path="v1"),
    "a lookup of an API's": source("api", profile="crm", path="v1/{{lookup:personal:rate}}"),
    "a file": source("file", scope="personal:mine", path="a.csv"),
    "a table": source("lake", table="personal:sales.orders"),
}


@pytest.fixture
def personal(jobs, app_db) -> None:
    """Each of the things the names in `BY_PERSONAL` say, in personal."""
    with inline_session("personal") as mine:
        ok(mine.dispatch("query.save", name="theirs", sql=SQL, engine="sqlite"))
        add_profile(mine, "home", "sqlite", settings={"path": str(app_db)})
        ok(mine.dispatch("lookups.set", name="rate", data=1))
        ok(mine.dispatch("storage.create", scope="mine"))
        ok(mine.dispatch("storage.write_file", b"id\n7\n", scope="mine", path="a.csv"))
        ok(mine.dispatch("storage.create", scope="lake", kind="lake", alias="sales"))
        ok(mine.dispatch("dataset.write", pa.table({"id": [7]}), table="sales.orders"))


@pytest.mark.parametrize("what", BY_PERSONAL)
def test_a_name_of_personal_s_is_refused_by_its_form(jobs, local, api, personal, what):
    saved = save(jobs, BY_PERSONAL[what], write("sales.a"))
    if not saved.ok:  # a query is read as the pipeline is saved
        errors = [refused(saved, "PERSONAL_NOT_COPIED")]
    else:
        errors = [
            refused(jobs.dispatch("pipeline.run", name="p", dry_run=dry), "PERSONAL_NOT_COPIED")
            for dry in (False, True)
        ]
        assert past(jobs)[0]["steps"] == []
    for error in errors:
        assert error.message.startswith("step `s1` (") and "personal's" in error.message
        assert "personal:" in error.message and "toft" in error.hint


def test_a_name_of_personal_s_is_refused_whether_or_not_it_has_one(jobs, local, api):
    for step in BY_PERSONAL.values():
        saved = save(jobs, step, write("sales.a"))
        refused(
            saved if not saved.ok else jobs.dispatch("pipeline.run", name="p"),
            "PERSONAL_NOT_COPIED",
        )


def test_a_write_to_personal_s_lake_is_refused_too(jobs, local, personal):
    document = chain(source("source", profile="local", query=SQL), write("personal:sales.b"))
    ok(jobs.dispatch("pipeline.save", document=document))
    refused(jobs.dispatch("pipeline.run", name="p"), "PERSONAL_NOT_COPIED")


def test_the_copy_a_refusal_names_can_be_taken(jobs, personal):
    """The Python in the hints runs as it stands, but for the place of the copy."""
    s: Any = jobs
    ok(save(s, BY_PERSONAL["a file"], write("sales.a")))
    hint = refused(s.dispatch("pipeline.run", name="p"), "PERSONAL_NOT_COPIED").hint
    data = s.personal.dispatch("storage.path", scope="mine", relative="a.csv").value.read_bytes()
    assert (
        "s.personal.dispatch('storage.path', scope='mine', relative='FILE').value.read_bytes()"
    ) in hint
    assert "s.dispatch('storage.write_file', data, scope='SCOPE', path='FILE')" in hint
    ok(s.dispatch("storage.create", scope="here"))
    ok(s.dispatch("storage.write_file", data, scope="here", path="a.csv"))
    ok(save(s, source("file", scope="here", path="a.csv"), write("sales.a", mode="overwrite")))
    ok(s.dispatch("pipeline.run", name="p"))
    assert ids(s) == [7]

    ok(save(s, BY_PERSONAL["a table"], write("sales.a", mode="overwrite")))
    hint = refused(s.dispatch("pipeline.run", name="p"), "PERSONAL_NOT_COPIED").hint
    assert (
        "s.dataset.write('LAKE.TABLE', value=s.personal.dataset.fetch_all(table='sales.TABLE'))"
    ) in hint
    s.dataset.write("sales.copy", value=s.personal.dataset.fetch_all(table="sales.orders"))
    ok(save(s, source("lake", table="sales.copy"), write("sales.a", mode="overwrite")))
    ok(s.dispatch("pipeline.run", name="p"))
