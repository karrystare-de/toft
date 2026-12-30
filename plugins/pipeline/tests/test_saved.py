"""Saved pipelines: what saving keeps, how a name and a revision are found, what loading
refuses, and what a listing, a show and a diff say. Every test goes through the Dispatcher
(`operations.py`)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.contracts import json_value
from toft.core.errors import ErrorCategory
from toft.core.names import ROW_NAME_RULE
from toft.core.tenant import toft_home
from toft.testing import inline_session, tenant_command
from toft_pipeline.catalog import PipelineCatalog, RunRow
from toft_pipeline.diff import changes
from toft_pipeline.document import PipelineDocument
from toft_pipeline.ops import OPS, Op, OpKind, register

from .conftest import ok, refused, save
from .fakes import KeepArgs
from .operations import document

MARKER = "hunter2-Marker"  # what an arg holds: no refusal and no run may keep it


def catalog_file(tenant: str = "t", module: str = "pipeline") -> Path:
    return toft_home() / "tenants" / tenant / "catalogs" / f"{module}.sqlite"


def rows(sql: str, *args: Any, tenant: str = "t", module: str = "pipeline") -> list[Any]:
    """What a catalog holds, read with sqlite3 itself."""
    with closing(sqlite3.connect(catalog_file(tenant, module))) as con:
        return con.execute(sql, args).fetchall()


def edit(sql: str, *args: Any, tenant: str = "t", module: str = "pipeline") -> None:
    """Change a catalog by hand, as a tool outside toft would."""
    with closing(sqlite3.connect(catalog_file(tenant, module))) as con, con:
        assert con.execute(sql, args).rowcount == 1


NEVER_RAN = {"last_run": None, "last_status": None, "last_started": None}


def load(s: Any, name: str = "orders", **params: Any) -> Any:
    return s.dispatch("pipeline.load", name=name, **params)


def show(s: Any, name: str = "orders", **params: Any) -> dict[str, Any]:
    return ok(s.dispatch("pipeline.show", name=name, **params))


def listed(s: Any) -> dict[str, dict[str, Any]]:
    return {p["name"]: p for p in ok(s.dispatch("pipeline.list"))["pipelines"]}


def problem(line: dict[str, Any], code: str) -> str:
    """The message of what a listing or a show says is wrong, under `code` and with a hint."""
    found = line["problem"]
    assert found is not None and found["code"] == code and found["hint"], found
    return found["message"]


def artifacts(s: Any, name: str = "orders", status: str = "all") -> list[dict[str, Any]]:
    found = s.dispatch("artifacts.find", type="pipeline", name=name, exact=True, status=status)
    return ok(found)["artifacts"]


# -- saving -------------------------------------------------------------------------------------


def test_a_save_keeps_the_canonical_json_and_its_sha256(s):
    given = document(description="Đơn hàng", vars={"since": None})
    kept = ok(s.dispatch("pipeline.save", document=given))
    assert (kept["name"], kept["rev"], kept["new"]) == ("orders", 1, True)
    text = (
        '{"description":"Đơn hàng","name":"orders","schema_version":1,"steps":['
        '{"args":{"table":"raw.orders"},"id":"read","inputs":[],"op":"fake_read"},'
        '{"args":{"expr":"amount > 1"},"id":"big","inputs":["read"],"op":"fake_keep"}],'
        '"vars":{"since":null}}'
    )
    assert rows("SELECT document, sha256 FROM revisions") == [(text, kept["sha256"])]
    assert kept["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_a_dry_run_says_what_a_save_would_keep_and_keeps_nothing(s):
    said = ok(s.dispatch("pipeline.save", document=document(), dry_run=True))
    assert (said["id"], said["rev"], said["new"], said["dry_run"]) == (None, 1, True, True)
    assert artifacts(s) == [] and listed(s) == {}
    made = save(s)
    for expr, rev, new in (("amount > 1", 1, False), ("amount > 2", 2, True)):
        said = ok(s.dispatch("pipeline.save", document=document(expr=expr), dry_run=True))
        assert (said["id"], said["rev"], said["new"]) == (made["id"], rev, new)
        assert (said["sha256"] == made["sha256"]) is not new
    assert ok(load(s))["rev"] == 1


@pytest.mark.parametrize(
    ("given", "params"),
    [
        (document("Orders"), {}),
        (document(expr="amount >>"), {}),
        (document(steps=[]), {}),
        (document(varz={}), {}),
        (document(), {"if_exists": "fail"}),
    ],
)
def test_a_dry_run_refuses_what_the_save_does(s, given, params):
    save(s)
    dry = s.dispatch("pipeline.save", document=given, dry_run=True, **params)
    real = s.dispatch("pipeline.save", document=given, **params)
    assert [(e.code, e.message) for e in dry.errors] == [(e.code, e.message) for e in real.errors]
    assert real.errors and list(listed(s)) == ["orders"]


def test_each_changed_document_is_the_next_revision(s):
    first = save(s, expr="amount > 1")
    second = save(s, expr="amount > 2")
    assert [first["rev"], second["rev"]] == [1, 2] and first["id"] == second["id"]
    assert first["sha256"] != second["sha256"]
    assert ok(load(s))["rev"] == 2


def test_saving_identical_content_gives_the_revision_there_is(s):
    first = save(s)
    again = save(s)
    same = {**first, "new": False, "changed": False}
    assert first["changed"] is True and again == same
    reordered = dict(reversed(document().items()))  # the same document, its keys as given
    assert ok(s.dispatch("pipeline.save", document=reordered)) == same
    assert show(s)["count"] == 1


def test_saving_an_earlier_revision_s_content_makes_it_the_latest_again(s):
    """What was saved last is what the name loads: a change taken back is taken back."""
    first = save(s, expr="amount > 1")
    save(s, expr="amount > 2")
    back = save(s, expr="amount > 1")
    assert back == {**first, "new": False}
    assert ok(load(s))["rev"] == 1 and listed(s)["orders"]["rev"] == 1
    assert save(s, expr="amount > 3")["rev"] == 3  # numbers are never used twice


def test_two_pipelines_may_hold_the_same_steps(s):
    one, other = save(s, "orders"), save(s, "orders_v2")
    assert one["id"] != other["id"] and [one["rev"], other["rev"]] == [1, 1]
    assert sorted(listed(s)) == ["orders", "orders_v2"]


def test_the_first_save_registers_the_artifact_and_the_next_ones_do_not(s):
    kept = save(s)
    save(s, expr="amount > 2")
    (artifact,) = artifacts(s)
    assert (artifact["id"], artifact["status"]) == (kept["id"], "active")
    got = ok(s.dispatch("artifacts.get", id=kept["id"]))
    assert (got["type"], got["module"]) == ("pipeline", "pipeline")


def test_a_save_writes_only_catalogs(s):
    """A pipeline has a catalog entry and no folder."""
    home = toft_home() / "tenants" / "t"
    before = {p for p in home.rglob("*") if "catalogs" not in p.parts}
    save(s)
    ok(load(s))
    assert {p for p in home.rglob("*") if "catalogs" not in p.parts} == before
    assert catalog_file().is_file()


def test_a_document_that_does_not_validate_is_refused_and_keeps_nothing(s):
    bad = document(expr=f"amount >> '{MARKER}'")
    error = refused(s.dispatch("pipeline.save", document=bad), "INVALID_PIPELINE")
    assert "step `big`" in error.message and MARKER not in error.message + error.hint
    assert artifacts(s) == [] and ok(s.dispatch("pipeline.list")) == {"pipelines": []}


def test_a_field_no_document_has_is_refused_naming_the_close_one(s):
    bad = document()
    bad["steps"][1]["arg"] = bad["steps"][1].pop("args")
    error = refused(s.dispatch("pipeline.save", document=bad), "INVALID_PIPELINE")
    assert "step 2" in error.message and "Did you mean `args`?" in error.hint
    error = refused(s.dispatch("pipeline.save", document=document(varz={})), "INVALID_PIPELINE")
    assert "Did you mean `vars`?" in error.hint


def by_hand(sql: str) -> None:
    """A trigger made or dropped in tenant t's pipeline catalog: how a write there fails."""
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute(sql)


