"""Screen 1, Today, as its page asks for it (ticket 60): each part by itself, so that a slow one
holds up none, and one that fails says so in its place. Looking is no run, and what its ticks and
its "Seen" change is one run each, with one undo."""

from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from toft.console.screens import Asked
from toft.contracts import Issue
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session
from toft_day.show import NAMED, PARTS

from .conftest import FakeSession, failed, result, until

ACME = "/api/levels/acme/"
MINE = "/api/levels/personal/"
RUN = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"


@pytest.mark.parametrize("part", [*PARTS, *NAMED])
def test_each_part_is_read_by_itself_with_recording_off(start, part):
    up = start({"day.show": {"day": "2026-12-21", part: {}}, "artifacts.screen": {"kept": {}}})
    assert up.browser.get(ACME + f"today/{part}").json()["day"] == "2026-12-21"
    asked = [call for call in up.calls if call[1] == "day.show"]
    assert asked == [("read", "day.show", {"parts": [part], "wide": True})]


START = {
    "shows": True,
    "there": 1,
    "total": 4,
    "lines": [
        {"line": "profile", "state": "there", "names": ["erp"], "lacks": "erp (never tested)"},
        {"line": "backup", "state": "not_known", "names": [], "lacks": None},
    ],
}


@pytest.mark.parametrize(
    ("kept", "is_away"),
    [
        ({"kept": {}}, False),
        ({"kept": {"start": "away"}}, True),
        ({"kept": {"start": "a later toft's word"}}, False),
        # what can't be read hides nothing
        (failed("artifacts.screen", "CATALOG_BUSY", ErrorCategory.CONFLICT), False),
    ],
)
def test_the_first_things_of_a_tenant_say_whether_they_were_dismissed(start, kept, is_away):
    up = start({"day.show": {"day": "2026-12-21", "start": START}, "artifacts.screen": kept})
    said = up.browser.get(ACME + "today/start").json()
    assert said["start"] == START | {"put_away": is_away}
    assert said["warnings"] == []


def test_a_tenant_s_page_is_told_how_much_is_there_and_never_what(start):
    """It stands in every level, and in Global."""
    busy = Issue(code="CATALOG_BUSY", message="the catalog of the lake sales is busy")
    said = result("day.show", {"start": START}, warnings=(busy,))
    up = start({"day.show": said, "artifacts.screen": {"kept": {"start": "away"}}})
    said = up.browser.get(ACME + "today/start/counts")
    assert said.json() == {"shows": True, "there": 1, "total": 4, "put_away": True, "not_known": 1,
                           "lacking": 1, "warnings": []}  # fmt: skip
    assert "erp" not in said.text and "sales" not in said.text


def test_a_dismissal_that_another_program_holds_up_is_not_waited_for(real):
    """The card shows without it: what can't be read hides nothing."""
    path = ACME + "today/start"
    assert real.post(path, {"put_away": True}).status == 200
    held = sqlite3.connect(toft_home() / "tenants/acme/catalogs/artifacts.sqlite")
    held.execute("PRAGMA locking_mode = EXCLUSIVE")
    waited = []
    read = Asked.read

    def timed(asked, operation, **params):
        at = time.monotonic()
        try:
            return read(asked, operation, **params)
        finally:
            if operation == "artifacts.screen":
                waited.append(time.monotonic() - at)

    try:
        held.execute("BEGIN EXCLUSIVE")
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(Asked, "read", timed)
            assert real.get(path).json()["start"]["put_away"] is False
    finally:
        held.close()
    assert len(waited) == 1 and waited[0] < 2  # and not the 5 s of a change
    assert real.get(path).json()["start"]["put_away"] is True


def test_what_a_tenant_s_page_asks_of_it_opens_no_session_there(start):
    """Global has a page of each tenant, and looking at one is no work in it."""
    opened = []

    def session(level):
        opened.append(level)
        raise AssertionError("a session was opened")

    reader = FakeSession("acme", {"day.show": {"start": START}, "artifacts.screen": {"kept": {}}})
    up = start(open_session=session, open_reader=lambda level: reader)
    assert up.browser.get(ACME + "today/start/counts").json()["there"] == 1
    assert opened == []


def test_a_toft_without_the_card_says_nothing_of_it(start):
    up = start({"day.show": {"not_here": ["start"]}})
    assert "start" not in up.browser.get(ACME + "today/start").json()
    assert up.browser.get(ACME + "today/start/counts").json() == {"warnings": []}


def test_the_card_goes_when_it_is_dismissed_and_comes_back_and_neither_is_a_run(real):
    before, path = history(), ACME + "today/start"
    assert real.get(path).json()["start"]["put_away"] is False
    assert real.post(path, {"put_away": True}).json()["put_away"] is True
    assert real.get(path).json()["start"]["put_away"] is True
    assert real.get(path + "/counts").json()["put_away"] is True
    # beside what else the level keeps of its screens
    assert real.get(ACME + "screens/menu").json()["kept"] == {}
    assert real.post(path, {"put_away": False}).json()["put_away"] is False
    assert real.get(path).json()["start"]["put_away"] is False
    assert history() == before


