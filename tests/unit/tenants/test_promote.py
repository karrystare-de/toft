"""Promote (`tenant.promote`): copies of what the owner wrote in a tenant, in personal, once a
scan finds nothing of the tenant's in them. Two real sessions, a home each test makes."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import subprocess
import zlib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.cli.main import main
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.session import Session
from toft.storage import projects
from toft.tenants import copies as copying
from toft.tenants.scan import STAND_IN
from toft.testing import add_profile, inline_session, ok, tenant_command
from toft.testing import failed as failed_with

TENANT, DISPLAY = "kestrelco", "Kestrel & Co"
# made up here: none of them was ever a real one
PASSWORD = "Vq9" + "-tern-" + "Lx27"
TOKEN = "ghp_" + "Ab3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zA3bC6"


@pytest.fixture
def s(monkeypatch) -> Iterator[Session]:
    """A session in the tenant, which has a display name and words."""
    monkeypatch.setattr(projects, "find_uv", lambda: "uv")
    tenant_command("tenant.create", name=TENANT, display_name=DISPLAY)
    tenant_command("tenant.set_promote_words", name=TENANT, words=["Halden Mills", "ZX-20417"])
    with inline_session(TENANT) as session:
        yield session


@pytest.fixture
def personal(s) -> Iterator[Session]:
    with inline_session("personal") as session:
        yield session


def note(s: Session, title: str = "Order rules", text: str = "# Rules\n", **more: Any) -> str:
    return ok(s.dispatch("docs.new", title=title, text=text, **more)).report["id"]


def query(s: Session, name: str = "orders", sql: str = "SELECT 1", **more: Any) -> str:
    more = {"engine": "sqlite", **more}
    return ok(s.dispatch("query.save", name=name, sql=sql, **more)).report["id"]


def pipeline(s: Session, name: str = "daily", **step: Any) -> str:
    steps = [{"op": "lake", "args": {"table": "raw.orders"}}, *([step] if step else [])]
    document = {"schema_version": 1, "name": name, "steps": steps}
    return ok(s.dispatch("pipeline.save", document=document)).report["id"]


def project(s: Session, scope: str = "work/fx", level: str = TENANT, **files: str) -> Path:
    """A project with `files` committed too, by its owner."""
    ok(s.dispatch("storage.create", scope=scope, kind="project"))
    root = toft_home() / "tenants" / level / "files" / scope
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    if files:
        git(root, "add", "--all")
        git(root, "commit", "-q", "-m", f"{DISPLAY}: the first load")
    return root


def git(root: Path, *args: str) -> str:
    who = ("-c", "user.name=Ann Lee", "-c", "user.email=ann@kestrelco.test")
    done = subprocess.run(
        ["git", "-C", str(root), *who, "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, text=True, encoding="utf-8",
    )  # fmt: skip
    return done.stdout


def promote(s: Session, *items: str, **params: Any) -> ExecutionResult:
    return s.dispatch("tenant.promote", items=list(items), **params)


def looked(s: Session, *items: str, **params: Any) -> dict[str, Any]:
    """What a dry run says, each copy by its original's id."""
    return dict(ok(promote(s, *items, texts=True, **params)).report)


def one_copy(s: Session, item: str, **params: Any) -> dict[str, Any]:
    (copy,) = looked(s, item, **params)["copies"].values()
    return copy


def found(report: dict[str, Any]) -> list[tuple[str, int, str, str]]:
    return [(f["part"], f["line"], f["kind"], f["matched"]) for f in report["findings"]]


def failed(result: ExecutionResult) -> Issue:
    """The one error of a call that failed, whatever its code."""
    return failed_with(result, result.errors[0].code if result.errors else "")


def names(s: Session) -> list[tuple[str, str]]:
    """Every artifact of the session's own level."""
    level = "tenant" if TENANT in repr(s) else "personal"
    lines = ok(s.dispatch("artifacts.find", status="all", level=level, limit=1000)).report
    return sorted((a["type"], a["name"]) for a in lines["artifacts"])


# -- what qualifies -----------------------------------------------------------------------------


def test_each_kind_of_thing_the_owner_writes_is_copied(s, personal):
    note(s, "Order rules", "# Rules\n\nOne line each.\n", kind="design", tags=["sales/daily"],
         description="How orders are kept")  # fmt: skip
    ok(s.dispatch("docs.set_fields", doc="Order rules", fields={"stage": "building"}))
    query(s, "orders", "SELECT :day", description="What came in")
    pipeline(s, "daily", op="filter", inputs=["s1"], args={"expr": "amount > 1"})
    call = {"operation": "storage.show", "params": {"scope": "raw", "size": True}}
    ok(s.dispatch("runs.preset_save", name="sizes", description="How large", **call))
    project(s, "work/fx", **{"src/fx/rates.py": "RATE = 2\n"})

    items = ["document:Order rules", "query:orders", "pipeline:daily", "preset:sizes",
             "project:work/fx"]  # fmt: skip
    done = ok(promote(s, *items, confirm=True))
    assert (done.report["copied"], done.report["open"]) == (5, 0)

    shown = ok(personal.dispatch("docs.show", doc="Order rules")).report
    assert (shown["text"], shown["kind"]) == ("# Rules\n\nOne line each.\n", "design")
    assert (shown["tags"], shown["description"]) == (["sales/daily"], "How orders are kept")
    assert shown["fields"] == {"stage": "building"}
    shown = ok(personal.dispatch("query.show", name="orders")).report
    assert (shown["sql"], shown["engine"], shown["description"]) == (
        "SELECT :day", "sqlite", "What came in",
    )  # fmt: skip
    copied = ok(personal.dispatch("pipeline.load", name="daily")).report["document"]
    assert copied == ok(s.dispatch("pipeline.load", name="daily")).report["document"]
    shown = ok(personal.dispatch("runs.preset_show", name="sizes")).report
    assert (shown["operation"], shown["params"]) == (call["operation"], call["params"])
    folder = toft_home() / "tenants/personal/files/work/fx"
    assert (folder / "src/fx/rates.py").read_text("utf-8") == "RATE = 2\n"
    ids = {t["id"] for t in done.report["things"]} | {t["copy"] for t in done.report["things"]}
    assert len(ids) == 10  # each copy has an id of its own


@pytest.mark.parametrize(
    ("item", "says"),
    [
        ("raw", "a folder of files"),
        ("scope:raw", "a folder of files"),
        ("raw:rows.csv", "a file in a scope"),
        ("work/fx:inputs/a.csv", "a file in a scope"),
        ("sales", "a lake"),
        ("lake_table:sales.orders", "a lake table"),
        ("table:sales.orders", "a lake table"),
        ("{run}", "a run"),
        ("{scope}", "a folder of files"),
        ("profile:shop", "a profile"),
    ],
)
def test_data_and_runs_are_refused_with_what_qualifies(s, item, says):
    made = ok(s.dispatch("storage.create", scope="raw", kind="folder"))
    ok(s.dispatch("storage.create", scope="sales", kind="lake", alias="sales"))
    project(s, "work/fx")
    error = failed(promote(s, item.format(run=made.run_id, scope=made.report["id"])))
    assert error.code == "NOT_PROMOTED" and says in error.message
    assert "document:TITLE" in error.hint and "project:SCOPE" in error.hint


def test_a_task_stays_and_is_refused_by_name(s):
    id_ = ok(s.dispatch("work.create", title="Agree the columns")).report["id"]
    for item in (id_, "Agree the columns", "task:Agree the columns", "task:no such one"):
        error = failed(promote(s, item))
        assert (error.code, "item 1 is a task:" in error.message) == ("NOT_PROMOTED", True), item
        assert "document:TITLE" in error.hint


def test_what_is_not_there_or_not_clear_is_refused_and_not_repeated(s):
    note(s, "orders")
    query(s, "orders")
    error = failed(promote(s, "query:orders", f"query:{PASSWORD}"))
    assert error.code == "PROMOTE_NOT_FOUND" and "item 2" in error.message
    assert PASSWORD not in f"{error.message} {error.hint}"
    error = failed(promote(s, "orders"))
    assert error.code == "PROMOTE_AMBIGUOUS" and "document:, query:" in error.hint
    assert failed(promote(s)).code == "INVALID_PARAMS"
    assert failed(promote(s, "personal:orders")).code == "NOT_PROMOTED"


def test_an_archived_thing_is_not_promoted(s):
    id_ = query(s)
    ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    error = failed(promote(s, "query:orders"))
    assert error.code == "NOT_PROMOTED" and f"set_status {id_} active" in error.hint


def test_a_thing_is_named_by_its_id_or_in_any_case_and_once(s):
    id_ = note(s, "ADR: Order rules")
    for item in (id_, id_.lower(), "adr: order rules", "document:ADR: Order rules"):
        (thing,) = looked(s, item, "document:ADR: Order rules")["things"]
        assert thing["id"] == id_


# -- the scan -----------------------------------------------------------------------------------


