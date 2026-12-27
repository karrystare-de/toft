"""What of a job's result goes through the scrubber of its call's secrets, and what never does: the
names toft reads again itself are not taken for a secret whose letters they hold."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from typing import Any

import pytest

from toft.contracts import Call, DeferredGrant, Effect, Issue, Status, json_value
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, Place
from toft.core.params import Params
from toft.core.redact import Scrubber
from toft.dispatch import Handler, HandlerContext, ModuleSpec, Outcome, Request
from toft.dispatch._ticketrun import TicketRun
from toft.dispatch.grants import Grants
from toft.dispatch.scrubbing import (
    is_scrubbed,
    lost_keys,
    scrubbed_after,
    scrubbed_issue,
    scrubbed_result,
)

GONE = "<redacted>"


@dataclass(frozen=True, kw_only=True)
class NamedParams(Params):
    name: str = "a"
    binds: Mapping[str, Any] = field(default_factory=dict)


class Keep(Handler):
    """A main-side write."""

    name = "probe.keep"
    module = "probe"
    params_cls = NamedParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:  # pragma: no cover - never in a runtime
        raise AssertionError("a main-side handler ran in a runtime")


class Read(Handler):
    """A read that is given binds."""

    name = "probe.read"
    module = "probe"
    params_cls = NamedParams
    safety_tier = "S0"
    runs_in = "runtime"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class Work(Handler):
    """Does `act`, and reports what that gives."""

    name = "probe.work"
    module = "probe"
    params_cls = NamedParams
    safety_tier = "S1"
    runs_in = "runtime"
    result_names = ("report.tables.*.name", "report.by_step", "report.at.step")
    act: Any = None

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=type(self).act(self.context) or {})


PROBE = ModuleSpec("probe", ModuleConfig, (Keep, Read, Work))


def work(make_ticket: Any, act: Any, *values: Any, **grants: Any) -> Any:
    """What the job sends back that does `act` for a call given `values`."""
    Work.act = staticmethod(act)
    binds = {f"v{n}": value for n, value in enumerate(values)}
    run = TicketRun(make_ticket("probe.work", {"binds": binds}, **grants), (PROBE,)).result()
    assert run.outcome.status is Status.SUCCESS, run.outcome.errors
    return run


def test_an_effect_says_which_grant_it_is_under_and_no_secret(make_ticket):
    """A table `sales.b` in a run that was given `sales`. Main has the name in its own ticket, so
    nothing the job sends holds it."""
    grants = [
        DeferredGrant(Call("probe", "probe.keep", {"name": name, "binds": {}}))
        for name in ("sales.a", "sales.b", "sales.b")
    ]

    def act(context: HandlerContext) -> None:
        for name in ("sales.b", "sales.a", "sales.b"):
            context.dispatch("probe.keep", name=name)

    run = work(make_ticket, act, "sales", deferred=tuple(grants))
    assert [(e.grant, e.call.params["name"]) for e in run.effects] == [
        (1, f"{GONE}.b"),
        (0, f"{GONE}.a"),
        (2, f"{GONE}.b"),
    ]


KEEP = Call("probe", "probe.keep", {"name": "sales.a", "binds": {}})
FILE = {"scope": "in", "path": "out", "staged": None, "from_file": None, "if_exists": "fail"}
FOLDER = DeferredGrant(Call("probe", "storage.write_file", FILE), path_under="out")


@pytest.mark.parametrize(
    ("sent", "grant", "planned"),
    [
        (KEEP.params, 0, KEEP.params),
        ({"name": f"{GONE}.a", "binds": {}}, 0, KEEP.params),
        ({"name": f"{GONE}.b"}, 0, {"name": f"{GONE}.b"}),  # no scrubbing of what was planned
        ({"name": "sales.b"}, 0, {"name": "sales.b"}),
        ({"name": f"{GONE}.a", "extra": 1}, 0, {"name": "sales.a", "extra": 1}),
        ({"name": f"{GONE}.a"}, None, {"name": f"{GONE}.a"}),  # an older runtime's
        ({"name": f"{GONE}.a"}, 1, {"name": f"{GONE}.a"}),  # another operation's grant
        ({"name": f"{GONE}.a"}, 7, {"name": f"{GONE}.a"}),
        ({"name": f"{GONE}.a"}, -2, {"name": f"{GONE}.a"}),
    ],
)
def test_main_takes_what_it_planned_of_an_effect_from_its_own_grant(
    make_ticket, sent, grant, planned
):
    """What is not its text scrubbed stays as it was sent, for the grant to refuse."""
    grants = Grants.from_ticket(make_ticket("probe.work", deferred=(DeferredGrant(KEEP), FOLDER)))
    call = grants.as_planned(Effect(Call("probe", "probe.keep", sent), grant=grant))
    assert call.to_dict()["params"] == json_value(planned)


def test_the_file_of_a_folder_grant_is_the_job_s_own_word(make_ticket):
    grants = Grants.from_ticket(make_ticket("probe.work", deferred=(FOLDER,)))
    sent = {**FILE, "scope": GONE, "path": f"{GONE}/a.csv", "if_exists": "overwrite"}
    call = grants.as_planned(Effect(Call("probe", "storage.write_file", sent), grant=0))
    assert dict(call.params) == {**sent, "scope": "in"}


@pytest.mark.parametrize(
    ("text", "own", "values", "kept"),
    [
        ("in-1/a-1.csv", "in-1/a-1.csv", ["1"], "in-1/a-1.csv"),
        ("in-1/a-1.csv", "in-1/", ["1"], f"in-1/a-{GONE}.csv"),
        ("in-1/a-1.csv", "", ["1"], f"in-{GONE}/a-{GONE}.csv"),
        ("sales/sales.csv", "sales/", ["sales"], f"sales/{GONE}.csv"),
        # a value that begins in main's words and ends in the job's: nothing of it stays
        ("sales/code.csv", "sales/", ["sales/code"], f"{GONE}.csv"),
        ("sales/code.csv", "sales/", ["sales/code", "code"], f"{GONE}.csv"),
        ("sales/code.csv", "sales/", ["sales", "s/co"], f"{GONE}de.csv"),  # not the first of them
        # one that ends where main's words do is all main's
        ("sales/code.csv", "sales/", ["sales/"], "sales/code.csv"),
    ],
)
def test_what_stands_behind_main_s_own_words_is_scrubbed(text, own, values, kept):
    assert scrubbed_after(text, own, Scrubber(values)) == kept


@pytest.mark.parametrize(
    ("sent", "whole", "is_it"),
    [
        ("a", "a", True),
        ("a", "b", False),
        (GONE, "sales", True),
        (GONE, "", False),
        (f"{GONE}.a", "sales.a", True),
        (f"{GONE}.a", "sales.b", False),
        (f"{GONE}.a", ".a", False),  # it took something out
        (f"x{GONE}", "sales", False),
        (f"a {GONE} b {GONE} c", "a 1 b 2 b 3 c", True),
        (f"a {GONE} b {GONE} c", "a 1 b c", False),
        (f"{GONE}{GONE}", "s", False),
        ("to <connection string> now", "to postgres://a:b@c/d now", True),
        ("<other>", "sales", False),  # no mark of the scrubber's
        ([f"{GONE}/a", "b"], ("in/a", "b"), True),
        ([f"{GONE}/a"], ("in/a", "b"), False),
        ({"k": [GONE]}, {"k": ["v"]}, True),
        ({GONE: 1}, {"k": 1}, True),  # a key of a mapping in a param is the owner's word
        ({GONE: 2}, {"k": 1}, False),
        ({f"{GONE}_id": 1}, {"k": 1}, False),
        ({f"{GONE}_id": GONE, "b": 2}, {"b": 2, "a_id": "a"}, True),
        ({f"{GONE}_id": 1, "b": 3}, {"b": 2, "a_id": 1}, False),
        ({f"{GONE}.b": 2, f"{GONE}.a": 1}, {"k.a": 1, "k.b": 2}, True),
        ({GONE: 2}, {"a": 1, "b": 2}, True),  # two that came out alike: the last one's stands
        ({GONE: 1, "b": 2}, {"b": 2}, False),
        ({"b": 2}, {"a": 1, "b": 2}, False),
        ({"x": {GONE: [1]}}, {"x": {"k": [1]}}, True),
        (1, 1, True),
        (1, True, False),
        (None, GONE, False),
        (GONE, 5, False),
    ],
)
def test_main_knows_its_own_text_scrubbed_from_another(sent, whole, is_it):
    assert is_scrubbed(sent, whole) is is_it


@pytest.mark.parametrize(
    ("sent", "whole", "lost"),
    [
        ({"a": GONE}, {"a": "k"}, set()),  # a value is told of by itself
        ({GONE: 1, "b": 2}, {"k": 1, "b": 2}, {"k"}),
        ({"b": {GONE: 1}}, {"b": {"k": 1}}, {"k"}),
        ([{"a": 1}, {GONE: 1}], ({"a": 1}, {"k": 1}), {"k"}),
        ({GONE: {"a": 1}}, {"k": {"a": 1}}, {"k", "a"}),  # what is below it, in any case
        (GONE, "k", set()),
    ],
)
def test_the_keys_a_scrubbing_took_out_are_known(sent, whole, lost):
    assert lost_keys(sent, whole) == lost


def test_a_text_of_marks_alone_takes_no_time_to_compare():
    """A worker may be broken, or worse, and main reads what it left."""
    assert not is_scrubbed(f"{GONE}a" * 20_000 + "b", "a" * 60_000)


def test_the_names_of_params_stay_and_the_keys_of_a_mapping_in_one_go(make_ticket):
    """Of a write main is asked for, and of a run the job made: `name` and `binds` are toft's."""
    params = {"name": "a name", "binds": {"name": 1}}

    def act(context: HandlerContext) -> None:
        context.dispatch("probe.keep", **params)
        context.dispatch("probe.read", **params)

    planned = Call("probe", "probe.keep", params)
    read = Call("probe", "probe.read", params)
    grants = {"deferred": (DeferredGrant(planned),), "children": (read,)}
    run = work(make_ticket, act, "name", "binds", **grants)
    (effect,), (child,) = run.effects, run.child_runs
    assert json_value(effect.call.params) == {"name": f"a {GONE}", "binds": {GONE: 1}}
    assert child["params"] == {"name": f"a {GONE}", "binds": GONE}  # history hides binds whole
    ticket = make_ticket("probe.work", deferred=grants["deferred"])
    assert Grants.from_ticket(ticket).as_planned(effect).to_dict() == planned.to_dict()