@pytest.mark.parametrize("body", [{}, {"put_away": "yes"}, {"put_away": None}, {"put_away": 1}])
def test_a_dismissal_says_plainly_what_it_wants(start, body):
    up = start()
    assert up.browser.post(ACME + "today/start", body).status == 400
    assert up.calls == []


@pytest.mark.parametrize("waiting", ["tasks", "start", "start/counts"])
def test_a_part_that_waits_holds_up_no_other_part_and_no_other_call(start, waiting):
    """One catalog that is locked is waited for by the parts that read it alone."""
    locked, answers = threading.Event(), {}

    def said(session, **asked):
        if asked["parts"] == [waiting.split("/")[0]]:
            locked.wait(60)
        return _one_part({part: {} for part in PARTS} | {"start": START}, **asked)

    kept = {"docs.daily_line": {"at": "09:15"}, "artifacts.screen": {"kept": {}}}
    up = start({"day.show": said, **kept})

    def ask(path):
        answers[path] = up.browser.get(ACME + path).status

    others = PARTS.keys() - {waiting}
    # the level's session is open, as while somebody works there: it does one thing at a time
    assert up.browser.post(ACME + "today/line", {"text": "Read the log"}).status == 200
    waits = threading.Thread(target=ask, args=(f"today/{waiting}",))
    waits.start()
    try:
        assert until(lambda: any(one[1] == "day.show" for one in up.calls))
        for part in others:
            ask(f"today/{part}")
        line = up.browser.post(ACME + "today/line", {"text": "Restarted the slot"})
        assert f"today/{waiting}" not in answers
    finally:
        locked.set()
        waits.join(60)
    assert line.status == 200
    assert answers == {f"today/{part}": 200 for part in {*others, waiting}}


def test_a_part_that_can_t_be_read_is_no_empty_one(start):
    up = start({"day.show": failed("day.show", "CATALOG_BUSY", ErrorCategory.CONFLICT)})
    said = up.browser.get(ACME + "today/tasks")
    assert (said.status, said.json()["error"]["code"]) == (409, "CATALOG_BUSY")


@pytest.mark.parametrize(
    ("target", "body", "operation"),
    [
        ("today/tick", {"line": 7, "day": "2026-12-21", "key": "a1", "closes": RUN}, "day.tick"),
        ("today/tick", {"line": 7, "day": "2026-12-21", "key": "a1", "closes": ""}, "day.tick"),
        ("today/seen", {"runs": [RUN]}, "day.seen"),
        ("today/visit", {"at": "2026-12-21T09:00:00.000+00:00"}, "day.visit"),
        ("today/line", {"text": "Restarted the slot"}, "docs.daily_line"),
        ("today/line", {"text": "none"}, "docs.daily_line"),
    ],
)
def test_what_is_done_there_is_one_call_as_it_was_sent(start, target, body, operation):
    up = start()
    assert up.browser.post(ACME + target, body).status == 200
    assert up.session("acme").calls == [("dispatch", operation, body)]


def test_a_tick_that_names_no_line_as_it_was_or_no_task_is_refused(start):
    """The page says what it showed: without that, the tick could be of another line or task."""
    up = start()
    whole = {"line": 7, "day": "2026-12-21", "key": "a1", "closes": ""}
    for left_out in whole:
        body = {key: value for key, value in whole.items() if key != left_out}
        assert up.browser.post(ACME + "today/tick", body).status == 400, left_out
    # a null is "not said" to the operation, which would then close what it finds
    assert up.browser.post(ACME + "today/tick", whole | {"closes": None}).status == 400
    assert up.calls == []


def test_the_failures_go_as_far_back_as_the_page_says_that_its_look_did(start):
    """It is opened with them, and each time that it asks again it says so."""
    up = start({"day.show": {"day": "2026-12-21"}, "day.seen": {"seen": 1}})
    at = "2026-12-14T12:00:00.000+00:00"
    assert up.browser.get(f"{ACME}today/failures?back_to={at.replace('+', '%2B')}").status == 200
    assert up.browser.post(ACME + "today/seen", {"runs": ["A"], "back_to": at}).status == 200
    assert up.calls == [
        ("read", "day.show", {"parts": ["failures"], "wide": True, "back_to": at}),
        ("dispatch", "day.seen", {"runs": ["A"], "back_to": at}),
    ]


def _one_part(said, **asked):
    (part,) = asked["parts"]
    return {"day": "2026-12-21", part: said[part]} if part in said else {"not_here": [part]}