NOT_FOUND, BOTH = "PIPELINE_NOT_FOUND", {"a": 1, "b": 1}
FAILS = "CREATE TRIGGER fails BEFORE {} BEGIN SELECT RAISE(ABORT, 'full'); END"


def test_a_first_save_that_fails_says_that_it_left_the_name_and_the_next_one_completes_it(s):
    save(s, "customers")
    by_hand(FAILS.format("INSERT ON revisions"))
    hint = refused(s.dispatch("pipeline.save", document=document()), "CATALOG_CONSTRAINT").hint
    (left,) = artifacts(s)
    assert "The pipeline `orders` is registered all the same" in hint and left["id"] in hint
    line = listed(s)["orders"]
    assert line["rev"] is None
    assert "its first save has not finished" in problem(line, "PIPELINE_NOT_FOUND")
    # which a command's exit code and the console's answer go by
    assert load(s).errors[0].category is ErrorCategory.NOT_FOUND
    later = s.dispatch("pipeline.save", document=document("customers", "a > 2"))
    assert "again completes it" not in refused(later, "CATALOG_CONSTRAINT").hint
    assert ok(load(s, "customers"))["rev"] == 1  # what was there stays as it was
    by_hand("DROP TRIGGER fails")
    kept = save(s)
    assert (kept["id"], kept["rev"], kept["new"]) == (left["id"], 1, True)


def test_a_first_save_that_is_stopped_leaves_its_name_and_the_next_one_completes_it(s, monkeypatch):
    def interrupted(*_: Any) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(PipelineCatalog, "keep", interrupted)
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("pipeline.save", document=document())
    (left,) = artifacts(s)
    assert listed(s)["orders"]["rev"] is None
    kept = save(s)
    assert (kept["id"], kept["rev"]) == (left["id"], 1)


def test_a_name_whose_level_has_no_catalog_yet_has_no_revision(s):
    """Its first save stopped before it made the file."""
    id_ = save(s)["id"]
    catalog_file().unlink()
    said = "its first save has not finished"
    line = listed(s)["orders"]
    assert line["rev"] is None and said in problem(line, "PIPELINE_NOT_FOUND")
    for operation, more in (("load", {}), ("load", {"rev": 1}), ("show", {}), ("diff", BOTH)):
        error = refused(s.dispatch(f"pipeline.{operation}", name="orders", **more), NOT_FOUND)
        assert said in error.message and f"set_status {id_} archived" in error.hint
    assert not catalog_file().exists()
    kept = save(s)
    assert (kept["id"], kept["rev"], ok(load(s))["rev"]) == (id_, 1, 1)


def test_a_save_whose_catalog_cannot_open_registers_no_name(s, monkeypatch):
    save(s, "customers")
    older = PipelineCatalog.MIGRATIONS
    monkeypatch.setattr(PipelineCatalog, "MIGRATIONS", older[:-1])  # a newer toft migrated it
    refused(s.dispatch("pipeline.save", document=document()), "CATALOG_TOO_NEW")
    assert artifacts(s) == []


@pytest.mark.parametrize("name", ["", "Orders", "a b", "a" * 101, "đơn", ".x", "a/b", "a:b"])
def test_a_name_that_breaks_the_rule_is_refused_with_the_rule(s, name):
    error = refused(s.dispatch("pipeline.save", document=document(name)), "INVALID_NAME")
    assert ROW_NAME_RULE in error.hint and "at most 100" in error.hint
    refused(load(s, name), "INVALID_NAME")


@pytest.mark.parametrize("name", ["a", "a" * 100, "9.orders_daily-v2", "aux", "x."])
def test_a_name_within_the_rule_is_kept(s, name):
    save(s, name)
    assert ok(load(s, name))["name"] == name


def test_a_source_step_keeps_the_profile_s_name_and_its_sql_and_no_more(s):
    sql = "select id, password_hash from erp.users where token = :t"
    step = {"id": "users", "op": "fake_query"}
    args = {"profile": "erp", "query": sql, "binds": {"t": 7}}
    given = {"schema_version": 1, "name": "users", "steps": [{**step, "args": args}]}
    ok(s.dispatch("pipeline.save", document=given))
    ((text,),) = rows("SELECT document FROM revisions")
    stored = json.loads(text)
    assert sorted(stored) == ["description", "name", "schema_version", "steps", "vars"]
    assert stored["steps"] == [{**step, "inputs": [], "args": args}]
    (revision,) = show(s, "users")["revisions"]
    sha256 = hashlib.sha256(sql.encode()).hexdigest()
    assert revision["steps"] == [
        {"id": "users", "op": "fake_query", "inputs": [], "sql_sha256": sha256}
    ]


@pytest.mark.parametrize(
    "args",
    [
        {"profile": f"postgresql://erp:{MARKER}@db/erp", "query": "select 1"},
        {"profile": "erp", "query": "select 1", "binds": {"password": MARKER}},
        {"profile": "erp", "query": "select 1", "password": MARKER},
    ],
)
def test_a_source_step_with_a_credential_is_refused_and_leaves_no_trace(s, args):
    given = {"schema_version": 1, "name": "users", "steps": [{"op": "fake_query", "args": args}]}
    error = refused(s.dispatch("pipeline.save", document=given), "INVALID_PIPELINE")
    assert MARKER not in error.message + error.hint
    assert holding(s, MARKER) == set()