def test_every_part_of_a_thing_is_looked_through(s):
    """The title, the text, the tags, the description, a file's name and what is in it."""
    note(s, "Kick-off with Halden Mills", "# x\nAsk zx-20417.\n", tags=["halden_mills/x"],
         description="From ann@orders.internal")  # fmt: skip
    query(s, "kestrelco_orders", "-- from db7.orders.internal\nSELECT 1")
    pipeline(s, "daily", op="filter", inputs=["s1"], args={"expr": "owner == 'HaldenMills'"})
    params = {"scope": "raw/zx-20417"}
    ok(s.dispatch("runs.preset_save", name="sizes", operation="storage.show", params=params))
    project(s, "work/fx", **{"src/haldenmills/a.py": "HOST = '10.20.30.9'\n"})
    report = looked(s, "document:Kick-off with Halden Mills", "query:kestrelco_orders", "daily",
                    "sizes", "project:work/fx")  # fmt: skip
    assert found(report) == [
        ("text", 2, "word", "zx-20417"),
        ("about", 1, "word", "halden_mills"),
        ("about", 2, "email", "ann@orders.internal"),
        ("SQL", 1, "host", "db7.orders.internal"),
        ("steps", 21, "word", "HaldenMills"),
        ("params", 2, "word", "zx-20417"),
        ("src/haldenmills/a.py", 1, "ip", "10.20.30.9"),
        ("file names", 17, "word", "haldenmills"),
    ]
    named = {c["original"]: c["name_problem"] for c in report["copies"].values()}
    assert "“Halden Mills”" in named["Kick-off with Halden Mills"]
    assert "the tenant's name" in named["kestrelco_orders"]
    assert report["open"] == 10
    assert report["found"] == "1 email address, 1 IP address, 1 hostname, 5 words of the list"


def test_what_the_scan_can_not_read_is_said_of_the_thing(s):
    note(s, text="# Rules\n\n![the plan](plan.png)\n")
    note(s, "Plain", "# Rules\n")
    project(s, **{"a.md": "![x](a.png)\n", "b.md": "![x](b.png)\n", "c.md": "H\u0430lden\n"})
    copies = looked(s, "document:Order rules", "document:Plain", "project:work/fx")["copies"]
    said = {one["original"]: [n for n in one["notes"] if "read" in n] for one in copies.values()}
    assert said == {
        "Order rules": ["Its text holds a picture, which the scan can't read: look at it."],
        "Plain": [],
        "work/fx": [
            "Its a.md and 1 more hold a picture, which the scan can't read: look at it.",
            "Its c.md holds a letter that only looks like a Latin one, which the scan can't read: "
            "look at it.",
        ],
    }


def test_the_display_name_is_looked_for_as_the_name_is():
    tenant_command("tenant.create", name="nwt", display_name="Nordwind Handel")
    with inline_session("nwt") as s:
        note(s, "Rules", "Ask NordwindHandel.\n")
        assert found(looked(s, "Rules")) == [("text", 1, "tenant", "NordwindHandel")]


def test_what_toft_wrote_is_no_finding(s):
    """A tenant may be called as a field of a pipeline: nobody can change that one."""
    tenant_command("tenant.set_promote_words", name=TENANT, words=["lake", "table", "scope"])
    pipeline(s, "daily", op="sql", inputs=["s1"], args={"query": "select 1 as table"})
    params = {"scope": "raw"}
    ok(s.dispatch("runs.preset_save", name="sizes", operation="storage.show", params=params))
    report = looked(s, "daily", "sizes")
    assert [(f["part"], f["matched"], f["around"]) for f in report["findings"]] == [
        ("steps", "table", None)
    ]


def test_a_new_project_as_toft_makes_it_is_clean(s):
    project(s)
    report = looked(s, "project:work/fx")
    assert (found(report), report["open"]) == ([], 0)


def a_design(s: Session, *own: tuple[str, str | None], template: str = "api") -> str:
    """A design with a baseline, its second line ticked, and `own` lines, each ticked too."""
    id_ = ok(s.dispatch("docs.new", title="Orders API", template=template)).report["id"]
    ok(s.dispatch("docs.design_tick", doc=id_, line=2))
    for text, topic in own:
        line = ok(s.dispatch("docs.design_add_line", doc=id_, text=text, topic=topic)).report[
            "line"
        ]
        ok(s.dispatch("docs.design_tick", doc=id_, line=line))
    ok(s.dispatch("docs.set_fields", doc=id_, fields={"stage": "building"}))
    ok(s.dispatch("docs.design_baseline", doc=id_))
    return id_


def checklist(s: Session, id_: str) -> list[tuple[str, str, bool, bool]]:
    lines = ok(s.dispatch("docs.design_show", doc=id_)).report["checklist"]
    return [(one["topic"], one["text"], one["ticked_at"] is not None, one["own"]) for one in lines]


def test_a_design_brings_its_template_its_ticks_and_its_own_lines_and_says_what_stays(s, personal):
    id_ = a_design(s, ("Ask Ana", "Security"), ("- [ ] ## odd: one", None))
    ok(s.dispatch("docs.design_add_line", doc=id_, text="Not done yet", topic="Security"))
    copy = one_copy(s, id_)
    (said,) = [one for one in copy["notes"] if "baseline" in one]
    assert "version 1" in said and "template" in said and "ticks" in said
    made = ok(promote(s, id_, confirm=True))
    assert made.report["things"][0]["thing"] == "document:Orders API"
    (there,) = ok(personal.dispatch("docs.design_list")).report["designs"]
    assert (there["template"], there["stage"], there["baseline"]) == ("api", "building", None)
    assert checklist(personal, there["id"]) == checklist(s, id_)
    assert [one[2:] for one in checklist(s, id_)].count((True, True)) == 2


def test_the_lines_added_to_a_design_are_looked_through_and_can_be_changed(s, personal):
    id_ = a_design(s, ("Ask Halden Mills", "Security"), ("Ask ann@orders.internal", "ZX-20417"))
    report = looked(s, id_)
    assert found(report) == [
        ("checklist", 2, "word", "Halden Mills"),
        ("checklist", 3, "word", "ZX-20417"),
        ("checklist", 4, "email", "ann@orders.internal"),
    ]
    failed_with(promote(s, id_, confirm=True), "PROMOTE_FINDINGS_OPEN")
    changed = {"checklist": "## Security\n- [x] Ask the client\n"}
    ok(promote(s, id_, copies={id_: {"parts": changed}}, confirm=True))
    (there,) = ok(personal.dispatch("docs.design_list")).report["designs"]
    own = [one for one in checklist(personal, there["id"]) if one[3]]
    assert own == [("Security", "Ask the client", True, True)]


def test_a_checklist_that_personal_can_not_read_is_a_problem_of_that_copy(s):
    id_ = a_design(s, ("Ask Ana", "Security"))
    changed = {"parts": {"checklist": "Ask Ana, or not\n"}}
    copy = one_copy(s, id_, copies={id_: changed})
    assert "- [ ]" in copy["problem"] and "Personal won't take it" in copy["problem"]


def test_the_latest_version_is_copied_never_a_draft_or_an_older_one(s, personal):
    id_ = note(s, text="one Halden Mills\n")
    edit = ok(s.dispatch("docs.show", doc=id_)).report["edit"]
    done = ok(s.dispatch("docs.save", doc=id_, text="two\n", base=edit)).report
    ok(s.dispatch("docs.draft", id=id_, text=f"three {PASSWORD}\n", base=done["edit"]))
    copy = one_copy(s, id_)
    assert (copy["parts"]["text"], copy["count"]) == ("two\n", 0)
    assert "version 2 is not saved" in " ".join(copy["notes"])
    ok(promote(s, id_, confirm=True))
    assert ok(personal.dispatch("docs.show", doc="Order rules")).report["text"] == "two\n"


def test_a_query_is_copied_without_its_draft_and_what_its_runs_were_given(s, personal):
    id_ = query(s, "orders", "SELECT 1")
    ok(s.dispatch("query.draft", of=id_, sql="SELECT 1 -- half", after=1))
    ok(s.dispatch("query.draft", of="new", sql="SELECT 2"))
    ok(s.dispatch("query.remember", of=id_, profile="sales", size=50))
    ok(promote(s, "query:orders", confirm=True))
    shown = ok(personal.dispatch("query.show", name="orders")).report
    assert (shown["sql"], shown["count"]) == ("SELECT 1", 1)
    assert ok(personal.dispatch("query.drafts")).report["drafts"] == []
    typed = ok(personal.dispatch("query.typed", of=shown["id"])).report
    assert (typed["sql"], typed["run"]) == (None, None)


def test_a_copy_knows_which_binds_are_secret_and_nothing_of_what_was_typed(s, personal):
    sql = "SELECT :region, :pin"
    id_ = query(s, "orders", sql, secret=["pin"])
    values = {"region": "kept-of-my-shop", "pin": "1234"}
    with inline_session(TENANT, opened_by="console") as page:
        ok(page.dispatch("query.remember", of=id_, profile="sales", values=values))
    ok(promote(s, "query:orders", confirm=True))
    shown = ok(personal.dispatch("query.show", name="orders")).report
    assert (shown["secret_binds"], shown["kept_binds"]) == (["pin"], [])
    assert ok(s.dispatch("query.show", name="orders")).report["kept_binds"] == ["region"]


