"""Screen 19, Lakes (ticket 69), as its page asks for it: every look is no run, a change is one,
what reads a whole table is a job, and personal's tables are read-only from a tenant."""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft.console.screens import lakes
from toft.console.starts import ENDED_KEPT
from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.testing import inline_session, ok

from .conftest import Browser, failed, kept_under, over_own_sessions, result, until

ACME = "/api/levels/acme/"
ORDERS = f"{ACME}lakes/table/sales.orders"
UNIQUE = [{"type": "unique", "columns": ["id"], "level": "error"}]


def lake(alias: str, **fields: Any) -> dict[str, Any]:
    return {"id": alias, "name": f"work/{alias}", "kind": "lake", "status": "active",
            "classification": None, "alias": alias, "owner": None, "purpose": None,
            **fields}  # fmt: skip


def table(name: str, level: str = "internal") -> dict[str, Any]:
    return {"lake": name.split(".")[0], "table": name, "artifact_id": f"A-{name}",
            "level": level, "registered": True}  # fmt: skip


# -- the list --------------------------------------------------------------------------------------


def test_each_lake_has_its_tables_and_personals_come_after(start):
    answers = {
        "storage.list": {"scopes": [lake("sales", classification="confidential"), lake("empty")]},
        "dataset.tables": {"tables": [table(f"sales.{n}", "confidential") for n in "ab"]},
        "personal:storage.list": {"scopes": [lake("mine", purpose="My own")]},
        "personal:dataset.tables": {"tables": [table("mine.budget")]},
    }  # fmt: skip
    up = start(answers)
    said = up.browser.get(ACME + "lakes").json()
    assert {how for how, *_ in up.calls} == {"read"}
    assert [(one["alias"], one["personal"]) for one in said["lakes"]] == [
        ("empty", False), ("sales", False), ("personal:mine", True),
    ]  # fmt: skip
    empty, sales, mine = said["lakes"]
    assert empty["tables"] == [] and empty["classification"] == "internal"
    assert sales["classification"] == "confidential"
    assert [row["table"] for row in sales["tables"]] == ["sales.a", "sales.b"]
    assert mine["tables"] == [{"table": "personal:mine.budget", "artifact_id": "A-mine.budget"}]
    assert (mine["purpose"], said["more"]) == ("My own", 0)


def test_a_level_with_no_lake_asks_for_no_table(start):
    up = start({"storage.list": {"scopes": []}})
    assert up.browser.get(ACME + "lakes").json()["lakes"] == []
    assert "dataset.tables" not in {operation for _, operation, _ in up.calls}


def test_personals_lakes_that_cant_be_read_are_a_warning_and_the_levels_own_stay(start):
    answers = {
        "storage.list": {"scopes": [lake("sales")]},
        "dataset.tables": {"tables": [table("sales.a")]},
        "personal:storage.list": failed("storage.list", "CATALOG_OLD", ErrorCategory.CONFLICT),
    }
    said = start(answers).browser.get(ACME + "lakes").json()
    assert [one["alias"] for one in said["lakes"]] == ["sales"]
    assert [warning["code"] for warning in said["warnings"]] == ["CATALOG_OLD"]


def test_a_lake_whose_folder_is_gone_says_so_in_its_own_place(start):
    """An empty lake is a new one; this one had tables, or has them elsewhere."""

    def tables(session: Any, lake: str | None = None) -> Any:
        gone = [
            Issue("LAKE_FOLDER_MISSING", f"the folder of lake {alias} is missing", f"Put {alias}.")
            for alias in ("lost", "old")
            if lake in (None, alias)
        ]
        odd = Issue("TABLE_SKIPPED", "'work/new/x' is not listed", "Look.")
        some = [table("sales.a")] if lake is None else []
        return result("dataset.tables", {"tables": some}, status=Status.SUCCESS,
                      warnings=(*gone, odd) if lake in (None, "new") else gone)  # fmt: skip

    listed = {"scopes": [lake(alias) for alias in ("sales", "old", "new", "lost")]}
    up = start({"storage.list": listed, "dataset.tables": tables})
    said = up.browser.get(ACME + "lakes").json()
    assert {one["alias"]: one["problem"] for one in said["lakes"]} == {
        "lost": {"code": "LAKE_FOLDER_MISSING", "message": "the folder of lake lost is missing",
                 "hint": "Put lost."},
        "new": None,
        "old": {"code": "LAKE_FOLDER_MISSING", "message": "the folder of lake old is missing",
                "hint": "Put old."},
        "sales": None,
    }  # fmt: skip
    assert [warning["code"] for warning in said["warnings"]] == ["TABLE_SKIPPED"]


def test_a_very_long_list_is_cut_and_says_so(start, monkeypatch):
    monkeypatch.setattr(lakes, "TABLES", 3)
    answers = {
        "storage.list": {"scopes": [lake("a"), lake("b")]},
        "dataset.tables": {"tables": [table(f"{of}.t{i}") for of in "ab" for i in range(4)]},
    }
    said = start(answers).browser.get(ACME + "lakes").json()
    assert [len(one["tables"]) for one in said["lakes"]] == [3, 0] and said["more"] == 5


def test_global_counts_lakes_and_tables_and_names_none(start):
    skipped = Issue("TABLE_SKIPPED", "'work/sales/secret-name' is not listed", "Look.")
    listed = result("dataset.tables", {"tables": [table("sales.a"), table("sales.b")]},
                    status=Status.SUCCESS, warnings=(skipped,))  # fmt: skip
    up = start({"storage.list": {"scopes": [lake("sales")]}, "dataset.tables": listed})
    reply = up.browser.get(ACME + "lakes/count")
    assert reply.json() == {"lakes": 1, "tables": 2, "warnings": []}


