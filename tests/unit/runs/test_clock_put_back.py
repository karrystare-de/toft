"""A computer's clock that was an hour ahead for a while, as after another system ran on it, and is
right again: the last run is the one that came in last, whatever the clock said when the ones before
it ran. A run's id has its time in front, and so `@last-run`, the list, and what Ctrl+Z goes back
through had the runs of that hour on top until it was over."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from toft.core.ages import stamp
from toft.dispatch.needed_runs import last_texts
from toft.runs import handlers
from toft.runs import latest as latest_module
from toft.session import Session

from .conftest import err, ok
from .test_cleaning import aged

LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # of a run's id, whose first ten are its time in ms
HOUR = timedelta(hours=1)


def later(run_id: str) -> str:
    """`run_id` as the clock an hour ahead would have made it."""
    time = 0
    for letter in run_id[:10]:
        time = time * 32 + LETTERS.index(letter)
    time += HOUR // timedelta(milliseconds=1)
    return "".join(LETTERS[time >> 5 * at & 31] for at in range(9, -1, -1)) + run_id[10:]


@pytest.fixture
def ahead(home):
    """Have the runs that there are be made by a clock that was an hour ahead; their ids."""

    def move() -> list[str]:
        with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
            rows = con.execute(
                "SELECT id, started_at, finished_at, parent_run_id FROM runs ORDER BY rowid"
            ).fetchall()
            for id_, *times, parent in rows:
                began, ended = (stamp(datetime.fromisoformat(at) + HOUR) for at in times)
                con.execute(
                    "UPDATE runs SET id = ?, started_at = ?, finished_at = ?, parent_run_id = ?"
                    " WHERE id = ?",
                    (later(id_), began, ended, parent and later(parent), id_),
                )
        return [later(id_) for id_, *_ in rows]

    return move


@pytest.fixture
def reader(home, specs):
    """A session that records no run of its own."""
    with Session("acme", opened_by="console", specs=specs) as session:
        yield session


def listed(reader, **filters) -> list[str]:
    return [run["run_id"] for run in ok(reader.read("runs.list", **filters))["runs"]]


def test_the_last_run_is_the_one_that_came_in_last(s, ahead):
    s.dispatch("probe.ok", text="before")
    ahead()
    now = s.dispatch("probe.ok", text="now").run_id
    assert ok(s.dispatch("runs.show", run_id="@last-run"))["run_id"] == now
    assert ok(s.read("runs.recent", limit=1))["runs"][0]["run_id"] == now


@pytest.mark.parametrize(
    "filters",
    [{}, {"operation": "probe.ok", "exact": True}, {"status": "success"}, {"operation": "probe."}],
)
def test_the_list_and_its_pages_go_by_when_a_run_came_in(s, reader, ahead, filters):
    for n in range(3):
        s.dispatch("probe.ok", text=str(n))
    old = ahead()
    new = [s.dispatch("probe.ok", text=str(n)).run_id for n in range(3)]
    whole = [*old, *new][::-1]
    assert listed(reader, **filters) == whole
    pages: list[str] = []
    while page := listed(reader, limit=2, **filters, **({"before": pages[-1]} if pages else {})):
        pages += page
    assert pages == whole


@pytest.mark.parametrize("gone", [2, 3], ids=["one of them", "the newest of all"])
def test_a_page_goes_on_from_a_run_that_was_deleted_meanwhile(s, reader, home, gone):
    made = [s.dispatch("probe.ok", text=str(n)).run_id for n in range(4)]
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
        con.execute("DELETE FROM runs WHERE id = ?", (made[gone],))
    assert listed(reader, before=made[gone]) == made[:gone][::-1]


@pytest.mark.parametrize("gone", [0, 1, 2, 4, 5])
def test_so_it_does_after_the_clock_was_put_back(s, reader, home, ahead, gone):
    """It would begin again with the newest run, as each of those has a lesser id."""
    for n in range(3):
        s.dispatch("probe.ok", text=str(n))
    made = [*ahead(), *(s.dispatch("probe.ok", text=str(n)).run_id for n in range(4))]
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
        con.execute("DELETE FROM runs WHERE id = ?", (made[gone],))
    assert listed(reader, before=made[gone]) == made[:gone][::-1]


@pytest.mark.parametrize("text", ["a", "in a child"])
def test_the_newest_run_of_a_value_is_the_one_that_came_in_last(s, ahead, text):
    call = {"a": "probe.ok", "in a child": "probe.parent"}[text]
    s.dispatch(call, **({"text": "a"} if text == "a" else {}))
    ahead()
    s.dispatch(call, **({"text": "a"} if text == "a" else {}))
    newest = s.read("runs.list", operation="probe.ok", exact=True, all=True, limit=1)
    (found, *_) = ok(s.read("runs.latest", operations=["probe.ok"], key="text"))["latest"]
    assert found["run_id"] == ok(newest)["runs"][0]["run_id"]


def test_a_job_s_child_that_came_in_at_its_end_is_as_new_as_when_it_ended(s, home):
    """Main hears of a job's own runs once it is over; another may have come and gone by then."""
    outer = s.dispatch("probe.parent").run_id
    catalog = home / "tenants/acme/catalogs/runs.sqlite"
    with closing(sqlite3.connect(catalog)) as con, con:
        texts = con.execute(
            "SELECT id, json_extract(result_json, '$.report.text') FROM runs"
            " WHERE operation = 'probe.ok' AND parent_run_id = ?",
            (outer,),
        ).fetchall()
        ((child, text), *_) = texts
        con.execute("DELETE FROM runs WHERE operation = 'probe.ok' AND id != ?", (child,))
        before = stamp(datetime.now(UTC) - HOUR)
        con.execute("UPDATE runs SET started_at = ?, finished_at = ?", (before, before))
    last = s.dispatch("probe.ok", text=text).run_id
    with closing(sqlite3.connect(catalog)) as con, con:
        con.execute("UPDATE runs SET rowid = 1000 WHERE id = ?", (child,))
    (found,) = ok(s.read("runs.latest", operations=["probe.ok"], key="text"))["latest"]
    assert found["run_id"] == last