def test_a_secret_bind_that_the_copy_s_text_has_no_more_keeps_it_from_nothing(s, personal):
    query(s, "orders", "SELECT :region, :pin, :code", secret=["pin", "code"])
    copies = {"query:orders": {"parts": {"SQL": "SELECT :region, :code"}}}
    ok(promote(s, "query:orders", copies=copies, confirm=True))
    assert ok(personal.dispatch("query.show", name="orders")).report["secret_binds"] == ["code"]


def test_a_query_over_the_lakes_says_which_tables_it_needs(s, personal):
    query(s, "eu", "SELECT o.id FROM raw.orders o JOIN raw.regions r USING (id)", engine="lakes")
    query(s, "db", "SELECT o.id FROM raw.orders o")
    notes = one_copy(s, "query:eu")["notes"]
    assert [n.partition(",")[0] for n in notes] == [
        "It names the lake table raw.orders", "It names the lake table raw.regions",
    ]  # fmt: skip
    assert all("Personal has none of that name" in n for n in notes)
    assert one_copy(s, "query:db")["notes"] == []  # a database's own


def test_how_the_console_was_left_stays_in_its_level(s, personal):
    query(s, "orders", "SELECT 1")
    for session, tag in ((s, "halden"), (personal, "mine")):
        ok(session.dispatch("artifacts.keep_screen", screen="queries", changed={"tag": tag}))
    ok(promote(s, "query:orders", confirm=True))
    for session, tag in ((s, "halden"), (personal, "mine")):
        kept = ok(session.dispatch("artifacts.screen", screen="queries")).report["kept"]
        assert kept == {"tag": tag}


# -- a dry run, and what keeps it one -----------------------------------------------------------


def test_without_confirm_it_lists_everything_and_copies_nothing(s, personal):
    note(s, text="# x\nAsk Halden Mills.\n")
    query(s)
    before = names(personal)
    report = dict(ok(promote(s, "document:Order rules", "query:orders")).report)
    assert [(t["thing"], t["to"], t["findings"], t["copy"]) for t in report["things"]] == [
        ("document:Order rules", "Order rules", 1, None),
        ("query:orders", "orders", 0, None),
    ]
    assert found(report) == [("text", 2, "word", "Halden Mills")]
    assert (report["open"], report["copied"]) == (1, 0) and "copies" not in report
    assert names(personal) == before
    assert not [r for r in runs(personal) if r["operation"].startswith("docs")]


def test_while_a_finding_is_open_confirm_copies_nothing_at_all(s, personal):
    note(s, text="Ask Halden Mills.\n")
    query(s)
    before = names(personal)
    result = promote(s, "query:orders", "document:Order rules", confirm=True)
    error = failed(result)
    assert error.code == "PROMOTE_FINDINGS_OPEN" and "1 finding in 1 of 2 things" in error.message
    assert "Edit the copy, or drop the thing" in error.hint and "--replace" in error.hint
    assert found(dict(result.report)) == [("text", 1, "word", "Halden Mills")]
    assert names(personal) == before


# -- the owner's changes ------------------------------------------------------------------------


def test_a_copy_can_be_edited_until_nothing_is_found_and_the_original_stays(s, personal):
    id_ = note(s, "Halden Mills rules", "Ask Halden Mills.\n", description="For Halden Mills")
    change = {"name": "Rules", "parts": {"text": "Ask them, ZX-20417.\n", "about": "For all"}}
    copy = one_copy(s, id_, copies={id_: change})
    assert (copy["count"], copy["name_problem"]) == (1, None)
    change["parts"]["text"] = "Ask them.\n"
    ok(promote(s, id_, copies={id_: change}, confirm=True))
    shown = ok(personal.dispatch("docs.show", doc="Rules")).report
    assert (shown["text"], shown["description"]) == ("Ask them.\n", "For all")
    original = ok(s.dispatch("docs.show", doc=id_)).report
    assert (original["title"], original["text"]) == ("Halden Mills rules", "Ask Halden Mills.\n")


def test_a_terminal_changes_them_by_rename_and_replace(s, personal):
    note(s, "Halden Mills rules", "Ask Halden Mills, or HALDEN_MILLS.\n")
    query(s, "orders", "-- Halden Mills\nSELECT 1")
    what = {
        "rename": {"query:orders": "orders_by_day"},
        "replace": {"Halden Mills": "the shop", "HALDEN_MILLS": "them"},
    }
    ok(promote(s, "Halden Mills rules", "query:orders", confirm=True, **what))
    shown = ok(personal.dispatch("docs.show", doc="the shop rules")).report
    assert shown["text"] == "Ask the shop, or them.\n"
    assert (
        ok(personal.dispatch("query.show", name="orders_by_day"))
        .report["sql"]
        .startswith("-- the shop\n")
    )


def test_a_thing_can_be_left_out_and_still_tells_of_a_credential(s, personal):
    """A password in a sentence is only known for one because another thing says so."""
    query(s, "orders", f"-- password = '{PASSWORD}'\nSELECT 1".replace("password", "db_password"))
    id_ = note(s, text=f"Try {PASSWORD} first.\n")
    left = {"query:orders": {"leave_out": True}}
    report = looked(s, "query:orders", id_, copies=left)
    assert [f["kind"] for f in report["findings"]] == ["credential"]
    assert [t["thing"] for t in report["things"]] == ["document:Order rules"]
    fixed = {**left, id_: {"parts": {"text": "Try it first.\n"}}}
    assert ok(promote(s, "query:orders", id_, copies=fixed, confirm=True)).report["copied"] == 1
    assert ("query", "orders") not in names(personal)
    nothing = promote(s, "query:orders", copies=left, confirm=True)
    assert failed(nothing).code == "NOTHING_TO_PROMOTE"


def test_a_replacement_that_is_in_no_copy_says_so_by_its_place(s, personal):
    note(s, "Rules", f"Ask Halden Mills.\npassword: {PASSWORD}\n")
    query(s, "orders", "-- Halden Mills\nSELECT 1")
    replace = {"Halden Mills": "the shop", "halden mills": "it", PASSWORD: "x"}
    result = ok(promote(s, "Rules", "query:orders", replace=replace))
    said = [w for w in result.warnings if w.code == "REPLACED_NOTHING"]
    assert [w.message.split(" is ")[0] for w in said] == ["replacement 2", "replacement 3"]
    assert "halden" not in str(said) and PASSWORD not in str(result)
    assert result.report["found"] == "1 credential"


def test_changes_that_fit_nothing_are_refused(s):
    query(s)
    for changes in (
        {"rename": {"query:other": "x"}},
        {"copies": {"query:other": {}}},
        {"copies": {"query:orders": {"title": "x"}}},
        {"copies": {"query:orders": {"parts": {"SQL": 1}}}},
        {"copies": {"query:orders": {"parts": {"text": "x"}}}},
        {"copies": {"query:orders": "x"}},
        {"copies": {"query:orders": {"leave_out": "yes"}}},
    ):
        error = failed(promote(s, "query:orders", **changes))
        assert error.code == "INVALID_PARAMS" and "entry 1" in error.message, changes


@pytest.mark.parametrize(
    ("item", "part", "text", "says"),
    [
        ("pipeline:daily", "steps", "{", "no JSON any more, at line 1"),
        ("pipeline:daily", "steps", "[]", "no JSON object"),
        ("preset:sizes", "params", "{'a': 1}", "no JSON any more"),
        ("project:work/fx", "file names", "a.py\n", "have to be"),
        ("project:work/fx", "about", "tags: a\u200bb", "each one that shows"),
        ("project:work/fx", "about", "tags: a//b", "an empty part"),
        ("project:work/fx", "about", "x" * 2001, "over 2000 characters"),
    ],
)
def test_an_edit_that_makes_no_copy_is_told_and_nothing_is_copied(s, item, part, text, says):
    pipeline(s)
    ok(s.dispatch("runs.preset_save", name="sizes", operation="storage.show",
                  params={"scope": "raw"}))  # fmt: skip
    ok(s.dispatch("storage.create", scope="work/fx", kind="project", purpose="Rates"))
    changed = {item: {"parts": {part: text}}}
    copy = one_copy(s, item, copies=changed)
    assert says in copy["problem"]
    error = failed(promote(s, item, copies=changed, confirm=True))
    assert error.code == "PROMOTE_FINDINGS_OPEN" and "1 copy that can't be made" in error.message


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda paths: ["/".join(["..", *paths[0].split("/")]), *paths[1:]], "`.` or `..`"),
        (lambda paths: [paths[1], *paths[1:]], "name one file"),
        (lambda paths: [f"{paths[1]}/x", *paths[1:]], "is where a folder is"),
        (lambda paths: [".git/config", *paths[1:]], "`.git` folder"),
        (lambda paths: ["aux.py", *paths[1:]], "reserved name"),
    ],
)
def test_a_file_can_be_renamed_to_a_name_that_every_machine_takes(s, change, says):
    project(s)
    paths = one_copy(s, "project:work/fx")["parts"]["file names"].splitlines()
    changed = "\n".join(change(paths))
    copy = one_copy(s, "project:work/fx", copies={"project:work/fx": {
        "parts": {"file names": changed}
    }})  # fmt: skip
    assert says in copy["problem"]