def test_the_facts_of_tables_are_asked_of_the_level_that_has_them(start):
    def told(session: Any, tables: list[str], marks: list[str]) -> dict[str, Any]:
        return {"tables": [{"table": name, "mark": mark} for name, mark in zip(tables, marks,
                strict=True)], "left": []}  # fmt: skip

    up = start({"dataset.facts": told, "personal:dataset.facts": told})
    asked = {"tables": ["sales.a", "personal:mine.b", "sales.c"], "marks": ["1", "2", "3"]}
    said = up.browser.post(ACME + "lakes/facts", asked).json()
    assert [(row["table"], row["mark"]) for row in said["tables"]] == [
        ("sales.a", "1"), ("sales.c", "3"), ("personal:mine.b", "2"),
    ]  # fmt: skip
    assert {how for how, *_ in up.calls} == {"read"}


def test_what_a_part_leaves_is_named_and_the_next_part_waits(start):
    part = {"tables": [{"table": "sales.a"}], "left": ["sales.c"]}
    up = start({"dataset.facts": part, "personal:dataset.facts": {"tables": [], "left": []}})
    asked = {"tables": ["sales.a", "personal:mine.b", "sales.c"], "marks": ["", "", ""]}
    said = up.browser.post(ACME + "lakes/facts", asked).json()
    assert said["left"] == ["sales.c", "personal:mine.b"]
    assert len(up.calls) == 1


def test_what_a_part_leaves_of_personals_tables_has_the_name_that_the_page_asked_for(start):
    up = start({"personal:dataset.facts": {"tables": [{"table": "mine.a"}], "left": ["mine.b"]}})
    names = ["personal:mine.a", "personal:mine.b"]
    said = up.browser.post(ACME + "lakes/facts", {"tables": names, "marks": ["", ""]}).json()
    assert [row["table"] for row in said["tables"]] == names[:1] and said["left"] == names[1:]


def test_an_archived_lake_and_many_entries_that_are_no_table_are_said(start):
    skipped = [Issue("TABLE_SKIPPED", f"'work/old/{n}' is not listed", "Look.") for n in range(14)]
    tables = result("dataset.tables", {"tables": [table("old.a")]}, status=Status.SUCCESS,
                    warnings=tuple(skipped))  # fmt: skip
    scopes = [lake("old", status="archived"), lake("sales")]
    said = start({"storage.list": {"scopes": scopes}, "dataset.tables": tables}).browser.get(
        ACME + "lakes"
    ).json()  # fmt: skip
    assert [one["archived"] for one in said["lakes"]] == [True, False]
    assert len(said["warnings"]) == lakes.SKIPPED + 1
    assert said["warnings"][-1]["message"].startswith("4 more entries")


def test_a_very_wide_table_and_a_very_long_rule_are_cut_and_say_so(start, monkeypatch):
    monkeypatch.setattr(lakes, "COLUMNS", 2)
    rules = [{"type": "sql", "sql": "é" * 600, "level": "error"}]
    shown = {
        "table": "sales.a", "level": "internal", "contract": {"count": 1, "rules": rules},
        "columns": [{"name": name, "type": "int64"} for name in "abcde"],
    }  # fmt: skip
    said = start({"dataset.show": shown}).browser.get(ACME + "lakes/table/sales.a").json()
    assert ([column["name"] for column in said["columns"]], said["more_columns"]) == (["a", "b"], 3)
    (rule,) = said["contract"]["rules"]
    assert len(rule["holds"]) == lakes.HOLDS_MAX and rule["holds"].endswith("…")
    assert "é" * 600 in said["contract"]["text"]  # as it was typed, to be edited


def test_each_link_says_which_way_it_goes_and_those_of_others_are_left_out(start):
    def node(id_: str) -> dict[str, Any]:
        shown = {"A": ("document", "design")}.get(id_, ("lake_table", None))
        about = dict(zip(("type", "kind"), shown, strict=True))
        return {"id": id_, "name": id_.lower(), "status": "active", **about}

    links = [("A", "T"), ("T", "B"), ("A", "B"), ("T", "T")]
    drawn = {
        "nodes": [node(id_) for id_ in "TAB"],
        "links": [{"source": s, "target": t, "type": "derived_from"} for s, t in links],
    }
    at = f"{ORDERS}/links?artifact=T"
    cut = tuple(Issue(f"GRAPH_{of}CUT", "too many", "Narrow it.") for of in ("", "RUNS_"))
    graph = result("artifacts.graph", drawn, warnings=cut)
    said = start({"artifacts.graph": graph}).browser.get(at).json()
    assert [(link["id"], link["out"]) for link in said["links"]] == [("A", False), ("B", True)]
    assert [link["kind"] for link in said["links"]] == ["design", None]  # it opens on its own page
    assert [one["code"] for one in said["warnings"]] == ["GRAPH_CUT"]  # its runs are not here


LOOKS = {
    "the list": ("GET", "lakes"),
    "the count": ("GET", "lakes/count"),
    "the last runs": ("GET", "lakes/last"),
    "the facts": ("POST", "lakes/facts"),
    "a table": ("GET", "lakes/table/sales.orders"),
    "its history": ("GET", "lakes/table/sales.orders/history"),
    "a rule's statement": ("GET", "lakes/table/sales.orders/rule?place=1&version=0&checked_as=A"),
    "its links": ("GET", "lakes/table/sales.orders/links?artifact=A"),
    "why a job can't start": ("GET", "lakes/table/sales.orders/job/check"),
}


