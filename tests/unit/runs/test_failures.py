"""`runs.failures`: what went wrong in a level since a moment, for the screen the day begins on.
What it leaves out nobody looks at, so it says how many there are in all."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone

import pytest

from toft.core.ages import stamp
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.dispatch.handler import LateParams
from toft.runs import failing
from toft.runs.catalog import RunCatalog
from toft.session import Session

from ..conftest import is_done_in
from .conftest import Fail, err, ok
from .test_latest import filled

LONG_AGO = "2020-01-01T00:00:00+00:00"


def failures(s, since: str = LONG_AGO, **params) -> dict:
    return ok(s.read("runs.failures", since=since, **params))


def ids(report: dict) -> list[str]:
    return [run["run_id"] for run in report["failures"]]


def change(home, run_id: str, **columns) -> None:
    """Have a run of acme's history as it can't be made in a test: ended long ago, or killed."""
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        sets = ", ".join(f"{name} = ?" for name in columns)
        cat.execute(f"UPDATE runs SET {sets} WHERE id = ?", (*columns.values(), run_id))


def ago(**by: float) -> str:
    return stamp(datetime.now(UTC) - timedelta(**by))


def test_a_failed_run_is_told_with_what_it_was_and_why(s):
    s.dispatch("probe.ok")
    failed = s.dispatch("probe.fail", text="orders", token="x")
    report = failures(s)
    (run,) = report["failures"]
    assert (run["run_id"], run["about"]) == (failed.run_id, "orders")
    assert (run["operation"], run["error_code"]) == ("probe.fail", "PROBE_BAD")
    assert run["status"] == "failed"
    assert run["error"].startswith("bad token") and "x" not in run["error"].split()
    assert run["ended_at"] >= run["started_at"] and run["ran_well"] is None
    assert (report["total"], report["left_out"]) == (1, 0)


def test_the_last_to_end_comes_first_and_the_rest_are_counted(s):
    runs = [s.dispatch("probe.fail", token="x").run_id for _ in range(4)]
    report = failures(s, limit=3)
    assert ids(report) == runs[:0:-1] and report["total"] == 4


def test_what_a_run_did_in_part_is_told_only_when_it_was_to_change_something(s, home):
    looked = s.dispatch("probe.partial").run_id  # of tier S0, as a doctor that found something is
    changed = s.dispatch("probe.partial").run_id
    change(home, changed, safety_tier="S1")
    assert ids(failures(s)) == [changed] != [looked]


def test_a_child_is_told_by_the_run_that_made_it(s, home):
    """The one that made it failed too, or went on without it."""
    parent = s.dispatch("probe.parent").run_id
    child = s.dispatch("probe.fail", token="x").run_id
    change(home, child, parent_run_id=parent)
    assert ids(failures(s)) == []


def test_only_those_that_ended_since_then(s, home):
    """One that began before the moment and failed after it is one of them: its id says when it
    began."""
    old, long_, new = (s.dispatch("probe.fail", token="x").run_id for _ in range(3))
    change(home, old, started_at=ago(days=9), finished_at=ago(days=8))
    change(home, long_, started_at=ago(days=9), finished_at=ago(hours=1))
    assert set(ids(failures(s, since=ago(days=3)))) == {long_, new}


def test_a_run_whose_process_was_killed_is_one(s, home):
    """Nobody saw it end. When that was is not known until its session is finished, so it shows
    whenever it began."""
    killed = s.dispatch("probe.ok").run_id
    change(home, killed, status="running", finished_at=None, pid=2**30, started_at=ago(days=9))
    (run,) = failures(s, since=ago(days=3))["failures"]
    assert (run["run_id"], run["status"], run["ended_at"]) == (killed, "interrupted", None)
    change(home, killed, finished_at=ago(days=8))  # its session was finished that long ago
    assert ids(failures(s, since=ago(days=3))) == []
    change(home, killed, finished_at=ago(hours=2))
    assert ids(failures(s, since=ago(days=3))) == [killed]


def test_one_that_runs_now_is_none(s, running_job):
    assert ids(failures(s)) == []


def test_those_that_were_seen_are_left_out_and_counted(s):
    seen, new = (s.dispatch("probe.fail", token="x").run_id for _ in range(2))
    report = failures(s, but=[seen, "NOT-THERE"])
    assert ids(report) == [new] and (report["total"], report["left_out"]) == (1, 1)


def test_what_an_operation_refused_can_be_left_out_and_never_what_nobody_saw_end(s, home):
    told, other, killed = (s.dispatch("probe.fail", token="x").run_id for _ in range(3))
    change(home, other, operation="probe.other")
    change(home, killed, status="running", finished_at=None, pid=2**30)
    assert set(ids(failures(s))) == {told, other, killed}
    report = failures(s, but_refused=["probe.fail"])
    assert set(ids(report)) == {other, killed} and report["total"] == 2


@pytest.fixture
def typed(home, s, specs):
    """A session whose calls a person asked for, and read what became of them there."""
    with Session("acme", opened_by="console", specs=specs) as console:
        yield console


REFUSED = {"category": "INVALID_INPUT", "code": "INVALID_PARAMS"}


def refusal(home, run_id: str, report: dict | None = None, **error) -> None:
    """Have that run be one that was refused so."""
    issue = {"message": "no", "hint": "Do.", **REFUSED, **error}
    change(home, run_id, result_json=json.dumps({"report": report or {}, "errors": [issue]}))


def test_what_a_person_typed_and_was_refused_can_be_left_out_and_is_counted(s, home, typed):
    """They read why at once, and typed it again: nothing of it failed."""
    left = [typed.dispatch("probe.fail").run_id for _ in range(3)]
    refusal(home, left[1], category="NOT_FOUND", code="TABLE_NOT_FOUND")
    refusal(home, left[2], category="CONFLICT", code="PROFILE_EXISTS")
    stays = [typed.dispatch("probe.fail").run_id for _ in range(3)]
    refusal(home, stays[0], category="CONFLICT", code="TABLE_CHANGED")
    refusal(home, stays[1], category="EXTERNAL", code="DB_UNREACHABLE")
    refusal(home, stays[2], category="PERMISSION", code="ACCESS_DENIED")
    assert set(ids(failures(s))) == {*left, *stays}
    report = failures(s, refusals=False)
    assert set(ids(report)) == set(stays)
    assert (report["total"], report["left_out"], report["refused"]) == (3, 0, 3)


def test_a_refusal_that_nobody_typed_is_a_failure(s, home, typed):
    """A cell's, a script's, and that of a command that runs where nobody sees it. Of a run older
    than this was kept nobody knows."""
    cell = s.dispatch("probe.fail").run_id
    old = typed.dispatch("probe.fail").run_id
    change(home, old, typed=None)
    report = failures(s, refusals=False)
    assert ids(report) == [old, cell] and report["refused"] == 0


def test_what_ran_before_it_failed_is_no_refusal(s, home, typed):
    """A job, whatever it said; a call that has something to tell; and one whose end nobody saw."""
    job, check, killed = (typed.dispatch("probe.fail").run_id for _ in range(3))
    change(home, job, runtime="default")
    refusal(home, check, report={"table": "sales.orders", "broken": 1})
    change(home, killed, status="running", finished_at=None, pid=2**30)
    assert set(ids(failures(s, refusals=False))) == {job, check, killed}


def test_what_worked_for_a_while_before_it_failed_is_no_refusal(s, home, typed):
    """A download of 60 million rows runs in main and fails at the last one, as a value there is no
    number: 12 seconds later nobody may be looking at the terminal any more."""
    soon, late = (typed.dispatch("probe.fail").run_id for _ in range(2))
    began = datetime.now(UTC) - timedelta(hours=1)
    for run, seconds in ((soon, 2), (late, 4)):
        end = began + timedelta(seconds=seconds)
        change(home, run, started_at=stamp(began), finished_at=stamp(end))
    report = failures(s, refusals=False)
    assert ids(report) == [late] and report["refused"] == 1


def test_the_call_of_a_preset_that_was_refused_is_a_failure(s, typed):
    """What stands in it was not typed with the call: its query was renamed since, say. A wrong
    name for a preset leaves no run."""
    ok(typed.dispatch("runs.preset_save", name="monthly", operation="probe.fail", params={}))
    by_hand = typed.dispatch("probe.fail").run_id
    assert not typed.dispatch("runs.preset_run", name="monthly").ok
    assert not typed.dispatch("runs.preset_run", name="monthyl").ok
    stale, other = ids(failures(s))
    assert other == by_hand
    report = failures(s, refusals=False)
    assert ids(report) == [stale] and report["refused"] == 1


def test_a_refusal_whose_result_was_too_long_to_keep_is_told(s, home, typed):
    run = typed.dispatch("probe.fail").run_id
    for kept in ('{"too_long": true}', "{}", None):
        change(home, run, result_json=kept)
        assert ids(failures(s, refusals=False)) == [run], kept


def test_one_that_was_run_again_well_says_so(s, home):
    failed = s.dispatch("probe.fail", token="x").run_id
    again = s.dispatch("probe.ok").run_id
    assert failures(s)["failures"][0]["ran_well"] is None  # another call's
    change(home, again, rerun_of=failed, operation="probe.fail")
    ran_well = failures(s)["failures"][0]["ran_well"]
    assert ran_well["run_id"] == again and ran_well["at"]


def called(s, home, *calls: str, text: str = "orders", **columns) -> list[str]:
    """Runs of one call of `probe.any`, one after the other, each of which ended so."""
    made = []
    for status in calls:
        run_id = s.dispatch("probe.fail" if status == "failed" else "probe.ok", text=text).run_id
        ended = {"finished_at": None} if status == "running" else {}
        change(home, run_id, operation="probe.any", status=status, **ended, **columns)
        made.append(run_id)
    return made


def mended(report: dict) -> list[str]:
    return [run["run_id"] for run in report["mended_runs"]]


def test_those_that_ran_well_since_can_be_left_out_and_are_told_apart(s, home):
    first, again = called(s, home, "failed", "success")
    other = s.dispatch("probe.fail", text="orders").run_id  # of another operation
    (elsewhere,) = called(s, home, "failed", text="customers")
    called(s, home, "success", text="suppliers")
    report = failures(s, mended=False)
    assert ids(report) == [elsewhere, other] and report["total"] == 2
    assert mended(report) == [first] and report["mended"] == 1
    assert report["mended_runs"][0]["ran_well"]["run_id"] == again
    assert [one["ran_well"] for one in report["failures"]] == [None, None]
    report = failures(s)  # for who keeps the runs, or looks back at a week
    assert set(ids(report)) == {first, other, elsewhere} and report["total"] == 3
    assert (report["mended"], report["mended_runs"]) == (0, [])


def test_one_that_failed_again_after_it_went_well_is_a_failure(s, home):
    first, _, last = called(s, home, "failed", "success", "failed")
    report = failures(s, mended=False)
    assert (ids(report), mended(report)) == ([last], [first])


@pytest.mark.parametrize("then", ["cancelled", "running", "partial", "failed"])
def test_only_a_run_that_ended_well_mends_one(s, home, then):
    """What somebody cancelled is not done, and of one that goes on nobody knows yet."""
    bad, _ = called(s, home, "failed", then)
    report = failures(s, mended=False)
    assert bad in ids(report) and report["mended"] == 0
    (well,) = called(s, home, "success")
    assert failures(s)["failures"][-1]["ran_well"]["run_id"] == well


@pytest.mark.parametrize("again", [True, False])  # a re-run, or typed once more
@pytest.mark.parametrize(
    ("first", "then", "well"),
    [
        (False, True, False),  # it did nothing of what was to be done
        (True, True, True),  # what the first was to tell was told
        (True, False, True),
        (False, False, True),
    ],
)
def test_a_dry_run_mends_a_dry_run_alone_and_a_real_one_mends_both(
    s, home, first, then, well, again
):
    bad, good = called(s, home, "failed", "success")
    for run_id, is_dry in ((bad, first), (good, then)):
        record = {"text": "orders"} | ({"dry_run": True} if is_dry else {})
        change(home, run_id, params_json=json.dumps(record))
    if again:
        change(home, good, rerun_of=bad)
    report = failures(s, mended=False)
    assert (ids(report), mended(report)) == (([], [bad]) if well else ([bad], []))
    (said,) = report["failures"] + report["mended_runs"]
    assert said["dry_run"] is first


def test_a_dry_run_of_another_call_mends_no_dry_run(s, home):
    for status, text in (("failed", "orders"), ("success", "customers")):
        (run_id,) = called(s, home, status)
        change(home, run_id, params_json=json.dumps({"text": text, "dry_run": True}))
    assert failures(s, mended=False)["mended"] == 0


def test_one_that_was_seen_or_refused_is_not_counted_among_those_that_ran_well(s, home, typed):
    seen, late, _ = called(s, home, "failed", "failed", "success")
    wrong = typed.dispatch("probe.fail", text="orders").run_id
    refusal(home, wrong)
    again = typed.dispatch("probe.ok", text="orders").run_id
    change(home, again, operation="probe.fail")
    report = failures(s, mended=False, refusals=False, but=[seen])
    assert (ids(report), mended(report)) == ([], [late])
    assert (report["total"], report["mended"]) == (0, 1)
    assert (report["left_out"], report["refused"]) == (1, 1)


def test_a_limit_is_of_each_of_the_two_and_hides_no_number(s, home):
    bad = called(s, home, "failed", "failed", "failed", "success")[:3]
    stay = [s.dispatch("probe.fail", token="x").run_id for _ in range(3)]
    report = failures(s, mended=False, limit=2)
    assert (ids(report), report["total"]) == (stay[:0:-1], 3)
    assert (mended(report), report["mended"]) == (bad[:0:-1], 3)


def test_the_same_call_made_again_by_hand_counts_too(s, home):
    failed = s.dispatch("probe.fail", text="orders").run_id
    other = s.dispatch("probe.ok", text="customers").run_id
    change(home, other, operation="probe.fail")
    assert failures(s)["failures"][0]["ran_well"] is None
    same = s.dispatch("probe.ok", text="orders").run_id
    change(home, same, operation="probe.fail")
    assert failures(s)["failures"][0]["run_id"] == failed
    assert failures(s)["failures"][0]["ran_well"]["run_id"] == same


def test_a_call_whose_params_history_lacks_is_not_said_to_be_the_same(s, home):
    """Two calls with other secrets, or other binds, look alike there."""
    s.dispatch("probe.fail", token="x")
    other = s.dispatch("probe.ok", token="y").run_id
    change(home, other, operation="probe.fail")
    assert failures(s)["failures"][0]["ran_well"] is None


def told_well(s, home, record: dict) -> bool:
    """Whether a call that history has so, which failed, is told as one that ran well since, once
    another one that it has just so did."""
    for operation in ("probe.fail", "probe.ok"):
        run_id = s.dispatch(operation).run_id
        change(home, run_id, operation="probe.any", params_json=json.dumps(record))
    return failures(s)["failures"][0]["ran_well"] is not None


@pytest.mark.parametrize("nothing", ["<0 not recorded>", None, [], {}])
def test_a_field_that_was_given_nothing_makes_no_other_call(s, home, nothing):
    """History keeps of a pipeline's variables how many there were, `<0 not recorded>` for none."""
    assert told_well(s, home, {"name": "nightly", "vars": nothing, "dry_run": False})


