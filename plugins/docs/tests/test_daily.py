"""The daily log: one document a day at each level, made when the owner asks for it, found by its
day whatever became of its title, and stepped through over the days that have none."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pytest

from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.testing import inline_session, tenant_command
from toft_docs import daily as module
from toft_docs.catalog import MIGRATIONS, DocsCatalog, names_in
from toft_docs.daily import log_day, strip

from .conftest import (
    FRIDAY,
    MODULES,
    MONDAY,
    catalog_file,
    daily,
    days,
    new,
    ok,
    refused,
    rows,
    runs,
    show,
    titles,
)  # fmt: skip

TITLE = "Daily log 2026-12-14"
MONTHS = Path(__file__).parents[3] / "console" / "tests" / "logmonths.json"


def logs_on(s, on, *which: date) -> dict[date, str]:
    """Make the log of each of these days, on that day; their ids."""
    made = {}
    for day in which:
        on(day)
        made[day] = daily(s)["id"]
    on(MONDAY)
    return made


# -- today's log -------------------------------------------------------------------------------


def test_todays_log_is_made_from_the_template_the_first_time_and_is_the_same_one_after(s, on):
    first = daily(s)
    assert first["made"] and first["day"] == "2026-12-14"
    held = show(s, first["id"])
    assert held["kind"] == "daily log" and held["title"] == TITLE
    assert held["text"] == "## Plan\n\n## Log\n\n## Open questions\n"
    again = daily(s)
    assert not again["made"] and again["id"] == first["id"]
    on(MONDAY + timedelta(days=1))
    assert daily(s)["id"] != first["id"]


def test_a_daily_log_is_a_document_with_drafts_and_versions(s, on):
    id_ = daily(s)["id"]
    ok(s.dispatch("docs.draft", id=id_, text="## Plan\n\nSee [[Extract by SCN]]\n", base=1))
    assert ok(s.dispatch("docs.save", doc=id_))["version"] == 2
    again = daily(s)
    assert (again["id"], again["made"], again["version"], again["edit"]) == (id_, False, 2, 2)
    assert [d["id"] for d in ok(s.dispatch("docs.list", kind="daily log"))["documents"]] == [id_]


def test_a_daily_log_is_searched_and_linked_as_any_document(s, on):
    id_, other = daily(s)["id"], new(s, "Extract by SCN", "Kept as the pattern.\n")
    ok(s.dispatch("docs.save", doc=id_, text="## Plan\n\nRead [[Extract by SCN]] once more\n"))
    found = ok(s.dispatch("docs.search", text="once more", kind="daily log"))["documents"]
    assert [one["id"] for one in found] == [id_]
    links = ok(s.dispatch("artifacts.related", id=other, direction="in"))["links"]
    assert [(link["id"], link["type"]) for link in links] == [(id_, "mentions")]
    ok(s.dispatch("docs.rename", doc=other, to="Read by SCN"))
    assert show(s, id_)["text"] == "## Plan\n\nRead [[Read by SCN]] once more\n"


def test_only_asking_for_todays_log_leaves_a_run(s, on):
    assert days(s)["id"] is None
    refused(s.dispatch("docs.daily_show"), "DAILY_LOG_NOT_FOUND")
    assert not catalog_file().exists()  # looking makes nothing at all
    daily(s)
    days(s)
    ok(s.dispatch("docs.daily_show"))
    assert [op for op, caller in runs() if caller is None] == ["docs.daily"]


def test_which_day_it_is_is_the_computers_own_not_utcs():
    code = """
from datetime import UTC, datetime
from toft_docs import clock
clock.now = lambda: datetime(2026, 12, 14, 11, 30, tzinfo=UTC)
print(clock.today())
"""
    said = {}
    for zone in ("TST-14", "TST+12"):  # POSIX writes east of Greenwich with a minus
        env = {**os.environ, "TZ": zone}
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                             timeout=120, check=True)  # fmt: skip
        said[zone] = out.stdout.strip()
    assert said == {"TST-14": "2026-12-15", "TST+12": "2026-12-13"}


ASKING = """
import json, sys, time
from datetime import UTC, date, datetime
from pathlib import Path

from toft.testing import inline_session
from toft_docs import clock

