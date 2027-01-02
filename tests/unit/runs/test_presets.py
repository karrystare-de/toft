"""Presets: a call kept under a name, with its params as run history keeps a run's, to be made
again with what history drops given each time, or with other params."""

from __future__ import annotations

import json
import os
import sqlite3
import warnings
from contextlib import closing
from datetime import UTC, date, datetime

import pytest

from toft import modules
from toft.artifacts.changes import Describe
from toft.contracts import ErrorCategory
from toft.core.errors import HandlerError
from toft.dispatch import Dispatcher, ModuleSpec
from toft.runs import catalog as runs_catalog
from toft.runs.catalog import RunCatalog
from toft.session import Session, TenantCommands
from toft.testing import act_before, clock_at, ctrl_c_at, inline_session

from .conftest import catalog_bytes, err, ok, runs, show
from .shop import SEEN, SHOP
from .test_rerun import DROPPED, MARK, edit, order


@pytest.fixture
def specs(specs) -> tuple[ModuleSpec, ...]:
    SEEN.clear()
    return (*specs, SHOP)


def save(s, name: str = "pens", operation: str = "shop.order", given=None, **options):
    params = {"name": "pens"} if given is None else given
    return s.dispatch("runs.preset_save", name=name, operation=operation, params=params, **options)


def run(s, name: str = "pens", **given):
    return s.dispatch("runs.preset_run", name=name, **given)


def listed(s) -> list[dict]:
    return ok(s.dispatch("runs.presets"))["presets"]


# -- saving and running ----------------------------------------------------------------------------


def test_ctrl_c_as_its_call_begins_makes_no_later_call_the_preset_s(s):
    ok(save(s))
    with ctrl_c_at(lambda: not got.pressed and runs_catalog.MAKING.get() is not None) as got:
        run(s)
    assert got.stopped
    ok(s.dispatch("shop.order", name="pens"))
    (preset,) = listed(s)
    assert preset["last_run"] is None


def test_a_preset_makes_its_call_as_a_recorded_run_of_the_operation(s):
    made = ok(save(s, given={"name": "pens", "count": 3, "sizes": [1, 2]}))
    assert (made["name"], made["operation"]) == ("pens", "shop.order")
    report = ok(run(s))
    p = SEEN[-1][1]
    assert (p.name, p.count, p.sizes) == ("pens", 3, (1, 2))
    assert report["preset"] == "pens" and report["ran"] == "shop.order"
    newest = runs(s)[0]
    assert (newest["run_id"], newest["operation"]) == (report["new_run"], "shop.order")
    assert show(s, report["new_run"])["rerun_of"] is None


def test_a_preset_that_was_saved_again_is_not_run_as_the_one_that_was_seen(s):
    ok(save(s, given={"name": "pens"}))
    seen = ok(s.dispatch("runs.preset_show", name="pens"))["saved_at"]
    assert ok(s.dispatch("runs.kept", name="pens"))["saved_at"] == seen
    ok(run(s, saved_at=seen))
    ok(save(s, given={"name": "ink", "count": 9}, if_exists="overwrite"))
    SEEN.clear()
    # what was seen is not what it calls now, so a yes to it was for another call
    for refused in (
        run(s, saved_at=seen, confirm=True),
        s.dispatch("runs.kept", name="pens", saved_at=seen),
    ):
        error = err(refused)
        assert (error.code, error.category) == ("PRESET_CHANGED", ErrorCategory.CONFLICT)
        assert "toft runs preset_show pens" in error.hint
    assert SEEN == []


@pytest.mark.parametrize("how", ["again", "anew", "once the clock was put back"])
def test_two_calls_saved_in_one_moment_are_told_apart(s, how):
    with clock_at(datetime(2026, 12, 1, 9, tzinfo=UTC)) as clock:
        made = ok(save(s, given={"name": "pens"}))
        seen = ok(s.dispatch("runs.preset_show", name="pens"))["saved_at"]
        if how == "anew":  # another preset has the name
            ok(s.dispatch("artifacts.set_status", id=made["id"], status="archived"))
        elif how != "again":
            clock.move(seconds=1)
            ok(save(s, given={"name": "blue"}, if_exists="overwrite"))
            clock.move(seconds=-1)
        ok(save(s, given={"name": "ink"}, if_exists="overwrite"))
        SEEN.clear()
        error = err(run(s, saved_at=seen, confirm=True))
    assert error.code == "PRESET_CHANGED" and SEEN == []