def test_global_is_told_how_many_and_no_word_of_a_level(start):
    parts = {
        "tasks": {"due": [{"title": "Load the ledger"}], "total": 3, "late": 1},
        "running": {"runs": [{"about": "ledger"}], "total": 2},
        "failures": {"runs": [{"about": "ledger"}], "total": 1, "mended": 2},
        "inbox": {"total": 4, "captures": [{"title": "secret"}]},
    }
    up = start({"day.show": lambda session, **asked: _one_part(parts, **asked)})
    said = up.browser.get(ACME + "today/counts")
    assert said.json() == {"due": 3, "late": 1, "running": 2, "failures": 1, "waiting": 4,
                           "warnings": []}  # fmt: skip
    assert "ledger" not in said.text


def test_global_says_of_a_count_that_it_is_not_known(start):
    """One part can't be read, and of another this toft has no plugin: neither is nought."""

    def said(session, **asked):
        if asked["parts"] == ["tasks"]:
            return failed("day.show", "CATALOG_BUSY", ErrorCategory.CONFLICT, "it is busy")
        return _one_part({"running": {"total": 0}, "failures": {"total": 0}}, **asked)

    up = start({"day.show": said})
    answer = up.browser.get(ACME + "today/counts").json()
    assert (answer["due"], answer["late"], answer["waiting"], answer["running"]) == (
        None, None, None, 0,
    )  # fmt: skip
    assert [one["message"] for one in answer["warnings"]] == ["it is busy"]


def test_global_says_of_a_count_that_may_be_more_that_it_is_not_known(start):
    def said(session, **asked):
        known = {"tasks": {"total": 0, "late": 0}, "failures": {"total": 0}}
        its = _one_part(known, **asked)
        return its | {"not_whole": ["failures"]} if asked["parts"] == ["failures"] else its

    answer = start({"day.show": said}).browser.get(ACME + "today/counts").json()
    assert (answer["due"], answer["late"], answer["failures"]) == (0, 0, None)


def history(level: str = "acme") -> int:
    with Session(level, record=False) as session:
        return session.dispatch("runs.counts").report["counts"][0]["runs"]


def test_a_day_with_real_modules_leaves_no_run_until_something_is_done(real):
    before = history()
    for part in PARTS:
        assert real.get(ACME + f"today/{part}").status == 200
    real.post(ACME + "today/visit", {"at": "2026-12-21T09:00:00.000+00:00"})
    assert real.get(MINE + "today/counts").status == 200
    assert history() == before


def test_global_counts_each_task_in_its_own_level_alone(real):
    """A tenant shows Personal's tasks beside its own; Global has them in Personal's count."""
    real.post(MINE + "tasks/create", {"title": "Dentist", "due": "18 Dec 2026"})
    real.post(ACME + "tasks/create", {"title": "Load the ledger", "due": "today"})
    assert real.get(ACME + "today/tasks").json()["tasks"]["total"] == 2
    counts = [real.get(level + "today/counts").json() for level in (ACME, MINE)]
    assert [(one["due"], one["late"]) for one in counts] == [(1, 0), (1, 1)]


def test_one_undo_takes_back_the_line_and_the_task(real):
    made = real.post(ACME + "tasks/create", {"title": "Load the ledger", "due": "today"}).json()
    log = real.post(ACME + "daily/start", {}).json()["id"]
    with Session("acme") as session:
        text = "## Plan\n\n- [ ] [[Load the ledger]]\n"
        session.dispatch("docs.save", doc=log, text=text).raise_for_error()
    seen = real.get(ACME + "today/log").json()
    (line,) = seen["log"]["plan"]
    assert line["closes"] == made["id"]
    body = {"line": line["line"], "day": seen["day"], "key": line["key"], "closes": line["closes"]}
    done = real.post(ACME + "today/tick", body).json()
    (run,) = done["runs_made"]  # one act, one run
    assert run["undoable"] is True
    assert real.get(ACME + "today/tasks").json()["tasks"]["total"] == 0
    changes = real.get(ACME + "changes").json()["changes"]
    assert (changes[0]["operation"], changes[0]["about"]) == ("day.tick", "Load the ledger")
    assert real.post(f"{ACME}changes/{run['run_id']}/undo", {}).status == 200
    assert real.get(ACME + "today/tasks").json()["tasks"]["total"] == 1
    assert real.get(ACME + "today/log").json()["log"]["plan"][0]["ticked"] is False


def test_what_the_day_warns_of_goes_with_the_part(start):
    issue = Issue("CATALOG_BUSY", "how it ran last is not known", "Wait.")
    said = result("day.show", {"day": "2026-12-21", "tasks": {}}, warnings=(issue,))
    up = start({"day.show": said})
    assert up.browser.get(ACME + "today/tasks").json()["warnings"][0]["code"] == "CATALOG_BUSY"