@pytest.mark.parametrize("look", LOOKS)
def test_no_look_waits_for_a_call_of_the_level_nor_holds_one_up(start, look):
    making, go = threading.Event(), threading.Event()

    def slow(session: Any, **params: Any) -> dict[str, Any]:
        making.set()
        assert go.wait(30)
        return {"runs": []}

    shown = {"table": "sales.orders", "level": "internal", "contract": {"count": 0}, "columns": []}
    up = start({
        "runs.list": slow,
        "runs.latest": {"latest": [], "by_param": []},
        "dataset.show": shown,
        "dataset.history": {"versions": []},
        "dataset.rule_query": {"table": "sales.orders", "version": 0, "sql": "", "others": []},
        "dataset.facts": {"tables": [], "left": []},
        "artifacts.graph": {"nodes": [], "links": []},
    })  # fmt: skip
    call = threading.Thread(target=up.browser.get, args=(ACME + "runs",))
    call.start()
    method, path = LOOKS[look]
    try:
        assert making.wait(30)
        began = time.monotonic()
        body = b'{"tables": [], "marks": []}' if method == "POST" else None
        assert up.browser.ask(method, ACME + path, body).status == 200
        assert time.monotonic() - began < 20 and not go.is_set()
    finally:
        go.set()
        call.join(30)
    assert not call.is_alive()


@pytest.mark.parametrize(
    "asked",
    [
        {"tables": ["sales.a"], "marks": []},
        {"tables": "sales.a", "marks": [""]},
        {"tables": [1], "marks": [""]},
        {"tables": ["sales.a"] * (lakes.ASKED + 1), "marks": [""] * (lakes.ASKED + 1)},
    ],
)
def test_a_question_about_tables_that_is_none_is_refused(start, asked):
    error = start({}).browser.post(ACME + "lakes/facts", asked).error
    assert error["code"] == "INVALID_REQUEST" and error["hint"]


def ran(value: str, run_id: str, *codes: str, status: str = "", **kept: Any) -> dict[str, Any]:
    return {"value": value, "run_id": run_id, "operation": "dataset.write",
            "status": status or ("failed" if codes else "success"),
            "started_at": "2026-12-22T09:00:00+00:00", "finished_at": "2026-12-22T09:00:01+00:00",
            "opened_by": "console", "parent_operation": None, "codes": list(codes),
            "report": kept}  # fmt: skip


def test_the_last_write_of_a_table_is_told_by_the_tables_id_and_else_by_its_name(start):
    """One that was tested, or written, kept the table's id: its lake may have another alias
    since. One that failed before, or runs still, has the name it was asked with alone. Which of
    the two is the last, and what it says of the rows, is the page's `trust.ts` to say."""

    def latest(session: Any, operations: list[str], **params: Any) -> dict[str, Any]:
        if operations == ["dataset.check"]:
            assert params == {"key": "checked_as", "tell": ["broken"]}
            checked = ran("C1@4.a", "R9", "RULE_FAILED", broken="2:6")
            return {"latest": [checked], "by_param": [], "since": None}
        assert params == {"key": "table_id", "param": "table", "dry_runs": False,
                          "tell": ["contract_id", "broken", "mode"]}  # fmt: skip
        return {
            "latest": [
                ran("L/a", "R1", contract_id=None, broken=None),
                ran("L/b", "R2", "CONTRACT_FAILED", contract_id="C2", broken="1:3"),
                # its rows are there: the catalog was busy as it was registered
                ran("L/c", "R3", "CATALOG_BUSY", contract_id="C3", broken=None),
            ],
            "by_param": [ran("s.d", "R4", status="running", contract_id=None, broken=None)],
            "since": None,
        }

    said = start({"runs.latest": latest}).browser.get(ACME + "lakes/last").json()
    told = {of: {key: (one["run_id"], one["status"], one["refused"], one["contract_id"],
                       one["broken"]) for key, one in said[of].items()}
            for of in ("writes", "named")}  # fmt: skip
    assert told == {
        "writes": {
            "L/a": ("R1", "success", False, None, None),
            "L/b": ("R2", "failed", True, "C2", "1:3"),
            "L/c": ("R3", "failed", False, "C3", None),
        },
        "named": {"s.d": ("R4", "running", False, None, None)},
    }
    (check,) = said["checks"].values()
    assert (check["status"], check["broken"]) == ("failed", "2:6")
    assert {"started_at", "finished_at", "operation", "opened_by"} < set(check)


# -- over toft's own sessions ----------------------------------------------------------------------


def rows(n: int = 3) -> pa.Table:
    return pa.table({"id": list(range(n)), "name": [f"name {i}" for i in range(n)]})


@pytest.fixture
def page() -> Iterator[Browser]:
    """A browser in a console over sessions whose runtime calls run in this process, on tenant
    acme, whose lake `sales` has a table `orders`, beside personal's `mine.budget`."""

    def session(level: str, environment: str | None = None) -> Any:
        return inline_session(level, environment=environment)

    with session("acme") as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake", alias="sales"))
        ok(s.dispatch("dataset.write", rows(), table="sales.orders"))
    with session("personal") as s:
        ok(s.dispatch("storage.create", scope="mine", kind="lake", classification="restricted"))
        ok(s.dispatch("dataset.write", rows(2), table="mine.budget"))
    with over_own_sessions(session, open_in=session) as browser:
        yield browser


def runs(level: str = "acme") -> list[dict[str, Any]]:
    with inline_session(level) as s:
        return s.read("runs.list", all=True, limit=200).report["runs"]


def shown(page: Browser, table: str = "sales.orders") -> dict[str, Any]:
    reply = page.get(f"{ACME}lakes/table/{table}")
    assert reply.status == 200, reply.text
    return reply.json()


def ended(page: Browser, begun: dict[str, Any], of: str = "lakes/answer") -> dict[str, Any]:
    assert begun["started"], begun
    at = f"{ACME}{of}/{begun['started']}"
    return until(lambda: said if (said := page.get(at).json())["ended"] else None)


