"""Screen 28, Runs and jobs, as its page asks for it (ticket 46, criteria 5 to 9): every
action is a dispatch, a read is recorded as no run, and no answer holds a secret."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from toft.console.screens import ROUTES
from toft.contracts import Issue
from toft.core.errors import ErrorCategory
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch.jobs import LOG_FILE
from toft.runs.catalog import RunCatalog
from toft.session import Session

from .conftest import failed, result

ACME = "/api/levels/acme/"
RUN = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
SHOWN = {"runs.show": {"run_id": RUN, "operation": "storage.list", "artifacts": ["A1"]},
         "artifacts.named": {"artifacts": [{"id": "A1", "name": "orders"}]},
         "runs.kept": {"asks_for": []}}  # fmt: skip


# -- every request is a dispatch in its level ------------------------------------------------------


@pytest.mark.parametrize(
    ("target", "calls"),
    [
        ("runs", [("read", "runs.list", {"wide": True, "limit": 51})]),
        (
            f"runs?status=failed&find=load&before={RUN}",
            [("read", "runs.list", {"wide": True, "limit": 51, "status": "failed",
                                    "find": "load", "before": RUN})],
        ),
        (
            "runs?operation=storage&level=personal",
            [("read", "runs.list", {"wide": True, "limit": 51, "operation": "storage",
                                    "level": "personal"})],
        ),
        ("runs/counts?module=etl", [("read", "runs.counts", {"module": "etl"})]),
        (
            f"runs/{RUN}",
            [("read", "runs.show", {"run_id": RUN}), ("read", "artifacts.named", {"ids": ["A1"]}),
             ("read", "runs.kept", {"run_id": RUN, "to": "copy"})],
        ),
        (
            f"runs/{RUN}/log?after=10",
            [("read", "runs.log", {"run_id": RUN, "limit": 131072, "after": "10"})],
        ),
        ("sessions", [("read", "sessions.list", {})]),
    ],
)  # fmt: skip
def test_what_the_page_reads_is_dispatched_with_recording_off(start, target, calls):
    up = start(SHOWN)
    assert up.browser.get(ACME + target).status == 200
    assert up.session("acme").calls == calls


def test_words_are_looked_for_in_a_log_with_recording_off_and_are_in_no_address(start):
    up = start({"runs.log_find": {"found": None}})
    said = up.browser.post(f"{ACME}runs/{RUN}/log/find", {"text": "row 2", "after": 10})
    assert said.status == 200 and said.json()["found"] is None
    assert up.calls == [("read", "runs.log_find", {"run_id": RUN, "text": "row 2", "after": 10})]
    assert up.browser.get(f"{ACME}runs/{RUN}/log/find?text=row").status == 405


@pytest.mark.parametrize(
    ("target", "call"),
    [
        (f"runs/{RUN}/cancel", ("dispatch", "runs.cancel", {"run_id": RUN})),
        (f"sessions/{RUN}/finish", ("dispatch", "sessions.finish", {"token": RUN})),
    ],
)
def test_what_changes_something_is_a_recorded_dispatch(start, target, call):
    up = start()
    assert up.browser.post(ACME + target).status == 200
    assert up.session("acme").calls == [call]


def test_a_read_can_never_change_anything(start):
    """A GET route's function is given no way to: that is what the page's own reads are."""
    up = start(SHOWN)
    for route in ROUTES:
        if route.method == "GET":
            up.browser.get(ACME + route.path.replace("{run_id}", RUN))
    assert {how for how, _, _ in up.calls} == {"read"}


def test_a_page_of_runs_says_whether_there_are_older_ones(start):
    rows = [{"run_id": str(i)} for i in range(51)]
    up = start({"runs.list": lambda s, limit, **p: {"runs": rows[: limit if p.get("all") else 9]}})
    all_ = up.browser.get(f"{ACME}runs?all=true").json()
    assert len(all_["runs"]) == 50 and all_["more"] is True
    few = up.browser.get(f"{ACME}runs").json()
    assert len(few["runs"]) == 9 and few["more"] is False


@pytest.mark.parametrize(
    "query", ["limit=9999", "wide=false", "x=1", "status=failed&status=success", "find=%ff",
              "&".join(f"a{i}=1" for i in range(60))],
)  # fmt: skip
def test_a_name_the_address_does_not_take_is_refused(start, query):
    up = start()
    reply = up.browser.get(f"{ACME}runs?{query}")
    assert reply.status == 400 and reply.error["code"] == "INVALID_REQUEST"
    assert up.calls == []


@pytest.mark.parametrize("body", [b"[]", b"{", b'"x"', b"\xff", b"[" * 100_000, b'{"x": 1}'])
def test_a_body_that_is_not_what_the_address_takes_is_refused(start, body):
    up = start()
    reply = up.browser.ask("POST", f"{ACME}runs/{RUN}/cancel", body)
    assert reply.status == 400 and reply.error["code"] == "INVALID_REQUEST"
    assert up.calls == []


# -- what an answer holds --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("category", "status"),
    [
        (ErrorCategory.INVALID_INPUT, 400),
        (ErrorCategory.PERMISSION, 403),
        (ErrorCategory.NOT_FOUND, 404),
        (ErrorCategory.CONFLICT, 409),
        (ErrorCategory.INTERNAL, 500),
    ],
)
def test_a_failed_call_is_shown_with_its_fix(start, category, status):
    up = start({"runs.cancel": failed("runs.cancel", "NOT_A_RUNNING_JOB", category)})
    reply = up.browser.post(f"{ACME}runs/{RUN}/cancel")
    assert reply.status == status
    assert reply.error == {"code": "NOT_A_RUNNING_JOB", "message": "no", "hint": "Do this."}


def test_a_warning_reaches_the_page(start):
    warning = Issue(code="CATALOG_OUTDATED", message="personal is left out", hint="Open it.")
    up = start({"sessions.list": result("sessions.list", {"sessions": []}, warnings=(warning,))})
    assert up.browser.get(f"{ACME}sessions").json()["warnings"] == [
        {"code": "CATALOG_OUTDATED", "message": "personal is left out", "hint": "Open it."}
    ]


def test_a_value_a_browser_cannot_read_exactly_is_text(start):
    odd = {"id": 12345678901234567890, "nan": float("nan"), "inf": [float("-inf")], "ok": 3,
           "name": "\ud800", "yes": True, "none": None, "half": 0.5}  # fmt: skip
    up = start(
        {
            "runs.show": {"run_id": RUN, "operation": "storage.list", "params": odd},
            "runs.kept": {"asks_for": []},
        }
    )
    params = up.browser.get(f"{ACME}runs/{RUN}").json()["params"]
    assert params == {**odd, "id": "12345678901234567890", "nan": "nan", "inf": ["-inf"]}


# -- over toft's own sessions ----------------------------------------------------------------------


@pytest.fixture
def acme(acme_and_beta):
    """A session in the tenant acme, as a notebook has one."""
    with Session("acme") as s:
        yield s


def run_ids(s: Session) -> list[str]:
    listed = s.read("runs.list", all=True, limit=1000).raise_for_error()
    return [r["run_id"] for r in listed.report["runs"]]


def test_browsing_adds_no_run_and_a_change_adds_one(acme, real, gone_session):
    acme.dispatch("storage.list").raise_for_error()
    token = gone_session("acme")
    before = run_ids(acme)
    for _ in range(3):  # a page that is open asks again and again
        for path in ("runs", "runs?all=true", "runs/counts", "sessions", f"runs/{before[0]}",
                     f"runs/{before[0]}/log"):  # fmt: skip
            assert real.get(ACME + path).status == 200, path
    assert run_ids(acme) == before
    done = real.post(f"{ACME}sessions/{token}/finish")
    assert done.status == 200 and done.json()["token"] == token
    (new,) = set(run_ids(acme)) - set(before)
    listed = real.get(f"{ACME}runs?opened_by=console").json()["runs"]
    assert [(r["run_id"], r["operation"]) for r in listed] == [(new, "sessions.finish")]
    left = real.get(f"{ACME}sessions").json()["sessions"]
    assert token not in [s["token"] for s in left]


def test_an_artifacts_page_links_to_the_runs_that_touched_it(acme, real):
    raw = acme.dispatch("storage.create", scope="raw", kind="folder").artifacts[0]
    acme.dispatch("storage.create", scope="other", kind="folder").raise_for_error()
    acme.dispatch("artifacts.tag", id=raw, tags=["daily"]).raise_for_error()
    listed = real.get(f"{ACME}runs?artifact={raw}").json()["runs"]
    assert [r["operation"] for r in listed] == ["artifacts.tag", "storage.create"]
    counted = real.get(f"{ACME}runs/counts?artifact={raw}").json()["counts"]
    assert {"filter": "total", "value": None, "runs": 2} in counted


def test_a_session_that_is_open_elsewhere_is_not_finished(acme, real):
    reply = real.post(f"{ACME}sessions/{acme.token}/finish")
    assert reply.status == 409 and reply.error["code"] == "SESSION_LIVE" and reply.error["hint"]


def test_no_answer_holds_a_secret(acme, real):
    secret = "hunter2-Zq8vK1"  # as a password, a bind value's text, a URL's
    texts = [f"password={secret}", f"postgresql://me:{secret}@db/x", f"PGPASSWORD={secret}"]
    for text in texts:
        acme.dispatch("storage.list", kind=text)  # refused: its error could quote it
        acme.dispatch("artifacts.find", text=text)
    with RunCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as cat:
        stored = " ".join(json.dumps(dict(r)) for r in cat.query("SELECT * FROM runs"))
    assert "artifacts.find" in stored and secret not in stored
    asked = ["runs", "runs?all=true", "runs/counts", "sessions", f"runs?find={secret}",
             f"runs?where=password={secret}", f"runs?since={secret}", f"runs?before={secret}",
             f"runs/{secret}", f"runs/{secret}/log"]  # fmt: skip
    asked += [f"runs/{r}{part}" for r in run_ids(acme) for part in ("", "/log")]
    for path in asked:
        assert secret not in real.get(ACME + path).text, path
    assert secret not in real.post(f"{ACME}runs/{secret}/cancel").text
    assert secret not in real.post(f"{ACME}sessions/{secret}/finish").text


def test_the_runs_of_one_operation_are_not_those_of_a_name_that_begins_so(acme, real):
    acme.dispatch("storage.list").raise_for_error()
    found = {
        asked: real.get(f"{ACME}runs?operation={asked}&all=true").json()["runs"]
        for asked in ("storage.li", "storage.li&exact=true", "storage.list&exact=true")
    }
    assert [len(runs) for runs in found.values()] == [1, 0, 1]


def test_one_level_never_shows_anothers_run(acme, real):
    acme.dispatch("artifacts.find", text="acme only").raise_for_error()
    (run_id,) = run_ids(acme)[:1]
    assert real.get(f"{ACME}runs/{run_id}").status == 200
    for level in ("beta", "personal"):
        assert "acme only" not in real.get(f"/api/levels/{level}/runs?all=true").text
        assert real.get(f"/api/levels/{level}/runs/{run_id}").status == 404


def test_a_job_another_session_started_is_cancelled(acme, real, start_job):
    job = start_job(acme)
    (Path(job.temp_folder) / LOG_FILE).write_bytes(b"loading\n")
    run_id = job.run_id
    shown = real.get(f"{ACME}runs/{run_id}").json()
    assert (shown["status"], shown["job"], shown["runs_in"]) == ("running", True, "etl")
    log = real.get(f"{ACME}runs/{run_id}/log").json()
    assert log["live"] is True and log["log"] == "loading\n"
    runs = len(run_ids(acme))
    found = real.post(f"{ACME}runs/{run_id}/log/find", {"text": "LOAD"}).json()["found"]
    assert found == {"at": 0, "end": 8, "line": 1, "lines": 1}
    refused = real.post(f"{ACME}runs/{run_id}/log/find", {"text": "  "})
    assert refused.status == 400 and "INVALID_PARAMS" in refused.text
    assert len(run_ids(acme)) == runs
    done = real.post(f"{ACME}runs/{run_id}/cancel")
    assert done.status == 200, done.text
    assert real.get(f"{ACME}runs/{run_id}").json()["status"] == "cancelled"
    listed = real.get(f"{ACME}runs?status=cancelled").json()["runs"]
    assert [r["run_id"] for r in listed] == [run_id]
    assert "NOT_A_RUNNING_JOB" in real.post(f"{ACME}runs/{run_id}/cancel").text