def test_an_override_replaces_the_saved_value_and_no_other(s):
    ok(save(s, given={"name": "pens", "count": 3}))
    ok(run(s, params={"count": 4}))
    s.runs.preset_run("pens", name="ink")  # its own param, as the preset came first
    ok(run(s))
    assert [(p.name, p.count) for _, p in SEEN] == [("pens", 4), ("ink", 3), ("pens", 3)]


@pytest.mark.parametrize(
    ("given", "says"),
    [({"count": "x"}, "`count`"), ({"cuont": 1}, "`count`"), ({"inner": "x"}, "`inner`")],
)
def test_an_override_is_read_as_any_param_is(s, given, says):
    ok(save(s))
    e = err(run(s, params=given))
    assert e.code == "INVALID_PARAMS" and says in f"{e.message} {e.hint}" and SEEN == []


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ({"name": "pens", "count": "x"}, "`count`"),
        ({"name": "pens", "cuont": 1}, "Did you mean `count`?"),
        ({"count": 1}, "missing required parameter `name`"),
        ({"name": "pens", "inner": "x"}, "`inner` is internal"),
    ],
)
def test_params_the_operation_refuses_are_not_saved(s, given, says):
    e = err(save(s, given=given))
    assert e.code == "INVALID_PARAMS" and says in f"{e.message} {e.hint}"
    assert listed(s) == []


def test_an_unknown_operation_is_refused_with_the_closest(s):
    e = err(save(s, operation="shop.ordr"))
    assert e.code == "UNKNOWN_OPERATION" and "shop.order" in e.hint and listed(s) == []


@pytest.mark.parametrize(
    ("operation", "code"),
    [
        ("runs.preset_run", "RERUN_REFUSED"),
        ("runs.rerun", "RERUN_REFUSED"),
        ("shop.batches", "RERUN_REFUSED"),
        ("shop.hidden", "RERUN_REFUSED"),
        ("shop.load", "VALUE_REQUIRED"),
    ],
)
def test_what_a_preset_could_never_run_is_not_saved(s, operation, code):
    assert err(save(s, operation=operation, given={})).code == code
    assert listed(s) == []


def test_a_preset_put_there_by_hand_that_calls_a_preset_never_loops(home, s):
    ok(save(s))
    call = json.dumps({"name": "pens", "params": {}})
    edit(home, "UPDATE presets SET operation = 'runs.preset_run', params_json = ?", call)
    e = err(run(s, confirm=True))
    assert e.code == "RERUN_REFUSED" and "makes another call again" in e.message


# -- what is dropped -------------------------------------------------------------------------------


def test_what_history_would_drop_is_asked_for_each_time(s):
    result = save(s, given={"name": "pens", **DROPPED, "note": "blue"})
    made = ok(result)
    dropped = set(DROPPED) - {"note"}
    assert set(made["asks_for"]) == dropped
    (warning,) = result.warnings
    assert warning.code == "PRESET_ASKS" and all(f"`{n}`" in warning.message for n in dropped)
    e = err(run(s))
    assert e.code == "MISSING_PARAMS" and all(f"`{n}`" in e.message for n in dropped)
    given = {name: DROPPED[name] for name in dropped}
    ok(run(s, params=given))
    assert SEEN[-1][1].token == MARK and SEEN[-1][1].note == "blue"


def test_a_secret_the_operation_needs_need_not_be_given_to_save(s):
    made = ok(save(s, "sign-in", "shop.sign_in", given={"user": "me"}))
    assert made["asks_for"] == ["password"]
    assert "`password`" in err(run(s, "sign-in")).message
    ok(run(s, "sign-in", params={"password": MARK}))
    assert (SEEN[-1][1].user, SEEN[-1][1].password) == ("me", MARK)


def test_the_marks_of_a_run_are_dropped_params_and_never_values(s):
    """What the console saves a run's preset from: its params as history shows them."""
    first = order(s, token=MARK, binds={"id": MARK}, tags=["a"], settings={"host": MARK})
    kept = {name: v for name, v in show(s, first)["params"].items() if name != "inner"}
    assert set(ok(save(s, given=kept))["asks_for"]) == {"token", "binds", "tags", "settings"}
    e = err(run(s))
    assert all(f"`{name}`" in e.message for name in ("token", "binds", "tags", "settings"))


def test_a_relative_path_is_asked_for_and_a_whole_one_is_kept(s, tmp_path):
    whole = str(tmp_path / "orders.csv")
    assert ok(save(s, given={"name": "x", "file": "orders.csv"}))["asks_for"] == ["file"]
    assert ok(save(s, "whole", given={"name": "x", "file": whole}))["asks_for"] == []
    ok(run(s, "whole"))
    assert os.path.expanduser(SEEN[-1][1].file.given) == whole