def test_a_table_shows_what_it_holds_and_looking_is_no_run(page):
    before = len(runs())
    listed = page.get(ACME + "lakes").json()["lakes"]
    assert [one["alias"] for one in listed] == ["sales", "personal:mine"]
    assert listed[1]["classification"] == "restricted"
    names = [row["table"] for one in listed for row in one["tables"]]
    assert names == ["sales.orders", "personal:mine.budget"]
    told = page.post(ACME + "lakes/facts", {"tables": names, "marks": ["", ""]}).json()
    assert [row["rows"] for row in told["tables"]] == [3, 2]
    said = shown(page)
    assert (said["version"], said["rows"], said["files"]) == (0, 3, 1)
    assert said["columns"] == [{"name": "id", "type": "int64"}, {"name": "name", "type": "string"}]
    assert (said["level"], said["classification"]) == ("acme", "internal")
    assert said["contract"] == {"count": 0, "rules": [], "text": ""}
    same = page.get(f"{ORDERS}?mark={said['mark']}").json()
    assert same == {"same": True, "archived_lakes": [], "warnings": []}
    assert page.get(f"{ORDERS}?mark=old").json() == said
    versions = page.get(f"{ORDERS}/history").json()
    assert [v["run_id"] for v in versions["versions"]] == [said["run_id"]]
    assert page.get(f"{ORDERS}/links?artifact={said['artifact_id']}").json()["links"] == []
    writes = page.get(ACME + "lakes/last").json()["writes"]
    assert writes[said["table_id"]]["run_id"] == said["run_id"]
    assert [row["table_id"] for row in told["tables"]][0] == said["table_id"]
    assert page.get(ACME + "lakes/count").json()["tables"] == 1
    assert len(runs()) == before
    assert str(toft_home()) not in json.dumps([listed, told, said, versions])


def test_a_page_with_an_old_mark_reads_the_tables_log_once(page, monkeypatch):
    """The log of ten thousand versions takes seconds, and was read to compare the mark too."""
    from toft_dataset.types.delta import tables as engine

    mark, read, really = shown(page)["mark"], [], engine.describe
    with monkeypatch.context() as patch:
        patch.setattr(engine, "describe", lambda found: read.append(1) or really(found))
        assert page.get(f"{ORDERS}?mark=old").json()["mark"] == mark and read == [1]
        assert page.get(f"{ORDERS}?mark={mark}").json()["same"] and read == [1]


def test_no_value_of_a_table_is_in_what_a_look_says(page):
    with inline_session("acme") as s:
        ok(s.dispatch("dataset.write", rows(9), table="sales.orders", mode="merge", keys=["id"]))
    texts = [page.get(ORDERS).text, page.get(f"{ORDERS}/history").text]
    texts.append(page.post(ACME + "lakes/facts", {"tables": ["sales.orders"], "marks": [""]}).text)
    assert not any("name 8" in text or "predicate" in text for text in texts)
    assert page.get(f"{ORDERS}/history").json()["versions"][0]["operation"] == "MERGE"


def test_the_history_says_who_made_each_version(page):
    with inline_session("acme") as s:
        ok(s.dispatch("dataset.fetch_all", table="sales.orders", to="sales.copied"))
    (first,) = page.get(f"{ORDERS}/history").json()["versions"]
    assert first["maker"]["run_id"] == first["run_id"]
    assert first["maker"]["parent_operation"] is None
    (copied,) = page.get(f"{ACME}lakes/table/sales.copied/history").json()["versions"]
    assert copied["maker"]["parent_operation"] == "dataset.fetch_all"
    (theirs,) = page.get(f"{ACME}lakes/table/{BUDGET}/history").json()["versions"]
    assert theirs["run_id"] and theirs["maker"] is None  # its run is in Personal's history


def test_a_note_that_holds_the_consoles_own_link_is_not_shown_nor_sent_back_changed(page):
    """Elsewhere it is taken out of an answer: what is left here would be saved as the note."""
    with inline_session("acme") as s:
        note = f"See {page.console.link} for more."
        ok(s.dispatch("dataset.annotate", table="sales.orders", note=note))
    assert page.get(ORDERS).error["code"] == "HOLDS_LINK"


def test_a_long_history_gives_a_part_and_says_that_there_is_more(page):
    with inline_session("acme") as s:
        for _ in range(3):
            ok(s.dispatch("dataset.write", rows(1), table="sales.orders"))
    said = page.get(f"{ORDERS}/history?limit=2").json()
    assert [v["version"] for v in said["versions"]] == [3, 2] and said["more"]
    said = page.get(f"{ORDERS}/history?limit=50").json()
    assert [v["version"] for v in said["versions"]] == [3, 2, 1, 0] and not said["more"]


def test_a_table_that_is_gone_says_what_to_do(page):
    with inline_session("acme") as s:
        ok(s.dispatch("dataset.drop", table="sales.orders"))
    for reply in (page.get(ORDERS), page.get(f"{ORDERS}/history")):
        assert (reply.status, reply.error["code"]) == (404, "TABLE_NOT_FOUND")
        assert reply.error["hint"]
    said = page.post(f"{ORDERS}/note", {"note": "x", "was": ""})
    assert said.error["code"] == "TABLE_NOT_FOUND"
    assert page.get(f"{ACME}lakes/table/nowhere.t").error["code"] == "LAKE_NOT_FOUND"


def test_a_read_that_takes_long_holds_back_no_other_request(page, monkeypatch):
    """A log of ten thousand versions takes seconds: the level's session answers meanwhile."""
    from toft_dataset.types.delta import tables

    reading, go = threading.Event(), threading.Event()
    real = tables.describe

    def slow(found: Any) -> Any:
        reading.set()
        assert go.wait(30)
        return real(found)

    with monkeypatch.context() as patch:
        patch.setattr(tables, "describe", slow)
        asked = threading.Thread(target=page.get, args=(ORDERS,))
        asked.start()
        try:
            assert reading.wait(30)
            began = time.monotonic()
            assert page.get(ACME + "runs").status == 200
            assert page.get(ACME + "lakes").status == 200  # and another look at the lakes
            assert time.monotonic() - began < 20
        finally:
            go.set()
            asked.join(30)
    assert not asked.is_alive()


