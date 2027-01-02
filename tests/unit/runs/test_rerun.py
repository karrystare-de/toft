"""`toft runs rerun RUN_ID` (`runs.rerun`): the call a run made, made again as a run of its own.
It gives that call what history kept of its params, asks for what history dropped and for what
the operation asks first, and refuses what would be another call than the first."""

from __future__ import annotations

import itertools
import json
import sqlite3
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from toft.contracts import ErrorCategory
from toft.dispatch import ModuleSpec, ended_run
from toft.runs import again
from toft.runs.catalog import RunHistory
from toft.session import Session, TenantCommands
from toft.testing import MemorySecrets, ctrl_c_at
from toft.vault.configs import VaultConfig

from .conftest import catalog_bytes, err, ok, runs, show
from .shop import CALLERS, HANDLERS, SEEN, SHOP, OrderParams

MARK = "hunter2-marker"  # in each secret and each bound value: it must be nowhere


@pytest.fixture
def specs(specs) -> tuple[ModuleSpec, ...]:
    SEEN.clear()
    return (*specs, SHOP)


def order(s, operation: str = "shop.order", **given) -> str:
    """The run of a call with these params."""
    result = s.dispatch(operation, **{"name": "pens", **given})
    assert result.run_id
    return result.run_id


def rerun(s, run_id: str, **given):
    return s.dispatch("runs.rerun", run_id=run_id, **given)


def edit(home: Path, sql: str, *values) -> None:
    """Change the tenant's runs catalog, as an older toft or another one left it."""
    with closing(sqlite3.connect(home / "tenants/acme/catalogs/runs.sqlite")) as con:
        con.execute(sql, values)
        con.commit()


# -- the same call, a run of its own ---------------------------------------------------------------


def test_ctrl_c_once_its_call_had_ended_says_so_and_what_it_gave(s, monkeypatch, capsys):
    """Whoever pressed would else make it again, and have its rows twice."""
    first, ended, real = order(s), [], RunHistory.finished

    def finished(self, *args, **kwargs):
        real(self, *args, **kwargs)
        ended.append(True)

    monkeypatch.setattr(RunHistory, "finished", finished)
    for step in itertools.count():
        ended.clear()
        steps, stops = itertools.count(), []

        def at(steps=steps, step=step) -> bool:  # in the call itself and what makes it
            code = sys._getframe(1).f_locals["code"]
            parts = ("dispatcher", "_history", "_frames", "_cursors", "_results", "again")
            within = Path(code.co_filename).stem in parts
            return bool(ended) and within and next(steps) == step

        with ctrl_c_at(at) as got:
            try:
                rerun(s, first)
            except KeyboardInterrupt as stop:
                stops.append(stop)
                raise
        if not got.pressed:
            break
        newest, said = runs(s)[0], capsys.readouterr().err
        assert newest["status"] == "success", got.pressed
        assert "toft: shop.order had ended (success) before it was stopped" in said, got.pressed
        done = ended_run(stops[0], "runs.rerun")
        assert (done.operation, done.run_id) == ("shop.order", newest["run_id"])
        assert ended_run(stops[0], "shop.order") is None  # nobody called that
    assert step > 10


def test_it_makes_the_same_call_as_a_new_run_that_names_the_first(s):
    first = order(s, count=3, note="blue", sizes=[1, 2], login={"user": "me"})
    report = ok(rerun(s, first))
    assert report["rerun_of"] == first and report["ran"] == "shop.order"
    assert report["ordered"] == "pens"  # and what the call itself reports
    assert SEEN[0] == SEEN[1]
    again_, before = runs(s)
    assert (again_["run_id"], before["run_id"]) == (report["new_run"], first)
    assert again_["operation"] == "shop.order" and again_["children"] == 0
    shown = show(s, report["new_run"])
    assert shown["rerun_of"] == first and shown["parent_run_id"] is None
    assert shown["params"] == show(s, first)["params"]
    assert show(s, first)["rerun_of"] is None


def test_last_run_names_the_run_to_make_again_and_then_the_new_one(s):
    first = order(s)
    second = ok(rerun(s, "@last-run"))
    third = ok(rerun(s, "@last-run"))
    assert second["rerun_of"] == first
    assert third["rerun_of"] == second["new_run"]  # a re-run is a run like any other
    assert [r["operation"] for r in runs(s)] == ["shop.order"] * 3