def holding(s: Any, marker: str) -> set[str]:
    """The files of the whole home that hold `marker` (catalogs with their -wal files, logs,
    temp files), by the name before their first dot. Closes the session, whose lock file
    Windows lets no one read."""
    s.close()
    files = [p for p in toft_home().rglob("*") if p.is_file()]
    return {p.name.split(".")[0] for p in files if marker.encode() in p.read_bytes()}


def test_run_history_keeps_no_arg_of_a_pipeline(s):
    """Only the pipeline catalog holds what its args do: not the runs that saved, loaded,
    showed or compared it."""
    save(s, expr=f"note == '{MARKER}'", vars={"since": f"{MARKER}-1"})
    save(s, expr=f"note == '{MARKER}2'")
    ok(load(s))
    show(s)
    changes = ok(s.dispatch("pipeline.diff", name="orders", a=1, b=2))["changes"]
    assert any(MARKER in (c["after"] or "") for c in changes)
    assert holding(s, MARKER) == {"pipeline"}


# -- loading ------------------------------------------------------------------------------------


def test_loading_gives_the_document_that_was_saved(s):
    save(s, expr="amount > 1", description="Big ones")
    save(s, expr="amount > 2")
    first = ok(load(s, rev=1))
    given = PipelineDocument.from_dict(document(description="Big ones"))
    assert PipelineDocument.from_dict(first["document"]) == given
    assert (first["rev"], first["sha256"]) == (1, given.sha256())
    assert ok(load(s))["document"]["steps"][1]["args"] == {"expr": "amount > 2"}


def test_an_unknown_name_is_refused_with_the_close_one(s):
    error = refused(load(s), "PIPELINE_NOT_FOUND")  # nothing was ever saved here
    assert "toft pipeline list" in error.hint
    save(s, "orders_daily")
    save(s, "customers")
    for operation, more in (("load", {}), ("show", {}), ("diff", {"a": 1, "b": 2})):
        result = s.dispatch(f"pipeline.{operation}", name="orders_dialy", **more)
        error = refused(result, "PIPELINE_NOT_FOUND")
        assert result.errors[0].category is ErrorCategory.NOT_FOUND
        assert "Did you mean `orders_daily`?" in error.hint and "customers" not in error.hint


def test_an_unknown_name_says_how_to_list_what_there_is_at_either_level(s, personal):
    save(s)
    for session, name in ((s, "zzz"), (s, "personal:zzz"), (personal, "zzz")):
        error = refused(load(session, name), "PIPELINE_NOT_FOUND")
        assert error.hint == "List them: toft pipeline list"


@pytest.mark.parametrize("rev", [0, -1, 4, 2**70])
def test_an_unknown_revision_lists_those_there_are(s, rev):
    for n in (1, 2, 3):
        save(s, expr=f"amount > {n}")
    error = refused(load(s, rev=rev), "PIPELINE_NOT_FOUND")
    assert error.message == f"the pipeline `orders` has no revision {rev}"
    assert "1-3" in error.hint
    refused(s.dispatch("pipeline.diff", name="orders", a=1, b=rev), "PIPELINE_NOT_FOUND")


# -- a row changed by hand ----------------------------------------------------------------------


def changed_text(text: str) -> str:
    return text.replace("amount > 1", "amount > 0")


def test_a_changed_document_is_corrupt_however_it_was_changed(s):
    save(s, expr=f"note == '{MARKER}'")
    ((text,),) = rows("SELECT document FROM revisions")
    for other in (text.replace(">", "<") + " ", text[:-1], "", "nonsense", text + "\n"):
        edit("UPDATE revisions SET document = ?", other)
        for operation, more in (("load", {}), ("load", {"rev": 1}), ("diff", {"a": 1, "b": 1})):
            result = s.dispatch(f"pipeline.{operation}", name="orders", **more)
            error = refused(result, "PIPELINE_CORRUPT")
            assert "revision 1 of the pipeline `orders`" in error.message
            assert MARKER not in error.message + error.hint
    (revision,) = show(s)["revisions"]
    assert revision["steps"] is None and revision["problem"]["code"] == "PIPELINE_CORRUPT"
    assert revision["problem"]["message"] == error.message
    assert revision["problem"]["hint"] == error.hint
    assert listed(s)["orders"]["rev"] == 1  # a listing reads no document


def test_text_that_is_no_utf_8_is_corrupt_and_quoted_nowhere(s):
    save(s)
    edit("UPDATE revisions SET document = CAST(? AS TEXT)", b"\xff" + MARKER.encode())
    error = refused(load(s), "PIPELINE_CORRUPT")
    assert MARKER not in error.message + error.hint
    edit("UPDATE revisions SET sha256 = ?", hashlib.sha256(b"\xff" + MARKER.encode()).hexdigest())
    refused(load(s), "PIPELINE_CORRUPT")


def test_a_changed_sha256_is_corrupt_and_the_other_revisions_still_load(s):
    save(s, expr="amount > 1")
    save(s, expr="amount > 2")
    save(s, expr="amount > 3")
    edit("UPDATE revisions SET sha256 = 'f00d' WHERE rev = 3")
    error = refused(load(s), "PIPELINE_CORRUPT")
    assert "1-2" in error.hint
    assert ok(load(s, rev=2))["rev"] == 2


def test_a_changed_document_s_hint_ends_with_the_ways_out_there_are(s):
    restore = "restore the level from a backup (toft backup restore NAME)."
    save(s, expr="amount > 1")
    edit("UPDATE revisions SET sha256 = 'x' WHERE rev = 1")
    assert (refused(load(s), "PIPELINE_CORRUPT").hint or "").endswith(f"as a new one. Or {restore}")
    save(s, expr="amount > 2")
    hint = refused(load(s, rev=1), "PIPELINE_CORRUPT").hint or ""
    assert hint.endswith(f"as a new one. Or load another by its number (2), or {restore}")


@pytest.mark.parametrize("changed", ["document", "sha256", "document, then renamed"])
def test_the_hint_for_a_changed_revision_works_when_it_is_followed(s, changed):
    """Save its document again, under the name it says: that name then loads it."""
    save(s, expr="amount > 1")
    save(s, expr="amount > 2")
    if changed == "sha256":
        edit("UPDATE revisions SET sha256 = ? WHERE rev = 2", "0" * 64)
    else:
        edit("UPDATE revisions SET document = replace(document, '> 2', '> 7') WHERE rev = 2")
    name = "sales" if "renamed" in changed else "orders"
    if name == "sales":
        ok(rename(s, "orders", "sales"))
    hint = refused(load(s, name), "PIPELINE_CORRUPT").hint
    assert f"Save its document again as `{name}`" in hint and "(1)" in hint
    assert ok(load(s, name, rev=1))["rev"] == 1  # the other one it offers
    kept = save(s, name, expr="amount > 2")
    assert (kept["rev"], kept["new"]) == ((2, False) if changed == "document" else (3, True))
    assert "as revision 2 if only its text was changed" in hint and "else as a new one" in hint
    assert ok(load(s, name))["document"]["steps"][1]["args"] == {"expr": "amount > 2"}