gate, me, rounds = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
with inline_session() as s:
    said = []
    (gate / me).touch()
    while len(list(gate.iterdir())) < 3:
        time.sleep(0.01)
    for n in range(1, rounds + 1):  # each a day of its own, which all of them ask for at once
        clock.now = lambda n=n: datetime(2026, 1, n, 12, tzinfo=UTC)
        got = s.dispatch("docs.daily")
        said.append([[e.code for e in (*got.errors, *got.warnings)], dict(got.report)])
print(json.dumps(said))
"""


def test_several_processes_that_ask_at_once_get_one_log_a_day(s, tmp_path):
    rounds, env = 12, {**os.environ, "TOFT_HOME": str(toft_home())}
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", ASKING, str(tmp_path), me, str(rounds)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        for me in "abc"
    ]  # fmt: skip
    try:
        done = [p.communicate(timeout=180) for p in procs]
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.communicate()
    assert [p.returncode for p in procs] == [0, 0, 0], done
    for of_a_day in zip(*(json.loads(out) for out, _ in done), strict=True):
        assert [codes for codes, _ in of_a_day] == [[], [], []]
        assert len({report["id"] for _, report in of_a_day}) == 1
        assert sum(report["made"] for _, report in of_a_day) == 1
    logs = rows("SELECT day FROM daily_logs")
    assert len(logs) == rounds == len(rows("SELECT id FROM documents"))


def test_a_log_that_another_call_made_meanwhile_and_renamed_is_the_days(s, on, monkeypatch):
    """Between the look and the making: the one made second goes to the trash."""
    real, theirs = module.start, []

    def start(documents, title):
        if not theirs:
            theirs.append("")
            theirs[0] = daily(s)["id"]
            ok(s.dispatch("docs.rename", doc=theirs[0], to="Theirs"))
        return real(documents, title)

    monkeypatch.setattr(module, "start", start)
    got = daily(s)
    assert got["id"] == theirs[0] and not got["made"]
    assert rows("SELECT day, document_id FROM daily_logs") == [("2026-12-14", theirs[0])]
    left = ok(s.dispatch("docs.list", status="trashed"))["documents"]
    assert [d["title"] for d in left] == [TITLE]


# -- stepping ----------------------------------------------------------------------------------


def test_stepping_goes_over_the_days_that_have_no_log(s, on):
    ids = logs_on(s, on, date(2026, 12, 10), FRIDAY, MONDAY)
    friday = ok(s.dispatch("docs.daily_show", step="previous"))
    assert friday["day"] == "2026-12-11" and friday["id"] == ids[FRIDAY]
    assert friday["text"].startswith("## Plan")
    assert (friday["previous"], friday["next"]) == ("2026-12-10", "2026-12-14")
    after = ok(s.dispatch("docs.daily_show", day="2026-12-11", step="next"))
    assert after["day"] == "2026-12-14" and after["next"] is None
    # a day with none has a one before and a one after too
    between = days(s, "2026-12-12")
    assert between["id"] is None
    assert (between["previous"], between["next"]) == ("2026-12-11", "2026-12-14")


def test_the_days_say_which_of_them_has_a_log(s, on):
    ids = logs_on(s, on, FRIDAY, MONDAY)
    shown = days(s)
    assert [d["day"] for d in shown["days"]] == [f"2026-12-{n:02}" for n in range(7, 15)]
    assert {d["day"]: d["id"] for d in shown["days"] if d["id"]} == {
        "2026-12-11": ids[FRIDAY],
        "2026-12-14": ids[MONDAY],
    }
    old = days(s, "2026-10-01", count=3)
    assert [d["day"] for d in old["days"]] == ["2026-09-30", "2026-10-01", "2026-10-02"]
    refused(s.dispatch("docs.daily_days", count=0), "INVALID_PARAMS")
    refused(s.dispatch("docs.daily_days", count=367), "INVALID_PARAMS")


@pytest.mark.parametrize("count", [1, 2, 7])
def test_the_days_that_are_looked_at_have_the_one_that_was_asked_for(s, on, count):
    for back in range(count + 3):
        day = (MONDAY - timedelta(days=back)).isoformat()
        looked = [d["day"] for d in days(s, day, count=count)["days"]]
        assert day in looked and len(looked) == count
        assert (looked[-1] == MONDAY.isoformat()) == (back < count)


def test_a_day_without_a_log_is_refused_with_the_way_to_the_nearest(s, on):
    assert "toft docs daily" in refused(s.dispatch("docs.daily_show"), "DAILY_LOG_NOT_FOUND").hint
    logs_on(s, on, date(2026, 12, 10), MONDAY)
    none = refused(s.dispatch("docs.daily_show", day="2026-12-12"), "DAILY_LOG_NOT_FOUND")
    assert "2026-12-10" in none.hint and "2026-12-14" in none.hint
    none = refused(s.dispatch("docs.daily_show", day="tomorrow"), "DAILY_LOG_NOT_FOUND")
    assert "from the template" in none.hint
    first = s.dispatch("docs.daily_show", day="10 Dec", step="previous")
    assert "before" in refused(first, "DAILY_LOG_NOT_FOUND").message


@pytest.mark.parametrize(
    ("typed", "day"),
    [
        ("today", MONDAY),
        ("Yesterday", date(2026, 12, 13)),
        ("fri", FRIDAY),
        ("Monday", MONDAY),
        ("tuesday", date(2026, 12, 8)),
        ("11 Dec", FRIDAY),
        ("20 Dec", date(2025, 12, 20)),  # a log is never of a day to come
        ("Sat 20 Dec", date(2025, 12, 20)),
        ("fri 11 dec 2026", FRIDAY),
        ("2026-12-01", date(2026, 12, 1)),
        ("tomorrow", date(2026, 12, 15)),
        ("31 Jan 2027", date(2027, 1, 31)),
        ("today.", MONDAY),
        ("Today,", MONDAY),
        (" yesterday. ", date(2026, 12, 13)),
        ("tomorrow.", date(2026, 12, 15)),
        ("Fri.", FRIDAY),
        ("Fri., 11 Dec.", FRIDAY),
    ],
)
def test_a_day_is_typed_as_one_of_a_log(typed, day):
    assert log_day(typed, MONDAY) == day


@pytest.mark.parametrize(
    "typed",
    ["", "someday", "31 Feb", "tue 11 Dec", "9" * 500, "11 Dec " * 9]
    + ["..", "todays", "yesterdays", "today fri", "to.day"],
)
def test_what_is_no_day_is_refused_with_how_to_write_one(typed):
    with pytest.raises(HandlerError) as exc:
        log_day(typed, MONDAY)
    assert exc.value.code == "INVALID_PARAMS" and exc.value.hint
    assert "next week" not in exc.value.hint
    assert not typed or typed not in f"{exc.value}{exc.value.hint}"


# -- what becomes of a day's log ----------------------------------------------------------------


def test_a_log_is_found_by_its_day_when_its_title_and_its_kind_changed(s, on):
    id_ = daily(s)["id"]
    ok(s.dispatch("docs.rename", doc=id_, to="The day the lake moved"))
    ok(s.dispatch("docs.set_kind", doc=id_, kind="note"))
    again = daily(s)
    assert again["id"] == id_ and not again["made"]
    assert again["title"] == "The day the lake moved"


def test_an_archived_log_is_still_its_days(s, on):
    id_ = daily(s)["id"]
    ok(s.dispatch("docs.archive", doc=id_))
    assert daily(s)["id"] == id_
    assert days(s)["status"] == "archived"
    on(MONDAY + timedelta(days=1))
    assert days(s)["previous"] == "2026-12-14"


def test_a_log_in_the_trash_is_stepped_over_and_comes_back_as_its_days(s, on):
    friday = logs_on(s, on, date(2026, 12, 10), FRIDAY, MONDAY)[FRIDAY]
    ok(s.dispatch("docs.delete", doc=friday))
    assert days(s)["previous"] == "2026-12-10"
    there = days(s, "2026-12-11")
    assert (there["id"], there["status"]) == (friday, "trashed") and there["restore_by"]
    assert {d["day"] for d in there["days"] if d["id"]} == {"2026-12-10", "2026-12-14"}
    said = refused(s.dispatch("docs.daily_show", day="2026-12-11"), "DOCUMENT_TRASHED")
    assert f"toft docs restore {friday}" in said.hint
    ok(s.dispatch("docs.restore", doc=friday))
    assert days(s)["previous"] == "2026-12-11"


def test_todays_log_can_be_started_again_when_it_is_in_the_trash(s, on):
    """As a document can be made under a deleted one's title: the deleted one stays in the trash,
    and is no day's log any more when it comes back."""
    old = daily(s)["id"]
    ok(s.dispatch("docs.delete", doc=old))
    fresh = daily(s)
    assert fresh["made"] and fresh["id"] != old
    assert f"toft docs restore {old}" in fresh["note"]
    assert ok(s.dispatch("docs.restore", doc=old, as_="The first of the day"))["id"] == old
    assert daily(s)["id"] == fresh["id"]
    assert rows("SELECT day, document_id FROM daily_logs") == [("2026-12-14", fresh["id"])]


