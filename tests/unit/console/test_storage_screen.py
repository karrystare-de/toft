"""Screen 33, Storage and Doctor, as its page asks for it (ticket 49): the level's scopes with
their sizes, one scope and its folders, what Global counts, and what Doctor finds. Looking is no
run; nothing outside a scope is ever read; and Doctor finds what `toft doctor` finds."""

from __future__ import annotations

import gc
import json
import threading
import weakref
from concurrent.futures import Future
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

from toft.cli.main import main
from toft.cli.on_level import OnLevel
from toft.console.doctors import Doctors, Look
from toft.console.server import Limits
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session, operations

from ..storage.test_paths import BAD_NAMES, ESCAPES
from ..storage.test_temp import insert_temp_row, refusing
from .conftest import START_S, Browser, failed, result
from .test_commands import begin, ended, until

ACME = "/api/levels/acme/"
MARK = "Zq7-plum-orchard-9931"


def got(browser: Browser, path: str, level: str = "acme") -> dict[str, Any]:
    reply = browser.get(f"/api/levels/{level}/{path}")
    assert reply.status == 200, reply.json()
    return reply.json()


def make(level: str = "acme", **scopes: str) -> None:
    """Scopes of `level`: their names, and their kinds."""
    with Session(level, record=False) as session:
        for name, kind in scopes.items():
            session.dispatch("storage.create", scope=name, kind=kind).raise_for_error()


def folder(scope: str, level: str = "acme") -> Path:
    return toft_home() / "tenants" / level / "files" / scope


def write(scope: str, name: str, data: bytes = b"12345", level: str = "acme") -> None:
    at = folder(scope, level) / name
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_bytes(data)


def counted(browser: Browser, level: str = "acme") -> dict[str, dict[str, Any]]:
    """The level's scopes by name, once every size has come."""

    def ask() -> dict[str, Any] | None:
        said = got(browser, "storage/scopes", level)
        return None if said["left"] else said

    return {row["name"]: row for row in until(ask)["scopes"]}


# -- the list and its sizes ------------------------------------------------------------------------


def test_each_scope_is_listed_with_its_size_and_how_old_that_is(real):
    make(raw="folder", erp="lake")
    write("raw", "a/b.csv", b"x" * 1500)
    before = stamp(datetime.now(UTC))
    first = got(real, "storage/scopes")
    assert {r["name"] for r in first["scopes"]} == {"raw", "erp"}
    assert "path" not in first["scopes"][0]
    rows = counted(real)
    assert (rows["raw"]["bytes"], rows["raw"]["size_problem"]) == (1500, None)
    assert before <= rows["raw"]["sized_at"] <= stamp(datetime.now(UTC))
    assert rows["erp"]["bytes"] > 0
    assert {k: rows["raw"][k] for k in ("kind", "status", "classification", "owner")} == {
        "kind": "folder", "status": "open", "classification": None, "owner": None,
    }  # fmt: skip


def test_looking_is_no_run_and_leaves_no_temp_scope(real):
    make(raw="folder")
    before = got(real, "runs")["runs"]
    counted(real)
    for path in ("storage/scopes/raw", "storage/scopes/raw/files", "storage/doctor"):
        got(real, path)
    got(real, "storage/used")
    real.post(f"{ACME}storage/sizes")
    counted(real)
    assert got(real, "runs")["runs"] == before