# -- names in personal --------------------------------------------------------------------------


def test_a_name_personal_has_is_refused_until_the_copy_has_another(s, personal):
    query(personal, "orders", "SELECT 2")
    note(personal, "order RULES")
    ok(personal.dispatch("storage.create", scope="work", kind="folder"))
    query(s)
    note(s, "Order Rules")
    project(s, "work/fx")
    items = ("query:orders", "document:Order Rules", "project:work/fx")
    problems = [c["name_problem"] for c in looked(s, *items)["copies"].values()]
    assert "Personal has a query of this name" in problems[0]
    assert "Personal has a document of this name" in problems[1]
    assert "no scope sits inside another" in problems[2]
    error = failed(promote(s, *items, confirm=True))
    assert error.code == "PROMOTE_FINDINGS_OPEN" and "3 names to change" in error.message
    other = {"query:orders": "orders_2", "document:Order Rules": "Mine", "project:work/fx": "fx"}
    assert ok(promote(s, *items, rename=other, confirm=True)).report["copied"] == 3
    assert ok(personal.dispatch("query.show", name="orders")).report["sql"] == "SELECT 2"


@pytest.mark.parametrize(
    ("item", "name", "says"),
    [
        ("query:orders", "", "needs a name"),
        ("query:orders", "Orders By Day", "lower-case letters"),
        ("query:orders", "a/b", "lower-case letters"),
        ("query:orders", "orders_haldenmills", "word of the list"),
        ("query:orders", "customers", "Two of what you picked"),
        ("document:Order rules", "a\nb", "one line"),
        ("document:Order rules", f"password: {PASSWORD}", "holds a password"),
        ("document:Order rules", "@last", "starts with @"),
        ("document:Order rules", "personal:x", "starts with personal:"),
        ("project:work/fx", "work//fx", "breaks the name rule"),
        ("project:work/fx", "con", "a Windows reserved name"),
        ("project:work/fx", "notebooks", "the notebook module's own scope"),
        ("project:work/fx", "runtimes", "holds only the runtimes"),
    ],
)
def test_a_name_that_can_not_be_is_told(s, item, name, says):
    query(s)
    query(s, "customers")
    note(s)
    project(s)
    report = looked(s, item, "query:customers", rename={item: name})
    first = next(iter(report["copies"].values()))
    assert says in first["name_problem"], first["name_problem"]
    assert first["problem"] is None  # the text would do under another name
    assert PASSWORD not in json.dumps(report)


@pytest.mark.parametrize(
    ("item", "part", "text", "says"),
    [
        ("query:orders", "SQL", " \n", "`sql` is blank"),
        ("pipeline:daily", "steps", '{"schema_version": 1, "steps": []}', "no steps"),
        ("pipeline:daily", "steps", '{"schema_version": 1, "steps": [{"op": "lakes"}]}', "no op"),
        ("preset:sizes", "params", '{"scop": "raw"}', "unknown parameter `scop`"),
    ],
)
def test_what_personal_would_refuse_is_told_before_anything_is_copied(
    s, personal, item, part, text, says
):
    """Each kind's own operation says it, so there is no other rule here that could be wrong."""
    note(s)
    query(s)
    pipeline(s)
    call = {"operation": "storage.show", "params": {"scope": "raw"}}
    ok(s.dispatch("runs.preset_save", name="sizes", **call))
    query(s, "first")
    before = names(personal)
    changed = {item: {"parts": {part: text}}}
    first, copy = looked(s, "query:first", item, copies=changed)["copies"].values()
    assert (first["problem"], first["name_problem"], copy["name_problem"]) == (None,) * 3
    assert "Personal won't take it" in copy["problem"] and says in copy["problem"]
    assert "toft " not in copy["problem"]  # it is the copy that is changed, and by no command
    error = failed(promote(s, "query:first", item, copies=changed, confirm=True))
    assert error.code == "PROMOTE_FINDINGS_OPEN" and names(personal) == before


def test_a_name_and_a_text_that_personal_refuses_are_both_told(s):
    query(s)
    changed = {"query:orders": {"name": "Halden Mills", "parts": {"SQL": ""}}}
    copy = one_copy(s, "query:orders", copies=changed)
    assert "word of the list" in copy["name_problem"] and "is blank" in copy["problem"]


def test_a_copy_with_a_credential_in_it_is_not_asked_about(s, monkeypatch):
    """What covers it is not the text that will go, and nothing hands it on uncovered."""
    from toft_query.handlers import Save

    query(s, sql=f"SELECT 1 -- password: {PASSWORD}")
    asked = []
    monkeypatch.setattr(Save, "on_handle", lambda self, request: asked.append(request))
    copy = one_copy(s, "query:orders")
    assert (copy["count"], copy["problem"], asked) == (1, None, [])


def test_asking_personal_is_in_neither_history(s, personal):
    query(s)
    before = [r["operation"] for r in runs(personal)]
    ok(promote(s, "query:orders"))
    assert [r["operation"] for r in runs(s)].count("query.save") == 1  # the tenant's own
    assert "query.save" not in before + [r["operation"] for r in runs(personal)]


# -- a pipeline that reads from outside the lakes -----------------------------------------------


def reads(s: Session, *steps: tuple[str, dict[str, Any]], name: str = "daily") -> str:
    """A pipeline with a step for each of `steps`: its op and its args."""
    document = {
        "schema_version": 1,
        "name": name,
        "steps": [{"op": op, "args": args} for op, args in steps],
    }
    return ok(s.dispatch("pipeline.save", document=document)).report["id"]


SAVED = ("source", {"profile": "erp", "saved_query": "orders"})


def test_what_a_pipeline_s_sources_name_is_told(s, personal):
    query(personal)
    project(s)
    reads(
        s,
        ("file", {"scope": "work/fx", "path": "2026/rates_*.csv"}),
        ("source", {"profile": "erp", "query": "SELECT 1"}),
        (
            "api",
            {
                "profile": "shop",
                "path": "v1/{{lookup:branch}}",
                "params": {"a": "{{ lookup:day }}"},
            },
        ),
    )
    notes = one_copy(s, "pipeline:daily")["notes"]
    assert [note for note in notes if "work/fx, which stays. Personal has none" in note]
    for profile in ("erp", "shop"):
        assert [n for n in notes if f"profile {profile}. Profiles never go along" in n]
    for lookup in ("branch", "day"):
        assert [n for n in notes if f"lookup {lookup}, which stays" in n]
    assert len(notes) == 5


def test_a_pipeline_s_sources_are_scanned_like_any_text(s):
    reads(
        s,
        ("source", {"profile": "erp",
                    "query": "SELECT *\nWHERE shop = 'Halden Mills'\n-- ask\nops@halde.internal"}),
        ("source", {"profile": "erp", "query": "SELECT :who", "binds": {"who": "halden mills"}}),
        ("api", {"profile": "shop", "path": "v1/x", "params": {"to": "db7.orders.internal"}}),
        ("file", {"scope": f"raw/{TENANT}", "path": "a.csv"}),
    )  # fmt: skip
    said = [(kind, matched) for _, _, kind, matched in found(looked(s, "pipeline:daily"))]
    assert said == [
        ("word", "Halden Mills"), ("email", "ops@halde.internal"), ("word", "halden mills"),
        ("host", "db7.orders.internal"), ("tenant", TENANT),
    ]  # fmt: skip


@pytest.mark.parametrize("first", ["query:orders", "pipeline:daily"])
def test_a_pipeline_comes_along_with_the_query_it_runs(s, personal, first):
    query(s, sql="SELECT 1")
    query(s, sql="SELECT :day")
    args = {**SAVED[1], "binds": {"day": "2026-12-01"}}
    reads(s, ("source", args))
    items = sorted(["query:orders", "pipeline:daily"], key=lambda item: item != first)
    copies = {c["type"]: c for c in looked(s, *items)["copies"].values()}
    assert copies["pipeline"]["problem"] is None
    assert "query orders, which comes along" in " ".join(copies["pipeline"]["notes"])
    # which revision it runs is for personal to say, of its own
    assert '"rev"' not in copies["pipeline"]["parts"]["steps"]
    assert "sha256" not in copies["pipeline"]["parts"]["steps"]
    done = ok(promote(s, *items, confirm=True))
    assert done.report["copied"] == 2 and done.warnings == ()
    (step,) = ok(personal.dispatch("pipeline.load", name="daily")).report["document"]["steps"]
    kept = ok(personal.dispatch("query.show", name="orders")).report
    assert step["args"] == {**args, "rev": 1, "sha256": kept["sha256"]}
    assert kept["sql"] == "SELECT :day"