def test_why_a_run_of_the_job_s_was_stopped_is_scrubbed(make_ticket, monkeypatch):
    def stop(self: Handler, request: Request) -> Outcome:
        raise KeyboardInterrupt

    def act(context: HandlerContext) -> None:
        with pytest.raises(KeyboardInterrupt):
            context.dispatch("probe.read")

    monkeypatch.setattr(Read, "on_handle", stop)
    read = Call("probe", "probe.read", {"name": "a", "binds": {}})
    (child,) = work(make_ticket, act, "Keyboard", children=(read,)).child_runs
    assert (child["status"], child["reason"]) == ("cancelled", f"{GONE}Interrupt")


def test_a_job_that_asks_for_one_write_twice_is_told_so(make_ticket):
    """Main does both, as it was planned to; the second finds what the first made."""
    grants = [
        DeferredGrant(Call("probe", "probe.keep", {"name": name, "binds": {}}))
        for name in ("a", "a", "b")
    ]

    def act(context: HandlerContext) -> dict[str, Any]:
        asked = [dict(context.dispatch("probe.keep", name=n).report) for n in ("a", "b", "a")]
        return {"asked": asked}

    run = work(make_ticket, act, deferred=tuple(grants))
    first = {"deferred": True}
    assert [dict(r) for r in run.outcome.report["asked"]] == [
        first,
        first,
        {**first, "again": True},
    ]
    assert len(run.effects) == 3