def test_a_hint_to_save_one_of_personal_s_again_says_where(s, personal):
    """From a tenant that save is refused: it is made in a personal session."""
    save(personal, "rates")
    save(personal, "rates", expr="amount > 2")
    where = "again as `rates` in a personal session"
    edit("UPDATE revisions SET sha256 = 'f00d' WHERE rev = 2", tenant="personal")
    assert where in refused(load(s, "personal:rates"), "PIPELINE_CORRUPT").hint
    edit("DELETE FROM revisions WHERE rev = 2", tenant="personal")
    assert where in refused(load(s, "personal:rates"), "PIPELINE_CORRUPT").hint
    save(personal, "rates", expr="amount > 2")
    assert ok(load(s, "personal:rates"))["rev"] == 3


def test_saving_the_same_document_puts_a_changed_one_back(s):
    save(s, expr="amount > 1")
    ((text,),) = rows("SELECT document FROM revisions")
    edit("UPDATE revisions SET document = ?", changed_text(text))
    refused(load(s), "PIPELINE_CORRUPT")
    kept = save(s, expr="amount > 1")
    assert (kept["rev"], kept["new"]) == (1, False)
    assert rows("SELECT document FROM revisions") == [(text,)]
    assert ok(load(s))["rev"] == 1


def loaded_with_why(s: Any, name: str, said: str) -> Any:
    """The document that loading `name` gives, with a warning that says why it does not run:
    what a run and a save of it are refused with."""
    result = load(s, name)
    (warning,) = result.warnings
    assert warning.code == "INVALID_PIPELINE" and warning.hint and said in warning.message
    assert warning.message.startswith(f"revision 1 of the pipeline `{name}`: ")
    assert problem(show(s, name)["revisions"][0], "INVALID_PIPELINE") == warning.message
    for more in ({}, {"dry_run": True}):
        error = refused(s.dispatch("pipeline.run", name=name, **more), "INVALID_PIPELINE")
        assert (error.message, error.hint) == (warning.message, warning.hint)
    kept = json_value(result.report["document"])
    refused(s.dispatch("pipeline.save", document=kept), "INVALID_PIPELINE")
    return kept


def test_a_document_changed_with_its_sha256_is_read_and_must_validate_to_run(s):
    """The hash can't tell this one: only the document itself can be wrong."""
    save(s)
    ((text,),) = rows("SELECT document FROM revisions")
    cycle = text.replace('"inputs":[],"op":"fake_read"', '"inputs":["big"],"op":"fake_keep"')
    cycle = cycle.replace('{"table":"raw.orders"}', '{"expr":"amount > 1"}')
    sha256 = hashlib.sha256(cycle.encode()).hexdigest()
    edit("UPDATE revisions SET document = ?, sha256 = ?", cycle, sha256)
    assert loaded_with_why(s, "orders", "wait for each other") == json.loads(cycle)
    other = changed_text(text)
    sha256 = hashlib.sha256(other.encode()).hexdigest()
    edit("UPDATE revisions SET document = ?, sha256 = ?", other, sha256)
    assert ok(load(s))["document"]["steps"][1]["args"] == {"expr": "amount > 0"}


def test_a_revision_whose_number_was_changed_is_found_by_the_new_one(s):
    save(s, expr="amount > 1")
    save(s, expr="amount > 2")
    edit("UPDATE revisions SET rev = 7 WHERE rev = 2")
    error = refused(load(s), "PIPELINE_CORRUPT")  # the latest is gone, not quietly another
    assert "its latest revision, 2, is gone" in error.message and "1, 7" in error.hint
    assert problem(listed(s)["orders"], "PIPELINE_CORRUPT") == error.message
    assert "1, 7" in refused(load(s, rev=2), "PIPELINE_NOT_FOUND").hint
    assert ok(load(s, rev=7))["rev"] == 7
    assert [r["rev"] for r in show(s)["revisions"]] == [7, 1]
    assert save(s, expr="amount > 3")["rev"] == 8  # and the name loads again
    assert ok(load(s))["rev"] == 8


def test_saving_the_same_document_puts_what_a_listing_says_of_it_back(s):
    save(s, description="Big ones")
    whole = listed(s)
    edit("UPDATE revisions SET description = 'EVIL', ops = 'nope', schema_version = 7")
    assert listed(s) != whole
    assert save(s, description="Big ones")["new"] is False
    assert listed(s) == whole


def test_a_pipeline_whose_latest_is_not_known_any_more_says_so_and_still_loads_by_number(s):
    save(s, expr="amount > 1")
    save(s, expr="amount > 2")
    edit("DELETE FROM pipelines")
    error = refused(load(s), "PIPELINE_CORRUPT")
    assert error.message == "the pipeline `orders`: the record of its latest revision is lost"
    assert "by its number (1-2)" in error.hint
    line = listed(s)["orders"]
    assert problem(line, "PIPELINE_CORRUPT") == error.message and line["rev"] is None
    shown = show(s)
    assert (shown["latest"], shown["count"]) == (None, 2)
    assert problem(shown, "PIPELINE_CORRUPT") == error.message
    assert [r["problem"] for r in shown["revisions"]] == [None, None]
    assert ok(load(s, rev=1))["rev"] == 1
    assert ok(s.dispatch("pipeline.diff", name="orders", a=1, b=2))["changed"] == 1
    save(s, expr="amount > 2")
    assert ok(load(s))["rev"] == 2 and show(s)["problem"] is None


@pytest.mark.parametrize("left", ["pipelines", "runs"])
def test_a_pipeline_whose_revisions_are_all_gone_says_so(s, left):
    id_ = save(s)["id"]
    if left == "runs":
        with PipelineCatalog.for_tenant(s.context) as catalog:
            add_run(catalog, run("R1", id_, rev=1))
        edit("DELETE FROM pipelines")
    edit("DELETE FROM revisions")
    said = "the pipeline `orders`: all its revisions are gone"
    assert problem(listed(s)["orders"], "PIPELINE_CORRUPT") == said
    calls = {"load": [{}, {"rev": 1}], "show": [{}], "diff": [{"a": 1, "b": 1}]}
    for operation, more in ((name, params) for name, each in calls.items() for params in each):
        result = s.dispatch(f"pipeline.{operation}", name="orders", **more)
        error = refused(result, "PIPELINE_CORRUPT")
        assert error.message == said and "by its number" not in error.hint
        assert "Save its document again as `orders`" in error.hint
    assert save(s)["rev"] == 2
    assert ok(load(s))["rev"] == 2


