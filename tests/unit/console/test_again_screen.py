"""Screen 28, what is made again (ticket 68, criteria 2, 5, 7, 9 and 10): a run's or a preset's
call in the form of its operation, filled in with what is kept, and as a command to copy. Every
answer comes from toft's own sessions."""

from __future__ import annotations

import json
import shlex
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import pytest

from toft.console import run_script
from toft.console.screens import again
from toft.console.screens.again import not_here
from toft.core.tenant import toft_home
from toft.session import Session, TenantCommands, operations
from toft.testing import make_tenants, run_cli

from ..runs.shop import SEEN, WITH_SHOP
from .conftest import Browser, kept_under, over_own_sessions
from .test_commands import ended

ACME = "/api/levels/acme/"
MARK = "Zq7-plum-orchard-9931"  # in each secret, bound value and unrecorded one
DROPPED = {"token": MARK, "binds": {"id": MARK}, "tags": [MARK]}


@pytest.fixture
def browser() -> Iterator[Browser]:
    SEEN.clear()
    make_tenants("acme", "beta")
    with over_own_sessions(specs=WITH_SHOP) as found:
        yield found


@pytest.fixture
def s(browser) -> Iterator[Session]:
    with Session("acme", opened_by="script", specs=WITH_SHOP) as session:
        yield session


def ordered(s: Session, operation: str = "shop.order", **given: Any) -> str:
    run_id = s.dispatch(operation, **{"name": "pens", **given}).run_id
    assert run_id
    return run_id


def got(browser: Browser, path: str) -> dict[str, Any]:
    reply = browser.get(f"{ACME}{path}")
    assert reply.status == 200, reply.json()
    return reply.json()


def refused(reply) -> dict[str, Any]:
    assert reply.status != 200, reply.json()
    error = reply.json()["error"]
    assert error["hint"]
    return error


def begin(browser: Browser, path: str, once: str = "k1", confirmed: Any = None, /, **params: Any):
    """Start the call of a form that was opened just now, as a page does."""
    body = {"params": params, "once": once, "confirmed": confirmed}
    if path.startswith("presets/"):
        body["saved_at"] = got(browser, path)["saved_at"]
    return browser.post(f"{ACME}{path}", body).json()


def runs(browser: Browser) -> list[dict[str, Any]]:
    return got(browser, "runs")["runs"]


# -- the form --------------------------------------------------------------------------------------


def test_the_form_is_the_operations_filled_in_with_what_the_run_kept(browser, s):
    given = {"count": 3, "note": "", "sizes": [1, 2], "settings": {}}
    form = got(browser, f"runs/{ordered(s, **given)}/rerun")
    assert form["name"] == "shop.order" and form["usage"] == "toft shop order NAME"
    assert form["fields"] == got(browser, "commands/shop.order")["fields"]
    assert form["values"] == {"name": "pens", "count": "3", "note": "''", "sizes": ["1", "2"]}
    assert (form["again"], form["added"]) == ([], [])


def test_the_form_asks_for_what_was_dropped_and_says_why(browser, s):
    run = ordered(s, **DROPPED, note=f"to {MARK}", settings={"host": "h", "port": 1})
    text = browser.get(f"{ACME}runs/{run}/rerun").text
    assert MARK not in text
    again = {each["field"]: each for each in json.loads(text)["again"]}
    assert again["token"]["why"] == "a secret, which run history never keeps"
    assert again["binds"]["why"].startswith("bind values")
    assert again["tags"]["why"] == "run history keeps only its size"
    assert again["note"]["left"].startswith("to ") and again["note"]["marked"]
    assert (again["binds"]["badge"], again["tags"]["badge"]) == (
        "bind values · not recorded",
        "not recorded",
    )
    assert again["settings"]["left"] == "host, port"
    # a text to put right stands in its field; what was hidden whole leaves it empty
    assert set(json.loads(text)["values"]) == {"name", "note"}