# -- the note --------------------------------------------------------------------------------------


def test_a_note_is_kept_as_a_run_and_never_over_one_that_was_not_read(page):
    kept = page.post(f"{ORDERS}/note", {"note": "One row an order.", "was": ""}).json()
    assert kept["note"] == "One row an order."
    assert "dataset.annotate" in [run["operation"] for run in runs()]
    assert shown(page)["note"] == "One row an order."
    late = page.post(f"{ORDERS}/note", {"note": "Mine", "was": ""})
    assert (late.status, late.error["code"]) == (409, "NOTE_CHANGED")
    back = {"note": "", "was": kept["note"]}
    assert page.post(f"{ORDERS}/note", back).json()["note"] is None  # what Undo asks for
    assert shown(page)["note"] is None
    long = page.post(f"{ORDERS}/note", {"note": "x" * 4001, "was": ""}).error
    assert long["code"] == "INVALID_PARAMS" and long["hint"]


def test_a_note_named_none_is_that_word(page):
    assert page.post(f"{ORDERS}/note", {"note": "none", "was": ""}).json()["note"] == "none"


# -- the contract ----------------------------------------------------------------------------------


def put(page: Browser, table: str = "sales.orders", **given: Any) -> dict[str, Any]:
    body = {"replaces": "", "once": str(time.monotonic_ns()), **given}
    reply = page.post(f"{ACME}lakes/table/{table}/contract", body)
    assert reply.status == 200, reply.text
    return ended(page, reply.json(), "started")


def test_a_contract_is_set_shown_in_words_replaced_and_cleared(page):
    rules = [
        *UNIQUE,
        {"type": "not_null", "column": "name", "level": "warn"},
        {"type": "row_count", "min": 9007199254740993, "level": "warn"},
    ]
    said = put(page, rules=json.dumps(rules))
    assert (said["status"], said["report"]["rules"]) == ("success", 3)
    contract = shown(page)["contract"]
    assert [(r["place"], r["holds"], r["level"]) for r in contract["rules"]] == [
        (1, "id: no value twice", "error"),
        (2, "name is never null", "warn"),
        (3, "at least 9007199254740993 rows", "warn"),
    ]
    assert json.loads(contract["text"]) == rules and not contract["tested"]
    other = put(page, rules=json.dumps(UNIQUE), replaces=contract["id"])
    assert other["report"]["replaced"]
    # Undo: the text the page showed, as it was, only in the place of what it set
    late = put(page, rules=contract["text"], replaces=contract["id"])
    assert late["errors"][0]["code"] == "CONTRACT_REPLACED"
    ok_ = put(page, rules=contract["text"], replaces=other["report"]["id"])
    assert ok_["status"] == "success"
    now = shown(page)["contract"]
    assert now["text"] == contract["text"]
    assert put(page, clear=True, replaces=now["id"])["report"]["cleared"]
    assert shown(page)["contract"]["count"] == 0


@pytest.mark.parametrize(
    ("given", "code"),
    [
        ({"rules": '[{"type": "uniqe", "columns": ["id"]}]'}, "INVALID_RULES"),
        ({"rules": "not json"}, "INVALID_PARAMS"),
        ({"rules": '[{"type":"relationship","column":"id","to":"sales.gone","to_column":"id"}]'},
         "TABLE_NOT_FOUND"),
        ({"rules_scope": "work/sales", "rules_file": "gone.toml"}, "RULES_UNREADABLE"),
        ({}, "RULES_REQUIRED"),
    ],
)  # fmt: skip
def test_a_refused_contract_says_why_and_changes_nothing(page, given, code):
    kept = put(page, rules=json.dumps(UNIQUE))["report"]["id"]
    said = put(page, replaces=kept, **given)
    assert (said["status"], said["errors"][0]["code"]) == ("failed", code)
    assert said["errors"][0]["message"] and said["errors"][0]["hint"]
    assert shown(page)["contract"]["id"] == kept


def test_a_contract_as_large_as_one_may_be_is_taken(page):
    """Any other request may be 1 MiB; a contract may hold that, and JSON writes it longer."""
    given = "\n" * 700_000 + json.dumps(UNIQUE)
    said = put(page, rules=given)
    assert (said["errors"], said["report"]["rules"]) == ([], len(UNIQUE))


def test_the_form_that_sets_a_contract_never_replaces_one_that_its_page_did_not_show(page):
    kept = put(page, rules=json.dumps(UNIQUE))["report"]["id"]
    params = {"table": "sales.orders", "replaces": "", "rules": json.dumps(UNIQUE)}
    asked = {"params": params, "once": "9"}
    start = f"{ACME}commands/dataset.contract/start"
    asks = page.post(start, asked).json()["asks"]
    said = ended(page, page.post(start, {**asked, "confirmed": asks}).json(), "started")
    assert said["errors"][0]["code"] == "CONTRACT_REPLACED"
    assert shown(page)["contract"]["id"] == kept


def test_undo_puts_back_a_contract_that_no_new_one_may_be(page):
    """Its rule names no column, and an older toft took it: Clear shows no box, as Undo brings the
    contract back. The page says what is wrong with it; the form refuses it as a new one."""
    text = json.dumps([*UNIQUE, {"type": "expect", "expr": "\"name\" != 'x'", "level": "error"}])
    assert put(page, rules=text)["status"] == "success"
    assert json.loads(shown(page)["contract"]["text"]) == json.loads(text)
    (warning,) = page.get(ORDERS).json()["warnings"]
    assert warning["code"] == "CONTRACT_RULE_CONSTANT"
    assert "write name without quotes" in warning["hint"]
    kept = shown(page)["contract"]["id"]
    params = {"table": "sales.orders", "replaces": kept, "rules": text}
    asked = {"params": params, "once": "9"}
    start = f"{ACME}commands/dataset.contract/start"
    asks = page.post(start, asked).json()["asks"]
    said = ended(page, page.post(start, {**asked, "confirmed": asks}).json(), "started")
    assert said["errors"][0]["code"] == "INVALID_RULES"
    assert shown(page)["contract"]["id"] == kept