def test_a_size_is_counted_once_however_often_a_page_asks_until_it_is_asked_for_again(start):
    rows = [{"id": f"i{n}", "name": f"s{n}", "kind": "folder"} for n in range(3)]
    up = start({"storage.list": lambda _, kind=None: {"scopes": [] if kind else rows},
                "storage.show": lambda _, scope, size=False: {
                    "id": f"i{scope[1:]}", "name": scope, "bytes": 5}})  # fmt: skip
    until(lambda: got(up.browser, "storage/scopes")["left"] == 0 or None)
    for _ in range(5):
        got(up.browser, "storage/scopes")

    def sized() -> list[str]:
        return [p["scope"] for how, op, p in up.calls if op == "storage.show" and p.get("size")]

    assert sized() == ["s0", "s1", "s2"]
    up.browser.post(f"{ACME}storage/sizes", {"scope": "s1"})
    until(lambda: sized()[3:] == ["s1"] or None)
    up.browser.post(f"{ACME}storage/sizes")
    until(lambda: sorted(sized()[4:]) == ["s0", "s1", "s2"] or None)


def test_personals_scopes_are_counted_again_from_a_tenant_too(real):
    make("personal", notes="folder")
    until(lambda: got(real, "storage/scopes")["left"] == 0 or None)
    write("notes", "a.txt", b"hello", "personal")

    def size() -> int:
        until(lambda: got(real, "storage/scopes")["left"] == 0 or None)
        return got(real, "storage/scopes")["personal"][0]["bytes"]

    assert size() == 0
    for body, more in (({"scope": "personal:notes"}, b"hello!"), ({}, b"hello, all")):
        write("notes", "a.txt", more, "personal")
        assert real.post(f"{ACME}storage/sizes", body).status == 200
        assert size() == len(more)
    assert real.post(f"{ACME}storage/sizes", {"scope": "nowhere"}).status == 404


def test_what_is_known_shows_while_the_rest_comes_and_the_level_answers(start):
    """A size that takes long holds neither the page nor the level."""
    go = threading.Event()

    def show(session: Any, scope: str, size: bool = False) -> dict[str, Any]:
        if scope == "large":
            assert go.wait(START_S)
        return {"bytes": 7, "unread": 0}

    rows = [{"id": "a", "name": "small"}, {"id": "b", "name": "large"}]
    up = start({"storage.list": lambda _, kind=None: {"scopes": [] if kind else rows},
                "storage.show": show})  # fmt: skip
    try:
        said = until(lambda: s if (s := got(up.browser, "storage/scopes"))["left"] == 1 else None)
        assert [r["bytes"] for r in said["scopes"]] == [7, None]
        assert said["scopes"][1]["sized_at"] is None
        assert got(up.browser, "runs/counts") is not None
    finally:
        go.set()
    until(lambda: got(up.browser, "storage/scopes")["left"] == 0 or None)


def test_a_scope_whose_folder_is_gone_breaks_only_itself(real):
    make(raw="folder", lost="folder")
    write("raw", "a.csv")
    folder("lost").rmdir()
    rows = counted(real)
    assert rows["raw"]["bytes"] == 5
    problem = rows["lost"]["size_problem"]
    assert problem["code"] == "SCOPE_FOLDER_MISSING" and problem["hint"]


def test_a_session_that_does_not_open_is_said_of_each_size_and_is_not_tried_at_every_poll(start):
    tried = []

    def open_reader(level: str) -> Any:
        tried.append(level)
        raise HandlerError(ErrorCategory.CONFLICT, "NEWER_CATALOG", "too new", "Update it.")

    rows = [{"id": "a", "name": "raw"}]
    up = start({"storage.list": lambda _, kind=None: {"scopes": [] if kind else rows}},
               open_reader=open_reader)  # fmt: skip
    until(lambda: got(up.browser, "storage/scopes")["left"] == 0 or None)
    (row,) = got(up.browser, "storage/scopes")["scopes"]
    assert (row["bytes"], row["size_problem"]["code"]) == (None, "NEWER_CATALOG")
    assert tried == ["acme"]