def test_a_day_whose_log_is_deleted_for_good_has_none_and_can_have_one_again(s, on):
    old = daily(s)["id"]
    ok(s.dispatch("docs.delete", doc=old))
    on(MONDAY + timedelta(days=40))
    assert ok(s.dispatch("docs.gc"))["deleted"] == 1
    assert rows("SELECT * FROM daily_logs") == []
    on(MONDAY)  # a clock that was wrong is set right
    fresh = daily(s)
    assert fresh["made"] and fresh["id"] != old


def test_a_day_whose_document_another_program_deleted_can_have_a_log_again(s, on):
    """A plain SQLite tool follows no foreign key: the day's row outlives its document."""
    old = daily(s)["id"]
    ok(s.dispatch("docs.rename", doc=old, to="Gone soon"))
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("DELETE FROM versions WHERE document_id = ?", (old,))
        con.execute("DELETE FROM documents WHERE id = ?", (old,))
    assert rows("SELECT document_id FROM daily_logs") == [(old,)]
    assert days(s)["id"] is None
    fresh = daily(s)
    assert fresh["made"]
    assert rows("SELECT document_id FROM daily_logs") == [(fresh["id"],)]


def test_a_document_that_has_no_version_any_more_is_no_days_log(s, on):
    old = daily(s)["id"]
    ok(s.dispatch("docs.rename", doc=old, to="Gone soon"))
    with closing(sqlite3.connect(catalog_file())) as con, con:
        con.execute("DELETE FROM versions WHERE document_id = ?", (old,))
    assert days(s)["id"] is None
    assert daily(s)["id"] != old