# -- its jobs --------------------------------------------------------------------------------------


def do(page: Browser, job: str, table: str = "sales.orders", once: str = "1",
       of: str = "") -> dict[str, Any]:  # fmt: skip
    reply = page.post(f"{ACME}lakes/table/{table}/job/{job}", {"once": once, "of": of})
    assert reply.status == 200, reply.text
    return reply.json()


def test_a_second_page_that_shows_the_same_gets_the_job_that_runs(start):
    """Two tabs on one table started a job each, and both read all of it."""
    go = threading.Event()

    def slow(session: Any, table: str) -> dict[str, Any]:
        assert go.wait(30)
        return {}

    up = start({"dataset.check": slow, "dataset.stats": slow})

    def begun(once: str, level: str = "acme", table: str = "sales.orders", job: str = "check",
              of: str = "C@1.a") -> str:  # fmt: skip
        body = {"once": once, "of": of}
        reply = up.browser.post(f"/api/levels/{level}/lakes/table/{table}/job/{job}", body)
        return reply.json()["started"]

    try:
        first = begun("1")
        assert begun("2") == begun("3") == first
        others = [
            begun("4", of="C@2.b"),  # that page shows other rows, or another contract
            begun("5", table="sales.lines"),
            begun("6", job="summary"),
            begun("7", level="beta"),
        ]
        assert len({first, *others}) == 5
    finally:
        go.set()
    until(lambda: up.browser.get(f"{ACME}started/{first}").json()["ended"])
    assert begun("2") == first  # that press, sent again
    assert begun("8") != first  # and one that ended is no job that runs


def test_a_summary_is_a_job_whose_values_are_in_its_answer_alone(page):
    begun = do(page, "summary")
    assert do(page, "summary") == begun  # a second press is the same job
    said = ended(page, begun)
    assert (said["status"], said["version"]) == ("success", 0)
    assert said["version_id"] == shown(page)["version_id"] and said["checked_as"] is None
    by_name = {column["name"]: column for column in said["columns"]}
    assert by_name["name"]["min"] == "name 0" and by_name["name"]["max"] == "name 2"
    assert (by_name["id"]["nulls"], by_name["id"]["distinct"], by_name["id"]["rows"]) == (0, 3, 3)
    (run,) = [run for run in runs() if run["operation"] == "dataset.stats"]
    assert run["run_id"] == said["run_id"]
    with inline_session("acme") as s:
        kept = ok(s.read("runs.show", run_id=run["run_id"])).report
    assert kept["result"]["report"]["table"] == "sales.orders"
    level = toft_home() / "tenants/acme"
    assert b"name 2" not in kept_under(level, but="files")  # the table itself is there
    assert "report" not in said


def test_how_a_job_goes_is_told_while_the_level_makes_a_call(page, monkeypatch):
    """Such as the job's cancel, which waits for its worker to end."""
    from toft_dataset.catalog import DatasetCatalog

    begun = do(page, "summary")
    ended(page, begun)
    making, go = threading.Event(), threading.Event()
    real = DatasetCatalog.set_note

    def slow(*args: Any, **given: Any) -> Any:
        making.set()
        assert go.wait(30)
        return real(*args, **given)

    with monkeypatch.context() as patch:
        patch.setattr(DatasetCatalog, "set_note", slow)
        call = threading.Thread(target=page.post, args=(f"{ORDERS}/note", {"note": "x", "was": ""}))
        call.start()
        try:
            assert making.wait(30)
            began = time.monotonic()
            assert ended(page, begun)["status"] == "success"
            assert time.monotonic() - began < 20
        finally:
            go.set()
            call.join(30)
    assert not call.is_alive()


def test_a_long_value_of_a_summary_is_cut_and_a_secret_is_hidden(page):
    token = "ghp_" + "a1B2" * 9
    with inline_session("acme") as s:
        wide = pa.table({"long": ["x" * 5000], "key": [token]})
        ok(s.dispatch("dataset.write", wide, table="sales.wide"))
    said = ended(page, do(page, "summary", "sales.wide"))
    long, key = said["columns"]
    assert len(long["min"]) == 300 and long["min"].endswith("…")
    assert token not in json.dumps(said) and key["min"]


def test_the_rows_that_break_a_rule_are_with_the_answer_of_the_form_that_tested_them(page):
    """A check that is started from its own form, or a run of one made again: the rows come once, as
    a grid's text, and a check that is kept has none for the page."""
    with inline_session("acme") as s:
        token = "ghp_" + "a1B2" * 9
        ids = pa.table({"id": [9007199254740993, 2], "name": ["x" * 279 + " " + token, None]})
        ok(s.dispatch("dataset.write", ids, table="sales.big"))
    given = {"table": "sales.big", "rules": json.dumps([
        {"type": "unique", "columns": ["name"]}, {"type": "not_null", "column": "name"},
        {"type": "accepted_values", "column": "id", "values": [2], "level": "warn"},
    ])}  # fmt: skip
    begun = page.post(f"{ACME}commands/dataset.check/start", {"params": given, "once": "1"}).json()
    said = ended(page, begun, "started")
    assert said["errors"][0]["code"] == "RULE_FAILED"
    assert [(one["place"], one["violations"]) for one in said["broken"]] == [(2, 1), (3, 1)]
    sample = said["broken"][1]["sample"]
    assert sample["columns"] == ["id", "name"] and sample["rows"][0][0] == "9007199254740993"
    assert "ghp_" not in json.dumps(said)  # a long value is cut after its secret is hidden
    assert [row["passed"] for row in said["report"]["verdicts"]] == [True, False, False]
    assert not any("sample" in row for row in said["report"]["verdicts"])
    given = {"rules": given["rules"]}  # which history never keeps
    again = page.post(f"{ACME}runs/{said['run_id']}/rerun", {"params": given, "once": "2"}).json()
    assert ended(page, again, "started")["broken"] == said["broken"]
    kept = page.get(f"{ACME}runs/{said['run_id']}").text
    assert "9007199254740993" not in kept and "sample" not in json.loads(kept)["result"]["report"]