def test_the_start_of_an_id_names_a_run(s):
    first = order(s)
    assert ok(rerun(s, first[:20].lower()))["rerun_of"] == first


def test_a_run_whose_params_say_last_run_means_the_one_it_meant_then(s):
    first = order(s)
    of = s.dispatch("shop.of_run", run="@last-run")
    order(s, name="ink")
    ok(rerun(s, of.run_id))
    assert SEEN[-1][1].run == first


def test_what_the_call_ends_as_is_what_the_re_run_ends_as(s):
    failed = rerun(s, order(s, "shop.broken", token=MARK), params={"token": MARK})
    (error,) = failed.errors
    assert (failed.status, error.code) == ("failed", "SHOP_CLOSED")
    assert failed.report["rerun_of"] and failed.report["new_run"] == runs(s)[0]["run_id"]
    assert show(s, failed.report["new_run"])["status"] == "failed"
    partly = rerun(s, order(s, "shop.partly"))
    assert partly.status == "partial" and [w.code for w in partly.warnings] == ["SOLD_OUT"]


def test_a_dry_run_is_a_dry_run_again(s):
    ok(rerun(s, order(s, dry_run=True)))
    assert SEEN[-1][1].dry_run is True


def test_the_rows_of_a_call_come_back_as_the_calls_own_do(s):
    first = order(s, "shop.rows")
    result = rerun(s, first)
    assert result.value.to_pydict() == {"id": [1, 2]}
    shown = s.runs.rerun(first)
    assert shown["rerun_of"] == first and "id" in repr(shown)


def test_the_facade_takes_the_params_to_change_by_name(s):
    first = order(s, count=3)
    for call in (
        lambda: s.runs.rerun(first, name="ink", note="new"),
        lambda: s.runs.rerun(run_id=first, name="ink", note="new"),  # as any operation is called
        lambda: s.runs.rerun(first, params={"name": "ink"}, note="new"),
    ):
        call()
        p = SEEN.pop()[1]
        assert (p.name, p.count, p.note) == ("ink", 3, "new")
    look = s.dispatch("shop.of_run", run=first).run_id
    s.runs.rerun(look, run="01J")  # the call's own param
    assert SEEN[-1][1].run == "01J"
    SEEN.clear()
    for wrong in (
        lambda: s.runs.rerun(name="ink"),
        lambda: s.runs.rerun(first, "ink"),
        lambda: s.runs.rerun(first, params={"note": "a"}, note="b"),
    ):
        with pytest.raises(TypeError):
            wrong()
    assert SEEN == []


def test_a_dry_run_made_again_says_that_it_is_one(s):
    dry = order(s, dry_run=True)
    assert ok(rerun(s, dry))["dry_run"] is True
    assert "dry_run" not in ok(rerun(s, dry, params={"dry_run": False}))


# -- which run -------------------------------------------------------------------------------------


def test_an_unknown_run_is_refused(s):
    e = err(rerun(s, "01MAENN4PR486KWMXGZ5NGHNR0"))
    assert (e.code, e.category) == ("RUN_NOT_FOUND", ErrorCategory.NOT_FOUND)


def test_with_no_run_yet_last_run_says_so(s):
    assert err(rerun(s, "@last-run")).code == "NO_RUNS"


def test_a_run_that_still_runs_is_refused(s, running_job):
    e = err(rerun(s, running_job.run_id))
    assert (e.code, e.category) == ("RUN_STILL_RUNNING", ErrorCategory.CONFLICT)
    assert "Wait" in e.hint and f"toft runs cancel {running_job.run_id}" in e.hint


def test_an_interrupted_run_is_made_again(home, s):
    first = order(s)
    edit(home, "UPDATE runs SET status = 'running', pid = 999999 WHERE id = ?", first)
    assert ok(rerun(s, first))["rerun_of"] == first


# -- what history dropped --------------------------------------------------------------------------

DROPPED = {
    "token": MARK,
    "binds": {"id": MARK},
    "tags": [f"{MARK}-1", "b"],
    "settings": {"host": MARK},
    "login": {"user": "me", "password": MARK},
    "note": f"password={MARK}",
    "file": "in/orders.csv",
}