@pytest.mark.parametrize("known", ["latest", "revisions", "runs"])
def test_a_lost_revision_s_number_is_not_used_again(s, known):
    """A recorded run names its document by the number, so it never comes to mean another."""
    id_ = [save(s, expr=f"amount > {n}")["id"] for n in (1, 2, 3)][0]
    if known != "latest":
        save(s, expr="amount > 1")  # the latest again
    if known == "runs":
        with PipelineCatalog.for_tenant(s.context) as catalog:
            add_run(catalog, run("R1", id_, rev=3))
    if known != "revisions":
        edit("DELETE FROM revisions WHERE rev = 3")
    assert save(s, expr="amount > 9")["rev"] == 4


def test_a_save_mends_a_pipeline_whose_latest_a_hand_put_below_1(s):
    save(s)
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("PRAGMA ignore_check_constraints = ON")
        con.execute("DELETE FROM revisions")
        con.execute("UPDATE pipelines SET latest = -4")
    given = document(expr="amount > 2")
    assert ok(s.dispatch("pipeline.save", document=given, dry_run=True))["rev"] == 1
    assert ok(s.dispatch("pipeline.save", document=given))["rev"] == 1
    assert ok(load(s))["rev"] == 1


@pytest.mark.parametrize("column", ["description", "sha256", "saved_at", "ops", "document"])
def test_the_catalog_takes_no_bytes_for_a_text(s, column):
    """One such row would make a whole listing, or a show, no JSON."""
    save(s)
    with pytest.raises(sqlite3.IntegrityError):
        edit(f"UPDATE revisions SET {column} = ?", b"\xff")


@pytest.mark.parametrize("number", ["two", 1.5, 0, None])
def test_the_catalog_takes_no_number_that_is_none(s, number):
    save(s)
    for column in ("revisions SET rev", "revisions SET schema_version", "pipelines SET latest"):
        with pytest.raises(sqlite3.IntegrityError):
            edit(f"UPDATE {column} = ?", number)
    assert ok(load(s))["rev"] == 1


# -- what another toft saved --------------------------------------------------------------------


def as_another_toft(change: Callable[[dict[str, Any]], None], **columns: Any) -> None:
    """Rewrite tenant t's only revision as another toft would have saved it, its sha256 too."""
    ((text,),) = rows("SELECT document FROM revisions")
    data = json.loads(text)
    change(data)
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    held = {"document": text, "sha256": hashlib.sha256(text.encode()).hexdigest(), **columns}
    names = ", ".join(f"{name} = ?" for name in held)
    edit(f"UPDATE revisions SET {names}", *held.values())


def test_a_newer_schema_version_is_listed_with_why_and_refused_when_loaded(s):
    save(s, "newer")

    def newer(data: dict[str, Any]) -> None:
        data["schema_version"] = 3

    as_another_toft(newer, schema_version=3)
    save(s, "orders")
    lines = listed(s)
    assert "version 3" in problem(lines["newer"], "UNSUPPORTED_SCHEMA_VERSION")
    assert "upgrade toft" in lines["newer"]["problem"]["hint"]
    assert lines["orders"]["problem"] is None and lines["orders"]["rev"] == 1
    error = refused(load(s, "newer"), "UNSUPPORTED_SCHEMA_VERSION")
    assert "revision 1 of the pipeline `newer`" in error.message and "upgrade" in error.hint
    (revision,) = show(s, "newer")["revisions"]
    assert revision["steps"] is None
    assert problem(revision, "UNSUPPORTED_SCHEMA_VERSION") == error.message


def test_an_op_this_toft_does_not_have_is_listed_and_shown_with_why(s):
    register(Op("fake_later", OpKind.SQL, KeepArgs))
    given = document("newer")
    given["steps"][1]["op"] = "fake_later"
    ok(s.dispatch("pipeline.save", document=given))
    save(s, "orders")
    del OPS["fake_later"]
    lines = listed(s)
    assert "`fake_later`" in problem(lines["newer"], "INVALID_PIPELINE")
    assert "fake_keep" in lines["newer"]["problem"]["hint"] and lines["orders"]["problem"] is None
    assert loaded_with_why(s, "newer", "`fake_later` is no op")["steps"][1]["op"] == "fake_later"
    (revision,) = show(s, "newer")["revisions"]
    assert [(x["id"], x["op"], x["inputs"]) for x in revision["steps"]] == [
        ("read", "fake_read", []),
        ("big", "fake_later", ["read"]),
    ]
    assert ok(s.dispatch("pipeline.diff", name="newer", a=1, b=1))["changes"] == []


def test_a_field_this_toft_does_not_know_is_loaded_with_a_warning(s):
    save(s)

    def newer(data: dict[str, Any]) -> None:
        data["owner"] = MARKER
        data["steps"][1]["timeout_s"] = 5

    as_another_toft(newer)
    result = load(s)
    assert result.ok, result.errors  # its text is what was saved: nothing is corrupt
    assert "owner" not in result.report["document"]
    (warning,) = result.warnings
    assert warning.code == "PIPELINE_FIELDS_IGNORED"
    assert "`owner`" in warning.message and "`timeout_s` of step 2" in warning.message
    assert MARKER not in warning.message + warning.hint
    save(s)  # a save from here leaves them out: another document, so another revision
    changes = ok(s.dispatch("pipeline.diff", name="orders", a=1, b=2))["changes"]
    assert [(c["step"], c["what"], c["after"]) for c in changes] == [
        (None, "owner", None),
        ("big", "timeout_s", None),
    ]


def test_the_warning_names_a_few_fields_and_no_value_typed_as_one(s):
    save(s)

    def newer(data: dict[str, Any]) -> None:
        data[f"a {MARKER}"] = 1
        data.update({f"later_{n}": n for n in range(50)})

    as_another_toft(newer)
    (warning,) = load(s).warnings
    assert MARKER not in warning.message and warning.message.endswith("`later_11`, ...")


def test_a_listing_does_not_repeat_what_was_typed_as_an_op(s):
    save(s)
    edit("UPDATE revisions SET ops = ?", f"fake_read {MARKER}")
    message = problem(listed(s)["orders"], "INVALID_PIPELINE")
    assert message == "revision 1 of the pipeline `orders`: it uses ops this toft does not have"
    assert ok(load(s))["rev"] == 1  # the document itself is whole


# -- listing and showing ------------------------------------------------------------------------