def test_no_secret_and_no_bound_value_is_stored_or_said(home, s, capsys):
    first = order(s, **DROPPED)
    ok(s.dispatch("runs.rerun", run_id=first, params=DROPPED))
    ok(save(s, given={"name": "pens", **DROPPED}, description="Every day"))
    failed = run(s, params={**DROPPED, "count": MARK})
    ok(run(s, params=DROPPED))
    shown = [ok(s.dispatch("runs.preset_show", name="pens")), listed(s), runs(s, all=True)]
    said = json.dumps([shown, [[e.message, e.hint] for e in failed.errors]], default=str)
    assert MARK not in said and MARK not in "".join(capsys.readouterr())
    assert MARK.encode() not in catalog_bytes(home)
    for path in home.rglob("*"):
        if path.is_file() and path.suffix != ".lock":
            assert MARK.encode() not in path.read_bytes(), path


@pytest.mark.parametrize("option", ["name", "description"])
def test_a_name_or_a_description_that_holds_a_secret_of_the_call_is_refused(home, s, option):
    options = {"name": f"orders-{MARK}"} if option == "name" else {"description": f"with {MARK}"}
    e = err(save(s, given={"name": "pens", "token": MARK}, **options))
    assert e.code == "SECRET_IN_TEXT" and f"`{option}`" in e.message and MARK not in e.message
    assert listed(s) == [] and MARK.encode() not in catalog_bytes(home)


@pytest.mark.parametrize(
    "given",
    [
        {"tags": ["plum orchard"]},  # an unrecorded field
        {"settings": {"tree": "plum orchard"}},  # one of which the names are kept
        {"binds": {"id": "plum orchard"}},
    ],
)
def test_nor_one_that_holds_any_value_history_leaves_out(s, given):
    e = err(save(s, given={"name": "pens", **given}, description="From the plum orchard"))
    assert e.code == "SECRET_IN_TEXT" and "plum" not in f"{e.message} {e.hint}"
    assert listed(s) == []
    ok(save(s, given={"name": "pens", **given}, description="Tree by tree"))


def test_what_only_looks_like_a_secret_is_left_to_the_artifacts_rule(s):
    """A call with no secret has none to keep out of its description."""
    ok(save(s, description="token=bucket rate limiter"))
    e = err(save(s, "other", description="token=ghp_" + "a1B2" * 9))
    assert e.code == "SECRET_IN_TEXT" and [line["name"] for line in listed(s)] == ["pens"]


def test_a_preset_of_a_dry_run_says_so(s):
    made = ok(save(s, given={"name": "pens", "dry_run": True}))
    assert made["dry_run"] is True
    assert ok(s.dispatch("runs.preset_show", name="pens"))["dry_run"] is True
    assert ok(run(s))["dry_run"] is True
    assert "dry_run" not in ok(run(s, params={"dry_run": False}))
    ok(save(s, "real"))
    assert "dry_run" not in ok(s.dispatch("runs.preset_show", name="real"))


def test_a_date_that_is_kept_as_text_is_told_when_it_is_saved(s):
    done = save(s, "any", "shop.any", {"data": {"when": date(2026, 1, 2)}})
    assert ok(done) and [w.code for w in done.warnings] == ["PARAM_AS_TEXT"]


def test_an_operation_no_tenant_session_can_run_is_not_saved(s):
    e = err(save(s, "new", "tenant.create", {"name": "zzz"}))
    assert e.code == "RERUN_REFUSED" and "toft tenant create" in e.hint and listed(s) == []


def test_the_facade_warns_at_the_line_of_the_owner_s_call(home, s):
    """Python shows a warning once for each line: at a line of toft's it would show the first
    preset's and no other."""
    data = {"when": date(2026, 1, 2)}
    first = s.dispatch("shop.any", data=data).run_id
    ok(save(s, "older"))
    edit(home, "UPDATE presets SET params_json = ?", json.dumps({"name": "a"}))
    with warnings.catch_warnings(record=True) as told:
        warnings.simplefilter("default")
        s.runs.preset_save("day", "shop.any", data=data)
        s.runs.preset_run("older")
        s.runs.rerun(first)
    codes = ["PARAM_AS_TEXT", "PARAMS_ADDED", "PARAM_AS_TEXT"]
    assert [str(w.message).partition(":")[0] for w in told] == codes
    here = told[0].lineno
    assert [(w.filename, w.lineno) for w in told] == [(__file__, here + n) for n in range(3)]