@pytest.mark.parametrize("first", ["query:eu", "pipeline:daily"])
def test_a_pipeline_comes_along_with_its_query_over_the_lakes(s, personal, first):
    """Its step names no profile, which SQL of its own would need."""
    sql = "SELECT * FROM sales.orders WHERE region = $region"
    query(s, "eu", sql, engine="lakes")
    args = {"saved_query": "eu", "binds": {"region": "EU"}}
    reads(s, ("source", args))
    items = sorted(["query:eu", "pipeline:daily"], key=lambda item: item != first)
    copies = {c["type"]: c for c in looked(s, *items)["copies"].values()}
    assert copies["pipeline"]["problem"] is None
    assert "query eu, which comes along" in " ".join(copies["pipeline"]["notes"])
    assert not [note for note in copies["pipeline"]["notes"] if "profile" in note]
    done = ok(promote(s, *items, confirm=True))
    assert done.report["copied"] == 2 and done.warnings == ()
    (step,) = ok(personal.dispatch("pipeline.load", name="daily")).report["document"]["steps"]
    kept = ok(personal.dispatch("query.show", name="eu")).report
    assert step["args"] == {**args, "rev": 1, "sha256": kept["sha256"]}
    assert (kept["engine"], kept["sql"]) == ("lakes", sql)


def test_a_pipeline_whose_query_stays_needs_one_of_personal_s(s, personal):
    query(s)
    reads(s, SAVED)
    problem = one_copy(s, "pipeline:daily")["problem"]
    assert "Personal won't take it" in problem and "no query `orders`" in problem
    renamed = looked(s, "pipeline:daily", "query:orders", rename={"query:orders": "orders_2"})
    pipe = next(c for c in renamed["copies"].values() if c["type"] == "pipeline")
    assert "no query `orders`" in pipe["problem"]
    assert "comes along as orders_2: change the name in this copy too" in " ".join(pipe["notes"])
    steps = pipe["parts"]["steps"].replace('"orders"', '"orders_2"')
    changed = {"pipeline:daily": {"parts": {"steps": steps}}, "query:orders": {"name": "orders_2"}}
    ok(promote(s, "pipeline:daily", "query:orders", copies=changed, confirm=True))
    query(personal, sql="SELECT 7")
    query(s, "customers")
    reads(s, SAVED, name="weekly")
    copy = one_copy(s, "pipeline:weekly")
    assert copy["problem"] is None
    assert "Personal has one of that name, and the copy will use it" in " ".join(copy["notes"])


def test_asking_of_a_pipeline_with_a_saved_query_is_in_neither_history(s, personal):
    query(s)
    query(personal)
    reads(s, SAVED)
    before = [[r["operation"] for r in runs(level)] for level in (s, personal)]
    ok(promote(s, "pipeline:daily"))
    mine, theirs = ([r["operation"] for r in runs(level)] for level in (s, personal))
    for asked in ("pipeline.save", "query.show"):
        assert mine.count(asked) == before[0].count(asked)
        assert theirs.count(asked) == before[1].count(asked)


# -- what stays behind --------------------------------------------------------------------------


def test_the_dry_run_says_what_a_copy_names_and_does_not_bring(s, personal):
    note(s, text="See [[Kick-off]], [[personal:MERGE notes]] and ![[flow.png]].\n")
    query(s)
    query(s, "customers")
    query(personal, "customers")
    pipeline(s)
    for name in ("orders", "customers", "personal:customers"):
        ok(s.dispatch("runs.preset_save", name=f"get_{name.replace(':', '_')}",
                      operation="query.fetch_all",
                      params={"name": name, "profile": "shop"}))  # fmt: skip
    report = looked(s, "document:Order rules", "query:orders", "pipeline:daily",
                    "preset:get_orders", "preset:get_customers",
                    "preset:get_personal_customers")  # fmt: skip
    said = {c["original"]: " ".join(c["notes"]) for c in report["copies"].values()}
    assert "1 link to the tenant's own things becomes plain text" in said["Order rules"]
    assert "It shows 1 thing of the tenant's" in said["Order rules"]
    first = next(iter(report["copies"].values()))
    assert first["parts"]["text"] == "See Kick-off, [[MERGE notes]] and flow.png.\n"
    assert "lake table raw.orders, which stays. Personal has none" in said["daily"]
    assert "query orders, which comes along" in said["get_orders"]
    assert "Profiles never go along" in said["get_orders"]
    assert "query customers, which stays. Personal has one" in said["get_customers"]
    assert "query" not in said["get_personal_customers"]  # it names personal's own already
    renamed = looked(s, "preset:get_orders", "query:orders", rename={"query:orders": "orders_2"})
    assert "query orders, which comes along as orders_2: change the name in this copy too" in str(
        renamed["notes"]
    )
    notes = {n["note"]: n["thing"] for n in report["notes"]}
    assert any("lake table raw.orders" in said for said in notes)
    assert set(notes.values()) >= {"document:Order rules", "pipeline:daily", "preset:get_orders"}


def test_a_table_that_a_copy_makes_is_not_asked_for_first(s):
    """Its first run in personal makes it, in a lake that has to be there."""
    pipeline(s, op="write", inputs=["s1"], args={"table": "out.daily"})
    ok(s.dispatch("runs.preset_save", name="get", operation="dataset.fetch_all",
                  params={"table": "raw.orders", "to": "out.daily"}))  # fmt: skip
    for picked in ("pipeline:daily", "preset:get"):
        (first, second) = [n for n in one_copy(s, picked)["notes"] if "lake table" in n]
        assert "raw.orders, which stays. Personal has none" in first
        assert "out.daily, which stays. The copy's first run makes one in personal's lake" in second
        assert "toft --tenant personal storage create out --kind lake" in second


def test_a_preset_s_lookups_and_scope_are_told(s):
    call = {"profile": "shop", "path": "v1/{{lookup:branch}}", "to_scope": "raw"}
    ok(s.dispatch("runs.preset_save", name="day", operation="httpapi.download", params=call))
    notes = " ".join(one_copy(s, "preset:day")["notes"])
    assert "lookup branch, which stays" in notes and "folder of files raw, which stays" in notes


def test_what_a_thing_is_linked_with_stays_and_the_dry_run_says_what_it_is(s, personal):
    rules, other = note(s, text="See [[Columns]].\n"), query(s, "orders")
    alone = note(s, "Columns")
    for title in ("Agree the columns", "Ask for access"):
        task = ok(s.dispatch("work.create", title=title)).report["id"]
        ok(s.dispatch("artifacts.link", source=task, type="related_to", target=rules))
    ok(s.dispatch("artifacts.link", source=rules, type="references", target=other))
    report = looked(s, rules, other, alone)
    said = {c["original"]: c["notes"] for c in report["copies"].values()}
    nothing = "No link is copied, and nothing linked comes along by itself."
    assert said["Order rules"] == [
        "1 link to the tenant's own things becomes plain text. Links to personal's stay.",
        f"It is linked with 1 query, 2 tasks. {nothing}",
    ]
    assert said["orders"] == [f"It is linked with 1 document. {nothing}"]
    assert said["Columns"] == []  # the link to it is in the other's text, and told there
    copy = ok(promote(s, rules, confirm=True)).report["things"][0]["copy"]
    assert ok(personal.dispatch("artifacts.related", id=copy)).report["links"] == []


def test_the_dry_run_says_which_links_will_name_nothing_in_personal(s, personal):
    note(personal, "MERGE notes")
    query(personal, "rates")
    note(s, "Order rules", "[[personal:MERGE notes]], [[personal:rates]] and [[personal:Gone]]\n")
    note(s, "Columns", "# Columns\n")
    query(s, "orders")
    note(s, "Clean", "[[personal:MERGE notes#Flow|there]] and [[Columns]]\n")
    copies = looked(s, "document:Order rules", "document:Clean")["copies"]
    said = {c["original"]: [n for n in c["notes"] if "[[" in n] for c in copies.values()}
    assert said == {
        "Order rules": ["Personal has nothing that this link names: [[Gone]]."],
        "Clean": [],
    }

    # what the owner writes in the copy is read there too, and what comes along is there
    text = "[[Clean]] [[query:orders]] [[orders]] [[columns]] [[scope:rates]] [[rates]] `[[x]]`\n"
    change = {"document:Order rules": {"parts": {"text": text}}}
    looks = looked(s, "document:Order rules", "document:Clean", "query:orders", copies=change,
                   rename={"document:Clean": "Clear"})  # fmt: skip
    notes = next(iter(looks["copies"].values()))["notes"]
    assert (
        "Personal has nothing that these links name: [[Clean]], [[columns]], [[scope:rates]]."
        in (notes)
    )