def test_a_log_whose_artifact_is_lost_says_how_to_get_it_back(s, on):
    id_ = daily(s)["id"]
    ok(s.dispatch("docs.save", doc=id_, text="What I did\n"))
    with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con, con:
        con.execute("DELETE FROM artifacts WHERE id = ?", (id_,))
    assert "--repair" in refused(s.dispatch("docs.daily"), "DOCUMENT_UNREGISTERED").hint
    lost = s.dispatch("docs.daily_days")
    assert lost.ok and [w.code for w in lost.warnings] == ["DOCUMENT_UNREGISTERED"]
    assert lost.report["id"] == id_ and lost.report["title"] is None
    ok(s.dispatch("docs.doctor", repair=True))  # under a new id: its day goes with it
    back = daily(s)
    assert not back["made"] and show(s, back["id"])["text"] == "What I did\n"


def test_a_log_made_by_hand_under_the_days_title_is_the_days(s, on):
    id_ = new(s, TITLE, "What I wrote\n", kind="daily log")
    got = daily(s)
    assert got["id"] == id_ and not got["made"]
    assert show(s, id_)["text"] == "What I wrote\n"
    assert days(s)["id"] == id_


def test_another_document_with_the_days_title_is_not_taken_for_its_log(s, on):
    holder = new(s, TITLE, kind="note")
    said = refused(s.dispatch("docs.daily"), "DOCUMENT_EXISTS")
    assert f"toft docs rename {holder}" in said.hint
    ok(s.dispatch("docs.rename", doc=holder, to="Something else"))
    assert daily(s)["made"]


def test_another_days_log_with_the_days_title_stays_that_days(s, on):
    friday = logs_on(s, on, FRIDAY)[FRIDAY]
    ok(s.dispatch("docs.rename", doc=friday, to=TITLE))
    refused(s.dispatch("docs.daily"), "DOCUMENT_EXISTS")
    assert rows("SELECT day FROM daily_logs") == [("2026-12-11",)]


# -- levels ------------------------------------------------------------------------------------


def test_each_level_keeps_its_own_logs(s, personal, on):
    ours, mine = daily(s)["id"], daily(personal)["id"]
    assert ours != mine
    assert daily(s)["id"] == ours and daily(personal)["id"] == mine
    on(MONDAY + timedelta(days=1))
    daily(personal)
    assert days(s)["id"] is None and days(s)["previous"] == "2026-12-14"
    assert days(s)["days"][-2]["id"] == ours