def test_a_console_that_stops_drops_the_size_it_counts(start):
    """Nothing is lost with it, and a scope may take minutes: it is not waited for."""
    go, began = threading.Event(), threading.Event()

    def show(session: Any, scope: str, size: bool = False) -> dict[str, Any]:
        began.set()
        go.wait(10 * START_S)
        return {"bytes": 7}

    rows = [{"id": n, "name": n} for n in "abc"]
    listed = {"storage.list": lambda _, kind=None: {"scopes": [] if kind else rows}}
    up = start({**listed, "storage.show": show}, limits=Limits(close_s=10 * START_S))
    try:
        got(up.browser, "storage/scopes")
        assert began.wait(START_S)
        up.stop()  # it waits START_S at most
        assert all(session.closed for session in up.opened)
    finally:
        go.set()
    assert [p["scope"] for _, op, p in up.calls if op == "storage.show"] == ["a"]


def test_the_trash_says_what_it_takes_and_its_oldest_entry(real):
    make(raw="folder", old="folder")
    write("old", "a.csv", b"x" * 100)
    assert got(real, "storage/scopes")["trash"] == {
        "entries": 0, "bytes": 0, "oldest": None, "trash_days": 7,
    }  # fmt: skip
    with Session("acme", record=False) as session:
        session.dispatch("storage.trash", scope="old").raise_for_error()
    trash = got(real, "storage/scopes")["trash"]
    assert (trash["entries"], trash["bytes"]) == (1, 100) and trash["oldest"].startswith("20")


# -- levels ----------------------------------------------------------------------------------------


def test_a_tenant_shows_personals_scopes_to_read_and_personal_no_tenants(real):
    make("personal", notes="folder")
    make(raw="folder")
    write("notes", "sub/a.txt", b"hello", "personal")
    said = got(real, "storage/scopes")
    assert [r["name"] for r in said["scopes"]] == ["raw"]
    assert [r["name"] for r in said["personal"]] == ["notes"]
    shown = got(real, "storage/scopes/personal%3Anotes")
    assert (shown["level"], shown["scope"]["name"]) == ("personal", "notes")
    inside = got(real, "storage/scopes/personal%3Anotes/files?dir=sub")
    assert [e["name"] for e in inside["entries"]] == ["a.txt"]
    home = got(real, "storage/scopes", "personal")
    assert [r["name"] for r in home["scopes"]] == ["notes"] and home["personal"] == []
    assert real.get("/api/levels/personal/storage/scopes/personal%3Anotes").status == 400


def test_personal_that_cant_be_read_is_a_warning_beside_the_tenants_scopes(start):
    up = start(
        {"personal:storage.list": failed("storage.list", "NEWER_CATALOG", ErrorCategory.CONFLICT)}
    )
    said = got(up.browser, "storage/scopes")
    assert said["personal"] == [] and [w["code"] for w in said["warnings"]] == ["NEWER_CATALOG"]


@pytest.mark.parametrize("scope", ["raw", "beta%2Fraw", "..%2Fbeta", "personal%3Araw"])
def test_another_levels_scope_is_not_reached_by_its_name_or_its_id(real, scope):
    make("beta", raw="folder")
    (row,) = counted(real, "beta").values()
    for name in (scope, row["id"].lower(), row["id"]):
        for path in (f"storage/scopes/{name}", f"storage/scopes/{name}/files"):
            reply = real.get(ACME + path)
            assert reply.status in (400, 404), reply.json()
            assert reply.error["hint"]


def test_global_gets_counts_and_bytes_and_no_name_and_opens_nothing(start):
    rows = [{"id": "a", "name": MARK, "purpose": MARK}]
    up = start({"storage.list": lambda _, kind=None: {"scopes": [] if kind else rows},
                "storage.show": {"bytes": 40, "unread": 0},
                "storage.trash_list": {"trash_days": 7,
                                       "trash": [{"bytes": 2, "deleted_at": "x"}]}},
               open_session=None)  # fmt: skip
    said = until(lambda: s if not (s := got(up.browser, "storage/used"))["left"] else None)
    assert said == {"scopes": 1, "bytes": 42, "left": 0, "warnings": []}
    assert all(how == "read" for how, _, _ in up.calls)