def test_the_facade_keeps_a_call_by_its_own_params(s):
    s.runs.preset_save("pens", "shop.order", name="ink", count=3, description="Ink")
    s.runs.preset_save(name="other", operation="shop.order", params={"name": "wax"})
    s.runs.preset_save("pens", "shop.look", params={"name": "wax"}, if_exists="overwrite")
    s.runs.preset_run(name="pens")
    seen = ok(s.dispatch("runs.preset_show", name="other"))["saved_at"]
    s.runs.preset_run("other", saved_at=seen)
    assert [(op, p.name) for op, p in SEEN] == [("shop.look", "wax"), ("shop.order", "wax")]
    with pytest.raises(TypeError, match="name"):
        s.runs.preset_save(operation="shop.look")


def test_a_preset_whose_param_is_gone_says_how_to_save_it_again(home, s):
    ok(save(s))
    edit(home, "UPDATE presets SET params_json = ?", json.dumps({"name": "a", "colour": "red"}))
    e = err(run(s))
    assert e.code == "PARAMS_CHANGED"
    assert "toft runs preset_save --if-exists overwrite pens shop.order" in e.hint


def test_params_too_long_to_keep_are_not_saved(s):
    e = err(save(s, given={"name": "pens", "note": "x" * 70_000}))
    assert e.code == "PARAMS_NOT_KEPT" and listed(s) == []


def test_a_confirmation_is_not_saved(s, monkeypatch):
    ok(save(s, given={"name": "pens", "if_exists": "overwrite", "confirm": True}))
    e = err(run(s))
    assert e.code == "CONFIRM_REQUIRED" and "toft runs preset_run pens --confirm" in e.hint
    ok(run(s, confirm=True))
    assert SEEN[-1][1].confirm is True


# -- names -----------------------------------------------------------------------------------------


def test_an_unknown_preset_is_refused_with_the_closest(s):
    ok(save(s, "daily-load"))
    e = err(run(s, "daily-laod"))
    assert (e.code, e.category) == ("PRESET_NOT_FOUND", ErrorCategory.NOT_FOUND)
    assert "Did you mean `daily-load`?" in e.hint and "toft runs presets" in e.hint


@pytest.mark.parametrize("name", ["Up Per", "../x", "", "-x"])
def test_a_name_no_preset_can_have_is_refused(s, name):
    assert err(save(s, name)).code == "INVALID_NAME"


def test_a_dry_run_says_what_would_be_saved_and_saves_nothing(s):
    said = ok(save(s, dry_run=True))
    assert (said["id"], said["name"], said["operation"]) == (None, "pens", "shop.order")
    assert said["dry_run"] is True and listed(s) == []
    kept = ok(save(s))
    assert ok(save(s, if_exists="overwrite", dry_run=True))["id"] == kept["id"]


@pytest.mark.parametrize(
    "asked",
    [
        {},
        {"name": "Up Per"},
        {"name": "ink", "operation": "shop.oder"},
        {"name": "ink", "given": {"nme": "ink"}},
        {"name": "ink", "description": "x" * 2001},
    ],
)
def test_a_dry_run_refuses_what_the_save_does(s, asked):
    ok(save(s))
    dry, real = save(s, dry_run=True, **asked), save(s, **asked)
    assert [(e.code, e.message) for e in dry.errors] == [(e.code, e.message) for e in real.errors]
    assert real.errors and len(listed(s)) == 1


def test_a_name_that_is_taken_is_refused_until_it_may_be_replaced(s):
    first = ok(save(s, given={"name": "pens", "count": 1}, description="Pens"))
    e = err(save(s, given={"name": "ink"}))
    assert (e.code, e.category) == ("PRESET_EXISTS", ErrorCategory.CONFLICT)
    assert "--if-exists overwrite" in e.hint
    second = ok(save(s, given={"name": "ink"}, if_exists="overwrite"))
    # it saves or it says why not: leaving the old call there in silence is no answer
    assert save(s, given={"name": "wax"}, if_exists="skip").errors[0].code == "INVALID_PARAMS"
    assert second["id"] == first["id"]
    (line,) = listed(s)
    assert (line["about"], line["description"]) == ("ink", "Pens")


@pytest.mark.parametrize("text", ["x" * 2100, "for password=Tr0ub4dor&3x"])
def test_a_save_refused_for_its_description_changes_nothing(s, text):
    ok(save(s, given={"name": "pens"}, description="Pens"))
    before = listed(s)
    for name in ("pens", "new"):
        done = save(s, name, given={"name": "ink"}, description=text, if_exists="overwrite")
        assert err(done).code in ("INVALID_PARAMS", "SECRET_IN_TEXT")
    assert listed(s) == before
    assert [a["name"] for a in ok(s.dispatch("artifacts.find", type="preset"))["artifacts"]] == [
        "pens"
    ]