def test_a_link_s_name_is_looked_through_like_any_text(s, personal):
    old = note(s, "Halden Mills orders", "# Orders\n")
    note(
        s, text="By [[Halden Mills orders]], ![[kestrelco.png]] and [[personal:Kestrelco plan]].\n"
    )
    copy = one_copy(s, "document:Order rules")
    text = copy["parts"]["text"]
    assert text == "By Halden Mills orders, kestrelco.png and [[Kestrelco plan]].\n"
    told = [(f["kind"], text[f["start"] : f["end"]]) for f in copy["findings"]]
    assert told == [("word", "Halden Mills"), ("tenant", "kestrelco"), ("tenant", "Kestrelco")]
    # a name it had is told to nobody
    ok(s.dispatch("docs.save", doc="Order rules", text="By [[Halden Mills orders]].\n"))
    ok(s.dispatch("docs.rename", doc=old, to="Orders"))
    ok(promote(s, "document:Order rules", "document:Orders", confirm=True))
    held = everything(toft_home() / "tenants/personal")
    assert [name for name, data in held if b"halden" in data.lower()] == []
    for title in ("Order rules", "Orders"):
        id_ = ok(personal.dispatch("docs.show", doc=title)).report["id"]
        assert ok(personal.dispatch("artifacts.related", id=id_)).report["links"] == []


def test_a_project_goes_without_its_history_its_data_and_its_notebooks_outputs(s, personal):
    book = {
        "cells": [
            {"cell_type": "code", "execution_count": 3, "metadata": {}, "source": ["1 + 1"],
             "outputs": [{"output_type": "stream", "name": "stdout", "text": ["Halden Mills"]}]},
        ],
        "metadata": {"widgets": {"x": "Halden Mills"}}, "nbformat": 4, "nbformat_minor": 5,
    }  # fmt: skip
    root = project(s, **{"notebooks/a.ipynb": json.dumps(book), "old.txt": "Halden Mills"})
    git(root, "rm", "-q", "old.txt")
    git(root, "commit", "-q", "-m", "gone")
    (root / "inputs/orders.csv").write_text("Halden Mills", encoding="utf-8")
    (root / "later.py").write_text("x = 1\n", encoding="utf-8")
    copy = one_copy(s, "project:work/fx")
    assert copy["count"] == 0
    said = " ".join(copy["notes"])
    assert "git history stays" in said and "1 file has changes that are not committed" in said
    assert "What 1 notebook put out stays" in said
    ok(promote(s, "project:work/fx", confirm=True))
    made = toft_home() / "tenants/personal/files/work/fx"
    assert git(made, "log", "--all", "--format=%an %s").splitlines() == ["toft First commit"]
    cell = json.loads((made / "notebooks/a.ipynb").read_text("utf-8"))["cells"][0]
    assert (cell["outputs"], cell["execution_count"], cell["source"]) == ([], None, ["1 + 1"])
    assert not (made / "later.py").exists() and not (made / "inputs/orders.csv").exists()


def test_a_project_s_code_is_read_as_code_and_its_other_files_are_not(s):
    # each in a project of its own: what is a credential in one text is one in the others too
    names = "connect(user=user, password=secret_of(user))\n"
    project(s, "work/code", **{"src/db.py": names})
    project(s, "work/text", **{"notes.md": names})
    assert found(looked(s, "project:work/code")) == []
    assert found(looked(s, "project:work/text")) == [
        ("notes.md", 1, "credential", "‹connection string, covered›")
    ]


def test_a_document_s_fields_go_along_only_when_one_was_changed(s, personal):
    note(s, "Kafka naming", kind="decision")
    note(s, "Orders", kind="decision")
    ok(s.dispatch("docs.set_fields", doc="Orders", fields={"status": "accepted"}))
    ok(promote(s, "document:Kafka naming", "document:Orders", confirm=True))
    assert [r["operation"] for r in runs(personal)].count("docs.set_fields") == 1
    assert ok(personal.dispatch("docs.show", doc="Orders")).report["fields"] == {
        "status": "accepted"
    }


def test_a_project_says_which_profiles_it_asks_for_and_what_was_a_program(s):
    """No profile goes along, and a copy's files are plain ones."""
    root = project(s, **{"run.sh": "echo 1\n", "load.py": "x = 1\n"})
    text = (root / "pyproject.toml").read_text("utf-8")
    text += '\n[tool.toft.secrets]\nERP = "erp-prod"\nMAIL = "erp-prod"\n'
    (root / "pyproject.toml").write_text(text, encoding="utf-8", newline="\n")
    git(root, "add", "--all")
    git(root, "update-index", "--chmod=+x", "run.sh")
    git(root, "commit", "-q", "-m", "secrets")
    notes = one_copy(s, "project:work/fx")["notes"]
    named = [n for n in notes if "erp-prod" in n]
    assert len(named) == 1 and "vault add" in named[0]
    (marked,) = [n for n in notes if "executable" in n]
    assert "run.sh" in marked and "load.py" not in marked


# -- no trace -----------------------------------------------------------------------------------


def test_personal_keeps_no_trace_of_the_tenant(s, personal):
    note(s, "Order rules", "See [[Kick-off]].\n", tags=["sales"], description="Rules")
    query(s, "orders", "SELECT 1", description="What came in")
    pipeline(s)
    ok(s.dispatch("runs.preset_save", name="sizes", operation="storage.show",
                  params={"scope": "raw"}))  # fmt: skip
    project(s, **{"src/fx/a.py": "x = 1\n"})
    items = ["document:Order rules", "query:orders", "pipeline:daily", "preset:sizes",
             "project:work/fx"]  # fmt: skip
    done = ok(promote(s, *items, confirm=True))
    ids = {t["id"] for t in done.report["things"]} | {r["run_id"] for r in runs(s)}
    ids |= {a["id"] for a in ok(s.dispatch("artifacts.find", status="all", limit=1000,
                                           level="tenant")).report["artifacts"]}  # fmt: skip
    ids.add(s.token)
    assert len(ids) > 15
    held = list(everything(toft_home() / "tenants/personal"))
    assert len(held) > 60
    for needle in (TENANT, "Kestrel", "Ann Lee", "ann@", *ids):
        for spelled in (needle.casefold().encode(), needle.casefold().encode("utf-16-le")):
            where = [name for name, data in held if spelled in data.lower()]
            assert where == [], needle


def everything(folder: Path) -> Iterator[tuple[str, bytes]]:
    """Each file of a level as its bytes, with its name; a git object as what it holds."""
    for path in folder.rglob("*"):
        name = path.relative_to(folder).as_posix()
        if not path.is_file():
            yield name, name.encode()
            continue
        try:
            data = path.read_bytes()
        except PermissionError:  # a session's lock, which its holder alone reads
            assert path.suffix == ".lock"
            data = b""
        if "/.git/objects/" in name and "/pack/" not in name and "/info/" not in name:
            data = zlib.decompress(data)
        yield name, name.encode() + b"\n" + data


# -- history ------------------------------------------------------------------------------------


def runs(s: Session) -> list[dict[str, Any]]:
    return list(ok(s.dispatch("runs.list", all=True, limit=1000)).report["runs"])


def test_the_tenants_history_has_the_promote_and_personals_only_the_copies(s, personal):
    note(s, text="Halden Mills\n")
    query(s)
    ok(promote(s, "query:orders", "document:Order rules"))
    done = ok(promote(s, "query:orders", confirm=True))
    kept = [r for r in runs(s) if r["operation"] == "tenant.promote"]
    assert len(kept) == 2
    shown = ok(s.dispatch("runs.show", run_id=done.run_id)).report
    assert shown["result"]["report"] == {
        "picked": "1 query", "found": "nothing", "open": 0, "copied": 1,
    }  # fmt: skip
    (child,) = [c for c in shown["children"] if c["operation"] == "query.save"]
    assert child["level"] == "personal"
    assert ("query.show", "orders") in [(c["operation"], c["about"]) for c in shown["children"]]
    theirs = [r["operation"] for r in runs(personal)]
    assert "query.save" in theirs and not [o for o in theirs if o.startswith("tenant")]