def test_what_a_job_names_itself_is_scrubbed_of_an_effect(make_ticket):
    """A folder grant takes the name of any file, so main knows no such text."""
    write = {"scope": "in", "path": "out", "staged": None, "if_exists": "fail"}
    grant = DeferredGrant(Call("probe", "storage.write_file", write), path_under="out")

    @dataclass(frozen=True, kw_only=True)
    class FileParams(Params):
        scope: str
        path: str
        staged: str | None = None
        if_exists: str = "fail"

    class WriteFile(Keep):
        name = "storage.write_file"
        module = "storage"
        params_cls = FileParams

    Work.act = staticmethod(
        lambda context: (
            context.dispatch("storage.write_file", scope="in", path="out/pw123.csv") and {}
        )
    )
    ticket = make_ticket("probe.work", {"binds": {"v": "pw123"}}, deferred=(grant,))
    storage = ModuleSpec("storage", ModuleConfig, (WriteFile,))
    run = TicketRun(ticket, (PROBE, storage)).result()
    assert run.outcome.status is Status.SUCCESS, run.outcome.errors
    assert run.effects[0].call.params["path"] == f"out/{GONE}.csv"


def test_the_names_an_operation_says_stand_in_its_result_stay(make_ticket):
    def act(context: HandlerContext) -> dict[str, Any]:
        return {
            "tables": [{"name": "sales.a", "note": "of sales", "sales": 1}],
            "by_step": {"sales": [{"cell": "sales", "sales": 2}]},
            "at": {"step": "sales", "why": "sales"},
            "said": "sales",
            "sales": 3,
        }

    report = work(make_ticket, act, "sales").outcome.report
    assert dict(report["tables"][0]) == {"name": "sales.a", "note": f"of {GONE}", "sales": 1}
    assert [dict(row) for row in report["by_step"]["sales"]] == [{"cell": GONE, GONE: 2}]
    assert dict(report["at"]) == {"step": "sales", "why": GONE}
    assert (report["said"], report["sales"]) == (GONE, 3)