def test_a_text_that_was_taken_out_whole_is_asked_for_and_never_sent(browser, s):
    """As history keeps the path of a file whose name holds a value of the call."""
    run = ordered(s, token="blue-pens", note="blue-pens")
    assert got(browser, f"runs/{run}")["params"]["note"] == "<redacted>"
    for text in ("<redacted>", "redacted pens"):  # the mark can be found, and is found as it shows
        assert [each["run_id"] for each in got(browser, f"runs?find={quote(text)}")["runs"]] == [
            run
        ]
    assert got(browser, "runs?find=blue")["runs"] == []
    form = got(browser, f"runs/{run}/rerun")
    assert {each["field"] for each in form["again"]} == {"token", "note"}
    assert form["values"] == {"name": "pens"}
    SEEN.clear()
    begun = begin(browser, f"runs/{run}/rerun", token="blue-pens")
    assert begun["started"] is None and SEEN == []
    assert [each["field"] for each in begun["problems"]] == ["note"]


def test_a_block_that_held_a_secret_is_typed_hidden(browser, s):
    run = ordered(s, login={"user": "me", "password": MARK})
    form = got(browser, f"runs/{run}/rerun")
    (login,) = [f for f in form["fields"] if f["name"] == "login"]
    (each,) = form["again"]
    assert login["secret"] and each["field"] == "login" and MARK not in json.dumps(form)
    login = json.dumps({"user": "me", "password": MARK})
    done = ended(browser, begin(browser, f"runs/{run}/rerun", login=login)["started"])
    assert done["status"] == "success" and SEEN[-1] == SEEN[0]


def test_what_history_keeps_the_names_of_is_given_again_as_key_and_value(browser, s):
    at = f"runs/{ordered(s, settings={'host': 'h', 'port': 1})}/rerun"
    begun = begin(browser, at, settings=["host=h", "port=1"])
    assert begun["problems"] == [], begun
    assert ended(browser, begun["started"])["status"] == "success"
    assert SEEN[-1] == SEEN[0]
    (problem,) = begin(browser, at, "k2", settings=["host=<redacted>"])["problems"]
    assert problem["field"] == "settings" and "still holds the mark" in problem["message"]


def test_loading_a_form_a_preset_or_a_command_is_no_run(browser, s):
    run = ordered(s)
    s.dispatch("runs.preset_save", name="mine", operation="shop.order", params={"name": "ink"})
    before = [r["run_id"] for r in runs(browser)]
    for path in (f"runs/{run}/rerun", f"runs/{run}/command", "presets", "presets/mine",
                 "presets/mine/run"):  # fmt: skip
        got(browser, path)
    assert [r["run_id"] for r in runs(browser)] == before


# -- a run again -----------------------------------------------------------------------------------


def test_a_run_with_nothing_dropped_starts_at_once_as_a_run_that_names_it(browser, s):
    run = ordered(s, count=3)
    begun = begin(browser, f"runs/{run}/rerun")
    assert begun["problems"] == [] and begun["asks"] == []
    done = ended(browser, begun["started"])
    assert done["status"] == "success" and SEEN[-1] == SEEN[0]
    shown = got(browser, f"runs/{done['run_id']}")
    assert shown["rerun_of"] == run and shown["operation"] == "shop.order"
    assert shown["opened_by"] == "console" and shown["parent_run_id"] is None
    assert begin(browser, f"runs/{run}/rerun")["started"] == begun["started"]  # one press
    assert len(runs(browser)) == 2


def test_nothing_starts_until_each_dropped_param_is_given_again(browser, s):
    run = ordered(s, **DROPPED, note=f"to {MARK}")
    left = got(browser, f"runs/{run}/rerun")["values"]["note"]
    problems = begin(browser, f"runs/{run}/rerun", note=left, tags=[MARK])["problems"]
    said = {p["field"]: p["message"] for p in problems}
    assert set(said) == {"token", "binds", "note"} and "never keeps" in said["token"]
    assert "mark" in said["note"]
    again = {"token": MARK, "binds": [f"id={MARK}"], "tags": [MARK], "note": "to me"}
    done = ended(browser, begin(browser, f"runs/{run}/rerun", "k2", **again)["started"])
    assert done["status"] == "success", done
    assert SEEN[-1][1].token == MARK and SEEN[-1][1].binds == {"id": MARK}
    assert MARK not in json.dumps(done)
    assert MARK.encode() not in kept_under(toft_home())