@pytest.mark.parametrize("name", DROPPED)
def test_a_dropped_param_is_asked_for_by_its_name(s, name):
    first = order(s, **{name: DROPPED[name]})
    SEEN.clear()
    e = err(rerun(s, first))
    assert (e.code, e.category) == ("MISSING_PARAMS", ErrorCategory.INVALID_INPUT)
    assert f"`{name}`" in e.message and "params" in e.hint
    assert MARK not in f"{e.message}{e.hint}" and SEEN == []
    ok(rerun(s, first, params={name: DROPPED[name]}))
    assert SEEN[-1][1] == SEEN[-1][1].__class__(**vars(SEEN[-1][1]))
    given = getattr(SEEN[-1][1], name)
    assert given is not None and "redacted" not in repr(vars(SEEN[-1][1]))


def test_every_dropped_param_is_named_at_once(s):
    e = err(rerun(s, order(s, **DROPPED), params={"token": MARK}))
    assert all(f"`{name}`" in e.message for name in DROPPED if name != "token")
    assert "`token`" not in e.message and "`count`" not in e.message


def test_a_secret_the_operation_needs_is_asked_for(s):
    first = s.dispatch("shop.sign_in", user="me", password=MARK).run_id
    assert "`password`" in err(rerun(s, first)).message
    ok(rerun(s, first, params={"password": MARK}))


def test_what_was_not_given_is_not_asked_for(s):
    first = order(s, token=None, binds={}, tags=[], settings={})
    ok(rerun(s, first))


def test_a_param_given_again_may_be_nothing(s):
    first = order(s, token=MARK, binds={"id": MARK})
    ok(rerun(s, first, params={"token": None, "binds": {}}))
    assert SEEN[-1][1].token is None


def test_a_text_the_scrub_changed_is_not_run_as_it_was_kept(s):
    first = order(s, note=f"select * from t where id = '{MARK}'", binds={"id": MARK})
    e = err(rerun(s, first, params={"binds": {"id": MARK}}))
    assert "`note`" in e.message and MARK not in e.message
    e = err(rerun(s, first, params={"binds": {"id": MARK}, "note": "id = <redacted>"}))
    assert e.code == "MISSING_PARAMS" and "`note`" in e.message  # its mark is no value


def test_a_param_that_was_too_long_to_keep(home, s):
    first = order(s, note="x" * 70_000)
    e = err(rerun(s, first))
    assert e.code == "PARAMS_NOT_KEPT" and "too long" in e.message


def test_no_secret_and_no_bound_value_is_stored_or_said(home, s, capsys):
    first = order(s, "shop.broken", **DROPPED)
    said = [err(rerun(s, first, params={**DROPPED, "count": MARK}))]
    said += rerun(s, first, params=DROPPED).errors
    said += [err(rerun(s, first, params={**DROPPED, MARK: 1}))]
    shown = json.dumps([[e.message, e.hint] for e in said[:-1]])
    assert MARK not in shown.replace(f"`{MARK}`", "")
    assert MARK.encode() not in catalog_bytes(home)
    for path in home.rglob("*"):
        if path.is_file() and path.suffix != ".lock":
            assert MARK.encode() not in path.read_bytes(), path
    assert MARK not in "".join(capsys.readouterr())


# -- params of its own -----------------------------------------------------------------------------


def test_a_param_given_replaces_the_one_that_was_kept(s):
    ok(rerun(s, order(s, count=3), params={"count": 4, "sizes": [9]}))
    assert (SEEN[-1][1].count, SEEN[-1][1].sizes, SEEN[-1][1].name) == (4, (9,), "pens")


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ({"count": "four"}, "`count`"),
        ({"cuont": 4}, "Did you mean `count`?"),
        ({"inner": "x"}, "`inner` is internal"),
    ],
)
def test_a_param_it_does_not_take_is_refused_before_anything_runs(s, given, says):
    first = order(s)
    SEEN.clear()
    e = err(rerun(s, first, params=given))
    assert e.code == "INVALID_PARAMS" and says in f"{e.message} {e.hint}"
    assert SEEN == [] and len(runs(s)) == 1