def test_a_listing_gives_each_pipeline_s_latest_revision_and_description(s):
    assert listed(s) == {}
    save(s, "orders", description="Every order")
    save(s, "orders", expr="amount > 2", description="Big orders")
    kept = save(s, "customers")
    lines = listed(s)
    assert list(lines) == ["customers", "orders"]
    assert (lines["orders"]["rev"], lines["orders"]["description"]) == (2, "Big orders")
    assert lines["customers"] == {
        "id": kept["id"],
        "name": "customers",
        "rev": 1,
        "description": None,
        "saved_at": kept["saved_at"],
        "problem": None,
        **NEVER_RAN,
        "inputs": "Never ran",
        "inputs_detail": {
            "state": "never_ran",
            "last_good_at": None,
            "last_good_rev": None,
            "newer": [],
            "not_known": [],
            "after": [],
        },
    }


def test_a_long_description_is_cut_in_a_listing_and_whole_when_loaded(s):
    save(s, description="x" * 5000)
    line = listed(s)["orders"]
    assert len(line["description"]) == 200 and line["description"].endswith("…")
    assert ok(load(s))["document"]["description"] == "x" * 5000


def test_showing_a_pipeline_lists_its_revisions_with_their_steps(s):
    save(s, expr="amount > 1", description="First")
    kept = save(s, expr="amount > 2")
    shown = show(s)
    assert (shown["id"], shown["latest"], shown["count"]) == (kept["id"], 2, 2)
    assert [(r["rev"], r["description"], r["problem"]) for r in shown["revisions"]] == [
        (2, None, None),
        (1, "First", None),
    ]
    assert shown["revisions"][0]["sha256"] == kept["sha256"]
    assert shown["revisions"][0]["steps"] == [
        {"id": "read", "op": "fake_read", "inputs": [], "sql_sha256": None},
        {"id": "big", "op": "fake_keep", "inputs": ["read"], "sql_sha256": None},
    ]


def test_showing_has_the_steps_as_they_run_whatever_order_the_document_has_them_in(s):
    given = document()
    given["steps"].reverse()
    ok(s.dispatch("pipeline.save", document=given))
    shown = show(s)
    assert [step["id"] for step in shown["steps"]] == ["read", "big"]
    assert shown["graph"] == "read: fake_read\nbig: fake_keep <- read"
    assert [step["id"] for step in ok(load(s))["document"]["steps"]] == ["big", "read"]  # as saved


def test_showing_has_the_latest_revision_however_old_it_is(s):
    for n in range(1, 26):
        save(s, expr=f"amount > {n}")
    save(s, expr="amount > 1")  # taken back: the first is the latest
    shown = show(s)
    assert (shown["latest"], shown["count"]) == (1, 25)
    assert [r["rev"] for r in shown["revisions"]] == [*range(25, 5, -1), 1]
    assert [r["rev"] for r in show(s, limit=1)["revisions"]] == [25, 1]
    assert [r["rev"] for r in show(s, limit=30)["revisions"]] == [*range(25, 0, -1)]


def test_showing_gives_the_newest_revisions_up_to_a_limit(s):
    for n in range(1, 24):
        save(s, expr=f"amount > {n}")
    shown = show(s)
    assert (shown["count"], [r["rev"] for r in shown["revisions"]]) == (23, [*range(23, 3, -1)])
    assert [r["rev"] for r in show(s, limit=2)["revisions"]] == [23, 22]
    assert len(show(s, limit=2**70)["revisions"]) == 23
    refused(s.dispatch("pipeline.show", name="orders", limit=0), "INVALID_PARAMS")


# -- what changed -------------------------------------------------------------------------------


def diff(s: Any, before: dict[str, Any], after: dict[str, Any]) -> list[tuple[Any, ...]]:
    """What `pipeline.diff` says of two documents saved one after the other."""
    a, b = (ok(s.dispatch("pipeline.save", document=d))["rev"] for d in (before, after))
    found = ok(s.dispatch("pipeline.diff", name="orders", a=a, b=b))
    assert found["changed"] == len(found["changes"])
    return [(c["step"], c["what"], c["before"], c["after"]) for c in found["changes"]]


def test_a_diff_lists_what_changed_step_by_step(s):
    before = document(description="Orders", vars={"since": None})
    after = document(expr="amount > 2", description="Big orders", vars={"since": None, "n": 1})
    after["steps"][0]["args"]["rows"] = 10
    after["steps"].append(
        {"id": "out", "op": "fake_store", "inputs": ["big"], "args": {"table": "a.b"}}
    )
    added = '{"args":{"table":"a.b"},"inputs":["big"],"op":"fake_store"}'
    assert diff(s, before, after) == [
        (None, "description", '"Orders"', '"Big orders"'),
        (None, "vars.n", None, "1"),
        ("read", "args.rows", None, "10"),
        ("big", "args.expr", '"amount > 1"', '"amount > 2"'),
        ("out", "step", None, added),
    ]
    back = ok(s.dispatch("pipeline.diff", name="orders", a=2, b=1))["changes"]
    gone = {"step": "out", "what": "step", "before": added, "after": None, "was": None}
    assert back[-1] == gone


def test_a_diff_tells_values_apart_that_are_equal_only_in_python(s):
    values = document(vars={"a": 1, "b": 1, "c": None})
    other = document(vars={"a": 1.0, "b": True})
    assert diff(s, values, other) == [
        (None, "vars.a", "1", "1.0"),
        (None, "vars.b", "1", "true"),
        (None, "vars.c", "null", None),
    ]


def test_a_diff_names_a_key_its_owner_chose(s):
    def adding(columns: dict[str, str]) -> dict[str, Any]:
        given = document()
        given["steps"][1] = {**given["steps"][1], "op": "fake_add", "args": {"columns": columns}}
        return given

    found = diff(s, adding({"Total due": "a", "tax": "b"}), adding({"Total due": "c", "tax": "b"}))
    assert found == [("big", 'args.columns."Total due"', '"a"', '"c"')]


def test_a_diff_says_when_only_the_order_of_the_steps_changed(s):
    after = document()
    after["steps"].reverse()
    assert diff(s, document(), after) == [
        (None, "the order of steps", '["read","big"]', '["big","read"]')
    ]


def chain(
    *steps: tuple[Any, ...], named: Mapping[int, str] = MappingProxyType({})
) -> dict[str, Any]:
    """A pipeline of steps, each (op, args) and taking the one before it, which have no name but
    those at the places in `named`."""
    made: list[dict[str, Any]] = []
    for place, (op, args) in enumerate(steps, 1):
        inputs = [] if op == "fake_read" else [made[-1]["id"]]
        id_ = named.get(place, f"s{place}")
        made.append({"id": id_, "op": op, "inputs": inputs, "args": args})
    return {**document(), "steps": made}


