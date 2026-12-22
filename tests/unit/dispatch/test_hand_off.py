"""A cursor handed off (`toft.dispatch.HandOff`): a fetch_many that runs in main and finds out
what to fetch, as a saved query does, gives the call it wants opened, and the Dispatcher opens
it as a top-level call of its own. What the caller gets, steps and closes is that call."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from typing import ClassVar

import pytest

import toft_echo
from toft.api import Cursor
from toft.contracts import Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, HandOff, ModuleSpec, Outcome, Request, Returns
from toft.testing import inline_session

MARKER = "hunter2-Marker"


@dataclass(frozen=True, kw_only=True)
class SavedParams(Params):
    name: str = field(default="orders", metadata={"help": "The query's name."})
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
    shut_down: ClassVar[list[str]] = []

    def on_shutdown(self) -> None:
        self.shut_down.append(self.name)

    def on_handle(self, request: Request[SavedParams]) -> Outcome:
        p = request.params
        warnings = (Issue("OLD_COPY", "it is old"),) if p.warn else ()
        params: dict[str, object] = {"n": p.n}
        if p.to == "echo.fetch_many":
            params["size"] = 2
        if p.to == "other.fetch_many":
            params = {"text": MARKER}
        if p.given is not None:
            params = {p.given: MARKER}
        report = {"saved": "orders", "cursor": "mine"}
        return Outcome(report=report, warnings=warnings, value=HandOff(p.to, params, own))


def own(issue: Issue) -> Issue:
    """What the opened call says, in this module's words."""
    said = (issue.message, issue.hint or "")
    message, hint = (text.replace("other.fetch_many", "saved.fetch_many") for text in said)
    return dataclasses.replace(issue, message=message, hint=hint)


class SavedList(SavedFetchMany):
    """No cursor's operation, so it has none to hand off."""

    name = "saved.list"
    returns = Returns.REPORT


class SavedInARuntime(SavedFetchMany):
    """A runtime has no caller to hand a cursor to: main opened the one it holds."""

    name = "saved.in_a_runtime"
    runs_in = "runtime"


@dataclass(frozen=True, kw_only=True)
class OtherParams(Params):
    text: str = field(metadata={"help": "Its SQL.", "unrecorded": True})


class OtherFetchMany(Handler):
    """The call handed to, when it opens no cursor."""

    name = "other.fetch_many"
    module = "other"
    safety_tier = "S0"
    params_cls = OtherParams
    returns = Returns.CURSOR
    raises: ClassVar[BaseException | None] = None

    def on_handle(self, request: Request[OtherParams]) -> Outcome:
        self.context.mark_secret("s3cret-of-the-call")
        assert self.raises is not None
        raise self.raises


class SavedChild(Handler):
    name = "saved.child"
    module = "saved"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("saved.fetch_many")
        return Outcome()


SAVED = ModuleSpec("saved", ModuleConfig, (SavedFetchMany, SavedList, SavedInARuntime, SavedChild))
OTHER = ModuleSpec("other", ModuleConfig, (OtherFetchMany,))


@pytest.fixture
def s():
    with inline_session(modules=(toft_echo.MODULE, SAVED, OTHER)) as session:
        yield session


def ok(res):
    assert res.status is Status.SUCCESS, res.errors
    return res


def runs(s) -> list[dict]:
    """Every run there is, the first one first."""
    listed = ok(s.dispatch("runs.list", limit=50, wide=True)).report["runs"]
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
    assert [r["handed_to"] for r in shown] == [cur.run_id, None]
    assert [r["handed_by"] for r in shown] == [None, first["run_id"]]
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


def test_two_cursors_open_at_once_are_told_apart_by_what_was_asked_for(s):
    """Their own params say how many rows, never which query."""
    cursors = [ok(s.dispatch("saved.fetch_many", name=name)) for name in ("orders", "sales")]
    assert [(r["operation"], r["about"]) for r in runs(s)] == [
        ("saved.fetch_many", "orders"),
        ("echo.fetch_many", "orders"),
        ("saved.fetch_many", "sales"),
        ("echo.fetch_many", "sales"),
    ]
    for cur, name in zip(cursors, ("orders", "sales"), strict=True):
        assert ok(s.dispatch("runs.show", run_id=cur.run_id)).report["about"] == name
        ok(s.close_cursor(cur.run_id))


def test_a_call_handed_off_that_fails_is_the_failure_of_the_call_that_was_made(s, monkeypatch):
    error = HandlerError(
        ErrorCategory.CONFLICT, "BUSY", "other.fetch_many is busy: s3cret-of-the-call",
        "Try other.fetch_many later.",
    )  # fmt: skip
    monkeypatch.setattr(OtherFetchMany, "raises", error)
    res = s.dispatch("saved.fetch_many", to="other.fetch_many", warn=True)
    e = refused(res, "BUSY", ErrorCategory.CONFLICT)
    first, opened = runs(s)
    assert (res.operation, res.run_id) == ("saved.fetch_many", first["run_id"])
    assert (first["status"], opened["status"]) == ("failed", "failed")
    assert e.message.startswith("saved.fetch_many is busy")  # as the call made says it
    assert e.hint == f"Try saved.fetch_many later. (child run {opened['run_id']})"
    assert [w.code for w in res.warnings] == ["OLD_COPY"]
    shown = [
        ok(s.dispatch("runs.show", run_id=r["run_id"])).to_dict()["report"] for r in (first, opened)
    ]
    kept = [r["result"]["errors"][0] for r in shown]
    assert [k["code"] for k in kept] == ["BUSY", "BUSY"]
    assert kept[1]["message"].startswith("other.fetch_many is busy")
    # a secret the opened call met is in neither run
    assert "s3cret-of-the-call" not in json.dumps(shown)


def test_a_call_handed_off_that_is_refused_before_it_runs_fails_the_call_that_was_made(s):
    res = s.dispatch("saved.fetch_many", given="size", warn=True)
    refused(res, "INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert res.operation == "saved.fetch_many"
    assert [w.code for w in res.warnings] == ["OLD_COPY"]
    (first,) = runs(s)
    assert (first["run_id"], first["status"]) == (res.run_id, "failed")


def test_ctrl_c_while_the_call_handed_off_opens_stops_both(s, monkeypatch):
    monkeypatch.setattr(OtherFetchMany, "raises", KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("saved.fetch_many", to="other.fetch_many")
    assert [r["status"] for r in runs(s)] == ["cancelled", "cancelled"]


def test_the_handler_that_hands_off_is_shut_down(s):
    SavedFetchMany.shut_down.clear()
    cur = ok(s.dispatch("saved.fetch_many"))
    assert SavedFetchMany.shut_down == ["saved.fetch_many"]  # before the cursor closes
    ok(s.close_cursor(cur.run_id))


def test_one_that_hands_off_to_one_that_hands_off_is_a_failure_in_both_runs(s):
    refused(s.dispatch("saved.fetch_many", to="saved.fetch_many"), "INVALID_HAND_OFF",
            ErrorCategory.INTERNAL)  # fmt: skip
    assert [(r["operation"], r["status"]) for r in runs(s)] == [
        ("saved.fetch_many", "failed"),
        ("saved.fetch_many", "failed"),
    ]


def test_one_that_runs_in_a_runtime_hands_nothing_off(s):
    e = refused(s.dispatch("saved.in_a_runtime"), "INVALID_HAND_OFF", ErrorCategory.INTERNAL)
    assert "runs in a runtime" in e.message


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