def test_an_archived_tenant_is_looked_at_and_doctored_like_any_other(real):
    make(raw="folder")
    write("raw", "a.csv")
    assert main(["tenant", "archive", "acme"]) == 0
    assert counted(real)["raw"]["bytes"] == 5
    assert got(real, "storage/scopes/raw/files")["total"] == 1
    assert doctored(real)["storage.doctor"]["state"] == "ok"


# -- one scope -------------------------------------------------------------------------------------


def test_a_scope_says_what_it_is_and_never_where_its_folder_is(real):
    make(raw="folder")
    said = got(real, "storage/scopes/raw")
    assert (said["scope"]["name"], said["scope"]["scoped_path"]) == ("raw", "raw:")
    assert str(toft_home()) not in json.dumps(said) and "path" not in said["scope"]


def test_a_folder_is_listed_a_part_at_a_time(real):
    make(raw="folder")
    for n in range(7):
        write("raw", f"many/f{n}.csv")
    first = got(real, "storage/scopes/raw/files?dir=many&limit=3")
    assert ([e["name"] for e in first["entries"]], first["total"], first["more"]) == (
        ["f0.csv", "f1.csv", "f2.csv"], 7, True,
    )  # fmt: skip
    assert got(real, "storage/scopes/raw/files?dir=many&name=f6")["total"] == 1


HOSTILE = {
    "%2e%2e": "PATH_OUTSIDE_SCOPE",
    "%2e%2e%2fbeta": "PATH_OUTSIDE_SCOPE",
    "..%5C..%5C": "PATH_OUTSIDE_SCOPE",
    "%252e%252e": "FILE_NOT_FOUND",  # a name of its own, decoded once
    "a%00b": "INVALID_NAME",
    **{quote(path, safe=""): "PATH_OUTSIDE_SCOPE" for path in ESCAPES},
    **{quote(name, safe=""): "INVALID_NAME" for name in BAD_NAMES},
}

ANSWERED = {"PATH_OUTSIDE_SCOPE": 403, "FILE_NOT_FOUND": 404, "INVALID_NAME": 400}


@pytest.mark.parametrize("path", HOSTILE)
def test_the_server_refuses_a_folder_outside_the_scope(real, path):
    make(raw="folder")
    reply = real.get(f"{ACME}storage/scopes/raw/files?dir={path}")
    assert (reply.error["code"], reply.status) == (HOSTILE[path], ANSWERED[HOSTILE[path]])
    assert reply.error["hint"]


@pytest.mark.parametrize("path", [p for p in HOSTILE if p != "%252e%252e"])
def test_the_server_refuses_a_scope_of_such_a_name(real, path):
    reply = real.get(f"{ACME}storage/scopes/{path}/files")
    assert reply.status in (400, 403, 404), reply.text


def test_a_link_out_of_the_scope_is_listed_and_never_entered(real, link, tmp_path):
    make(raw="folder")
    (tmp_path / "secret.txt").write_text(MARK, encoding="utf-8")
    link(folder("raw") / "out", tmp_path)
    (row,) = got(real, "storage/scopes/raw/files")["entries"]
    assert (row["name"], row["kind"]) == ("out", "link")
    reply = real.get(f"{ACME}storage/scopes/raw/files?dir=out")
    assert reply.error["code"] == "PATH_OUTSIDE_SCOPE" and MARK not in reply.text


def test_a_temp_scope_shows_and_is_not_browsed(real):
    make(raw="folder")
    counted(real)  # its session is open: one that opens later removes a temp scope of nobody's
    temp = insert_temp_row(toft_home(), "work-01kdfake", None)
    row = counted(real)["work-01kdfake"]
    assert (row["kind"], row["id"], row["discard_problem"]) == ("temp", temp, None)
    assert got(real, "storage/scopes/work-01kdfake")["scope"]["made_for"] == "runtimes"
    reply = real.get(f"{ACME}storage/scopes/work-01kdfake/files")
    assert reply.error["code"] == "TEMP_MANAGED"