def test_a_result_s_own_fields_stay_and_an_issue_s_code_stays_a_code():
    """A value the call was given may be any word: `internal`, `rows` or a piece of an id."""
    result = {
        "schema_version": 1,
        "run_id": "01JFZ8Q4V6",
        "operation": "probe.work",
        "status": "success",
        "report": {"rows": "internal"},
        "warnings": [{"code": "NO_ROWS", "message": "no rows", "hint": None}],
        "errors": [],
        "metrics": {"rows": 1},
        "classification": "internal",
        "artifacts": ["01JFZ8Q4V6"],
    }

    def scrub(text: str) -> str:
        for word in ("internal", "rows", "ROWS", "success", "01JFZ", "probe"):
            text = text.replace(word, GONE)
        return text

    out = scrubbed_result(result, scrub)
    same = ("schema_version", "run_id", "operation", "status", "classification", "artifacts")
    assert [out[name] for name in same] == [result[name] for name in same]
    assert out["report"] == {GONE: GONE}
    # a metric's name is the operation's own word only when it says so
    assert out["metrics"] == {GONE: 1}
    assert scrubbed_result(result, scrub, ("metrics",))["metrics"] == {"rows": 1}
    assert out["warnings"] == [{"code": "NO_REDACTED", "message": f"no {GONE}", "hint": None}]


AT = Place(3, 2, 5)


@pytest.mark.parametrize(
    ("message", "at", "said"),
    [
        ("line 3: regin: 3 is wrong", AT, f"line 3: regin: {GONE} is wrong"),
        ("line 3, at the end: 3 is wrong", AT, f"line 3, at the end: {GONE} is wrong"),
        # any other 3 may be the value: one with no place beside it, one that is another line
        # than the place says, and one that the message does not begin with
        ("line 3: regin", None, f"line {GONE}: regin"),
        ("line 3: regin", Place(4, 2, 5), f"line {GONE}: regin"),
        ("in line 3: regin", AT, f"in line {GONE}: regin"),
        ("line 3 of the file", AT, f"line {GONE} of the file"),
        ("line 3", AT, f"line {GONE}"),
    ],
)
def test_a_value_hides_no_line_that_an_issue_says_as_its_place(message, at, said):
    """The place has that number too, in the open: so the message tells nothing more."""
    issue = Issue("SQL_NOT_READ", message, "try 3", ErrorCategory.INVALID_INPUT, at)
    scrub = Scrubber(["3"]).scrub
    hidden = scrubbed_issue(issue, scrub)
    assert (hidden.message, hidden.hint, hidden.at) == (said, f"try {GONE}", at)
    for key in ("warnings", "errors"):  # and the same in what a job sends
        (sent,) = scrubbed_result({key: [issue.to_dict()]}, scrub)[key]
        assert Issue.from_dict(sent) == hidden