def test_a_description_that_cannot_be_kept_is_a_warning_and_the_call_is_saved(s, monkeypatch):
    ok(save(s, description="Pens"))

    def fail(self, request):
        raise HandlerError(ErrorCategory.UNAVAILABLE, "CATALOG_BUSY", "busy", "Try again.")

    monkeypatch.setattr(Describe, "on_handle", fail)
    done = save(s, given={"name": "ink"}, description="Ink", if_exists="overwrite")
    (line,) = listed(s)
    assert ok(done) and (line["about"], line["description"]) == ("ink", "Pens")
    assert "DESCRIPTION_NOT_KEPT" in [w.code for w in done.warnings]


def test_a_name_another_save_completed_meanwhile_is_taken(s, monkeypatch):
    """The other registered it, or found it, between this save's two steps: this one is told
    that the name is taken, never to save it again."""
    act_before(monkeypatch, RunCatalog, "save_preset", lambda: ok(save(s, given={"name": "ink"})))
    e = err(save(s, given={"name": "wax"}))
    assert e.code == "PRESET_EXISTS" and "completes" not in e.hint
    assert [line["about"] for line in listed(s)] == ["ink"]


def test_a_preset_is_an_artifact_of_runs(s):
    made = ok(save(s, "daily", description="Every day"))
    (found,) = ok(s.dispatch("artifacts.find", type="preset"))["artifacts"]
    assert (found["id"], found["name"], found["description"]) == (made["id"], "daily", "Every day")
    assert ok(s.dispatch("artifacts.get", id=made["id"]))["module"] == "runs"
    ok(s.dispatch("artifacts.tag", id=made["id"], tags=["nightly"]))
    assert listed(s)[0]["tags"] == ["nightly"]
    # archived: gone from the list, its name free
    ok(s.dispatch("artifacts.set_status", id=made["id"], status="archived"))
    assert listed(s) == []
    e = err(run(s, "daily"))
    assert e.code == "PRESET_NOT_FOUND" and "archived" in e.message
    assert ok(save(s, "daily"))["id"] != made["id"]


def test_last_names_the_preset_saved_last(s):
    ok(save(s, "one"))
    ok(save(s, "two"))
    assert ok(run(s, "@last"))["preset"] == "two"
    assert ok(s.dispatch("runs.preset_show", name="@last"))["name"] == "two"


def test_the_list_says_what_each_does_and_records_no_run(s):
    ok(save(s, "b", description="B"))
    ok(save(s, "a", "shop.wipe", given={"name": "all"}))
    before = runs(s, all=True)
    lines = listed(s)
    assert [(p["name"], p["operation"], p["about"]) for p in lines] == [
        ("a", "shop.wipe", "all"),
        ("b", "shop.order", "pens"),
    ]
    assert lines[1]["description"] == "B" and lines[1]["saved_at"]
    assert runs(s, all=True) == before


def test_the_list_says_what_each_asks_for(home, s):
    ok(save(s, "whole"))
    ok(save(s, "login", "shop.sign_in", given={"user": "me"}))
    ok(save(s, "secret", given={"name": "pens", "token": MARK}))
    every = {"name": "x", "count": 2, "note": "n", "sizes": [1], "login": {"user": "me"},
             "file": os.path.abspath("orders.csv"), "dry_run": True}  # fmt: skip
    ok(save(s, "every", given=every))
    assert {p["name"]: p["asks_for"] for p in listed(s)} == {
        "whole": [], "login": ["password"], "secret": ["token"], "every": [],
    }  # fmt: skip
    assert not any(p["wrong"] for p in listed(s))
    # one that can't run now is no reason to list none: preset_show says why
    edit(home, "UPDATE presets SET operation = 'shop.gone' WHERE operation = 'shop.sign_in'")
    assert {p["name"]: p["asks_for"] for p in listed(s)}["login"] is None


def test_a_long_list_looks_no_longer_for_each_operation_than_a_short_one(s, monkeypatch):
    """Each preset's operation was found in a list of them all, made anew each time: 500 presets
    took 2 seconds."""
    lists = []
    made = Dispatcher.operations
    monkeypatch.setattr(Dispatcher, "operations", lambda self: lists.append(1) or made(self))
    counts = []
    for many in (1, 12):
        for at in range(many):
            ok(save(s, f"p{at}", if_exists="overwrite"))
        lists.clear()
        assert len(listed(s)) == many
        counts.append(len(lists))
    assert counts[0] == counts[1] <= 1