# -- Doctor ----------------------------------------------------------------------------------------


def doctored(browser: Browser, level: str = "acme", once: str = "k1") -> dict[str, dict[str, Any]]:
    """What each doctor said, once the look `once` has ended."""
    reply = browser.post(f"/api/levels/{level}/storage/doctor", {"once": once})
    assert reply.status == 200, reply.json()

    def ask() -> dict[str, Any] | None:
        look = got(browser, "storage/doctor", level)["look"]
        ended = all(d["state"] not in ("waiting", "running") for d in look["doctors"])
        return look if ended and not look["going"] else None

    return {d["operation"]: d for d in until(ask)["doctors"]}


def faults() -> None:
    """A lake whose lake.toml says another alias, one with none, and a scope with no folder."""
    make(erp="lake", dwh="lake")
    (folder("erp") / "lake.toml").write_text('alias = "other"\n', encoding="utf-8")
    (folder("dwh") / "lake.toml").unlink()


@pytest.mark.parametrize(
    ("refusal", "problem", "fix"),
    [
        ((32,), "TEMP_BUSY", "Close the session"),
        ((5,), "TEMP_ACCESS_DENIED", "permissions"),
        ((None, OSError, 5), "TEMP_DISCARD_FAILED", "delete it by hand"),
    ],
)
def test_a_temp_scope_that_stays_shows_with_its_problem_and_its_fix(
    real, monkeypatch, refusal, problem, fix
):
    make(raw="folder")
    name = new_id().lower()  # as toft names one
    insert_temp_row(toft_home(), name, None)
    held = toft_home() / "tenants/acme/temp/scopes" / name / "value.arrow"
    held.parent.mkdir(parents=True, exist_ok=True)
    held.write_bytes(b"ARROW1")
    monkeypatch.setattr(ScopedPath, "unlink", refusing(*refusal))  # the system lets it not go
    assert counted(real)[name]["discard_problem"] == problem
    shown = got(real, f"storage/scopes/{name}")["scope"]
    assert shown["discard_problem"] == problem and fix in shown["fix"]
    (finding,) = [i for i in doctored(real)["storage.doctor"]["issues"] if name in i["message"]]
    assert (finding["code"], finding["hint"]) == (problem, shown["fix"])
    assert held.is_file()


@pytest.mark.parametrize("level", ["acme", "personal"])
def test_doctor_finds_what_toft_doctor_finds(real, capsys, level):
    """The same words, but for the level that the terminal's commands name, as it was typed."""
    faults()
    typed = OnLevel(level, operations())
    said = doctored(real, level)
    capsys.readouterr()
    main(["--tenant", level, "doctor", "--json"])
    printed = {d["operation"]: d for d in json.loads(capsys.readouterr().out)["doctors"]}
    assert said.keys() == printed.keys()
    for name, its in printed.items():
        mine = [i for i in said[name]["issues"] if i["kind"] != "note"]
        found = [*its["errors"], *its["warnings"]]
        assert [(i["code"], i["message"], typed.text(i["hint"])) for i in mine] == [
            (i["code"], i["message"], i.get("hint") or "") for i in found
        ], name
    if level == "acme":
        assert said["storage.doctor"]["state"] == "found"
        fixes = [i["fixes"][0]["command"] for i in said["storage.doctor"]["issues"]]
        assert fixes == [f"toft --tenant acme storage mark --alias {n} {n}" for n in ("dwh", "erp")]