@pytest.mark.parametrize(
    "given",
    [
        {"name": "<redacted>"},
        {"note": "to <redacted>, soon"},
        {"token": "<redacted>"},
        {"tags": ["blue", "<redacted>"]},
        {"binds": ["id=<redacted>"]},
        {"login": '{"user": "me", "password": "<redacted>"}'},
    ],
)
def test_no_run_is_made_again_with_the_mark_of_what_was_taken_out_as_its_value(browser, s, given):
    """Whatever kind of field it is typed in, and also where history kept a value."""
    run = ordered(s, **DROPPED, note="blue")
    whole = {"token": MARK, "binds": [f"id={MARK}"], "tags": [MARK]}
    SEEN.clear()
    begun = begin(browser, f"runs/{run}/rerun", **{**whole, **given})
    assert begun["started"] is None and SEEN == []
    (problem,) = begun["problems"]
    assert problem["field"] in given and "mark" in problem["message"]


def test_a_field_that_was_changed_is_the_new_runs_and_a_cleared_one_has_its_default(browser, s):
    run = ordered(s, count=3, note="blue", sizes=[1])
    begun = begin(browser, f"runs/{run}/rerun", count="5", note=None)
    assert ended(browser, begun["started"])["status"] == "success"
    asked = SEEN[-1][1]
    assert (asked.name, asked.count, asked.note, asked.sizes) == ("pens", 5, None, (1,))


def test_what_is_wrong_is_said_on_its_field(browser, s):
    run = ordered(s)
    (count, name) = begin(browser, f"runs/{run}/rerun", count="many", name=None)["problems"] + [{}]
    assert count["field"] == "count" and "whole number" in count["message"] and name == {}
    (name,) = begin(browser, f"runs/{run}/rerun", name=None)["problems"]
    assert (name["field"], name["message"]) == ("name", "This is required")
    error = refused(
        browser.post(f"{ACME}runs/{run}/rerun", {"params": {"colour": "x"}, "once": "k"})
    )
    assert error["code"] == "INVALID_REQUEST"


def test_a_call_of_tier_s2_asks_twice_when_it_is_made_again_too(browser, s):
    run = ordered(s, "shop.wipe")
    SEEN.clear()
    first = begin(browser, f"runs/{run}/rerun")
    assert first["asks"] == ["Every order is deleted."]
    second = begin(browser, f"runs/{run}/rerun", "k1", first["asks"])
    assert second["started"] is None and len(second["asks"]) == 2 and SEEN == []
    ended(browser, begin(browser, f"runs/{run}/rerun", "k1", second["asks"])["started"])
    assert [name for name, _ in SEEN] == ["shop.wipe"]


def test_what_replaces_something_asks_first_and_the_yes_is_for_what_was_shown(browser, s):
    run = ordered(s, if_exists="overwrite")
    asks = begin(browser, f"runs/{run}/rerun")["asks"]
    assert asks == ["The order that is there is replaced."]
    assert begin(browser, f"runs/{run}/rerun", "k1", ["Something else."])["asks"] == asks
    assert len(SEEN) == 1
    begun = begin(browser, f"runs/{run}/rerun", "k1", asks)
    assert ended(browser, begun["started"])["status"] == "success" and len(SEEN) == 2


@pytest.mark.parametrize("operation", ["shop.rows", "shop.batches", "shop.edit"])
def test_the_console_makes_no_call_again_that_it_would_not_make(browser, s, operation):
    run = ordered(s, operation)
    for reply in (
        browser.get(f"{ACME}runs/{run}/rerun"),
        browser.post(f"{ACME}runs/{run}/rerun", {"params": {}, "once": "k"}),
    ):
        error = refused(reply)
        assert error["code"] in ("OPERATION_NOT_OFFERED", "RERUN_REFUSED")
    assert len(runs(browser)) == 1


@pytest.mark.parametrize(
    ("operation", "params", "page"),
    [
        ("db.fetch_many", {"profile": "erp", "sql": "SELECT 1"}, "the Scratch page"),
        ("dataset.fetch_many", {"sql": "SELECT 1"}, "the Scratch page"),
        ("dataset.fetch_many", {"table": "sales.orders"}, "its table's page, on Lakes"),
        ("dataset.fetch_many", {"table": "sales.orders", "sql": None}, "its table's page"),
        ("query.fetch_many", {"name": "orders", "profile": "erp"}, "its query's page"),
        ("mail.fetch_many", {}, None),
        ("db.fetch_many", None, "the Scratch page"),  # history kept none of them
    ],
)
def test_a_run_whose_rows_only_another_page_shows_says_which(operation, params, page):
    """No form makes a cursor again: there is nothing on this page to change its text in."""
    run = {"operation": operation, "run_id": "R", "params": params}
    said = not_here(SimpleNamespace(operations=operations), run)
    assert said is not None and "terminal" not in said
    assert (page in said) if page else said.endswith("which no form shows.")