@pytest.mark.parametrize(
    "given",
    [
        "<1 not recorded>",
        "<10 not recorded>",
        "<redacted>",
        ["day=<redacted>"],
        {"day": "@yesterday", "...": "<1 value>"},
        [{"type": "range", "min": "<1 value>"}],
    ],
)
def test_a_call_of_which_history_keeps_a_value_back_may_be_another_one(s, home, given):
    assert not told_well(s, home, {"name": "nightly", "vars": given})


def test_two_calls_of_which_history_keeps_only_the_names_of_what_they_gave_may_be_two(s, home):
    """`runs.preset_run` keeps of the params that it was given which they were."""
    record = {"name": "nightly", "params": ["count"], "saved_at": None}
    first, second = (s.dispatch(name).run_id for name in ("probe.fail", "probe.ok"))
    for run_id in (first, second):
        change(home, run_id, operation="runs.preset_run", params_json=json.dumps(record))
    assert failures(s)["failures"][0]["ran_well"] is None
    for run_id in (first, second):
        change(home, run_id, params_json=json.dumps(record | {"params": []}))
    assert failures(s)["failures"][0]["ran_well"]["run_id"] == second


@dataclass(frozen=True, kw_only=True)
class Shown(Params):
    """Those of a call that says what its caller saw, and that names a file."""

    name: str = "nightly"
    seen: int | None = field(default=None, metadata={"as_seen": True})
    size: int | None = field(default=None, metadata={"only_how": True})
    id: str | None = field(default=None, metadata={"revision_of": "name", "is_id": True})
    to_name: str | None = None
    since: str | None = field(default=None, metadata={"day_words": "today"})
    today: str | None = None
    file: OutsidePath | None = field(default=None, metadata={"outside": Outside()})