READ = ("fake_read", {"table": "sales.orders"})
KEEP = ("fake_keep", {"expr": "amount > 1"})
ADD = ("fake_add", {"columns": {"net": "amount * 2"}})
STORE = ("fake_store", {"table": "a.b"})


def test_a_step_put_in_between_two_is_that_step_and_what_takes_its_rows(s):
    found = diff(s, chain(READ, KEEP, ADD, KEEP, STORE), chain(READ, ADD, KEEP, ADD, KEEP, STORE))
    assert [(step, what) for step, what, _, _ in found] == [("s3", "inputs"), ("s2", "step")]
    assert found[0][2:] == ('["s1"]', '["s2"]') and '"fake_add"' in found[1][3]
    (first, _) = ok(s.dispatch("pipeline.diff", name="orders", a=1, b=2))["changes"]
    assert first["was"] == "s2"
    back = ok(s.dispatch("pipeline.diff", name="orders", a=2, b=1))["changes"]
    # what took its rows takes those of the first now; it is gone, and its name is another step's
    assert (back[0]["step"], back[0]["what"], back[0]["after"]) == ("s2", "step", None)
    taken = {"what": "inputs", "before": '["s2 (gone)"]', "after": '["s1"]'}
    assert back[1:] == [{"step": "s2", "was": "s3", **taken}]


def test_a_step_that_changed_is_told_apart_from_those_around_it(s):
    more = ("fake_keep", {"expr": "amount > 9"})
    found = diff(s, chain(READ, KEEP, ADD, STORE), chain(READ, more, ADD, STORE))
    assert found == [("s2", "args.expr", '"amount > 1"', '"amount > 9"')]
    found = diff(s, chain(READ, KEEP, STORE), chain(READ, ADD, STORE))  # another op in its place
    assert [(step, what) for step, what, _, _ in found] == [
        ("s2", "args.columns"), ("s2", "args.expr"), ("s2", "op"),
    ]  # fmt: skip
    found = diff(s, chain(READ, KEEP, KEEP, STORE), chain(READ, ADD, more, KEEP, STORE))
    assert [(step, what) for step, what, _, _ in found][-1] == ("s2", "step")


def test_a_step_with_a_name_is_matched_by_it_wherever_it_is(s):
    before = chain(READ, KEEP, ADD, STORE, named={2: "big"})
    more = ("fake_keep", {"expr": "amount > 9"})
    after = chain(READ, ADD, ADD, more, STORE, named={4: "big"})
    found = diff(s, before, after)
    assert ("big", "args.expr", '"amount > 1"', '"amount > 9"') in found
    assert (None, "the order of steps") in [(step, what) for step, what, _, _ in found]


def test_a_step_put_before_thousands_that_are_alike_is_that_one():
    found = changes(chain(READ, *[KEEP] * 6000), chain(READ, ADD, *[KEEP] * 6000))
    assert [(one.step, one.was, one.what) for one in found] == [
        ("s3", "s2", "inputs"), ("s2", None, "step"),
    ]  # fmt: skip
    assert len(changes(chain(READ, *[KEEP] * 3000), chain(READ, *[ADD] * 3001))) > 3000


def test_a_step_stored_without_an_id_is_compared_by_its_place(s):
    """No save leaves one out, and a document changed by hand, its sha256 too, may."""
    given = document()
    del given["steps"][0]["id"]
    given["steps"][1]["inputs"] = ["s1"]
    ok(s.dispatch("pipeline.save", document=given))

    def without(data: dict[str, Any]) -> None:
        del data["steps"][0]["id"]

    as_another_toft(without)
    assert ok(load(s))["document"]["steps"][0]["id"] == "s1"
    given["steps"][0]["args"]["rows"] = 5
    ok(s.dispatch("pipeline.save", document=given))
    changes = ok(s.dispatch("pipeline.diff", name="orders", a=1, b=2))["changes"]
    assert [(c["step"], c["what"]) for c in changes] == [("s1", "args.rows")]


# -- renamed, archived, superseded --------------------------------------------------------------


def rename(s: Any, name: str, to: str) -> Any:
    return s.dispatch("pipeline.rename", name=name, to=to)


def test_a_renamed_pipeline_has_the_same_revisions_under_its_new_name(s):
    kept = save(s, expr="amount > 1")
    save(s, expr="amount > 2")
    assert ok(rename(s, "orders", "orders_daily"))["id"] == kept["id"]
    loaded = ok(load(s, "orders_daily", rev=1))
    assert (loaded["id"], loaded["sha256"]) == (kept["id"], kept["sha256"])
    # what is loaded goes by the name it has now, so saving it again never makes `orders`
    assert loaded["document"]["name"] == "orders_daily"
    assert (show(s, "orders_daily")["count"], list(listed(s))) == (2, ["orders_daily"])
    refused(load(s, "orders"), "PIPELINE_NOT_FOUND")
    again = ok(s.dispatch("pipeline.save", document=ok(load(s, "orders_daily"))["document"]))
    assert (again["id"], again["rev"]) == (kept["id"], 3)
    changes = ok(s.dispatch("pipeline.diff", name="orders_daily", a=2, b=3))["changes"]
    assert [c["what"] for c in changes] == ["name"]


def test_the_old_name_of_a_renamed_pipeline_is_a_new_pipeline_when_saved(s):
    first = save(s, expr="amount > 1")
    ok(rename(s, "orders", "orders_old"))
    second = save(s, expr="amount > 9")
    assert second["id"] != first["id"] and second["rev"] == 1
    assert ok(load(s, "orders_old"))["sha256"] == first["sha256"]
    refused(rename(s, "orders", "orders_old"), "ARTIFACT_EXISTS")
    refused(rename(s, "nothing", "orders_new"), "PIPELINE_NOT_FOUND")
    refused(rename(s, "orders", "Orders New"), "INVALID_NAME")


@pytest.mark.parametrize("status", ["archived", "superseded"])
def test_an_archived_or_superseded_pipeline_is_not_loaded_until_it_is_active(s, status):
    first = save(s, expr="amount > 1")
    newer = {"superseded_by": save(s, "orders_v2")["id"]} if status == "superseded" else {}
    ok(s.dispatch("artifacts.set_status", id=first["id"], status=status, **newer))
    assert "orders" not in listed(s)
    error = refused(load(s), "PIPELINE_NOT_FOUND")
    assert error.message == f"the pipeline `orders` is {status}"
    assert f"toft artifacts set_status {first['id']} active" in error.hint
    # its name is free: saving it makes another pipeline, and touches nothing of the first
    second = save(s, expr="amount > 9")
    assert second["id"] != first["id"] and second["rev"] == 1
    assert ok(load(s))["id"] == second["id"]
    ok(rename(s, "orders", "orders_new"))
    ok(s.dispatch("artifacts.set_status", id=first["id"], status="active"))
    assert ok(load(s))["sha256"] == first["sha256"]