def test_a_credential_is_found_and_appears_in_no_result_run_or_log(s, personal, caplog):
    texts = [
        f"db_password = '{PASSWORD}'\n",
        f"postgresql://reader:{PASSWORD}@db7.orders.internal/x\n",
        f"Authorization: Bearer {TOKEN}\n",
    ]
    ids = [note(s, f"note {n}", text) for n, text in enumerate(texts)]
    project(s, **{"a.ipynb": json.dumps({"cells": [
        {"cell_type": "code", "metadata": {}, "source": [f'pw = "{PASSWORD}"\n'], "outputs": []}
    ], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}), f"k-{TOKEN}.bin": "\0"})  # fmt: skip
    items = [*ids, "project:work/fx"]
    results = [
        promote(s, *items),
        promote(s, *items, texts=True),
        promote(s, *items, confirm=True),
        promote(s, *items, copies={ids[0]: {"parts": {"text": f"pw: {TOKEN}\n"}}}, texts=True),
        promote(s, *items, rename={ids[0]: PASSWORD}, replace={PASSWORD: TOKEN}),
        promote(s, PASSWORD, f"query:{TOKEN}"),
        promote(s, ids[0], copies={TOKEN: {PASSWORD: 1}}),
    ]
    assert [f["matched"] for f in results[0].report["findings"] if f["kind"] == "credential"] == [
        "‹password, covered›", "‹connection string, covered›", "‹access token, covered›",
        "‹password, covered›",
    ]  # fmt: skip
    # the way to put something else there, which names no credential
    assert (
        "for a credential --replace '‹password, covered›=<from the vault>'"
        in results[2].errors[0].hint
    )
    told = "".join(json.dumps(r.to_dict(), default=str) for r in results) + caplog.text
    catalogs = [
        data
        for level in (TENANT, "personal")
        for name, data in everything(toft_home() / "tenants" / level)
        if "runs" in name or "/logs/" in name or level == "personal"
    ]
    for secret in (PASSWORD, TOKEN):
        assert secret not in told
        assert not [1 for data in catalogs if secret.encode() in data]


def test_a_thing_titled_with_its_password_is_shown_without_it(s, personal):
    """A name alone says nothing of what it is: the text does, and then it is covered in both."""
    id_ = note(s, PASSWORD, f"db_password = '{PASSWORD}'\n")
    given = {id_: {"name": "Order rules", "parts": {"text": "# Rules\n"}}}
    told = [
        promote(s, id_, texts=True),
        promote(s, id_, confirm=True),
        # nothing in the copy has it now: the original is still scanned with it
        promote(s, id_, texts=True, copies=given),
        promote(s, id_, texts=True, copies={id_: given[id_] | {"leave_out": True}}),
        promote(s, id_, confirm=True, copies=given),
    ]
    assert told[0].report["things"][0]["thing"] == "document:‹password, covered›"
    assert told[2].report["copies"][id_]["original"] == "‹password, covered›"
    assert told[4].report["things"][0]["thing"] == "document:‹password, covered›"
    assert told[4].report["copied"] == 1
    assert PASSWORD not in "".join(json.dumps(r.to_dict(), default=str) for r in told)
    assert not [1 for n, data in everything(toft_home() / "tenants/personal")
                if PASSWORD.encode() in data]  # fmt: skip


# -- who may, and where -------------------------------------------------------------------------


def test_it_runs_in_a_tenant_and_not_in_personal(personal):
    error = failed(promote(personal, "query:orders"))
    assert error.code == "PROMOTE_FROM_TENANT" and "toft --tenant NAME" in error.hint


class Promoter(Handler):
    """Promote what the owner wrote, on nobody's word."""

    name, module, safety_tier = "promoter.go", "promoter", "S1"
    params_cls = Params

    def on_handle(self, request: Request) -> Outcome:
        how = {"items": ["orders"], "confirm": True}
        done = self.context.dispatch("tenant.promote", check=False, **how)
        return Outcome(Status.SUCCESS, report={"code": done.errors[0].code})


def test_no_other_module_promotes(s, personal):
    module = ModuleSpec("promoter", ModuleConfig, (Promoter,))
    query(s)
    with inline_session(TENANT, modules=(module,)) as other:
        assert ok(other.dispatch("promoter.go")).report == {"code": "PROMOTE_IS_YOURS"}
    assert names(personal) == []


def test_an_archived_tenant_can_still_be_promoted_from(s, personal):
    query(s)
    tenant_command("tenant.archive", name=TENANT)
    with inline_session(TENANT) as gone:
        assert failed(gone.dispatch("query.save", name="x", sql="SELECT 1", engine="sqlite")).code
        done = ok(promote(gone, "query:orders", confirm=True))
        assert done.run_id in {r["run_id"] for r in runs(gone)}
    assert ("query", "orders") in names(personal)


def test_personals_names_that_can_not_be_read_yet_are_warned_of_and_taken_all_the_same(
    s, monkeypatch
):
    """An older toft made personal's catalog: a tenant only reads it, and reads it not."""
    with inline_session("personal") as before:
        query(before)
    newer = (*ArtifactCatalog.MIGRATIONS, "CREATE TABLE later (id TEXT) STRICT")
    monkeypatch.setattr(ArtifactCatalog, "MIGRATIONS", newer)
    query(s)
    result = promote(s, "query:orders")
    assert [w.code for w in ok(result).warnings] == ["CATALOG_OUTDATED"]
    assert "won't take this name" in str(result.report["things"][0]["problem"])  # it says so itself
    assert promote(s, "query:orders").warnings == ()  # that has brought it up to date


def test_a_process_kept_to_one_tenant_reaches_no_personal(s, personal, monkeypatch):
    query(s)
    monkeypatch.setenv("TOFT_TENANT", TENANT)
    ok(promote(s, "query:orders"))
    assert [w.code for w in promote(s, "query:orders").warnings] == ["TENANT_LOCKED"]
    error = failed(promote(s, "query:orders", confirm=True))
    assert error.code == "TENANT_LOCKED"
    assert ("query", "orders") not in names(personal)


# -- what goes wrong half way -------------------------------------------------------------------


def test_what_changed_since_the_dry_run_is_not_copied(s, personal):
    id_ = note(s, text="one\n")
    seen = one_copy(s, id_)["seen"]
    kept = ok(s.dispatch("docs.show", doc=id_)).report["edit"]
    ok(s.dispatch("docs.save", doc=id_, text="two\n", base=kept))
    error = failed(promote(s, id_, copies={id_: {"seen": seen}}, confirm=True))
    assert error.code == "PROMOTE_CHANGED"
    assert ("document", "Order rules") not in names(personal)
    copy = one_copy(s, id_, copies={id_: {"seen": seen, "parts": {"text": "mine\n"}}})
    assert "changed after you did" in copy["notes"][0] and copy["parts"]["text"] == "mine\n"
    ok(promote(s, id_, copies={id_: {"seen": copy["seen"]}}, confirm=True))


def test_one_that_fails_stops_the_rest_and_the_same_again_makes_no_second_copy(
    s, personal, monkeypatch
):
    from toft_query.handlers import Save

    query(s, "a")
    query(s, "b")
    note(s, "c")
    real, calls = Save.on_handle, []

    def second_fails(self: Any, request: Any) -> Any:
        if request.params.dry_run:
            return real(self, request)
        calls.append(request.params.name)
        if len(calls) == 2:
            raise HandlerError(ErrorCategory.EXTERNAL, "DISK_FULL", "no room", "Make some.")
        return real(self, request)

    monkeypatch.setattr(Save, "on_handle", second_fails)
    result = promote(s, "query:a", "query:b", "document:c", confirm=True)
    assert result.status is Status.PARTIAL and result.report["copied"] == 1
    assert (result.errors[0].code, calls) == ("DISK_FULL", ["a", "b"])
    assert "1 of 3 copies made: number 2 failed" in result.errors[0].message
    assert [bool(t["copy"]) for t in result.report["things"]] == [True, False, False]
    again = failed(promote(s, "query:a", "query:b", "document:c", confirm=True))
    assert again.code == "PROMOTE_FINDINGS_OPEN"
    assert ok(promote(s, "query:b", "document:c", confirm=True)).report["copied"] == 2
    assert [n for t, n in names(personal) if t in ("query", "document")] == ["c", "a", "b"]


def test_a_name_taken_as_it_copies_adds_nothing_to_what_personal_has(s, personal, monkeypatch):
    query(s, sql="SELECT 1")
    from toft_query.handlers import Save

    real, waiting = Save.on_handle, [lambda: query(personal, sql="SELECT 2")]

    def taken_first(self: Any, request: Any) -> Any:
        if waiting and not request.params.dry_run:
            waiting.pop()()
        return real(self, request)

    monkeypatch.setattr(Save, "on_handle", taken_first)
    result = promote(s, "query:orders", confirm=True)
    assert failed(result).code == "QUERY_EXISTS"
    shown = ok(personal.dispatch("query.show", name="orders")).report
    assert (shown["sql"], shown["count"]) == ("SELECT 2", 1)


def test_a_copy_whose_tags_fail_is_made_all_the_same_and_says_so(s, personal, monkeypatch):
    from toft.artifacts.changes import Tag

    id_ = query(s)
    ok(s.dispatch("artifacts.tag", id=id_, tags=["daily"]))

    def fails(self: Any, *args: Any) -> Any:
        raise HandlerError(ErrorCategory.EXTERNAL, "DISK_FULL", "no room", "Make some.")

    monkeypatch.setattr(Tag, "run", fails)
    result = ok(promote(s, "query:orders", confirm=True))
    assert [w.code for w in result.warnings] == ["COPY_NOT_WHOLE"]
    assert ("query", "orders") in names(personal)