@pytest.fixture
def pair(s, home, monkeypatch) -> Callable[..., bool]:
    """Whether a call that failed is told as one that ran well since, once the next one did."""
    monkeypatch.setattr(Fail, "params_cls", Shown)

    def told(first: dict, then: dict, **columns: tuple) -> bool:
        for at, (operation, record) in enumerate((("probe.fail", first), ("probe.ok", then))):
            run_id = s.dispatch(operation).run_id
            its = {name: both[at] for name, both in columns.items()}
            change(home, run_id, operation="probe.fail", params_json=json.dumps(record), **its)
        return failures(s)["failures"][0]["ran_well"] is not None

    return told


@pytest.mark.parametrize("then", [{}, {"seen": None, "id": None}, {"id": "01", "seen": 4}])
def test_what_its_caller_saw_makes_no_other_call(pair, then):
    """A page sends the revision that it shows, a terminal none: one that was mended has another."""
    assert pair({"name": "nightly", "seen": 3, "id": "01"}, {"name": "nightly", **then})


def test_how_many_rows_come_at_a_time_makes_no_other_call(pair):
    assert pair({"name": "nightly", "size": 200}, {"name": "nightly", "size": 50})


@pytest.mark.parametrize(
    ("first", "then", "same"),
    [
        (("nightly", "01"), ("nightly", "02"), False),  # renamed, and another one has the name
        (("nightly", "01"), ("nightly_old", "01"), True),  # renamed, and run under its new name
        (("nightly", "01"), ("weekly", None), False),
        (("nightly", None), ("weekly", "01"), False),
        (("nightly", None), ("nightly", "01"), True),  # a terminal's, by name alone
    ],
)
def test_the_id_says_which_one_a_call_was_of_and_the_name_where_one_has_none(
    pair, first, then, same
):
    assert pair(*({"name": name, "id": id_} for name, id_ in (first, then))) is same