def test_a_check_says_how_each_rule_went_with_the_rows_that_break_it(page):
    rules = [{"type": "row_count", "min": 1}, {"type": "not_null", "column": "name"},
             {"type": "accepted_values", "column": "name", "values": ["name 0"]}]  # fmt: skip
    put(page, rules=json.dumps(rules))
    said = ended(page, do(page, "check"))
    assert (said["status"], said["errors"][0]["code"]) == ("failed", "RULE_FAILED")
    assert [(v["place"], v["passed"], v["violations"]) for v in said["verdicts"]] == [
        (1, True, 0), (2, True, 0), (3, False, 2),
    ]  # fmt: skip
    broken = said["verdicts"][2]["sample"]
    assert len(broken["rows"]) == 2
    assert broken["columns"] == ["id", "name"] and ["1", "name 1"] in broken["rows"]
    # and the list finds it, by the contract and the version it was of
    now = shown(page)["contract"]["checked_as"]
    check = page.get(ACME + "lakes/last").json()["checks"][now]
    assert (check["run_id"], check["broken"]) == (said["run_id"], "3:2")
    assert said["checked_as"] == now and said["version_id"] is None


def test_a_broken_rule_has_the_statement_that_finds_its_rows(page):
    wants = {"type": "accepted_values", "column": "name", "values": ["name 0"], "level": "warn"}
    put(page, rules=json.dumps([{"type": "row_count", "min": 1}, wants]))
    ended(page, do(page, "check"))
    now, before = shown(page), len(runs())
    asked = f"version={now['version']}&checked_as={now['contract']['checked_as']}"
    said = page.get(f"{ORDERS}/rule?place=2&{asked}").json()
    text = """SELECT * FROM "sales"."orders@0" WHERE "name" NOT IN ('name 0')"""
    assert said == {"sql": text, "version": 0, "others": [], "warnings": []}
    assert len(runs()) == before
    # as the Scratch page runs it
    sent = {"sql": text, "size": 50, "once": "s1"}
    opened = page.post(ACME + "scratch/rows", sent).json()
    cursor = f"{ACME}cursors/{opened['started']}"
    said = until(lambda: x if (x := page.get(cursor).json())["state"] == "ended" else None)
    assert [row[1] for row in said["batch"]["rows"]] == ["name 1", "name 2"]
    for bad, code in (
        (f"place=1&{asked}", "RULE_HAS_NO_ROWS"),
        (f"place=2&{asked}x", "CONTRACT_REPLACED"),
        (f"place=two&{asked}", "INVALID_REQUEST"),
        ("place=2", "INVALID_REQUEST"),
    ):
        assert page.get(f"{ORDERS}/rule?{bad}").json()["error"]["code"] == code, bad


def test_a_table_says_which_lakes_no_statement_reads(page):
    """SQL sees the active lakes alone. A lake can be archived while the table stays as it is, so
    it is in the answer for a page that has the table already too."""
    with inline_session("acme") as s:
        ok(s.dispatch("storage.create", scope="work/crm", kind="lake"))
        ok(s.dispatch("dataset.write", rows(), table="crm.people"))
    looks = {"type": "relationship", "column": "id", "to": "crm.people", "to_column": "id"}
    put(page, rules=json.dumps([looks, {"type": "not_null", "column": "id"}]))
    said = shown(page)
    assert said["archived_lakes"] == []
    assert [rule["to"] for rule in said["contract"]["rules"]] == ["crm.people", None]
    for scope, archived in (("work/crm", ["crm"]), ("work/sales", ["crm", "sales"])):
        with inline_session("acme") as s:
            ok(s.dispatch("storage.mark", scope=scope, status="archived"))
        same = page.get(f"{ORDERS}?mark={said['mark']}").json()
        assert same == {"same": True, "archived_lakes": archived, "warnings": []}
        assert shown(page)["archived_lakes"] == archived


def test_a_refused_write_is_known_though_the_lake_has_another_alias_since(page):
    put(page, rules=json.dumps(UNIQUE))
    with inline_session("acme") as s:
        assert not s.dispatch("dataset.write", rows(), table="sales.orders").ok
        ok(s.dispatch("storage.mark", scope="work/sales", alias="shop"))
    said = shown(page, "shop.orders")
    write = page.get(ACME + "lakes/last").json()["writes"][said["table_id"]]
    assert (write["refused"], write["broken"], write["mode"]) == (True, "1:3", "append")
    assert write["contract_id"] == said["contract"]["id"]


def test_the_answer_of_a_job_that_the_console_let_go_of_says_where_its_run_is(page):
    assert ENDED_KEPT  # it holds that many
    error = page.get(ACME + "lakes/answer/none").error
    assert error["code"] == "STARTED_NOT_FOUND" and error["hint"]
    assert page.post(f"{ORDERS}/job/drop", {"once": "1"}).error["code"] == "INVALID_REQUEST"
    assert page.post(f"{ORDERS}/job/summary", {}).error["code"] == "INVALID_REQUEST"
    assert page.post(f"{ORDERS}/job/summary", {"once": "1"}).error["code"] == "INVALID_REQUEST"


# -- its rows --------------------------------------------------------------------------------------


def test_the_rows_come_from_a_cursor(page):
    begun = page.post(f"{ORDERS}/rows", {"once": "1"}).json()
    at = f"{ACME}cursors/{begun['started']}"
    now = until(lambda: said if (said := page.get(at).json())["state"] == "ended" else None)
    assert (now["how"], now["rows"]) == ("done", 3)
    assert now["batch"]["rows"][0] == ["0", "name 0"]
    assert page.post(f"{ORDERS}/rows", {}).error["code"] == "INVALID_REQUEST"