def test_an_issue_that_is_scrubbed_twice_says_what_it_said_once():
    """A runtime scrubs it, and main once more for history."""
    issue = Issue("SQL_NOT_READ", "line 3: regin", None, ErrorCategory.INVALID_INPUT, AT)
    for values in (["3"], ["3", "line"], ["3", "line 3"], ["3: regin"]):
        scrub = Scrubber(values).scrub
        once = scrubbed_issue(issue, scrub)
        assert scrubbed_issue(once, scrub) == once, values


def test_a_value_that_is_a_word_of_the_contract_breaks_no_issue():
    """`line` given as a bind took the name of the field away, and main refused the answer."""
    issue = Issue("SQL_NOT_READ", "it is wrong", "mend it", ErrorCategory.INVALID_INPUT, AT, "sql")
    words = [f.name for kind in (Issue, Place) for f in fields(kind)]
    for word in (*words, ErrorCategory.INVALID_INPUT.value):
        (sent,) = scrubbed_result({"errors": [issue.to_dict()]}, Scrubber([word]).scrub)["errors"]
        assert Issue.from_dict(sent) == issue, word


@pytest.mark.parametrize(
    ("more", "said"),
    [
        ({"at": {"line": 3, "said": "a 3"}}, {"at": {"line": 3, "said": f"a {GONE}"}}),
        (
            {"at": {"line": "3", "column": 1, "length": 1}},
            {"at": {"line": GONE, "column": 1, "length": 1}},
        ),
        ({"at": "3"}, {"at": GONE}),
        ({"category": "3"}, {"category": GONE}),
        ({"3": "3"}, {GONE: GONE}),
    ],
)
def test_what_is_no_place_and_no_field_of_an_issue_is_scrubbed_as_any_text(more, said):
    """A job of another toft may send it: no 3 in it is taken for a line."""
    issue = {"code": "SQL_NOT_READ", "message": "line 3: regin", **more}
    (sent,) = scrubbed_result({"errors": [issue]}, Scrubber(["3"]).scrub)["errors"]
    assert sent == {"code": "SQL_NOT_READ", "message": f"line {GONE}: regin", **said}


@pytest.mark.parametrize("given", [False, True])
def test_a_value_that_is_no_secret_hides_nothing_unless_the_call_was_given_it(make_ticket, given):
    def act(context: HandlerContext) -> dict[str, Any]:
        context.mark_open("sales", 2026, None, True)
        for value in ("sales", 2026, "hidden"):
            context.dispatch("probe.read", binds={"w": value})
        return {"said": "sales in 2026, and hidden"}

    children = tuple(
        Call("probe", "probe.read", {"name": "a", "binds": {"w": value}})
        for value in ("sales", 2026, "hidden")
    )
    run = work(make_ticket, act, *(["sales"] if given else ["other"]), children=children)
    assert run.outcome.report["said"] == f"{GONE if given else 'sales'} in 2026, and {GONE}"
    # how a call was given it is a bind's own rule, and history keeps none
    assert {record["params"]["binds"] for record in run.child_runs} == {GONE}


def test_what_a_planned_child_was_to_be_given_is_a_secret_though_it_never_ran(make_ticket):
    """A plan's refusal of it, say, may hold the value, and the call tells that one on."""
    child = Call("probe", "probe.read", {"name": "a", "binds": {"w": "hidden"}})
    run = work(make_ticket, lambda context: {"said": "not hidden"}, children=(child,))
    assert run.outcome.report["said"] == f"not {GONE}"