def test_a_call_that_is_another_one_is_so_whatever_its_caller_saw(pair):
    assert not pair({"name": "nightly", "seen": 3}, {"name": "weekly", "seen": 3})


def test_another_environment_makes_another_call(pair):
    """What failed in prod is not well because it ran well in dev."""
    call = {"name": "nightly"}
    assert not pair(call, call, environment=("prod", "dev"))


@pytest.mark.parametrize("both", ["prod", None])
def test_the_same_environment_makes_the_same_call(pair, both):
    assert pair({"name": "nightly"}, {"name": "nightly"}, environment=(both, both))


def test_a_file_that_is_named_by_the_day_makes_another_day_s_call_another_one(pair):
    call = {"name": "nightly", "to_name": "orders_{date}.csv"}
    noon = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    days = tuple(stamp(noon - timedelta(days=n)) for n in (2, 1))
    assert not pair(call, call, started_at=days)
    assert pair(call, call, started_at=(days[0], stamp(noon - timedelta(days=2, hours=-3))))


def test_a_call_that_has_a_day_of_its_own_names_its_file_by_that_whenever_it_runs(pair):
    """One for a day that was missed, say, which fails and is run for that day again."""
    day = {"to_name": "orders_{date}.csv", "since": "@yesterday", "today": "2026-12-01"}
    days = (ago(days=2), ago(days=1))
    assert pair(day, day, started_at=days)
    assert not pair(day, {**day, "today": "2026-12-02"}, started_at=days)