def test_a_shortcut_word_among_them_means_what_it_does_now(s):
    of = s.dispatch("shop.of_run", run="x")
    last = order(s)
    ok(rerun(s, of.run_id, params={"run": "@last-run"}))
    assert SEEN[-1][1].run == last


# -- another call than the first -------------------------------------------------------------------


def test_a_child_run_is_made_again_by_its_parent(s):
    basket = order(s, "shop.basket")
    for child in show(s, basket)["children"]:
        e = err(rerun(s, child["run_id"]))
        assert e.code == "RERUN_REFUSED" and "part of" in e.message
        assert f"toft runs rerun {basket}" in e.hint


def test_rows_given_to_a_call_are_kept_nowhere(s):
    result = s.dispatch("shop.load", value=object(), name="pens")
    e = err(rerun(s, result.run_id))
    assert e.code == "VALUE_REQUIRED" and "s.shop.load(value=table)" in e.hint


def test_a_cursor_is_opened_by_who_reads_it(home, s):
    first = order(s)
    edit(home, "UPDATE runs SET operation = 'shop.batches' WHERE id = ?", first)
    e = err(rerun(s, first))
    assert e.code == "RERUN_REFUSED" and "cursor" in e.message and "s.shop.batches" in e.hint


def test_an_operation_no_person_calls_is_not_made_again(home, s):
    first = order(s)
    edit(home, "UPDATE runs SET operation = 'shop.hidden' WHERE id = ?", first)
    assert err(rerun(s, first)).code == "RERUN_REFUSED"


def test_an_operation_that_is_gone_is_named_with_the_closest(home, s):
    first = order(s)
    edit(home, "UPDATE runs SET operation = 'shop.ordr' WHERE id = ?", first)
    e = err(rerun(s, first))
    assert e.code == "UNKNOWN_OPERATION" and "shop.ordr" in e.message and first in e.message
    assert "shop.order" in e.hint


def test_a_param_the_operation_lost_is_named(home, s):
    first = order(s)
    kept = json.dumps({"name": "pens", "colour": f"x{MARK}"})
    edit(home, "UPDATE runs SET params_json = ? WHERE id = ?", kept, first)
    e = err(rerun(s, first))
    assert e.code == "PARAMS_CHANGED" and "`colour`" in e.message and MARK not in e.message


def test_a_text_that_reads_like_a_count_is_asked_for(s):
    """Of a field that history keeps whole, `<0 not recorded>` may be the very text: it is no
    empty one."""
    first = order(s, note="<0 not recorded>")
    e = err(rerun(s, first))
    assert e.code == "MISSING_PARAMS" and "`note`" in e.message
    ok(rerun(s, first, params={"note": "x"}))
    assert SEEN[-1][1].note == "x"


def test_a_date_that_comes_back_as_text_is_told(s):
    """JSON has no type for it, and nobody knows it from a text the owner gave."""
    day = date(2026, 1, 2)
    first = s.dispatch("shop.any", data={"when": day, "n": 1}).run_id
    done = rerun(s, first)
    assert ok(done) and SEEN[-1][1].data == {"when": "2026-01-02", "n": 1}
    (told,) = done.warnings
    assert told.code == "PARAM_AS_TEXT" and "`data`" in told.message and told.hint
    assert "2026" not in told.message.replace(first, "")  # an id may hold it
    done = rerun(s, first, params={"data": {"when": day}})
    assert SEEN[-1][1].data == {"when": day} and done.warnings == ()
    text = s.dispatch("shop.any", data={"when": "2026-01-02"}).run_id
    assert rerun(s, text).warnings == ()


def test_a_param_the_operation_gained_is_told(home, s):
    first = order(s)
    params = show(s, first)["params"]
    del params["count"], params["name"]
    edit(home, "UPDATE runs SET params_json = ? WHERE id = ?", json.dumps(params), first)
    e = err(rerun(s, first))
    assert e.code == "MISSING_PARAMS" and "`name`" in e.message
    result = rerun(s, first, params={"name": "ink"})
    ok(result)
    (warning,) = result.warnings
    assert warning.code == "PARAMS_ADDED" and "`count`" in warning.message


