"""A cursor handed off (`toft.dispatch.HandOff`): a fetch_many that runs in main and finds out
what to fetch, as a saved query does, gives the call it wants opened, and the Dispatcher opens
it as a top-level call of its own. What the caller gets, steps and closes is that call."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest

import toft_echo
from toft.api import Cursor
from toft.contracts import Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, HandOff, ModuleSpec, Outcome, Request, Returns
from toft.testing import inline_session

MARKER = "hunter2-Marker"


@dataclass(frozen=True, kw_only=True)
class SavedParams(Params):
    n: int = field(default=5, metadata={"help": "How many rows."})
    to: str = field(default="echo.fetch_many", metadata={"help": "What it hands off to."})
    warn: bool = field(default=False, metadata={"help": "Whether it warns."})
    given: str | None = field(default=None, metadata={"help": "A param of the call it opens."})


class SavedFetchMany(Handler):
    name = "saved.fetch_many"
    module = "saved"
    safety_tier = "S0"
    params_cls = SavedParams
    returns = Returns.CURSOR
    history_keys = ("saved",)

    def on_handle(self, request: Request[SavedParams]) -> Outcome:
        p = request.params
        warnings = (Issue("OLD_COPY", "it is old"),) if p.warn else ()
        params: dict[str, object] = {"n": p.n}
        if p.to == "echo.fetch_many":
            params["size"] = 2
        if p.given is not None:
            params = {p.given: MARKER}
        report = {"saved": "orders", "cursor": "mine"}
        return Outcome(report=report, warnings=warnings, value=HandOff(p.to, params))


class SavedList(SavedFetchMany):
    """No cursor's operation, so it has none to hand off."""

    name = "saved.list"
    returns = Returns.REPORT


class SavedChild(Handler):
    name = "saved.child"
    module = "saved"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("saved.fetch_many")
        return Outcome()


SAVED = ModuleSpec("saved", ModuleConfig, (SavedFetchMany, SavedList, SavedChild))


@pytest.fixture
def s():
    with inline_session(modules=(toft_echo.MODULE, SAVED)) as session:
        yield session


def ok(res):
    assert res.status is Status.SUCCESS, res.errors
    return res


def runs(s) -> list[dict]:
    """Every run there is, the first one first."""
    listed = ok(s.dispatch("runs.list", limit=50)).report["runs"]
    return [r for r in reversed(listed) if r["operation"] != "runs.list"]


def refused(res, code: str, category: ErrorCategory) -> Issue:
    assert res.status is Status.FAILED
    (error,) = res.errors
    assert (error.code, error.category) == (code, category), error
    return error


def test_the_caller_steps_and_closes_the_cursor_of_the_call_it_was_handed(s):
    cur = ok(s.dispatch("saved.fetch_many", n=5))
    assert cur.operation == "echo.fetch_many" and cur.value.num_rows == 2
    assert (cur.report["cursor"], cur.report["done"]) == (cur.run_id, False)
    assert cur.report["saved"] == "orders"  # what the first call said, where it adds to it
    assert ok(s.next_batch(cur.run_id, 2)).value.num_rows == 2
    ok(s.close_cursor(cur.run_id))
    assert s.next_batch(cur.run_id).errors[0].code == "CURSOR_NOT_FOUND"


def test_the_two_calls_are_two_runs_neither_the_other_s_child(s):
    cur = ok(s.dispatch("saved.fetch_many"))
    first, opened = runs(s)
    assert (first["operation"], first["status"]) == ("saved.fetch_many", "success")
    assert (opened["operation"], opened["status"]) == ("echo.fetch_many", "running")
    assert opened["run_id"] == cur.run_id
    shown = [ok(s.dispatch("runs.show", run_id=r["run_id"])).report for r in (first, opened)]
    assert [r["parent_run_id"] for r in shown] == [None, None]
    assert shown[0]["result"]["report"] == {"saved": "orders"}  # its own keys: no cursor
    ok(s.close_cursor(cur.run_id))
    assert runs(s)[1]["status"] == "success"


def test_a_facade_gives_the_cursor(s):
    with s.saved.fetch_many(n=3) as cur:
        assert isinstance(cur, Cursor)
        assert cur.to_arrow().num_rows == 2 and cur.fetch_all().num_rows == 1


def test_the_first_call_s_warnings_are_told_with_the_cursor(s):
    cur = s.dispatch("saved.fetch_many", warn=True)
    assert [w.code for w in cur.warnings] == ["OLD_COPY"]
    ok(s.close_cursor(cur.run_id))


def test_a_call_handed_off_that_fails_is_the_caller_s_failure(s):
    res = s.dispatch("saved.fetch_many", given="size", warn=True)
    refused(res, "INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert res.operation == "echo.fetch_many"
    assert [w.code for w in res.warnings] == ["OLD_COPY"]


def test_what_is_handed_over_stays_out_of_the_first_run(s):
    res = s.dispatch("saved.fetch_many", given="secret_word")  # no param of echo.fetch_many
    refused(res, "INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert MARKER not in repr(HandOff("echo.fetch_many", {"n": MARKER}))
    first = ok(s.dispatch("runs.show", run_id=runs(s)[0]["run_id"])).to_dict()
    assert MARKER not in json.dumps(first)
    assert not [f for f in toft_home().rglob("*") if f.is_file() and MARKER.encode() in _bytes(f)]


def _bytes(path) -> bytes:
    try:
        return path.read_bytes()
    except PermissionError:  # a lock held: it holds no text
        return b""


@pytest.mark.parametrize(
    ("operation", "to", "code", "category"),
    [
        ("saved.fetch_many", "gone.fetch_many", "UNKNOWN_OPERATION", ErrorCategory.NOT_FOUND),
        ("saved.fetch_many", "echo.say", "INVALID_HAND_OFF", ErrorCategory.INTERNAL),
        ("saved.fetch_many", "saved.fetch_many", "INVALID_HAND_OFF", ErrorCategory.INTERNAL),
        ("saved.list", "echo.fetch_many", "INVALID_HAND_OFF", ErrorCategory.INTERNAL),
    ],
)
def test_only_a_fetch_many_hands_off_and_only_to_one_that_opens_a_cursor(
    s, operation, to, code, category
):
    refused(s.dispatch(operation, to=to), code, category)
    assert "running" not in [r["status"] for r in runs(s)]


def test_a_child_call_is_handed_no_cursor(s):
    refused(s.dispatch("saved.child"), "CURSOR_IN_CHILD", ErrorCategory.PERMISSION)