@pytest.mark.parametrize("target", [{"to_name": "orders_{date}.csv"}, {"to_dir": "in/{date}"}])
@pytest.mark.parametrize(
    ("day", "same"),
    [
        (lambda ran: ran.date(), True),  # for the day that was missed, as `--today` says it
        (lambda ran: (ran + timedelta(days=1)).date(), False),
        (lambda ran: None, False),  # none: of the day it ran on
    ],
)
def test_the_day_of_a_file_is_what_the_call_says_or_else_the_day_here_it_began(
    pair, target, day, same
):
    """History of before kept no day of a call without a date word."""
    ran = datetime.now().astimezone() - timedelta(days=2)
    given = day(ran) and day(ran).isoformat()
    days = (stamp(ran), ago(days=1))
    assert pair(target, {**target, "today": given}, started_at=days) is same


def test_that_day_is_the_one_here_and_not_utc_s(pair, monkeypatch):
    """At half past midnight east of Greenwich, UTC has the day before."""

    class Here(datetime):
        def astimezone(self, tz=None):
            return super().astimezone(tz or timezone(timedelta(hours=7)))

    monkeypatch.setattr(failing, "parse_moment", lambda *_: Here.fromisoformat(_[0]))
    call = {"to_name": "orders_{date}.csv"}
    early, late, before = (f"2026-12-{at}:00+00:00" for at in ("28T17:30", "29T16:30", "28T16:30"))
    assert pair(call, call, started_at=(early, late))
    assert not pair(call, call, started_at=(before, early))