def test_a_param_that_no_longer_fits_is_the_operations_own_refusal(home, s):
    first = order(s)
    params = show(s, first)["params"] | {"if_exists": "replace"}
    edit(home, "UPDATE runs SET params_json = ? WHERE id = ?", json.dumps(params), first)
    e = err(rerun(s, first))
    assert e.code == "INVALID_PARAMS" and "`if_exists`" in e.message
    ok(rerun(s, first, params={"if_exists": "fail"}))


def test_a_run_in_another_environment_is_made_again_there(home, s, specs):
    first = order(s)
    s.close()
    with Session("acme", environment="prod", specs=specs) as prod:
        e = err(rerun(prod, first))
        assert e.code == "RERUN_REFUSED" and "environment" in e.message and "prod" in e.message
        there = order(prod)
    with Session("acme", specs=specs) as plain:
        e = err(rerun(plain, there))
        assert "--environment prod" in e.hint


def test_a_run_at_personal_is_not_made_again_in_the_tenant(s):
    first = s.personal.dispatch("shop.look", name="pens").run_id
    e = err(rerun(s, first))
    assert e.code == "RERUN_REFUSED" and "personal" in e.message
    assert "s.personal.shop.look" in e.hint


# -- its tier, and what it asks first --------------------------------------------------------------


def test_it_carries_its_operations_own_tier(home, s, specs):
    first, look = order(s), order(s, "shop.look")
    s.close()
    with TenantCommands(specs=specs) as commands:
        ok(commands.dispatch("tenant.archive", name="acme"))
    with Session("acme", specs=specs) as archived:
        SEEN.clear()
        e = err(rerun(archived, first))
        assert e.code == "TENANT_ARCHIVED" and "shop.order" in e.message and SEEN == []
        ok(rerun(archived, look))


@pytest.mark.parametrize(
    ("operation", "given", "says"),
    [
        ("shop.wipe", {}, "Every order is deleted."),
        ("shop.order", {"if_exists": "overwrite"}, "The order that is there is replaced."),
    ],
)
def test_off_a_terminal_what_it_asks_first_is_refused_until_it_is_confirmed(
    s, operation, given, says
):
    first = order(s, operation, **given)
    SEEN.clear()
    e = err(rerun(s, first))
    assert (e.code, e.category) == ("CONFIRM_REQUIRED", ErrorCategory.PERMISSION)
    assert says in e.message and "confirm=True" in e.hint and SEEN == []
    ok(rerun(s, first, confirm=True))
    assert len(SEEN) == 1


def test_a_param_given_again_is_asked_about_as_a_kept_one_is(s):
    first = order(s)
    assert err(rerun(s, first, params={"if_exists": "overwrite"})).code == "CONFIRM_REQUIRED"
    wipe = order(s, "shop.wipe")
    ok(rerun(s, wipe, params={"dry_run": True}))  # it deletes nothing


@pytest.mark.parametrize(
    ("answer", "runs_it"), [("y", True), ("yes", True), ("", False), ("n", False)]
)
def test_a_terminal_is_asked(s, monkeypatch, capsys, answer, runs_it):
    first = order(s, "shop.wipe")
    SEEN.clear()
    monkeypatch.setattr(again, "interactive", lambda: True)
    monkeypatch.setattr(again, "ask", lambda question: print(question) or answer + "\n")
    result = rerun(s, first)
    out = "".join(capsys.readouterr())
    assert "Every order is deleted." in out and "shop.wipe" in out
    assert bool(SEEN) is runs_it is result.ok
    if not runs_it:
        assert err(result).code == "NOT_CONFIRMED"


def test_a_confirmation_of_the_first_call_is_not_one_of_the_second(s):
    first = order(s, confirm=True)
    ok(rerun(s, first))
    assert SEEN[-1][1].confirm is False
    ok(rerun(s, first, confirm=True))
    assert SEEN[-1][1].confirm is True


def test_the_words_a_tool_was_given_are_given_again(s):
    first = order(s, "shop.tool", args=("push", "--force"))
    ok(rerun(s, first, confirm=True))
    assert SEEN[-1][1].args == ("push", "--force")


# -- whose call it is ------------------------------------------------------------------------------