# -- personal's, from a tenant ---------------------------------------------------------------------

BUDGET = "personal:mine.budget"


def test_personals_table_is_read_from_a_tenant_and_not_changed(page):
    said = shown(page, BUDGET)
    assert (said["table"], said["level"], said["rows"]) == (BUDGET, "personal", 2)
    at = f"{ACME}lakes/table/{BUDGET}"
    assert len(page.get(f"{at}/history").json()["versions"]) == 1
    before = len(runs("personal"))
    refused = page.post(f"{at}/note", {"note": "x", "was": ""}).error
    assert refused["code"] == "PERSONAL_READ_ONLY" and refused["hint"]
    no = put(page, BUDGET, rules=json.dumps(UNIQUE))
    assert no["errors"][0]["code"] == "PERSONAL_READ_ONLY"
    assert shown(page, BUDGET)["note"] is None and len(runs("personal")) == before


@pytest.mark.parametrize("job", ["summary", "check"])
def test_a_job_of_personals_table_is_refused_in_a_tenant_and_says_where_it_runs(page, job):
    before = len(runs())
    refused = page.post(f"{ACME}lakes/table/{BUDGET}/job/{job}", {"once": "1", "of": ""}).error
    assert refused["code"] == "RUNS_IN_PERSONAL"
    assert (
        f"toft --tenant personal {lakes.JOBS[job].replace('.', ' ')} mine.budget" in refused["hint"]
    )
    assert len(runs()) == before


def test_the_rows_of_personals_table_are_read_by_a_run_of_the_tenant(page):
    before = len(runs("personal"))
    begun = page.post(f"{ACME}lakes/table/{BUDGET}/rows", {"once": "9"}).json()
    at = f"{ACME}cursors/{begun['started']}"
    now = until(lambda: one if (one := page.get(at).json())["state"] == "ended" else None)
    assert now["rows"] == 2 and now["error"] is None
    assert "dataset.fetch_many" in [run["operation"] for run in runs()]
    assert len(runs("personal")) == before


def test_in_personal_its_lakes_are_its_own(page):
    said = page.get("/api/levels/personal/lakes").json()["lakes"]
    assert [(one["alias"], one["personal"]) for one in said] == [("mine", False)]
    assert page.get("/api/levels/personal/lakes/table/mine.budget").json()["table"] == "mine.budget"


# -- an archived tenant ----------------------------------------------------------------------------


def test_an_archived_tenant_says_why_a_job_cant_start(start):
    refusal = Issue("TENANT_ARCHIVED", "no runtime is ready, and tenant 'acme' is archived", "Hm.")
    asked: list[dict[str, Any]] = []

    def explain(session: Any, **params: Any) -> Any:
        asked.append(params)
        return result("runtimes.explain", warnings=(refusal,))

    up = start({"runtimes.explain": explain})
    said = up.browser.get(f"{ORDERS}/job/summary").json()
    assert said == {"refused": {"code": refusal.code, "message": refusal.message, "hint": "Hm."},
                    "warnings": []}  # fmt: skip
    assert asked == [{"operation": "dataset.stats", "params": {"table": "sales.orders"}}]


@pytest.mark.parametrize(
    ("rule", "words"),
    [
        ({"type": "unique", "columns": ["a", "b"]}, "a, b: no value together twice"),
        ({"type": "range", "column": "a", "min": 0}, "a is at least 0"),
        ({"type": "range", "column": "a", "min": 0, "max": 9}, "a is 0 to 9"),
        ({"type": "range", "column": "a", "max": 9}, "a is at most 9"),
        ({"type": "freshness", "column": "ts", "max_age": "2d"}, "the newest ts is at most 2d old"),
        ({"type": "relationship", "column": "c", "to": "crm.cust", "to_column": "id"},
         "each c is in crm.cust, as its id"),
        ({"type": "columns", "expect": ["a", "b"]}, "the columns are a, b"),
        ({"type": "columns", "expect": {"a": "integer"}}, "the columns are a (integer)"),
        ({"type": "expect", "expr": "a >= 0"}, "a >= 0"),
        ({"type": "sql", "sql": "SELECT * FROM data"}, "SELECT * FROM data"),
        ({"type": "accepted_values", "column": "a", "values": list(range(25))},
         "a is one of " + ", ".join(map(str, range(20))) + " and 5 more"),
    ],
)  # fmt: skip
def test_a_rule_is_said_in_words(rule: dict[str, Any], words: str, holding: Callable[..., str]):
    assert holding(rule) == words


@pytest.fixture
def holding(start) -> Callable[[dict[str, Any]], str]:
    """What the page is told of a rule, as its table's contract has it."""

    def said(rule: dict[str, Any]) -> str:
        table = {"table": "s.t", "columns": [], "level": "internal",
                 "contract": {"count": 1, "rules": [{**rule, "level": "error"}]}}  # fmt: skip
        reply = start({"dataset.show": table}).browser.get(f"{ACME}lakes/table/s.t")
        return reply.json()["contract"]["rules"][0]["holds"]

    return said


def test_the_line_that_an_empty_lake_shows_makes_its_first_table(page):
    """It is run as the page has it, by a reader who has `rows`."""
    screen = Path(__file__).parents[3] / "console/src/screens/lakes/LakesPage.vue"
    (line,) = re.findall(r"<code>(s\.dataset\.write\(.*?\))</code>", screen.read_text("utf-8"))
    line = re.sub(r"\{\{.*?\}\}", "sales", line)
    with inline_session("acme") as s:
        eval(line, {"s": s, "rows": rows(4)})
    assert shown(page, "sales.my_table")["rows"] == 4