def test_a_run_made_again_another_day_that_names_its_file_by_that_day_did_not_do_the_first(
    s, home, monkeypatch
):
    """One of an operation that has no day of its own to take along."""
    monkeypatch.setattr(Fail, "params_cls", Shown)
    named, plain = {"to_name": "orders_{date}.csv"}, {"to_name": "orders.csv"}
    for record, then, well in ((named, 2, True), (named, 1, False), (plain, 1, True)):
        first, again = (s.dispatch(name).run_id for name in ("probe.fail", "probe.ok"))
        kept = {"operation": "probe.fail", "params_json": json.dumps(record)}
        change(home, first, **kept, started_at=ago(days=2))
        change(home, again, **kept, started_at=ago(days=then), rerun_of=first)
        assert (failures(s)["failures"][0]["ran_well"] is not None) is well


def test_a_file_whose_name_has_no_day_makes_the_same_call_the_next_day(pair):
    call = {"name": "nightly", "to_name": "orders.csv"}
    assert pair(call, call, started_at=(ago(days=2), ago(days=1)))


def test_a_relative_path_may_be_another_file_the_next_time(pair, tmp_path):
    assert not pair({"file": "orders.csv"}, {"file": "orders.csv"})


def test_a_whole_path_is_the_same_file(pair, tmp_path):
    whole = {"file": str(tmp_path / "orders.csv")}
    assert pair(whole, whole)