def test_the_owners_re_run_is_the_owners_call(s):
    first = order(s)
    new = ok(rerun(s, first))["new_run"]
    assert CALLERS[-2:] == [None, None] and show(s, new)["caller"] is None


def test_a_re_run_a_plugin_asks_for_is_the_plugins_call(s):
    first = order(s)
    asked = s.dispatch("shop.repeat", run=first)
    new = ok(asked)["new_run"]
    assert CALLERS[-1] == "shop" and show(s, new)["caller"] == "shop"
    assert show(s, new)["parent_run_id"] == asked.run_id
    SEEN.clear()
    assert err(s.dispatch("shop.repeat", run=first, as_owner=True)).code == "RUNS_MODULE_ONLY"
    assert SEEN == []


def test_a_change_of_an_artifact_made_again_can_be_undone(s):
    made = s.dispatch("storage.create", scope="raw", kind="folder").artifacts[0]
    tagged = s.dispatch("artifacts.tag", id=made, tags=["blue"])
    report = ok(rerun(s, tagged.run_id, params={"tags": ["red"]}))
    assert report["undo"] == report["new_run"]
    ok(s.dispatch("artifacts.undo", run_id=report["undo"]))
    assert ok(s.dispatch("artifacts.get", id=made))["tags"] == ["blue"]


def test_a_link_made_again_is_the_owners(s):
    one, two, three = (
        s.dispatch("storage.create", scope=scope, kind="folder").artifacts[0]
        for scope in ("one", "two", "three")
    )
    first = s.dispatch("artifacts.link", source=one, type="references", target=two)
    ok(rerun(s, first.run_id, params={"target": three}))
    links = s.dispatch("artifacts.related", id=one).to_dict()["report"]
    assert json.dumps(links).count('"written_by": "owner"') == 2


def test_a_file_of_the_owners_goes_to_the_trash_again(home, s):
    ok(s.dispatch("storage.create", scope="raw", kind="folder"))
    file = home / "tenants/acme/files/raw/a.txt"
    file.write_text("one", encoding="utf-8")
    first = s.dispatch("storage.trash", scope="raw", path="a.txt")
    assert first.ok and not file.exists()
    file.write_text("two", encoding="utf-8")
    ok(rerun(s, first.run_id, confirm=True))
    assert not file.exists()


def test_what_the_owner_is_refused_is_refused_again(home, specs):
    """An export with no file to write gives its bytes to a module alone."""
    configs = {"vault": VaultConfig(secret_store=MemorySecrets())}
    with Session("acme", configs=configs, opened_by="script", specs=specs) as s:
        given = {"passphrase": "correct horse battery staple 1"}
        first = s.dispatch("vault.export", **given)
        assert err(first).code == "EXPORT_PATH_REQUIRED"
        again_ = rerun(s, first.run_id, params=given)
        assert err(again_).code == "EXPORT_PATH_REQUIRED" and again_.value is None


def test_a_value_the_operation_does_not_give_is_not_given(s):
    ok(s.dispatch("storage.create", scope="raw", kind="folder"))
    first = s.dispatch("storage.path", scope="raw")
    assert first.value is not None  # for a module; no facade and no command gives it
    assert rerun(s, first.run_id).value is None


def test_one_that_needs_a_terminal_is_made_again_from_one(s):
    """Whether there is a terminal is its own to say; only the console never runs it."""
    first = s.dispatch("shop.edit", name="pens").run_id
    assert ok(rerun(s, first))["ran"] == "shop.edit" and len(SEEN) == 2


def test_every_operation_of_the_shop_is_tried_here():
    """An operation without a case above would be one nobody looked at."""
    tried = Path(__file__).read_text(encoding="utf-8")
    assert all(f'"{h.name}"' in tried or f"'{h.name}'" in tried for h in HANDLERS)
    assert OrderParams.__dataclass_fields__.keys() >= DROPPED.keys()


def test_its_new_run_is_the_sessions_as_any_run_is(home, specs):
    with Session("acme", opened_by="console", specs=specs) as s:
        first = order(s)
        new = show(s, ok(rerun(s, first))["new_run"])
        assert (new["session_id"], new["opened_by"]) == (s.token, "console")