def test_a_lake_in_the_trash_is_a_note_with_its_command_and_no_finding(real):
    """toft doctor exits 0 with it, so the page counts nothing either, and offers what it names."""
    from toft_dataset.catalog import DatasetCatalog, Key

    make(erp="lake")
    with Session("acme", record=False) as session:
        lake = session.dispatch("storage.show", scope="erp").raise_for_error().report["id"]
        with DatasetCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as catalog:
            catalog.set_note(Key(lake, "orders"), "kept", stamp(datetime.now(UTC)))
        away = session.dispatch("storage.trash", scope="erp").raise_for_error().report["trash_id"]
    said = doctored(real)["dataset.doctor"]
    (note,) = said["issues"]
    assert (said["state"], note["kind"], note["code"]) == ("ok", "note", "LAKE_IN_TRASH")
    command = f"toft --tenant acme storage restore {away}"
    assert [fix["command"] for fix in note["fixes"]] == [command]


def test_doctor_runs_when_it_is_asked_and_is_a_recorded_run_as_in_a_terminal(real):
    assert got(real, "storage/doctor") == {"look": None, "warnings": []}
    doctored(real)
    runs = [r for r in got(real, "runs")["runs"] if r["operation"].endswith(".doctor")]
    assert "storage.doctor" in {r["operation"] for r in runs}
    for _ in range(3):
        got(real, "storage/doctor")
    again = [r for r in got(real, "runs")["runs"] if r["operation"].endswith(".doctor")]
    assert again == runs


def ran(up: Any, operation: str) -> int:
    return sum(op == operation for _, op, _ in up.calls)


def test_a_double_click_runs_doctor_once_and_asking_again_runs_it_again(start):
    up = start()
    for _ in range(2):
        up.browser.post(f"{ACME}storage/doctor", {"once": "k1"})
    doctored(up.browser, once="k1")
    assert ran(up, "storage.doctor") == 1
    doctored(up.browser, once="k2")
    assert ran(up, "storage.doctor") == 2


@pytest.mark.parametrize("once", [None, "", 7, "x" * 101])
def test_a_look_without_a_once_of_its_own_is_refused(start, once):
    up = start()
    reply = up.browser.post(f"{ACME}storage/doctor", {} if once is None else {"once": once})
    assert reply.error["code"] == "INVALID_REQUEST" and not up.calls


def test_a_doctor_that_hangs_shows_as_running_and_the_others_still_show(start):
    go = threading.Event()

    def hangs(session: Any) -> dict[str, Any]:
        assert go.wait(START_S)
        return {}

    up = start({"docs.doctor": hangs, "vault.doctor": found("VAULT_X")})
    up.console.doctors.slow_s = 0.2

    def look() -> dict[str, Any]:
        return got(up.browser, "storage/doctor")["look"]

    try:
        up.browser.post(f"{ACME}storage/doctor", {"once": "a"})
        until(lambda: not look()["going"] or None)
        by = {d["operation"]: d for d in look()["doctors"]}
        assert by.pop("docs.doctor")["state"] == "running"
        assert {d["state"] for d in by.values()} == {"ok", "found"}
        up.browser.post(f"{ACME}storage/doctor", {"once": "b"})  # it is waited for, not run again
        until(lambda: not look()["going"] or None)
        assert (ran(up, "docs.doctor"), ran(up, "vault.doctor")) == (1, 2)
    finally:
        go.set()
    until(lambda: {d["state"] for d in look()["doctors"]} == {"ok", "found"} or None)


def found(code: str, message: str = "m", hint: str = "h") -> ExecutionResult:
    return result("x", {}, status=Status.SUCCESS, warnings=(Issue(code, message, hint),))


def test_a_doctor_that_fails_shows_as_failed_and_the_others_still_show(start):
    def breaks(session: Any) -> dict[str, Any]:
        raise RuntimeError(MARK)

    up = start(
        {
            "docs.doctor": failed("docs.doctor", "NEWER_CATALOG", ErrorCategory.CONFLICT),
            "vault.doctor": breaks,
        }
    )
    said = doctored(up.browser)
    assert said["docs.doctor"]["state"] == "failed"
    assert [i["code"] for i in said["docs.doctor"]["issues"]] == ["NEWER_CATALOG"]
    assert [i["code"] for i in said["vault.doctor"]["issues"]] == ["INTERNAL_ERROR"]
    assert MARK not in json.dumps(said)
    assert said["storage.doctor"]["state"] == "ok"