def test_no_kit_is_loaded_to_tell_whether_its_run_went_well_since(s, home, monkeypatch):
    failed, well = (s.dispatch(name, text="orders").run_id for name in ("probe.fail", "probe.ok"))
    change(home, well, operation="probe.fail")

    def load():
        raise AssertionError("a look at Today ran a kit's script")

    monkeypatch.setattr(Fail, "params_cls", LateParams(load))
    (said,) = failures(s)["failures"]
    assert (said["run_id"], said["ran_well"]["run_id"]) == (failed, well)


def test_two_calls_whose_params_were_too_long_to_keep_may_be_two(s, home):
    assert not told_well(s, home, {"truncated": True, "bytes": 70000})


def test_one_that_ran_well_before_it_failed_is_no_better_for_it(s, home):
    before = s.dispatch("probe.ok", text="orders").run_id
    change(home, before, operation="probe.fail")
    s.dispatch("probe.fail", text="orders")
    assert failures(s)["failures"][0]["ran_well"] is None


def test_a_moment_that_is_none_and_a_limit_below_one_are_refused(s):
    assert err(s.dispatch("runs.failures", since="yesterday-ish")).code == "INVALID_PARAMS"
    assert err(s.dispatch("runs.failures", since=LONG_AGO, limit=0)).code == "INVALID_PARAMS"


def test_a_history_that_is_not_there_has_none(home, specs):
    from toft.session import Session

    with Session("personal", opened_by="script", specs=specs) as s:
        assert failures(s) == {
            "failures": [],
            "total": 0,
            "left_out": 0,
            "refused": 0,
            "mended": 0,
            "mended_runs": [],
            "deleted": None,
        }


def test_a_long_history_is_read_quickly(s, home):
    s.dispatch("probe.ok", text="a")
    filled(home, 60_000, 500)
    s.dispatch("probe.fail", token="x")
    failures(s, since=ago(days=3))
    took = []
    for _ in range(3):
        began = time.perf_counter()
        assert len(ids(failures(s, since=ago(days=3)))) == 1
        took.append(time.perf_counter() - began)
    assert min(took) < 0.3, took


@pytest.mark.parametrize("text", ["n{}", "n"])
def test_many_failures_of_one_operation_that_ran_often_since_are_read_quickly(s, home, text):
    """Each is looked for among the later good runs of its operation: once, for all of them. Of
    another call each, or all of one that went well ever since."""
    failed = [s.dispatch("probe.fail", text=text.format(n)).run_id for n in range(50)]
    s.dispatch("probe.ok", text="n")
    filled(home, 60_000, 500)
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        cat.execute("UPDATE runs SET operation = 'probe.ok'")
    report = failures(s)
    assert ids(report) == failed[::-1]
    assert [one["ran_well"] is None for one in report["failures"]] == [text != "n"] * 50
    assert is_done_in(lambda: failures(s), 0.4)


def test_many_good_dry_runs_after_a_real_failure_of_their_call_are_passed_over_quickly(s, home):
    """They mend nothing of it, and run history says so itself: none is read to be looked at."""
    failed = s.dispatch("probe.fail", text="n").run_id
    s.dispatch("probe.ok", text="n")
    filled(home, 20_000, 500)
    real, dry = '"dry_run": false', '"dry_run": true'
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        cat.execute(
            "UPDATE runs SET operation = 'probe.ok', params_json ="
            " CASE WHEN id = ? THEN params_json ELSE replace(params_json, ?, ?) END",
            (failed, real, dry),
        )
    (one,) = failures(s)["failures"]
    assert (one["run_id"], one["dry_run"], one["ran_well"]) == (failed, False, None)
    assert is_done_in(lambda: failures(s), 0.2)