def test_a_runs_page_knows_that_the_console_never_makes_its_call_again(
    browser, s, capsys, monkeypatch
):
    def said(run_id: str) -> str | None:
        return got(browser, f"runs/{run_id}")["no_rerun"]

    assert said(ordered(s)) is None
    rows = ordered(s, "shop.rows")
    assert said(rows) == (
        "The console does not run shop.rows: its answer is rows for code, which no form "
        f"shows. In a terminal: toft runs rerun {rows}"
    )
    assert f"toft runs rerun {rows}" in refused(browser.get(f"{ACME}runs/{rows}/rerun"))["hint"]
    typed = ["--tenant", "acme", "runs", "rerun", rows]
    code, out, _ = run_cli(typed, capsys, monkeypatch, tty=False, specs=WITH_SHOP)
    assert code == 0 and "new_run" in out
    assert "terminal" not in str(said(ordered(s, "shop.batches")))  # no cursor lives that long
    call = {"operation": "shop.rows", "params": {"name": "pens"}}
    s.dispatch("runs.preset_save", name="all", **call).raise_for_error()
    error = refused(browser.get(f"{ACME}presets/all/run"))
    assert error["hint"] == "Run it in a terminal: toft runs preset_run all"


@pytest.mark.parametrize("operation", ["runs.rerun", "runs.preset_run"])
def test_the_form_of_any_operation_is_no_way_around_it(browser, s, operation):
    assert operation not in [o["name"] for o in got(browser, "commands")["operations"]]
    for reply in (
        browser.get(f"{ACME}commands/{operation}"),
        browser.post(f"{ACME}commands/{operation}/start", {"params": {}, "once": "k"}),
    ):
        error = refused(reply)
        assert error["code"] == "OPERATION_NOT_OFFERED" and "Runs and jobs" in error["hint"]


def test_nobody_is_asked_in_the_consoles_own_terminal(browser, s, monkeypatch):
    monkeypatch.setattr("toft.core.terminal.is_terminal", lambda _stream: True)
    run = ordered(s, "shop.wipe")
    # as if what the call asks had changed right after the page asked
    monkeypatch.setattr("toft.console.screens.again.asked_first", lambda *_: [])
    done = ended(browser, begin(browser, f"runs/{run}/rerun")["started"])
    assert [e["code"] for e in done["errors"]] == ["CONFIRM_REQUIRED"]


# -- presets ---------------------------------------------------------------------------------------


def test_a_run_is_saved_as_a_preset_and_run_through_its_form(browser, s):
    run = ordered(s, count=3, token=MARK)
    reply = browser.post(f"{ACME}presets", {"name": "pens-3", "run_id": run})
    saved = reply.json()
    assert saved["name"] == "pens-3" and saved["asks_for"] == ["token"]
    assert [w["code"] for w in saved["warnings"]] == ["PRESET_ASKS"] and MARK not in reply.text
    (line,) = got(browser, "presets")["presets"]
    assert (line["name"], line["operation"], line["about"]) == ("pens-3", "shop.order", "pens")
    form = got(browser, "presets/pens-3/run")
    assert form["values"] == {"name": "pens", "count": "3"}
    assert [each["field"] for each in form["again"]] == ["token"]
    done = ended(browser, begin(browser, "presets/pens-3/run", token="t2", count="4")["started"])
    assert done["report"]["preset"] == "pens-3" and SEEN[-1][1].count == 4
    assert runs(browser)[0]["run_id"] == done["run_id"]


def test_a_run_of_another_environment_or_level_is_not_saved_as_a_preset_here(browser, s):
    """A preset keeps neither: here it would make another call, as a re-run would."""
    with Session("acme", "prod", opened_by="script", specs=WITH_SHOP) as prod:
        there = ordered(prod)
    theirs = s.personal.dispatch("shop.look", name="pens").run_id
    for run, says, where in (
        (there, "`prod`", "toft --tenant acme --environment prod runs preset_save"),
        (theirs, "personal", "toft --tenant personal runs preset_save"),
    ):
        reply = browser.post(f"{ACME}presets", {"name": "mine", "run_id": run})
        error = refused(reply)
        assert reply.status == 422  # refused: no fault of the server's
        assert error["code"] == "RERUN_REFUSED" and says in error["message"]
        assert where in error["hint"]
    assert got(browser, "presets")["presets"] == []