def test_what_personal_warns_of_is_said_of_the_copy(s, personal, monkeypatch):
    from toft_query.handlers import Save

    query(s)
    real = Save.on_handle

    def warns(self: Any, request: Any) -> Any:
        said = Issue("SEARCH_BEHIND", "the search index is behind", "Look again later.")
        return dataclasses.replace(real(self, request), warnings=(said,))

    monkeypatch.setattr(Save, "on_handle", warns)
    done = ok(promote(s, "query:orders", confirm=True))
    (warning,) = done.warnings
    (thing,) = done.report["things"]
    assert (warning.code, warning.hint) == ("SEARCH_BEHIND", "Look again later.")
    assert warning.message == f"the copy {thing['copy']} in personal: the search index is behind"


def test_the_copies_are_made_in_one_session_of_personals(s, personal):
    for name in ("a", "b", "c"):
        query(s, name)
    ok(promote(s, "query:a", "query:b", "query:c", confirm=True))
    path = toft_home() / "tenants/personal/catalogs/runs.sqlite"
    with closing(sqlite3.connect(path)) as con:
        made = con.execute("SELECT session_id FROM runs WHERE operation = 'query.save'").fetchall()
    assert len(made) == 3 and len(set(made)) == 1


def test_one_thing_that_can_not_be_read_stops_no_other(s):
    query(s, "good")
    query(s, "bad")
    folder = toft_home() / "tenants" / TENANT / "files/query"
    id_ = ok(s.dispatch("query.show", name="bad")).report["id"]
    (folder / id_ / "1.sql").write_text("changed by hand", encoding="utf-8")
    report = looked(s, "query:good", "query:bad")
    copies = {c["original"]: c for c in report["copies"].values()}
    assert copies["good"]["problem"] is None and "It can't be read" in copies["bad"]["problem"]
    assert failed(promote(s, "query:good", "query:bad", confirm=True))
    ok(promote(s, "query:good", confirm=True))


def test_more_than_can_be_looked_through_is_refused(s, monkeypatch):
    note(s, text="x" * 200)
    monkeypatch.setattr(copying, "MOST_TEXT", 100)
    assert failed(promote(s, "document:Order rules")).code == "PROMOTE_TOO_MUCH"


def test_of_very_many_findings_the_first_are_listed_and_all_are_counted(s):
    ids = [note(s, f"note {n}", "Halden Mills\n" * 600) for n in range(2)]
    result = promote(s, *ids, texts=True)
    report = ok(result).report
    assert [one["findings"] for one in report["things"]] == [600, 600]
    assert report["open"] == 1200 and report["found"] == "1,200 words of the list"
    assert len(report["findings"]) == 1000
    assert sum(len(copy["findings"]) for copy in report["copies"].values()) == 1000
    assert "1,200 findings in 2 of 2" in failed(promote(s, *ids, confirm=True)).message


# -- what it warns of ---------------------------------------------------------------------------


def test_a_tenant_with_no_words_or_a_very_short_name_is_warned_of(s):
    tenant_command("tenant.set_promote_words", name=TENANT, words=[])
    query(s)
    assert [w.code for w in promote(s, "query:orders").warnings] == ["NO_PROMOTE_WORDS"]
    with inline_session("ab") as short:
        query(short, sql="-- ab, and absolutely\nSELECT 1")
        result = promote(short, "query:orders")
        assert [w.code for w in result.warnings] == ["NO_PROMOTE_WORDS", "SHORT_TENANT_NAME"]
        assert found(dict(result.report)) == [("SQL", 1, "tenant", "ab")]


# -- odd things -----------------------------------------------------------------------------


def test_the_hint_to_look_for_more_words_adds_them_and_takes_none_away(monkeypatch):
    tenant_command("tenant.create", name="kx", display_name="Kestrel & Co")
    tenant_command("tenant.set_promote_words", name="kx", words=["Halden Mills"])
    with inline_session("kx") as short:
        note(short)
        (warning,) = promote(short, "document:Order rules").warnings
        assert warning.code == "SHORT_TENANT_NAME"
        assert "toft tenant set-promote-words kx WORD --add" in warning.hint
    # an archived tenant's settings stay as they are
    ok(tenant_command("tenant.archive", name="kx"))
    with inline_session("kx") as archived:
        (warning,) = promote(archived, "document:Order rules").warnings
        assert warning.hint.index("toft tenant unarchive kx") < warning.hint.index("--add")


def test_a_project_with_files_named_like_toft_s_own_parts_keeps_them(s, personal):
    project(s, **{"about": "of the file\n", "file names": "x\n"})
    note = {"project:work/fx": {"parts": {"about": "tags: a, b\nWhat it is for"}}}
    error = failed(promote(s, "project:work/fx", copies=note))
    assert error.code == "INVALID_PARAMS"  # it has no description: `about` is no part of it
    parts = one_copy(s, "project:work/fx")["parts"]
    assert (parts["./about"], parts["./file names"]) == ("of the file\n", "x\n")
    assert "about" in parts["file names"].splitlines()
    ok(promote(s, "project:work/fx", confirm=True))
    folder = toft_home() / "tenants/personal/files/work/fx"
    assert (folder / "about").read_text("utf-8") == "of the file\n"


def test_a_file_of_a_project_can_be_renamed_and_moved(s, personal):
    project(s, **{"src/haldenmills/load.py": "x = 1\n"})
    copy = one_copy(s, "project:work/fx")
    paths = copy["parts"]["file names"].replace("haldenmills", "shop")
    change = {"project:work/fx": {"seen": copy["seen"], "parts": {"file names": paths}}}
    ok(promote(s, "project:work/fx", copies=change, confirm=True))
    folder = toft_home() / "tenants/personal/files/work/fx/src"
    assert (folder / "shop/load.py").exists() and not (folder / "haldenmills").exists()


def test_two_promotes_of_one_thing_at_once_make_one_copy(s, personal):
    query(s)
    with inline_session(TENANT) as other, ThreadPoolExecutor(2) as pool:
        both = list(pool.map(lambda one: promote(one, "query:orders", confirm=True), (s, other)))
    assert sorted(r.status.value for r in both) == ["failed", "success"]
    (lost,) = [r for r in both if r.errors]
    assert failed(lost).code in ("QUERY_EXISTS", "PROMOTE_FINDINGS_OPEN")
    assert ok(personal.dispatch("query.show", name="orders")).report["count"] == 1


def test_the_last_thing_is_then_the_copy_which_the_tenant_reads_as_personals(s, personal):
    query(s)
    (thing,) = ok(promote(s, "query:orders", confirm=True)).report["things"]
    last = ok(s.dispatch("artifacts.get", id="@last")).report
    assert (last["id"], last["name"]) == (f"personal:{thing['copy']}", "personal:orders")


def test_a_terminal_says_what_was_found_and_ends_with_1_while_it_is_open(s, capsys):
    note(s, text=f"Ask Halden Mills.\ndb_password = '{PASSWORD}'\n")
    call = ["--tenant", TENANT, "tenant", "promote", "Order rules"]
    assert main(call) == 0
    out, err = capsys.readouterr()
    assert "found: 1 credential, 1 word of the list" in out and "copied: 0" in out
    assert PASSWORD not in out + err
    assert main([*call, "--confirm"]) == 1
    out, err = capsys.readouterr()
    cover = "‹password, covered›"
    assert "PROMOTE_FINDINGS_OPEN" in err and f"--replace '{cover}={STAND_IN}'" in err
    changed = ["--replace", "Halden Mills=them", "--replace", f"{cover}={STAND_IN}"]
    assert main([*call, *changed, "--rename", "Order rules=Rules", "--confirm"]) == 0
    assert "copied: 1" in capsys.readouterr().out
    with inline_session("personal") as mine:
        shown = ok(mine.dispatch("docs.show", doc="Rules")).report
    assert shown["text"] == f"Ask them.\ndb_password = '{STAND_IN}'\n"


def test_the_names_that_the_tenant_keeps_of_a_database_stay_in_it(s, personal, tmp_path):
    """`db.load_names`: what an employer's server calls its tables is the employer's."""
    with closing(sqlite3.connect(tmp_path / "erp.db")) as db, db:
        db.execute("CREATE TABLE halden_payroll (halden_salary INTEGER)")
    add_profile(s, "erp", "sqlite", settings={"path": str(tmp_path / "erp.db")})
    ok(s.dispatch("db.load_names", profile="erp"))
    (table,) = ok(s.dispatch("db.names", profile="erp")).report["tables"]
    ok(s.dispatch("db.load_columns", profile="erp", table=table["number"]))
    items = [note(s), query(s), pipeline(s)]
    ok(promote(s, *items))
    levels = toft_home() / "tenants"
    files = [p for p in toft_home().rglob("*") if p.is_file() and p.suffix != ".lock"]
    with_it = {p.relative_to(toft_home()) for p in files if b"halden_" in p.read_bytes()}
    assert Path("tenants", TENANT, "catalogs", "db.sqlite") in with_it
    assert {p.parts[:2] for p in with_it} == {("tenants", TENANT)}
    assert not (levels / "personal" / "catalogs" / "db.sqlite").exists()
