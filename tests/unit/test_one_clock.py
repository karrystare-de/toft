"""One clock for all of toft in a test (`toft.testing.clock_at`): a run, a session and what each
module keeps are of its day, whichever thread writes them."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pyarrow as pa
import pytest

from toft.core import ages
from toft.core.ages import use_clock
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import read_tenants, toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.dispatch.http.connection import retry_after
from toft.runtimes.common import timestamp
from toft.session import TenantCommands
from toft.testing import add_profile, clock_at, inline_session, ok

ROOT = Path(__file__).parents[2]
LOCAL = (  # the first: files.write, .pack and .unpack, and dataset.download
    "tests/unit/test_one_clock.py::test_a_name_is_filled_with_the_owner_s_own_day_and_time",
    "tests/unit/capture/test_clipboard.py::test_a_picture_is_named_by_the_owner_s_own_time",
    "tests/unit/capture/test_window.py"
    "::test_which_day_it_is_toft_s_clock_says_in_the_owner_s_own_time",
    "tests/unit/storage/test_project_template.py::test_a_library_is_ready_to_build_and_version",
    "plugins/toolkit/tests/test_running.py"
    "::test_history_does_not_say_which_value_stands_in_a_kit_s_file_s_name",
)
NINE = datetime(2031, 5, 6, 9, tzinfo=UTC)
# the computer's own time, as none is named: another hour in UTC, and east of it the day before
LATE, EARLY = datetime(2031, 5, 6, 23, 45, 10), datetime(2031, 5, 6, 0, 5, 10)
ROWS = ("run", "its end", "task", "document", "artifact", "session")


def test_it_stands_still_until_it_is_moved():
    with clock_at(NINE) as clock:
        assert ages.now() == ages.now() == clock.at == NINE
        clock.move(days=31, minutes=1)
        assert ages.now() == clock.at == datetime(2031, 6, 6, 9, 1, tzinfo=UTC)
        clock.move(days=-31)
        assert ages.now() == NINE + timedelta(minutes=1)
        clock.at = NINE
        assert ages.now() == NINE


@pytest.mark.parametrize("fold", (0, 1))
def test_a_move_is_as_long_as_it_says_where_the_hour_comes_twice(fold):
    """In Oslo 02:30 comes twice on 25 October 2026: in summer time, and an hour later without."""
    oslo = ZoneInfo("Europe/Oslo")
    at = datetime(2026, 10, 25, 2, 30, tzinfo=oslo, fold=fold)
    with clock_at(at) as clock:
        began = ages.now()
        assert began == datetime(2026, 10, 25, fold, 30, tzinfo=UTC)
        clock.move(hours=1)
        assert ages.now() - began == timedelta(hours=1)
        clock.move(hours=-1)
        assert ages.now() == began and clock.at.tzinfo is oslo


@pytest.fixture
def restless() -> Iterator[None]:
    """Python changes threads as often as it can: one that holds no lock is soon interrupted."""
    was = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        yield
    finally:
        sys.setswitchinterval(was)


def test_no_move_is_lost_when_several_threads_move_it(restless):
    with clock_at(NINE) as clock, ThreadPoolExecutor(4) as pool:
        moving = [
            pool.submit(lambda: [clock.move(milliseconds=1) for _ in range(2000)]) for _ in range(4)
        ]
        for one in moving:
            one.result(timeout=60)
        assert ages.now() == NINE + timedelta(seconds=8)


def test_the_clock_before_it_is_back_when_the_block_fails_too():
    with clock_at(NINE):
        with pytest.raises(RuntimeError), clock_at(NINE + timedelta(days=1)):
            assert ages.now() > NINE
            raise RuntimeError("the test fails")
        assert ages.now() == NINE
    assert abs(ages.now() - datetime.now(UTC)) < timedelta(minutes=1)


def days_kept(title: str) -> dict[str, str]:
    """A session in which a task is done and a document saved: the day of each row of them."""
    with inline_session() as s:

        def report(operation: str, **params: Any) -> Any:
            return ok(s.dispatch(operation, **params)).report

        task = report("work.create", title=title)["id"]
        report("work.set_status", tasks=[task], status="done")
        document = report("docs.new", kind="note", title=title)["id"]
        saved = ok(s.dispatch("docs.save", doc=document, text="By region."))
        moments = {
            "run": report("runs.show", run_id=saved.run_id)["started_at"],
            "its end": report("runs.show", run_id=saved.run_id)["finished_at"],
            "task": report("work.show", task=task)["closed_at"],
            "document": report("docs.versions", doc=document)["versions"][0]["saved_at"],
            "artifact": report("docs.show", doc=document)["created_at"],
            "session": report("sessions.list")["sessions"][0]["opened_at"],
        }
    return {what: moment[:10] for what, moment in moments.items()}


def in_a_thread(work: Callable[[], Any]) -> Any:
    """What `work` gives in a thread of its own, as the console runs its calls."""
    with ThreadPoolExecutor(max_workers=1) as threads:
        return threads.submit(work).result()


@pytest.mark.parametrize("where", [lambda work: work(), in_a_thread], ids=["here", "in a thread"])
def test_all_that_a_session_keeps_is_of_the_clocks_day(where):
    with clock_at(NINE) as clock:
        assert where(lambda: days_kept("Orders")) == dict.fromkeys(ROWS, "2031-05-06")
        clock.move(days=31)
        assert where(lambda: days_kept("Customers")) == dict.fromkeys(ROWS, "2031-06-06")


def test_the_other_modules_keep_their_times_by_it_too():
    with clock_at(NINE), inline_session() as s:
        ok(s.dispatch("storage.create", scope="erp"))
        add_profile(s, "crm", "oracle", secret="not a real one")
        ok(s.dispatch("backup.create", passphrase="a passphrase"))
        ok(s.dispatch("query.save", name="rates", sql="SELECT 1", engine="sqlite"))
        ok(s.dispatch("runs.preset_save", name="all", operation="storage.list", params={}))
        load = {"id": "s1", "op": "lake", "inputs": [], "args": {"table": "sales.orders"}}
        load = {"schema_version": 1, "name": "load", "vars": {}, "steps": [load]}
        ok(s.dispatch("pipeline.save", document=load))
        (tenant,) = (one for one in read_tenants(toft_home()) if one.name == "t")
        days = {
            "tenant": tenant.created_at,
            "scope": ok(s.dispatch("storage.show", scope="erp")).report["created_at"],
            "profile": ok(s.dispatch("vault.list")).report["profiles"][0]["updated_at"],
            "lookup": ok(s.dispatch("lookups.set", name="region", data="EU")).report["updated_at"],
            "backup": ok(s.dispatch("backup.list")).report["backups"][0]["made_at"],
            "runtime": timestamp(),  # a session with a real one has to build it
            "query": ok(s.dispatch("query.show", name="rates")).report["saved_at"],
            "preset": ok(s.dispatch("runs.presets")).report["presets"][0]["saved_at"],
            "pipeline": ok(s.dispatch("pipeline.load", name="load")).report["saved_at"],
        }
    assert {what: at[:10] for what, at in days.items()} == dict.fromkeys(days, "2031-05-06")


@pytest.mark.parametrize("at", [LATE, EARLY], ids=["late", "early"])
def test_a_name_is_filled_with_the_owner_s_own_day_and_time(at):
    """As before the one clock, which says its time in UTC."""
    day, when, rows = f"{at:%Y-%m-%d}", f"{at:%Y-%m-%d_%H%M%S}", pa.table({"id": [1]})

    def to(name: str) -> dict[str, str]:
        return {"to_scope": "out", "to_dir": "{date}", "to_name": name}

    with clock_at(at), inline_session() as s:
        ok(s.dispatch("storage.create", scope="lake", kind="lake"))
        ok(s.dispatch("dataset.write", rows, table="lake.orders"))
        ok(s.dispatch("storage.create", scope="out"))
        ok(s.dispatch("files.write", rows, format="csv", **to("written_{date}_{time}.csv")))
        ok(s.dispatch("dataset.download", table="lake.orders", **to("read_{date}_{time}.parquet")))
        packed = {"scope": "out", "dir": day, "names": [f"written_{when}.csv"]}
        ok(s.dispatch("files.pack", **packed, **to("packed_{date}_{time}.zip")))
        zipped = {"scope": "out", "dir": day, "name": f"packed_{when}.zip"}
        ok(s.dispatch("files.unpack", **zipped, to_scope="out", to_dir="all_{date}_{time}"))
        out = Path(ok(s.dispatch("storage.path", scope="out")).report["path"])
        found = {file.relative_to(out).as_posix() for file in out.rglob("*") if file.is_file()}
    assert found == {
        f"{day}/written_{when}.csv", f"{day}/read_{when}.parquet", f"{day}/packed_{when}.zip",
        f"all_{when}/written_{when}.csv",
    }  # fmt: skip


def test_a_local_time_is_the_computer_s_own_where_that_is_far_from_utc():
    """A computer in UTC, as CI's are, can't tell the two apart: so these run again in a process
    that is 14 hours ahead of it, where the day is another one. Each place that shows a local time
    or writes one into a name has its test here."""
    env = {**os.environ, "TZ": "TST-14"}  # POSIX writes east of Greenwich with a minus
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--color=no", *LOCAL],
        cwd=ROOT, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=170,
    )  # fmt: skip
    assert ran.returncode == 0, ran.stdout[-3000:] + ran.stderr[-1000:]


def test_what_a_tenant_s_setting_replaced_is_kept_for_an_hour_of_it():
    with clock_at(NINE) as clock, inline_session(), TenantCommands() as levels:
        ok(levels.dispatch("tenant.set_promote_words", name="t", words=["Globex"]))

        def undo() -> Any:
            return ok(levels.read("tenant.settings", name="t")).report["changes"][0]["undo"]

        assert undo()
        clock.move(minutes=61)
        assert undo() is None


def test_a_name_has_the_day_its_call_was_made_when_midnight_passes_meanwhile(monkeypatch):
    """The first call of an operation sets its handler up first: the day is over by then."""
    rows, days = pa.table({"id": [1]}), []
    with clock_at(LATE) as clock, inline_session() as s:
        ok(s.dispatch("storage.create", scope="lake", kind="lake"))
        ok(s.dispatch("dataset.write", rows, table="lake.orders"))
        ok(s.dispatch("storage.create", scope="out"))
        monkeypatch.setattr(Handler, "on_init", lambda self, context: clock.move(days=1))

        def made(operation: str, *value: Any, **params: Any) -> str:
            """The day a call is made, which names its folder."""
            days.append(f"{clock.at:%Y-%m-%d}")
            ok(s.dispatch(operation, *value, to_scope="out", to_dir="{date}", **params))
            assert f"{clock.at:%Y-%m-%d}" > days[-1]
            return days[-1]

        first = made("files.write", rows, format="csv", to_name="w_{date}.csv")
        made("dataset.download", table="lake.orders", to_name="r_{date}.parquet")
        third = made("files.pack", scope="out", dir=first, names=[f"w_{first}.csv"],
                     to_name="p_{date}.zip")  # fmt: skip
        last = made("files.unpack", scope="out", dir=third, name=f"p_{third}.zip")
        out = Path(ok(s.dispatch("storage.path", scope="out")).report["path"])
        found = {file.relative_to(out).as_posix() for file in out.rglob("*") if file.is_file()}
    assert found == {
        f"{first}/w_{first}.csv", f"{days[1]}/r_{days[1]}.parquet", f"{third}/p_{third}.zip",
        f"{last}/w_{first}.csv",
    }  # fmt: skip


def test_a_server_s_date_is_waited_for_by_it():
    with clock_at(NINE):
        assert retry_after("Tue, 06 May 2031 09:00:30 GMT") == 30


class LongCall(Handler):
    """A call that goes on past midnight, and says its day before and after."""

    name, module, params_cls, safety_tier = "probe.long", "probe", Params, "S0"

    def on_handle(self, request: Request[Params]) -> Outcome:
        before = self.context.called_at
        use_clock(lambda: NINE + timedelta(days=1))
        days = [before, self.context.called_at, ages.now().astimezone()]
        return Outcome(report={"days": [day.isoformat() for day in days]})


PROBE = ModuleSpec("probe", ModuleConfig, (LongCall,))


def test_a_call_keeps_its_own_day_when_the_clock_moves_on():
    called = NINE.astimezone().isoformat()  # the owner's own time
    with clock_at(NINE), inline_session(modules=(PROBE,)) as s:
        days = ok(s.dispatch("probe.long")).report["days"]
    assert days == [called, called, (NINE + timedelta(days=1)).astimezone().isoformat()]