def test_nothing_of_a_doctors_answer_is_kept_but_what_shows(start):
    """A report may be large, and an exception holds all that its frames held."""

    class Held:
        pass

    held: list[weakref.ref[Held]] = []

    def answers(session: Any) -> ExecutionResult:
        inside = Held()
        held.append(weakref.ref(inside))
        return result("docs.doctor", {"rows": inside})

    def breaks(session: Any) -> ExecutionResult:
        inside = Held()
        held.append(weakref.ref(inside))
        raise RuntimeError(MARK)

    up = start({"docs.doctor": answers, "vault.doctor": breaks})
    doctored(up.browser)

    def gone() -> bool | None:
        gc.collect()
        return all(ref() is None for ref in held) or None

    assert len(held) == 2 and until(gone)


def test_a_doctor_that_has_just_ended_never_hides_the_next_one_that_runs():
    """A look may begin between the end of a doctor's call and what is done about it."""

    def nothing() -> Any:
        raise AssertionError("no session is opened, and no second call made")

    doctors, name = Doctors(lambda level: nothing(), nothing), "docs.doctor"
    looks = [Look("acme", str(n), (name,)) for n in range(3)]
    old: Future[ExecutionResult] = Future()
    new: Future[ExecutionResult] = Future()
    old.add_done_callback(lambda _: doctors.begin(looks[1], name, lambda: new))
    doctors.begin(looks[0], name, lambda: old)
    old.set_result(result(name, {}))
    assert doctors.begin(looks[2], name, nothing) == (new, True)


def test_a_level_whose_session_does_not_open_still_shows_the_other_doctors(start):
    def refuses(level: str) -> Any:
        raise HandlerError(ErrorCategory.CONFLICT, "TENANT_BROKEN", "it is", "Mend it.")

    up = start(open_passing=refuses)
    said = doctored(up.browser)
    assert said["storage.doctor"]["issues"][0]["code"] == "TENANT_BROKEN"
    alone = [op.name for op in operations() if op.name in said and not op.needs_tenant]
    assert alone and all(said[name]["state"] == "ok" for name in alone)


def test_a_finding_shows_no_secret(start):
    dirty = f"password={MARK} and postgres://me:{MARK}@db/x"
    up = start(
        {"vault.doctor": found("X", dirty, f"Run toft vault edit dwh --tag password={MARK}")}
    )
    text = json.dumps(doctored(up.browser)["vault.doctor"])
    assert MARK not in text and "X" in text


def test_a_saved_query_whose_file_is_gone_is_a_finding_with_the_command_that_saves_it(real):
    with Session("acme") as session:
        session.dispatch(
            "query.save", name="orders", sql="SELECT 1", engine="sqlite"
        ).raise_for_error()
    (at,) = (toft_home() / "tenants" / "acme").rglob("1.sql")
    at.unlink()
    said = doctored(real)["query.doctor"]
    (issue,) = said["issues"]
    assert (said["state"], issue["code"]) == ("found", "QUERY_CORRUPT")
    assert issue["fixes"][0]["values"] == {"name": "orders", "file": "FILE", "engine": "sqlite"}
    assert issue["fixes"][0]["fill"] == ["FILE"]