def test_a_value_the_operation_takes_no_longer_is_said_by_the_list_and_by_show(home, s):
    ok(save(s))
    ok(save(s, "whole", given={"name": "ink", "if_exists": "overwrite"}))
    changed = """UPDATE presets SET params_json = replace(params_json, 'overwrite', 'attic')"""
    edit(home, changed)
    assert {p["name"]: p["wrong"] for p in listed(s)} == {
        "pens": {}, "whole": {"if_exists": "attic"},
    }  # fmt: skip
    shown = s.dispatch("runs.preset_show", name="whole")
    assert ok(shown)["wrong"] == {"if_exists": "attic"} and shown.report["asks_for"] == []
    (warning,) = shown.warnings
    assert warning.code == "PRESET_VALUE_REFUSED"
    assert "`if_exists`" in warning.message and "`attic`" in warning.message
    assert "fail" in warning.hint and "runs preset_run whole --if-exists" in warning.hint
    # another value for one run is enough, as for any param
    assert err(run(s, "whole")).code == "INVALID_PARAMS"
    ok(run(s, "whole", params={"if_exists": "fail"}))


def test_the_list_says_when_each_last_ran_and_how_it_went(s):
    ok(save(s))
    ok(save(s, "never"))
    ok(save(s, "broken", "shop.broken"))

    def last() -> dict[str, tuple]:
        return {p["name"]: (p["last_run"], p["last_status"]) for p in listed(s)}

    assert last() == dict.fromkeys(("pens", "never", "broken"), (None, None))
    ok(run(s))
    second = ok(run(s, params={"count": 9}))[
        "new_run"
    ]  # with other params it is the preset's run too
    failed = run(s, "broken")
    assert err(failed).code == "SHOP_CLOSED"
    # neither the same call by hand nor a re-run is one of the preset's
    ok(s.dispatch("shop.order", name="pens"))
    ok(s.dispatch("runs.rerun", run_id=second))
    assert last() == {
        "pens": (second, "success"),
        "never": (None, None),
        "broken": (failed.report["new_run"], "failed"),
    }
    (at,) = [p["last_run_at"] for p in listed(s) if p["name"] == "pens"]
    assert at == show(s, second)["started_at"]


def test_a_list_with_none_makes_nothing(home, s, specs):
    s.close()
    with TenantCommands(specs=specs) as commands:
        ok(commands.dispatch("tenant.create", name="empty"))
    with Session("empty", specs=specs) as empty:
        assert listed(empty) == []


def test_show_gives_the_call_and_what_it_asks_for(s):
    ok(save(s, given={"name": "pens", "count": 3, "token": MARK}, description="Pens"))
    shown = ok(s.dispatch("runs.preset_show", name="pens"))
    assert (shown["operation"], shown["description"]) == ("shop.order", "Pens")
    given = {"name": "pens", "count": 3, "token": "<redacted>"}
    assert given.items() <= shown["params"].items()
    assert shown["params"]["note"] is None and "confirm" not in shown["params"]
    (asked,) = shown["asks_for"]
    assert asked["field"] == "token" and "never keeps" in asked["why"]


def test_what_would_be_kept_of_a_call_is_known_before_it_is_made(s):
    """A form's params, for the command that makes its call."""
    given = {"name": "pens", "count": 3, "token": MARK, "file": "orders.csv"}
    kept = ok(s.dispatch("runs.kept", operation="shop.order", params=given, to="copy"))
    assert kept["operation"] == "shop.order"
    assert {"name": "pens", "count": 3}.items() <= kept["params"].items()
    assert [each["field"] for each in kept["asks_for"]] == ["token", "file"]
    assert MARK not in json.dumps(kept) and SEEN == [] and runs(s, all=True) == []
    # a secret it needs is one to give, and any other param it needs is refused
    login = ok(s.dispatch("runs.kept", operation="shop.sign_in", params={"user": "me"}))
    assert [each["field"] for each in login["asks_for"]] == ["password"]
    assert err(s.dispatch("runs.kept", operation="shop.order")).code == "INVALID_PARAMS"
    assert err(s.dispatch("runs.kept", operation="shop.oder")).code == "UNKNOWN_OPERATION"


@pytest.mark.parametrize("given", [{}, {"name": "pens", "operation": "shop.look"},
                                   {"run_id": "@last-run", "name": "pens"}])  # fmt: skip
