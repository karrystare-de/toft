"""How the calls go that this console's pages started, in every level: what any page follows them
by, wherever its reader is and after a reload (ticket 118)."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from toft.console import starts
from toft.console.server import Limits
from toft.core.errors import ErrorCategory

from .conftest import START_S, TENANTS, FakeSession, failed, result, until
from .test_backups_screen import PASSPHRASE, agreed, back_up
from .test_commands import begin, ended, slow  # noqa: F401 (a fixture)

ACME = "/api/levels/acme/"


def calls(browser) -> list[dict[str, Any]]:
    reply = browser.get("/api/calls")
    assert reply.status == 200, reply.text
    return reply.json()["calls"]


def seen(browser, *ids: str) -> list[dict[str, Any]]:
    reply = browser.post("/api/calls/seen", {"ids": list(ids)})
    assert reply.status == 200, reply.text
    return reply.json()["calls"]


def over(browser, count: int = 1) -> list[dict[str, Any]]:
    """The calls, once `count` of them have ended."""

    def look() -> list[dict[str, Any]] | None:
        said = calls(browser)
        return said if sum(one["status"] != "running" for one in said) >= count else None

    return until(look)


def start_in(browser, level: str, operation: str, once: str, **params: Any) -> str:
    body = {"params": params, "once": once, "confirmed": None}
    return browser.post(f"/api/levels/{level}/commands/{operation}/start", body).json()["started"]


def test_a_call_is_told_while_it_runs_and_how_it_ended_until_that_was_seen(start, slow):  # noqa: F811
    runs, go, answer = slow
    up = start({"storage.create": answer})
    assert calls(up.browser) == []
    id_ = begin(up.browser, "storage.create", scope="raw").json()["started"]
    assert runs.wait(START_S)
    (one,) = calls(up.browser)
    assert (one["id"], one["level"], one["operation"]) == (id_, "acme", "storage.create")
    assert (one["status"], one["dry_run"], one["error"], one["ended_at"]) == (
        "running", False, None, None,
    )  # fmt: skip
    assert seen(up.browser, id_) == [one]  # nobody has seen how it ended yet
    go.set()
    (one,) = over(up.browser)
    assert (one["status"], one["error"]) == ("success", None)
    assert one["began_at"] <= one["ended_at"]
    assert calls(up.browser) == [one]  # as many pages as ask
    assert seen(up.browser, id_) == [] == calls(up.browser)
    assert ended(up.browser, id_)["status"] == "success"  # its own page still has the answer


@pytest.mark.parametrize(
    ("answer", "status", "error"),
    [
        (result("storage.create", {}, status="partial"), "partial", None),
        (
            failed("storage.create", "SCOPE_EXISTS", ErrorCategory.CONFLICT, "it is there", "Go."),
            "failed", {"code": "SCOPE_EXISTS"},
        ),
        (
            failed("storage.create", "JOB_CANCELLED", ErrorCategory.CONFLICT, "stopped", None),
            "cancelled", {"code": "JOB_CANCELLED"},
        ),
    ],
)  # fmt: skip
def test_how_it_ended_is_said_with_the_code_of_why(start, answer, status, error):
    up = start({"storage.create": answer})
    begin(up.browser, "storage.create", scope="raw")
    (one,) = over(up.browser)
    assert (one["status"], one["error"]) == (status, error)


def test_a_call_whose_session_did_not_open_failed(start):
    opened: list[FakeSession] = []

    def open_session(level: str) -> FakeSession:
        if opened:
            raise OSError("no more files")
        opened.append(FakeSession(level, {}))
        return opened[-1]

    up = start(open_session=open_session)
    begin(up.browser, "storage.create", scope="raw")
    (one,) = over(up.browser)
    assert (one["status"], one["error"]["code"]) == ("failed", "INTERNAL_ERROR")


def test_asking_is_no_run(real):
    begin(real, "storage.create", scope="raw", kind="folder")
    (one,) = over(real)
    before = len(real.get(f"{ACME}runs?all=true").json()["runs"])
    for _ in range(5):
        calls(real)
    assert seen(real, one["id"], "01J") == []
    assert len(real.get(f"{ACME}runs?all=true").json()["runs"]) == before


def test_calls_of_every_level_are_told_each_with_its_own(real):
    ids = {
        level: start_in(real, level, "storage.create", level, scope="raw", kind="folder")
        for level in ("acme", "beta", "personal")
    }
    said = {one["level"]: one for one in over(real, 3)}
    assert {level: one["id"] for level, one in said.items()} == ids
    for level, one in said.items():
        run = real.get(f"/api/levels/{level}/runs/{one['run_id']}").json()
        assert (run["operation"], run["status"]) == ("storage.create", "success")
    assert [one["level"] for one in seen(real, ids["acme"])] == ["beta", "personal"]


def test_one_that_failed_has_a_way_to_its_run(real):
    agreed(real, "storage.trash", {"scope": "nothing-there"}, asks=1)
    (one,) = over(real)
    assert (one["status"], one["error"]["code"]) == ("failed", "SCOPE_NOT_FOUND")
    run = real.get(f"{ACME}runs/{one['run_id']}").json()
    assert (run["operation"], run["status"]) == ("storage.trash", "failed")


def test_a_call_made_again_names_the_run_it_made(real):
    begin(real, "storage.create", "k", scope="raw", kind="folder")
    (one,) = over(real)
    seen(real, one["id"])
    again = real.post(f"{ACME}runs/{one['run_id']}/rerun", {"once": "k2"}).json()
    assert again["started"], again
    (made,) = over(real)
    assert made["operation"] == "storage.create"  # not `runs.rerun`, which has made it
    run = real.get(f"{ACME}runs/{made['run_id']}").json()
    assert (run["operation"], run["rerun_of"]) == ("storage.create", one["run_id"])


def test_the_run_of_a_call_is_not_that_of_a_part_of_it(real):
    begin(real, "docs.new", title="Plan", kind="note")
    (one,) = over(real)
    runs = {run["run_id"]: run for run in real.get(f"{ACME}runs?all=true").json()["runs"]}
    assert len(runs) > 1  # what it had other modules do
    assert (one["operation"], runs[one["run_id"]]["operation"]) == ("docs.new", "docs.new")
    assert [made["run_id"] for made in one["runs_made"]] == [one["run_id"]]


def test_how_they_go_is_said_while_a_tenant_command_runs(start):
    """Making one, or archiving one, may take long: every page asks this once a second."""
    begun, go, waits = threading.Event(), threading.Event(), []

    def listed(session, **params):
        if waits:
            begun.set()
            assert go.wait(START_S)
        return TENANTS

    browser = start(tenants=listed).browser
    waits.append("from now on")
    with ThreadPoolExecutor(1) as other:
        slow_one = other.submit(browser.get, "/api/tenants")
        try:
            assert begun.wait(START_S)
            assert calls(browser) == [] and not slow_one.done()
        finally:
            go.set()


def test_what_the_page_left_goes_on_and_is_still_told(start, slow):  # noqa: F811
    """A pipeline's page is closed: its answer is nobody's, and how it ended is."""
    runs, go, answer = slow
    up = start({"storage.create": answer})
    id_ = begin(up.browser, "storage.create", scope="raw").json()["started"]
    assert runs.wait(START_S)
    assert up.browser.post(f"{ACME}started/{id_}/left", {}).status == 200
    assert [one["status"] for one in calls(up.browser)] == ["running"]
    for n in range(4):  # others start and end meanwhile
        begin(up.browser, "artifacts.types", f"t{n}")
    go.set()
    said = {one["id"]: one["status"] for one in over(up.browser, 5)}
    assert said[id_] == "success"
    (left,) = [one for one in up.console.starts.followed() if one.id == id_]
    assert left.result is None  # what it answered is not kept


def test_a_running_call_that_was_left_is_not_let_go_of_with_the_ended_ones(
    start, slow, monkeypatch  # noqa: F811
):  # fmt: skip
    monkeypatch.setattr(starts, "ENDED_KEPT", 1)
    runs, _, answer = slow
    up = start({"storage.create": answer})
    id_ = begin(up.browser, "storage.create", scope="raw").json()["started"]
    assert runs.wait(START_S)
    up.browser.post(f"{ACME}started/{id_}/left", {})
    for n in range(4):
        ended(up.browser, begin(up.browser, "artifacts.types", f"t{n}").json()["started"])
    assert id_ in [one["id"] for one in calls(up.browser)]


def test_the_oldest_that_ended_are_let_go_of_also_when_their_page_left(start, monkeypatch):
    """They would stay in memory for as long as the console runs."""
    monkeypatch.setattr(starts, "ENDED_KEPT", 1)
    up = start()
    for n in range(4):
        id_ = begin(up.browser, "artifacts.types", f"t{n}").json()["started"]
        until(lambda n=n: ended_of(up.browser, n))
        up.browser.post(f"{ACME}started/{id_}/left", {})
    assert len(calls(up.browser)) == 2  # one of those that ended, and the one just started


def ended_of(browser, n: int) -> bool:
    return bool(calls(browser)) and calls(browser)[-1]["status"] != "running"


def test_a_dry_run_that_the_page_left_is_told_as_one(start, slow):  # noqa: F811
    """Its form was loaded anew, say, and whoever pressed it wants to know that it failed."""
    runs, go, answer = slow
    up = start({"storage.gc": answer})
    id_ = begin(up.browser, "storage.gc", dry_run="true").json()["started"]
    assert runs.wait(START_S)
    assert [one["dry_run"] for one in calls(up.browser)] == [True]
    up.browser.post(f"{ACME}started/{id_}/left", {})
    go.set()
    (one,) = over(up.browser)
    assert (one["id"], one["dry_run"], one["runs_made"]) == (id_, True, [])


def test_the_same_call_that_two_pages_asked_for_is_told_once(start, slow):  # noqa: F811
    runs, go, answer = slow
    up = start({"storage.create": answer})
    one = up.console.starts.start("acme", "storage.create", {"scope": "raw"}, "a", alike="x")
    two = up.console.starts.start("acme", "storage.create", {"scope": "raw"}, "b", alike="x")
    assert one is two and len(calls(up.browser)) == 1


def test_only_the_code_of_why_it_failed_is_told_of_it(start):
    """Neither its params, nor what it answered, nor the words of the error: a page of another level
    asks this too, and they may name what is in this one. A page of this one has the run."""
    why = failed("vault.export", "X", ErrorCategory.INTERNAL, "no plan for Ada", "Ask Ada.")
    up = start({"vault.export": why})
    begin(up.browser, "vault.export", passphrase="Zq7-plum", path="x")
    said = over(up.browser)
    assert "Zq7-plum" not in json.dumps(said) and "Ada" not in json.dumps(said)
    assert said[0]["error"] == {"code": "X"}
    assert set(said[0]) == {
        "id", "level", "operation", "dry_run", "run_id", "began_at", "ended_at", "status", "error",
        "progress", "can_cancel", "runs_made",
    }  # fmt: skip


@pytest.mark.parametrize("ids", [None, "01J", [1], [["a"]], {"a": 1}])
def test_ids_that_are_no_list_of_ids_are_refused(start, ids):
    reply = start().browser.post("/api/calls/seen", {"ids": ids})
    assert (reply.status, reply.error["code"]) == (400, "INVALID_REQUEST")


def test_a_call_that_has_the_level_to_itself_is_told_while_it_does(start, slow):  # noqa: F811
    """Its level answers nothing meanwhile, and this asks nothing of it."""
    runs, go, answer = slow
    up = start({"backup.restore": answer}, limits=Limits(alone_s=0.1))
    agreed(up.browser, "backup.restore", {"name": "acme-1", "passphrase": "Plum-orchard-9931"})
    assert runs.wait(START_S)
    assert [(one["operation"], one["status"]) for one in calls(up.browser)] == [
        ("backup.restore", "running")
    ]
    go.set()
    assert over(up.browser)[0]["status"] == "success"


def test_a_restore_is_told_with_its_run_which_the_level_it_put_back_has(real):
    name = back_up(real)
    started = agreed(real, "backup.restore", {"name": name, "passphrase": PASSPHRASE})
    (one,) = [one for one in over(real, 2) if one["id"] == started]
    assert one["status"] == "success"
    run = real.get(f"{ACME}runs/{one['run_id']}").json()
    assert (run["operation"], run["status"]) == ("backup.restore", "success")