def test_a_runs_page_says_what_run_history_did_not_keep_of_it(browser, s):
    """What a re-run asks for, in the server's words alone: names, a relative path too."""
    given = {**DROPPED, "settings": {"a": 1}, "file": "orders.csv"}
    shown = got(browser, f"runs/{ordered(s, **given)}")["asks_for"]
    assert [each["field"] for each in shown] == ["token", "binds", "tags", "settings", "file"]
    assert MARK not in json.dumps(shown)
    assert got(browser, f"runs/{ordered(s, note='<3 values> of it')}")["asks_for"] == []
    assert got(browser, f"runs/{ordered(s, 'shop.hidden')}")["asks_for"] == []


def test_a_dry_run_is_shown_as_one_and_may_be_made_a_real_one(browser, s):
    run = ordered(s, dry_run=True)
    form = got(browser, f"runs/{run}/rerun")
    assert form["values"]["dry_run"] == "yes"
    ended(browser, begin(browser, f"runs/{run}/rerun", "k1")["started"])
    assert SEEN[-1][1].dry_run is True
    ended(browser, begin(browser, f"runs/{run}/rerun", "k2", dry_run=None)["started"])
    assert SEEN[-1][1].dry_run is False


def test_a_kept_value_the_operation_takes_no_longer_is_said_as_its_form_opens(browser, s):
    first = ordered(s, count=3, if_exists="fail")
    s.dispatch(
        "runs.preset_save", name="pens", operation="shop.order", params={"name": "pens"}
    ).raise_for_error()
    with closing(sqlite3.connect(toft_home() / "tenants/acme/catalogs/runs.sqlite")) as con:
        for table in ("runs", "presets"):
            con.execute(
                f"UPDATE {table} SET params_json = replace(params_json, '\"fail\"', '\"fial\"')"
            )
        con.commit()
    for path in (f"runs/{first}/rerun", "presets/pens/run"):
        form = got(browser, path)
        assert form["values"]["if_exists"] == "fial"
        (wrong,) = form["wrong"]
        assert wrong["field"] == "if_exists" and "not one of its choices" in wrong["message"]
        assert "Did you mean fail?" in wrong["hint"]
        SEEN.clear()
        assert begin(browser, path)["problems"][0]["field"] == "if_exists" and SEEN == []
        begun = begin(browser, path, "k2", if_exists="fail")
        assert ended(browser, begun["started"])["status"] == "success"
    (listed,) = got(browser, "presets")["presets"]
    assert listed["wrong"] == {"if_exists": "fial"}


def test_a_preset_saved_again_while_its_form_was_open_is_not_run(browser, s):
    def save(**given: Any) -> None:
        s.dispatch(
            "runs.preset_save", name="mine", operation="shop.order", if_exists="overwrite",
            params={"if_exists": "overwrite", **given},
        ).raise_for_error()  # fmt: skip

    save(name="pens")
    form = got(browser, "presets/mine/run")
    asks = begin(browser, "presets/mine/run")["asks"]
    assert form["values"]["name"] == "pens" and asks
    save(name="ink", count=9)
    body = {"params": {}, "once": "k2", "confirmed": asks, "saved_at": form["saved_at"]}
    error = refused(browser.post(f"{ACME}presets/mine/run", body))
    assert error["code"] == "PRESET_CHANGED" and "reload the page" in error["hint"]
    # a page that does not say what it showed is not one of these
    body["saved_at"] = None
    error = refused(browser.post(f"{ACME}presets/mine/run", body))
    assert error["code"] == "INVALID_REQUEST" and SEEN == []


def test_a_name_that_is_taken_and_a_run_that_is_no_whole_call_are_refused(browser, s):
    run = ordered(s)
    assert browser.post(f"{ACME}presets", {"name": "mine", "run_id": run}).status == 200
    taken = refused(browser.post(f"{ACME}presets", {"name": "mine", "run_id": run}))
    assert taken["code"] == "PRESET_EXISTS"
    for body in ({"name": "x"}, {"name": "x", "run_id": run, "operation": "shop.look"}):
        assert refused(browser.post(f"{ACME}presets", body))["code"] == "INVALID_REQUEST"