def test_what_is_kept_is_asked_of_one_thing(s, given):
    ok(save(s))
    e = err(s.dispatch("runs.kept", **given))
    assert e.code == "INVALID_PARAMS" and "one of" in e.message


def test_a_preset_whose_operation_is_gone_is_listed_and_shown_and_refused(home, s):
    ok(save(s))
    edit(home, "UPDATE presets SET operation = 'shop.gone'")
    assert listed(s)[0]["operation"] == "shop.gone"
    result = s.dispatch("runs.preset_show", name="pens")
    assert ok(result)["params"]["name"] == "pens"
    assert [w.code for w in result.warnings] == ["UNKNOWN_OPERATION"]
    e = err(run(s))
    assert e.code == "UNKNOWN_OPERATION" and "the preset `pens`" in e.message


# -- a save that stops on the way ------------------------------------------------------------------


def test_a_save_that_fails_leaves_a_name_that_the_next_one_completes(home, s):
    ok(save(s, "first"))  # makes the catalog
    trigger = "CREATE TRIGGER full BEFORE INSERT ON presets BEGIN SELECT RAISE(ABORT, 'x'); END"
    edit(home, trigger)
    e = err(save(s))
    assert "saving it again completes it" in e.hint
    edit(home, "DROP TRIGGER full")
    assert err(run(s)).code == "PRESET_NOT_FOUND"
    ok(save(s))
    ok(run(s))


def test_an_artifact_with_no_call_is_told_and_completed_by_a_save(home, s):
    ok(save(s))
    edit(home, "DELETE FROM presets")
    result = s.dispatch("runs.presets")
    assert ok(result)["presets"][0]["operation"] is None
    assert [w.code for w in result.warnings] == ["PRESET_NOT_FOUND"]
    e = err(run(s))
    assert e.code == "PRESET_NOT_FOUND" and "Save it again" in e.hint
    ok(save(s))
    ok(run(s))


# -- levels ----------------------------------------------------------------------------------------


@pytest.fixture
def of_personal(home, specs):
    """Save a preset at personal, in a personal session."""

    def make(name: str = "pens", **options) -> dict:
        with inline_session("personal", specs=specs) as personal:
            return ok(save(personal, name, **options))

    return make


def test_a_tenant_lists_personals_and_runs_none_until_it_has_a_copy(of_personal, home, specs):
    made = of_personal()
    with inline_session("personal", specs=specs) as personal:
        ok(run(personal))
        assert listed(personal)[0]["last_run"]
    SEEN.clear()
    with inline_session("acme", specs=specs) as s:
        ok(save(s, "mine"))
        assert [p["name"] for p in listed(s)] == ["mine", "personal:pens"]
        assert listed(s)[1]["last_run"] is None  # it ran, at personal, whose runs stay there
        assert listed(s)[1]["id"] == f"personal:{made['id']}"
        shown = ok(s.dispatch("runs.preset_show", name="personal:pens"))
        assert shown["params"]["name"] == "pens"
        e = err(run(s, "personal:pens"))
        assert (e.code, e.category) == ("PERSONAL_NOT_COPIED", ErrorCategory.PERMISSION)
        assert "Use here" in e.hint and "toft use personal:pens" in e.hint
        e = err(s.personal.dispatch("runs.preset_run", name="pens"))
        assert e.code == "PERSONAL_NOT_COPIED"
        e = err(save(s, "personal:new"))
        assert e.code == "PERSONAL_READ_ONLY"
        assert SEEN == []
        ok(s.dispatch("tenant.use_here", name="personal:pens"))  # the copy, and it runs
        ok(run(s))
        e = err(run(s, "personal:pesn"))
        assert "`personal:pens`" in e.hint


def test_personal_runs_its_own(of_personal, specs):
    of_personal()
    with inline_session("personal", specs=specs) as personal:
        assert [p["name"] for p in listed(personal)] == ["pens"]
        ok(run(personal))
        ok(run(personal, "personal:pens"))


def test_an_archived_tenant_runs_what_reads_and_changes_nothing(home, s, specs):
    ok(save(s, "order"))
    ok(save(s, "look", "shop.look"))
    s.close()
    with TenantCommands(specs=specs) as commands:
        ok(commands.dispatch("tenant.archive", name="acme"))
    with Session("acme", specs=specs) as archived:
        assert err(run(archived, "order")).code == "TENANT_ARCHIVED"
        ok(run(archived, "look"))
        assert err(save(archived, "new")).code == "TENANT_ARCHIVED"