def test_a_finding_is_kept_when_its_commands_cant_be_read(start, monkeypatch):
    def breaks(hint: str, *_: Any) -> list[Any]:
        if "erp" in hint:
            raise RuntimeError(MARK)
        return []

    monkeypatch.setattr("toft.console.screens.storage.fixes_in", breaks)
    findings = (
        Issue("ONE", "one", "toft storage show erp"),
        Issue("TWO", "two", "Move it by hand."),
    )
    up = start({"storage.doctor": result("x", {}, warnings=findings)})
    said = doctored(up.browser)["storage.doctor"]
    assert said["state"] == "found"
    one, two, note = said["issues"]
    assert (one["code"], one["hint"], one["fixes"]) == ("ONE", "toft storage show erp", [])
    assert two["code"] == "TWO"
    assert (note["kind"], note["code"]) == ("note", "INTERNAL_ERROR")  # and it is no secret
    assert "RuntimeError" in note["message"] and MARK not in json.dumps(said)


def test_a_command_that_only_answers_is_copied_and_never_run_from_a_card(start):
    up = start(
        {"storage.doctor": found("X", "m", "See toft storage show erp, then: toft storage gc")}
    )
    show, gc = doctored(up.browser)["storage.doctor"]["issues"][0]["fixes"]
    assert (show["command"], show["operation"]) == ("toft --tenant acme storage show erp", None)
    assert (show["only_answers"], show["values"]) == (True, None)
    assert (gc["operation"], gc["only_answers"], gc["values"]) == ("storage.gc", False, {})


def test_a_doctor_with_very_many_findings_gives_the_first_and_says_how_many_more(start):
    many = tuple(Issue("X", str(n), "toft storage mark a --alias a") for n in range(5000))
    up = start({"storage.doctor": result("x", {}, status=Status.SUCCESS, warnings=many)})
    said = doctored(up.browser)["storage.doctor"]
    assert (len(said["issues"]), said["more"]) == (100, 4900)


def test_an_unlink_that_a_fix_makes_can_be_taken_back(real):
    make(raw="folder", reports="folder")
    with Session("acme") as session:
        made = session.dispatch("artifacts.link", source="raw", type="supports", target="reports")
        link = made.report["link_id"]

    def links() -> list[str]:
        with Session("acme") as session:
            found = session.dispatch("artifacts.related", id="raw").report["links"]
        return [one["name"] for one in found]

    said = ended(real, begin(real, "artifacts.unlink", link_id=link).json()["started"])
    assert (said["report"]["undo"], links()) == (said["run_id"], [])
    assert real.post(f"{ACME}changes/{said['run_id']}/undo", {}).status == 200
    assert links() == ["reports"]


def test_what_a_doctor_found_before_shows_until_it_has_looked_again(start):
    go, answers = threading.Event(), {"docs.doctor": found("OLD"), "vault.doctor": found("SAME")}

    def docs(session: Any) -> ExecutionResult:
        said = answers["docs.doctor"]
        if said.warnings[0].code != "OLD":
            go.wait(START_S)
        return said

    up = start({"docs.doctor": docs, "vault.doctor": lambda session: answers["vault.doctor"]})
    try:
        doctored(up.browser)
        answers["docs.doctor"] = found("NEW")
        up.browser.post(ACME + "storage/doctor", {"once": "k2"})
        look = until(lambda: _running(got(up.browser, "storage/doctor")["look"], "docs.doctor"))
        said = {doctor["operation"]: doctor for doctor in look["doctors"]}
        assert [i["code"] for i in said["docs.doctor"]["issues"]] == ["OLD"]
        assert said["vault.doctor"]["state"] in ("waiting", "running")
        assert [i["code"] for i in said["vault.doctor"]["issues"]] == ["SAME"]
    finally:
        go.set()
    said = doctored(up.browser, once="k2")
    assert [i["code"] for i in said["docs.doctor"]["issues"]] == ["NEW"]


def _running(look: dict[str, Any], operation: str) -> dict[str, Any] | None:
    states = {doctor["operation"]: doctor["state"] for doctor in look["doctors"]}
    return look if states[operation] == "running" else None


def test_the_look_of_one_level_is_not_anothers(start):
    up = start()
    doctored(up.browser)
    assert got(up.browser, "storage/doctor", "beta")["look"] is None