def test_what_was_done_last_is_what_is_told_first(s, ahead):
    """What Ctrl+Z goes back through: it would take back a change from before the last one."""
    for text in "ab":
        s.dispatch("probe.ok", text=text)
    a, b = ahead()
    c = s.dispatch("probe.ok", text="c").run_id
    runs = ok(s.read("runs.ended", since="2026-01-01T00:00:00+00:00"))["runs"]
    assert [run["run_id"] for run in runs] == [c, b, a]


def test_a_failure_is_mended_by_the_good_run_after_it(s, home, ahead):
    s.dispatch("probe.fail", text="a")
    (failed,) = ahead()
    err(s.dispatch("probe.fail", text="b"))
    good = s.dispatch("runs.rerun", run_id=failed)
    assert not good.ok  # it fails again: a run of the same call that went well is put there
    since = {"since": "2026-01-01T00:00:00+00:00"}
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
        con.execute(
            "UPDATE runs SET status = 'success' WHERE rerun_of = ? AND id != ?", (failed, failed)
        )
    told = {
        one["run_id"]: one["ran_well"] for one in ok(s.read("runs.failures", **since))["failures"]
    }
    assert told[failed] is not None


def test_who_picks_the_newer_of_two_values_runs_is_told_which_came_in_later(s, ahead):
    """One that a report kept, and one of a run that failed: a query's, by its id and its name."""
    s.dispatch("probe.ok", text="a")
    ahead()
    s.dispatch("probe.fail", text="a")
    told = ok(
        s.read("runs.latest", operations=["probe.ok", "probe.fail"], key="text", param="text")
    )
    ((good,), (bad,)) = told["latest"], told["by_param"]
    assert good["run_id"] > bad["run_id"] and good["came"] < bad["came"]
    assert last_texts({"by_param": [good, bad]}) == [bad, good]


def test_what_can_be_cancelled_is_offered_the_newest_first(s, home, ahead, monkeypatch):
    first = s.dispatch("probe.ok", text="a").run_id
    (first,) = ahead()
    last = s.dispatch("probe.ok", text="b").run_id
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
        con.execute("UPDATE runs SET status = 'running', finished_at = NULL")
    monkeypatch.setattr(handlers, "running_job", lambda context, row: row)
    offered = ok(s.read("runs.cancellable"))["runs"]
    assert [run["run_id"] for run in offered] == [last, first]


def test_the_last_run_of_a_preset_is_the_one_that_came_in_last(s, reader, ahead):
    ok(s.dispatch("runs.preset_save", name="mine", operation="probe.ok", params={"text": "a"}))
    s.dispatch("runs.preset_run", name="mine")
    ahead()
    s.dispatch("runs.preset_run", name="mine")
    last, *_ = listed(reader, operation="probe.ok", all=True)
    (preset,) = ok(s.dispatch("runs.presets"))["presets"]
    assert preset["last_run"] == last


def test_of_the_old_runs_the_one_that_came_in_last_stays(s, home, ahead):
    s.dispatch("probe.ok", text="a")
    ahead()
    last = s.dispatch("probe.ok", text="a").run_id
    aged(home)
    ok(s.dispatch("runs.gc"))
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con:
        found = con.execute("SELECT id FROM runs WHERE operation = 'probe.ok'").fetchall()
    assert found == [(last,)]


def test_a_run_that_was_going_on_then_has_no_duration(s, home):
    """It says that it ended before it began: nobody knows how long it took."""
    ended, runs_now = (s.dispatch("probe.ok", text=text).run_id for text in "ab")
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
        con.execute("UPDATE runs SET started_at = ?", (stamp(datetime.now(UTC) + HOUR),))
        con.execute(
            "UPDATE runs SET status = 'running', finished_at = NULL WHERE id = ?", (runs_now,)
        )
    for id_ in (ended, runs_now):
        assert ok(s.read("runs.show", run_id=id_))["duration"] is None
    listed = ok(s.read("runs.list", operation="probe.ok"))["runs"]
    assert [run["duration"] for run in listed] == [None, None]


@pytest.mark.parametrize(("sooner", "first"), [(5, "long"), (90, "short")])
def test_two_that_began_at_one_time_may_come_in_the_other_way_round(s, home, sooner, first):
    """The one that began first waited for the catalog: that puts no clock back. Of two that went
    on at one time the last to end is first; a minute or more is no such wait."""
    began = datetime(2026, 12, 1, 9, tzinfo=UTC)
    of = {"long": (began, 60), "short": (began - timedelta(seconds=sooner), 20)}
    made = {text: s.dispatch("probe.ok", text=text).run_id for text in of}
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con, con:
        for text, (at, lasted) in of.items():
            con.execute(
                "UPDATE runs SET started_at = ?, finished_at = ? WHERE id = ?",
                (stamp(at), stamp(at + timedelta(seconds=lasted)), made[text]),
            )
    found = ok(s.read("runs.latest", operations=["probe.ok"], key="text"))["latest"]
    assert found[0]["value"] == first and len(found) == 2


def test_a_level_without_that_hour_is_read_as_before(s, monkeypatch):
    monkeypatch.setattr(latest_module, "LOOKED_AT", 2)
    for text in "abc":
        s.dispatch("probe.ok", text=text)
    found = ok(s.read("runs.latest", operations=["probe.ok"], key="text"))["latest"]
    assert [one["value"] for one in found] == ["c", "b"]