def test_a_personal_catalog_of_an_older_toft_is_left_out_with_how_to_bring_it(
    of_personal, home, monkeypatch, specs
):
    of_personal()
    newer = (*runs_catalog.MIGRATIONS, "CREATE TABLE later (id TEXT) STRICT")
    with inline_session("acme", specs=specs) as s:
        ok(save(s, "mine"))
    monkeypatch.setattr(RunCatalog, "MIGRATIONS", newer)
    with inline_session("acme", specs=specs) as s:
        ok(save(s, "other"))
        result = s.dispatch("runs.presets")
        assert [p["name"] for p in ok(result)["presets"]] == ["mine", "other"]
        assert [w.code for w in result.warnings] == ["CATALOG_OUTDATED"]
        assert "toft --tenant personal runs presets" in result.warnings[0].hint


def test_a_preset_keeps_what_last_run_meant_when_it_was_saved(s):
    first = order(s)
    ok(save(s, "that", "shop.of_run", given={"run": "@last-run"}))
    order(s, name="ink")
    ok(run(s, "that"))
    assert SEEN[-1][1].run == first


@pytest.mark.parametrize("version", [5, 6])  # before a history found an operation's runs, and after
def test_a_history_of_an_older_toft_keeps_its_runs_and_says_when_its_presets_run(
    home, s, version, specs
):
    ok(save(s))
    order(s)
    before = [r["run_id"] for r in runs(s)]
    s.close()
    undone = ["DROP INDEX runs_of"]
    undone += ["DROP TRIGGER runs_touched_new", "DROP TRIGGER runs_touched_ended"]
    undone += ["DROP TABLE touched", "ALTER TABLE runs DROP COLUMN typed"]
    undone += ["DROP INDEX runs_of_preset", "ALTER TABLE runs DROP COLUMN preset"]
    undone += ["DROP INDEX runs_by_operation"] if version < 6 else []
    history = home / "tenants" / "acme" / "catalogs" / "runs.sqlite"
    with closing(sqlite3.connect(history)) as con:
        con.executescript(f"{'; '.join(undone)}; PRAGMA user_version = {version};")

    with inline_session("acme", specs=specs) as again:
        assert [r["run_id"] for r in runs(again)] == before
        assert listed(again)[0]["last_run"] is None
        made = ok(run(again))["new_run"]
        assert listed(again)[0]["last_run"] == made
    with closing(sqlite3.connect(history)) as con:
        assert con.execute("PRAGMA user_version").fetchone() == (10,)
        indexes = {name for (name,) in con.execute("SELECT name FROM pragma_index_list('runs')")}
        assert {"runs_by_operation", "runs_of_preset"} <= indexes


# -- what names a profile --------------------------------------------------------------------------


def test_a_preset_names_the_profile_its_call_is_given(s):
    ok(save(s, "test-erp", "vault.test", {"name": "erp"}))
    ok(save(s, "a-copy", "vault.copy", {"profile": "Erp"}))
    ok(save(s, "other", "vault.test", {"name": "erp-2"}))
    ok(save(s, "erp", "shop.order"))  # its own name is no profile's
    report = ok(s.read("runs.names_profile", profile="ERP"))
    assert report["named"] == [
        {"type": "preset", "name": "a-copy"},
        {"type": "preset", "name": "test-erp"},
    ]


def test_a_preset_whose_plugin_is_gone_may_name_what_it_was_given(s):
    """Which of its params is a profile, only its plugin knew."""
    ok(save(s, "gone", "shop.order", {"name": "Erp"}))
    ok(save(s, "far", "shop.order", {"name": "ink"}))  # it says the name nowhere
    ok(save(s, "kept", "vault.test", {"name": "erp"}))
    with Session("acme", specs=modules.MANAGING) as later:
        result = later.read("runs.names_profile", profile="erp")
        assert ok(result) == {"named": [{"type": "preset", "name": "kept"}], "total": 1}
        (warning,) = result.warnings
        assert warning.code == "NAMES_NOT_TOLD"
        assert warning.message.endswith("that may name the profile: preset gone")
        assert "toft runs preset_show NAME" in (warning.hint or "")


def test_a_preset_whose_save_did_not_finish_may_name_any(s, monkeypatch):
    ok(save(s, "half", "vault.test", {"name": "erp"}))
    monkeypatch.setattr(RunCatalog, "presets", lambda self: {})
    result = s.read("runs.names_profile", profile="erp")
    assert ok(result)["total"] == 0
    assert [w.message.rpartition(": ")[2] for w in result.warnings] == ["preset half"]