# -- levels -------------------------------------------------------------------------------------


def test_a_tenant_lists_and_loads_personal_s_pipelines_with_the_prefix(s, personal):
    theirs = save(personal, "rates", description="Mine")
    save(personal, "orders", expr="amount > 9")
    save(s, "orders")
    lines = listed(s)
    assert list(lines) == ["orders", "personal:orders", "personal:rates"]
    assert lines["personal:rates"].pop("inputs_detail")["state"] == "in_personal"
    assert lines["personal:rates"] == {
        "id": f"personal:{theirs['id']}",
        "name": "personal:rates",
        "rev": 1,
        "description": "Mine",
        "saved_at": theirs["saved_at"],
        "problem": None,
        **NEVER_RAN,
        "inputs": "Shown in Personal",
    }
    loaded = ok(load(s, "personal:orders", rev=1))
    assert loaded["document"]["steps"][1]["args"] == {"expr": "amount > 9"}
    assert loaded["name"] == loaded["document"]["name"] == "personal:orders"
    assert show(s, "personal:orders")["count"] == 1
    assert ok(s.dispatch("pipeline.diff", name="personal:orders", a=1, b=1))["changes"] == []
    assert list(listed(personal)) == ["orders", "rates"]  # and personal reads no tenant


def test_a_tenant_changes_none_of_personal_s_pipelines(s, personal):
    save(personal, "rates")
    loaded = ok(load(s, "personal:rates"))["document"]  # as given back, unchanged or not
    error = refused(s.dispatch("pipeline.save", document=loaded), "PERSONAL_READ_ONLY")
    assert "personal session" in error.hint
    refused(rename(s, "personal:rates", "mine"), "PERSONAL_READ_ONLY")
    refused(s.personal.dispatch("pipeline.save", document=document()), "PERSONAL_READ_ONLY")
    assert ok(load(personal, "rates"))["rev"] == 1
    assert not catalog_file("t").exists()  # a refused save makes nothing here either


def test_a_personal_session_s_prefix_names_its_own(s, personal):
    save(personal, "personal:rates")
    loaded = ok(load(personal, "personal:rates"))
    assert loaded["name"] == loaded["document"]["name"] == "rates"
    assert ok(s.personal.dispatch("pipeline.load", name="rates"))["name"] == "rates"


def test_an_unknown_name_suggests_the_level_it_is_in(s, personal):
    save(personal, "rates")
    save(s, "orders")
    error = refused(load(s, "rates"), "PIPELINE_NOT_FOUND")
    assert "Did you mean `personal:rates`?" in error.hint
    error = refused(load(s, "personal:rate"), "PIPELINE_NOT_FOUND")
    assert "Did you mean `personal:rates`?" in error.hint and "orders" not in error.hint


def test_an_archived_tenant_reads_its_pipelines_and_saves_none(s):
    save(s)
    s.close()
    tenant_command("tenant.archive", name="t")
    with inline_session("t") as old:
        assert ok(load(old))["rev"] == 1 and list(listed(old)) == ["orders"]
        refused(old.dispatch("pipeline.save", document=document()), "TENANT_ARCHIVED")


UPGRADE = "toft --tenant personal pipeline list"


def test_an_outdated_personal_catalog_is_left_out_with_a_warning(s, personal, monkeypatch):
    save(personal, "rates")
    save(s, "orders")
    later = (*PipelineCatalog.MIGRATIONS, "CREATE TABLE later (x)")
    monkeypatch.setattr(PipelineCatalog, "MIGRATIONS", later)
    result = s.dispatch("pipeline.list")
    (warning,) = result.warnings
    assert warning.code == "CATALOG_OUTDATED" and UPGRADE in warning.hint
    assert [p["name"] for p in result.report["pipelines"]] == ["orders"]
    assert UPGRADE in refused(load(s, "personal:rates"), "CATALOG_OUTDATED").hint
    assert list(listed(personal)) == ["rates"]  # which brings it up to date
    assert "personal:rates" in listed(s)


def test_an_outdated_personal_artifacts_catalog_is_left_out_with_a_warning(
    s, personal, monkeypatch
):
    save(personal, "rates")
    save(s, "orders")
    later = (*ArtifactCatalog.MIGRATIONS, "CREATE TABLE later (x)")
    monkeypatch.setattr(ArtifactCatalog, "MIGRATIONS", later)
    result = s.dispatch("pipeline.list")
    assert [w.code for w in result.warnings] == ["CATALOG_OUTDATED"]
    assert [p["name"] for p in result.report["pipelines"]] == ["orders"]
    refused(load(s, "personal:rates"), "CATALOG_OUTDATED")
    assert "orders" in refused(load(s, "order"), "PIPELINE_NOT_FOUND").hint


# -- the run index ------------------------------------------------------------------------------


def add_run(catalog: PipelineCatalog, run: RunRow) -> None:
    """A run kept as it starts, at its own time, and ended with its status."""
    catalog.start_run(run.run_id, run.pipeline_id, run.rev)
    catalog.end_run(run.run_id, run.status)
    catalog.execute(
        "UPDATE runs SET started_at = ?, finished_at = ? WHERE run_id = ?",
        (run.started_at, run.finished_at, run.run_id),
    )


def run(run_id: str, pipeline_id: str, rev: int, *, day: int = 20) -> RunRow:
    """A run of a pipeline's revision, as `pipeline.record_run` will record it."""
    at = f"2026-12-{day}T09:00:0"
    return RunRow(
        run_id=run_id,
        pipeline_id=pipeline_id,
        rev=rev,
        status="success",
        started_at=f"{at}0.000+00:00",
        finished_at=f"{at}5.000+00:00",
    )


def test_the_newest_run_is_the_one_that_came_in_last_though_the_clock_was_put_back(s):
    id_ = save(s)["id"]
    ahead, now = run("R9", id_, rev=1, day=21), run("R2", id_, rev=1, day=20)
    with PipelineCatalog.for_tenant(s.context) as catalog:
        for each in (ahead, now):
            add_run(catalog, each)
        assert catalog.runs(id_, 10) == [now, ahead] and catalog.runs(id_, 1) == [now]


def test_the_run_index_keeps_each_real_run_once_the_newest_first(s):
    id_ = save(s)["id"]
    save(s, expr="amount > 2")
    first, second = run("R1", id_, rev=1), run("R2", id_, rev=2, day=21)
    with PipelineCatalog.for_tenant(s.context) as catalog:
        for each in (first, second, first):  # recording one again changes nothing
            add_run(catalog, each)
        assert catalog.runs(id_, 10) == [second, first]
        assert catalog.runs(id_, 1) == [second]
        assert catalog.runs("another", 10) == []