@pytest.mark.parametrize(
    ("call", "mended"),
    [
        (lambda n, _: {"text": n}, 2000),  # a script's loads, each another call, and made again
        # a job that runs each minute and names its file by the day: today's are not yesterday's
        (lambda *_: {"to_name": "orders_{date}.csv"}, 0),
        # a pipeline that was deleted and made anew under its name
        (lambda _, status: {"name": "nightly", "id": status}, 0),
        # a load whose dry run goes well again and again, which one of its dry runs did not
        (lambda n, status: {"text": "a", "dry_run": status == "success" or n == 0}, 1),
    ],
)
def test_many_calls_that_failed_while_a_server_was_down_and_ran_well_since_are_told_quickly(
    s, home, monkeypatch, call, mended
):
    """Which is whose is no matter of comparing each with each. Today asks for it again and
    again."""
    monkeypatch.setattr(Fail, "params_cls", Shown)
    one = s.dispatch("probe.fail").run_id
    with RunCatalog(home / "tenants/acme/catalogs/runs.sqlite") as cat, cat.transaction():
        (row,) = cat.query("SELECT * FROM runs WHERE id = ?", (one,))
        columns, marks = ", ".join(row), ", ".join("?" * len(row))
        for status, days in (("failed", 1), ("success", 0)):
            for n in range(2000):
                given = json.dumps(call(n, status))
                its = {"id": new_id(), "status": status, "params_json": given}
                when = {name: ago(days=days) for name in ("started_at", "finished_at")}
                values = tuple({**row, **its, **when}.values())
                cat.execute(f"INSERT INTO runs ({columns}) VALUES ({marks})", values)
    report = failures(s, mended=False, limit=1)
    assert (report["total"], report["mended"]) == (2001 - mended, mended)
    assert is_done_in(lambda: failures(s, mended=False, limit=1), 2)


def test_each_failure_has_the_first_good_run_after_it(s, home, monkeypatch):
    """However many good runs of the same call there are, before it and after it."""
    monkeypatch.setattr(failing, "GOOD", 2)
    runs = {}
    for name in ("good0", "bad1", "good1", "good2", "good3", "bad2", "bad3", "good4", "good5"):
        what = "probe.fail" if name.startswith("bad") else "probe.ok"
        runs[name] = s.dispatch(what, text="orders").run_id
        change(home, runs[name], operation="probe.any")
    other = s.dispatch("probe.fail", text="customers").run_id
    change(home, other, operation="probe.any")
    same_words = s.dispatch("probe.fail", text="orders").run_id  # of another operation
    last = s.dispatch("probe.ok", text="orders").run_id
    change(home, last, operation="probe.any")
    said = {one["run_id"]: one["ran_well"] for one in failures(s)["failures"]}
    first = {run: well and well["run_id"] for run, well in said.items()}
    assert first == {
        runs["bad1"]: runs["good1"], runs["bad2"]: runs["good4"], runs["bad3"]: runs["good4"],
        other: None, same_words: None,
    }  # fmt: skip


@pytest.mark.parametrize("limit", [1, 50])
def test_a_limit_never_hides_how_many_there_are(s, limit):
    for _ in range(3):
        s.dispatch("probe.fail", token="x")
    report = failures(s, limit=limit)
    assert report["total"] == 3 and len(report["failures"]) == min(limit, 3)


def test_those_that_ended_before_a_moment_alone(s, home):
    """What somebody who was away has not seen, beside those of the last days. One whose end is
    not known counts from when it began."""
    old, killed, new = (s.dispatch("probe.fail", token="x").run_id for _ in range(3))
    change(home, old, started_at=ago(days=9), finished_at=ago(days=8))
    change(
        home, killed, status="running", finished_at=None, pid=2**30, started_at=ago(days=5)
    )  # fmt: skip
    assert set(ids(failures(s, until=ago(days=3)))) == {old, killed} != {new}
    assert ids(failures(s, since=ago(days=7), until=ago(days=6))) == []


def test_which_of_some_runs_are_among_them(s):
    one, two = (s.dispatch("probe.fail", token="x").run_id for _ in range(2))
    fine = s.dispatch("probe.ok").run_id
    report = failures(s, ids=[one, fine, "NO SUCH RUN"])
    assert ids(report) == [one] != [two] and report["total"] == 1
    assert ids(failures(s, ids=[])) == []