def test_a_copy_of_a_log_in_another_level_is_a_document_there(s, personal, on):
    on(FRIDAY)
    ours = show(s, daily(s)["id"])
    on(MONDAY)
    copy = new(personal, ours["title"], ours["text"], kind="daily log")
    seen = days(personal, day="2026-12-11")
    assert seen["id"] is None and copy not in [one["id"] for one in seen["days"]]
    assert days(s, day="2026-12-11")["id"] == ours["id"]


def test_a_level_that_is_brought_back_from_a_backup_has_the_days_it_had(on, tmp_path):
    catalogs = catalog_file().parent
    on(FRIDAY)
    with inline_session(modules=MODULES) as session:
        friday = daily(session)["id"]
    shutil.copytree(catalogs, tmp_path / "backup")
    on(MONDAY)
    with inline_session(modules=MODULES) as session:
        daily(session)
        ok(session.dispatch("docs.delete", doc=friday))
    shutil.rmtree(catalogs)
    shutil.copytree(tmp_path / "backup", catalogs)
    with inline_session(modules=MODULES) as session:
        seen = days(session)
        assert (seen["id"], seen["previous"]) == (None, "2026-12-11")
        assert days(session, day="2026-12-11")["id"] == friday
        assert daily(session)["made"]


def test_an_archived_tenants_logs_are_read_and_none_is_made(s, on):
    id_ = daily(s)["id"]
    tenant_command("tenant.archive", name="t")
    on(MONDAY + timedelta(days=1))
    with inline_session("t", modules=MODULES) as archived:
        refused(archived.dispatch("docs.daily"), "TENANT_ARCHIVED")
        assert ok(archived.dispatch("docs.daily_show", day="yesterday"))["id"] == id_
        shown = days(archived)
        assert shown["id"] is None and shown["previous"] == "2026-12-14"
        assert shown["read_only"] is True


# -- a home an older toft made -----------------------------------------------------------------


@pytest.mark.parametrize("version", range(1, len(MIGRATIONS)))
@pytest.mark.parametrize("archived", [False, True])
def test_a_home_an_older_toft_made_gets_its_daily_logs(s, on, version, archived):
    """Its docs catalog as each version of toft before this one left it, with a document."""
    id_ = new(s, "From before", "- [ ] Old\n")
    catalog_file().unlink()

    class Older(DocsCatalog):
        MIGRATIONS = MIGRATIONS[:version]

    with Older.for_tenant(TenantContext.at(toft_home(), "t")) as catalog, catalog.transaction():
        if version == 1:  # it had no search index and no links yet
            catalog.execute("INSERT INTO documents (id) VALUES (?)", (id_,))
            catalog.execute(
                "INSERT INTO versions VALUES (?, 1, NULL, '2026-12-01T08:00:00.000+00:00', 10, 0, "
                "0, '- [ ] Old' || char(10))",
                (id_,),
            )
        else:
            text = "- [ ] Old\n"
            catalog.add(id_, text, "2026-12-01T08:00:00.000+00:00", names_in(text))
    assert rows("PRAGMA user_version") == [(version,)]
    if archived:
        tenant_command("tenant.archive", name="t")
    with inline_session("t", modules=MODULES) as after:
        assert days(after)["id"] is None
        assert show(after, id_)["text"] == "- [ ] Old\n"
        assert titles(after.dispatch("docs.search", text="old")) == ["From before"]
        if not archived:
            assert daily(after)["made"] and days(after)["title"] == TITLE
    assert rows("PRAGMA user_version") == [(len(MIGRATIONS),)]


@pytest.mark.parametrize("case", json.loads(MONTHS.read_text(encoding="utf-8")))
def test_what_the_page_asks_for_a_month_gives_all_its_days_that_were(case):
    """The page asks for the month by a day and a count (`screens/daily/month.ts`)."""
    today, first, last = (date.fromisoformat(case[key]) for key in ("today", "first", "last"))
    begins, ends = strip(date.fromisoformat(case["asks"]["day"]), today, case["asks"]["count"])
    assert begins == first
    assert ends >= min(last, today)
    assert case["asks"]["count"] <= 63