def test_personals_presets_are_listed_and_run_only_as_a_copy(browser, s):
    with Session("personal", opened_by="script", specs=WITH_SHOP) as mine:
        mine.dispatch(
            "runs.preset_save", name="daily", operation="shop.order",
            params={"name": "ink", "token": MARK},
        ).raise_for_error()  # fmt: skip
    (line,) = got(browser, "presets")["presets"]
    assert line["name"] == "personal:daily"
    for reply in (
        browser.get(f"{ACME}presets/personal:daily/run"),
        browser.post(f"{ACME}presets/personal:daily/run", {"params": {}, "once": "k"}),
    ):
        assert refused(reply)["code"] == "PERSONAL_NOT_COPIED"
    copied = browser.post(f"{ACME}use", {"of": "personal:daily"})
    assert copied.json()["name"] == "daily", copied.json()
    assert got(browser, "presets/daily")["asks_for"][0]["field"] == "token"
    done = ended(browser, begin(browser, "presets/daily/run", token=MARK)["started"])
    assert done["status"] == "success" and SEEN[-1][1].name == "ink"


def test_an_archived_tenants_run_is_refused_by_the_operations_own_tier(browser, s):
    changes, looks = ordered(s), ordered(s, "shop.look")
    with TenantCommands(specs=WITH_SHOP) as commands:
        commands.dispatch("tenant.archive", name="acme").raise_for_error()
    done = ended(browser, begin(browser, f"runs/{changes}/rerun", "k1")["started"])
    assert [e["code"] for e in done["errors"]] == ["TENANT_ARCHIVED"]
    done = ended(browser, begin(browser, f"runs/{looks}/rerun", "k2")["started"])
    assert done["status"] == "success"
    error = refused(browser.post(f"{ACME}presets", {"name": "x", "run_id": changes}))
    assert error["code"] == "TENANT_ARCHIVED"


# -- the command to copy ---------------------------------------------------------------------------


def test_the_command_of_a_run_makes_the_same_call(browser, s, capsys, monkeypatch):
    run = ordered(s, count=3, note='two\nlines "and" $HOME', sizes=[1, 2], settings={})
    answer = got(browser, f"runs/{run}/command")
    assert answer["lacks"] == [] and answer["folder"] is False
    assert answer["command"].startswith("toft --escaped --tenant acme shop order ")
    toft, *words = shlex.split(answer["command"])
    code, _, err = run_cli(words, capsys, monkeypatch, tty=False, specs=WITH_SHOP)
    assert (toft, code) == ("toft", 0), err
    assert len(SEEN) == 2 and SEEN[1] == SEEN[0]


def test_what_was_dropped_is_a_placeholder_in_the_command(browser, s):
    text = browser.get(f"{ACME}runs/{ordered(s, **DROPPED)}/command").text
    answer = json.loads(text)
    assert MARK not in text and answer["lacks"] == ["token", "binds", "tags"]
    assert answer["command"] == (
        "toft --tenant acme shop order pens --token <token> --binds <binds> --tags <tags>"
    )


def test_a_command_is_for_the_environment_and_the_level_of_its_run(browser):
    with Session("acme", "prod", opened_by="script", specs=WITH_SHOP) as s:
        command = got(browser, f"runs/{ordered(s)}/command")["command"]
        assert command == "toft --tenant acme --environment prod shop order pens"


def test_a_run_that_cannot_be_made_again_here_has_its_command_all_the_same(browser, s):
    run = ordered(s, "shop.batches")  # a cursor, which a terminal reads
    command = got(browser, f"runs/{run}/command")["command"]
    assert command == "toft --tenant acme shop batches pens"


def test_a_console_that_a_script_started_names_the_script(browser, s, monkeypatch):
    monkeypatch.setenv(run_script.RUN_SCRIPT, "D:\\my toft\\run.bat")
    for asks in (run_script, again):  # these two alone: the rest runs on the system that it is on
        monkeypatch.setattr(asks, "sys", SimpleNamespace(platform="win32"))
    answer = got(browser, f"runs/{ordered(s, note='50% off')}/command")
    assert answer["folder"] is True
    start, _, words = answer["command"].partition(" -- ")
    assert start == 'D:/"my toft"/run.bat'
    assert words == "--escaped --tenant acme shop order --note '50\\u0025\\u0020off' pens"
