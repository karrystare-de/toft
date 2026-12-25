"""Screen 32's server part (ticket 94, criteria 3 to 5): every tenant with its dates and how many
promote words it has, made, archived and brought back from the page; and a level's own word list,
which is in no answer but that level's."""

from __future__ import annotations

import json
import os
import re
import shlex
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from toft.core.processes import ProcessIdentity
from toft.core.tenant import TenantColour, TenantContext, toft_home
from toft.dispatch.jobs import STOP_FILE
from toft.session import Session, TenantCommands
from toft.sessions.catalog import SessionsCatalog

from ..conftest import job_record
from ..tenants.test_history import WORD, holding, operations, outside_the_list, runs
from .conftest import START_S, make_tenants, over_own_sessions
from .test_levels import until

ALL = "/api/tenants"
ACME, BETA, PERSONAL = (f"/api/levels/{level}" for level in ("acme", "beta", "personal"))


def said(reply, status: int = 200):
    assert reply.status == status, reply.text
    return reply.json()


def refused(reply, status: int, code: str):
    assert (reply.status, reply.error["code"]) == (status, code), reply.text
    return reply.error


def status_of(browser, name: str) -> str:
    return next(t["status"] for t in said(browser.get(ALL))["tenants"] if t["name"] == name)


def words(browser, level: str = ACME) -> list[str]:
    return said(browser.get(f"{level}/settings"))["promote_words"]


# -- the list --------------------------------------------------------------------------------------


def test_the_list_has_every_tenant_and_personal_with_dates_and_counts(real):
    said(real.post(f"{ACME}/settings/words", {"words": ["Contoso", "ORA7"], "base": 0}))
    said(real.post(f"{ALL}/beta/archive"))
    personal, acme, beta = said(real.get(ALL))["tenants"]
    assert set(acme) == {
        "name", "display_name", "number", "colour", "status", "created_at", "archived_at",
        "personal", "word_count",
    }  # fmt: skip
    assert [(t["number"], t["colour"]) for t in (personal, acme, beta)] == [
        (1, None), (2, "blue"), (3, "brown"),
    ]  # fmt: skip
    assert (personal["name"], personal["personal"], personal["word_count"]) == ("personal", True, 0)
    assert (acme["name"], acme["status"], acme["archived_at"]) == ("acme", "active", None)
    assert acme["word_count"] == 2 and acme["created_at"].endswith("+00:00")
    assert beta["status"] == "archived" and beta["archived_at"] >= beta["created_at"]


def test_a_home_with_no_tenant_has_an_empty_list_and_stays_unmade():
    with over_own_sessions() as browser:
        assert said(browser.get(ALL))["tenants"] == []
        assert not toft_home().exists()
        said(browser.post(ALL, {"name": "acme"}))
        assert [t["name"] for t in said(browser.get(ALL))["tenants"]] == ["personal", "acme"]


def test_the_list_says_what_the_next_tenant_gets_and_so_it_does(monkeypatch):
    with over_own_sessions() as browser:

        def coming():
            return said(browser.get(ALL))["next"]

        assert coming() == {"number": 2, "colour": "blue"}  # before there is any, too
        for name in ("acme", "beta", "cobalt"):
            expected = coming()
            made = said(browser.post(ALL, {"name": name}))
            assert {key: made[key] for key in expected} == expected
            said(browser.post(f"{ALL}/{name}/archive"))  # it keeps both
        assert coming() == {"number": 5, "colour": "pink"}
        with monkeypatch.context() as held:  # one that may not see the others is not told of them
            held.setenv("TOFT_TENANT", "acme")
            assert coming() is None


def test_loading_the_screen_records_no_run_in_any_level(real):
    for address in (ALL, "/api/start", *(f"{level}/settings" for level in (ACME, BETA, PERSONAL))):
        said(real.get(address))
        said(real.get(address))
    assert [runs(level) for level in ("personal", "acme", "beta")] == [[], [], []]


def test_what_is_about_the_tenants_is_asked_of_no_level_and_the_other_way_round(real):
    for address in (
        f"{ACME}/tenants",
        "/api/settings",
        "/api/runs",
        "/api/levels",
        "/api/tenants/",
    ):
        refused(real.get(address), 404, "NOT_FOUND")
    refused(real.get(f"{ALL}/acme/archive"), 405, "METHOD_NOT_ALLOWED")
    refused(real.post(ALL, {"name": "gamma", "root": "C:/"}), 400, "INVALID_REQUEST")
    refused(
        real.post(f"{ACME}/settings/words", {"name": "beta", "words": []}), 400, "INVALID_REQUEST"
    )
    assert [t["name"] for t in said(real.get(ALL))["tenants"]] == ["personal", "acme", "beta"]


# -- a new tenant ----------------------------------------------------------------------------------


def test_a_tenant_made_on_the_page_is_there_at_once_and_its_history_begins_with_it(real):
    made = said(real.post(ALL, {"name": "gamma", "display_name": "Gamma, & <Sons>"}))
    assert (made["name"], made["display_name"]) == ("gamma", "Gamma, & <Sons>")
    assert "gamma" in [level["name"] for level in said(real.get("/api/start"))["levels"]]
    assert said(real.get("/api/levels/gamma/runs"))["runs"][0]["operation"] == "tenant.create"
    (run,) = runs("gamma")
    assert (run["operation"], run["opened_by"]) == ("tenant.create", "console")
    assert run["run_id"] == made["run_id"] and "root" not in made
    assert [runs(level) for level in ("personal", "acme", "beta")] == [[], [], []]


def test_the_form_is_copied_as_the_command_that_makes_the_same_tenant(real):
    def command(**given: str) -> str:
        address = f"{ALL}/command?{urllib.parse.urlencode(given)}"
        return said(real.get(address))["command"]

    assert command() == "toft tenant create <name>"
    assert command(name="gamma", display_name="") == "toft tenant create gamma"
    line = command(name="gamma", display_name="Gamma Sons")
    assert shlex.split(line) == [
        "toft", "tenant", "create", "--display-name", "Gamma Sons", "gamma",
    ]  # fmt: skip
    assert [t["name"] for t in said(real.get(ALL))["tenants"]] == ["personal", "acme", "beta"]


@pytest.mark.parametrize("display_name", ["none", "null", "[]", "2024", "@last", "-"])
def test_a_display_name_is_kept_just_as_it_was_typed(real, display_name):
    assert (
        said(real.post(ALL, {"name": "gamma", "display_name": display_name}))["display_name"]
        == display_name
    )


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("", "INVALID_NAME"),
        (" gamma", "INVALID_NAME"),
        ("gamma\n", "INVALID_NAME"),
        ("Gamma", "INVALID_NAME"),
        ("../gamma", "INVALID_NAME"),
        ("..", "INVALID_NAME"),
        ("gam/ma", "INVALID_NAME"),
        ("C:gamma", "INVALID_NAME"),
        ("gam\u0000ma", "INVALID_NAME"),
        ("g\u00e4mma", "INVALID_NAME"),
        ("con", "INVALID_NAME"),
        ("g" * 300, "INVALID_NAME"),
        ("--help", "INVALID_NAME"),
        ("personal", "TENANT_NAME_RESERVED"),
        ("acme", "TENANT_EXISTS"),
        (None, "INVALID_PARAMS"),
        (["gamma"], "INVALID_PARAMS"),
        (7, "INVALID_PARAMS"),
    ],
)
def test_a_name_the_rules_refuse_is_refused_from_the_page_too_and_makes_nothing(real, name, code):
    before = sorted(p for p in toft_home().rglob("*") if p.is_dir())
    reply = real.post(ALL, {"name": name, "display_name": WORD})
    assert reply.error["code"] == code and reply.error["hint"], reply.text
    assert sorted(p for p in toft_home().rglob("*") if p.is_dir()) == before
    assert [t["name"] for t in said(real.get(ALL))["tenants"]] == ["personal", "acme", "beta"]
    assert holding(toft_home(), WORD) == []


# -- a colour --------------------------------------------------------------------------------------


def test_a_colour_that_is_picked_is_on_every_page_at_once_and_the_other_tenant_has_the_old_one(
    real,
):
    said(real.post(f"{ALL}/beta/archive"))
    changed = said(real.post(f"{ALL}/acme/colour", {"colour": "brown"}))
    assert (changed["name"], changed["colour"], changed["was"]) == ("acme", "brown", "blue")
    assert (changed["swapped_with"], changed["changed"]) == ("beta", True)
    levels = said(real.get("/api/start"))["levels"]
    assert [(level["name"], level["number"], level["colour"]) for level in levels] == [
        ("personal", 1, None), ("acme", 2, "brown"), ("beta", 3, "blue"),
    ]  # fmt: skip
    assert levels[2]["archived_at"] and not levels[1]["archived_at"]
    (run,) = runs("acme")
    assert run["operation"] == "tenant.set_colour" and "beta" not in json.dumps(run)
    assert [o for o in operations("beta") if "colour" in o] == []


def test_the_page_draws_the_colours_that_toft_gives_in_the_same_order():
    """It offers those of its own list, and the first of either is a new tenant's. That the styles
    have each is held by console/tests/contrast.test.ts."""
    tones = (Path(__file__).parents[3] / "console/src/tones.ts").read_text("utf-8")
    drawn = tones.split("export const TONES = {")[1].split("}")[0]
    assert re.findall(r"(\w+): '#[0-9a-f]{6}'", drawn) == [*TenantColour]


def test_a_colour_there_is_not_or_for_personal_is_refused(real):
    refused(real.post(f"{ALL}/acme/colour", {"colour": "gold"}), 400, "INVALID_PARAMS")
    refused(real.post(f"{ALL}/acme/colour", {}), 400, "INVALID_PARAMS")
    refused(real.post(f"{ALL}/acme/colour", {"colour": "teal", "to": 1}), 400, "INVALID_REQUEST")
    refused(real.post(f"{ALL}/personal/colour", {"colour": "teal"}), 422, "PERSONAL_HAS_ITS_COLOUR")
    refused(real.post(f"{ALL}/nobody/colour", {"colour": "teal"}), 404, "TENANT_NOT_FOUND")
    assert [t["colour"] for t in said(real.get(ALL))["tenants"]] == [None, "blue", "brown"]


# -- archived, and brought back --------------------------------------------------------------------


VIEW = {"name": "sales", "filter": {"text": "sales"}}


def test_a_level_that_is_archived_takes_no_change_from_then_on_until_it_is_brought_back(real):
    """Its session was open: it would go on as the tenant was when it opened."""
    said(real.post(f"{ACME}/settings/words", {"words": ["Contoso"], "base": 0}))
    said(real.post(f"{ACME}/views/save", VIEW))
    assert said(real.post(f"{ALL}/acme/archive"))["status"] == "archived"
    refused(real.post(f"{ACME}/settings/words", {"words": [], "base": 1}), 403, "TENANT_ARCHIVED")
    refused(real.post(f"{ACME}/views/save", VIEW), 403, "TENANT_ARCHIVED")
    assert words(real) == ["Contoso"]  # it can be read
    assert said(real.post(f"{ALL}/acme/unarchive"))["status"] == "active"
    said(real.post(f"{ACME}/settings/words", {"words": [], "base": 1}))
    said(real.post(f"{ACME}/views/save", VIEW))
    done = operations("acme")
    assert [o for o in done if "archive" in o] == ["tenant.archive", "tenant.unarchive"]


def test_one_archived_in_a_terminal_is_seen_by_the_page_that_is_open(real):
    said(real.post(f"{ACME}/views/save", VIEW))
    with TenantCommands() as terminal:
        terminal.dispatch("tenant.archive", name="acme").raise_for_error()
    said(real.get("/api/start"))  # every page asks it now and again
    refused(real.post(f"{ACME}/views/save", VIEW), 403, "TENANT_ARCHIVED")
    assert said(real.get(f"{BETA}/settings"))["status"] == "active"


def test_the_run_of_a_tenant_command_says_where_it_is_made_again(real):
    """It stands in its tenant's history, and no session of the tenant makes it."""
    run_id = said(real.post(f"{ALL}/acme/archive"))["run_id"]
    shown = said(real.get(f"{ACME}/runs/{run_id}"))
    assert "Tenants and settings" in shown["no_rerun"] and "toft tenant" in shown["no_rerun"]
    for part in ("rerun", "command"):
        assert real.get(f"{ACME}/runs/{run_id}/{part}").error["code"] == "RERUN_REFUSED"


def test_archiving_twice_says_so_and_does_no_more(real):
    first = said(real.post(f"{ALL}/acme/archive"))
    assert first["already"] is False and first["warnings"] == []  # the page asked first
    assert said(real.post(f"{ALL}/acme/archive"))["already"] is True


def test_what_goes_on_in_a_level_is_told_before_it_is_archived(real, tmp_path):
    """How many runs, and how many jobs that no session has collected: read without a session of
    the level's, which would collect them, so nothing of it changes."""
    asked = f"{ACME}/goes-on"
    assert said(real.get(asked)) == {"running": 0, "waiting": 0, "warnings": []}
    ended = ProcessIdentity(os.getpid(), "a start long gone")
    acme = TenantContext.at(toft_home(), "acme")
    with SessionsCatalog.for_tenant(acme) as catalog:
        catalog.job_started(job_record(temp=tmp_path / "job", worker=ended))
    before = operations("acme")
    assert said(real.get(asked))["waiting"] == 1
    assert operations("acme") == before
    done = said(real.post(f"{ALL}/acme/archive"))
    assert done["warnings"] == []  # the page said it before it was done
    assert said(real.get(asked))["waiting"] == 1


def test_a_job_and_a_text_that_go_on_as_the_tenant_is_archived_are_there_when_it_is_back(start_job):
    """The job is of the console's own session, which another one takes the place of."""
    make_tenants("acme")
    sessions: list[Session] = []

    def open_session(level: str) -> Session:
        sessions.append(Session(level, opened_by="console"))
        return sessions[-1]

    with over_own_sessions(open_session) as browser:

        def goes_on() -> tuple[int, int]:
            now = said(browser.get(f"{ACME}/goes-on"))
            return now["running"], now["waiting"]

        made = said(browser.post(f"{ACME}/documents/new", {"title": "T", "text": "one"}))
        typed = {"text": "typed as it was archived", "base": made["edit"], "writer": "w"}
        draft = f"{ACME}/documents/{made['id']}/draft"
        job = start_job(sessions[0])
        run = f"{ACME}/runs/{job.run_id}"
        assert goes_on() == (1, 0)
        said(browser.post(f"{ALL}/acme/archive"))
        refused(browser.post(draft, typed | {"number": 1}), 403, "TENANT_ARCHIVED")
        assert len(sessions) == 2 and goes_on() == (1, 0)
        (Path(job.temp_folder) / STOP_FILE).touch()  # its worker ends
        assert until(lambda: goes_on() == (0, 1))
        assert said(browser.get(run))["status"] == "interrupted"  # nobody finished it
        assert Path(job.temp_folder).is_dir()

        said(browser.post(f"{ALL}/acme/unarchive"))
        assert said(browser.post(draft, typed | {"number": 2}))["kept"] is True
        assert until(lambda: said(browser.get(run))["status"] in ("failed", "cancelled"))
        assert goes_on() == (0, 0)


def test_two_that_archive_and_bring_back_at_once_both_get_an_answer(real):
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(
            lambda at: real.post(f"{ALL}/acme/{'archive' if at % 2 else 'unarchive'}"), range(16)
        ))  # fmt: skip
    assert {r.status for r in replies} == {200}
    now = status_of(real, "acme")
    changed = real.post(f"{ACME}/settings/words", {"words": ["Contoso"]})
    assert changed.status == (200 if now == "active" else 403), changed.text


def test_personal_is_never_archived_and_has_no_words_by_any_way_the_page_has(acme_and_beta):
    with over_own_sessions() as browser:
        error = refused(browser.post(f"{ALL}/personal/archive"), 422, "PERSONAL_NOT_ARCHIVABLE")
        assert "never archived" in error["hint"]
        assert status_of(browser, "personal") == "active"
        mine = {"words": [WORD]}
        refused(browser.post(f"{PERSONAL}/settings/words", mine), 422, "PERSONAL_HAS_NO_WORDS")
        assert said(browser.get(f"{PERSONAL}/settings"))["promote_words"] == []
    assert holding(toft_home(), WORD) == []


@pytest.mark.parametrize("name", ["PERSONAL", "nobody", "..", "acme%2f..%2fpersonal", "%20acme"])
def test_a_tenant_there_is_not_is_neither_archived_nor_told_of(real, name):
    for act in ("archive", "unarchive"):
        assert real.post(f"{ALL}/{name}/{act}").status in (400, 404)
    assert {t["status"] for t in said(real.get(ALL))["tenants"]} == {"active"}


def test_what_a_level_was_asked_before_it_was_archived_is_still_answered(start):
    """Its session is let go of: not closed under a call that runs, nor under one that waits."""
    began, go = threading.Event(), threading.Event()
    state = {"status": "active"}
    told: list[str] = []

    def tenants(commands, **params):
        rows = [{"name": n, "status": "active"} for n in ("personal", "acme")]
        rows[1]["status"] = state["status"]
        told.append(state["status"])
        return {"tenants": rows}

    def answer(session, **params):
        began.set()
        assert go.wait(START_S)
        return {"runs": []}

    up = start({"runs.list": answer}, tenants=tenants)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(up.browser.get, f"{ACME}/runs")
        try:
            assert began.wait(START_S)
            before = len(told)
            second = pool.submit(up.browser.get, f"{ACME}/runs")
            # it was told that the tenant is active, and waits for its turn
            assert until(lambda: len(told) > before)
            state["status"] = "archived"
            assert up.browser.get("/api/start").status == 200
            assert [s.closed for s in up.opened] == [False]
        finally:
            go.set()
        assert first.result(START_S).status == second.result(START_S).status == 200
    assert up.browser.get(f"{ACME}/runs").status == 200
    old, new = up.opened
    assert len(old.calls) == 2 and len(new.calls) == 1 and not new.closed
    up.stop()
    assert old.closed and new.closed


# -- the word list ---------------------------------------------------------------------------------


@pytest.mark.parametrize("given", [["[]"], ['["a", "b"]'], ["none"], ["2024"], ["-"], ["@last"]])
def test_a_word_is_kept_just_as_it_was_typed(real, given):
    said(real.post(f"{ACME}/settings/words", {"words": given, "base": 0}))
    assert words(real) == given


@pytest.mark.parametrize("given", ["Contoso", None, [1], [["a"]], {"a": 1}])
def test_what_is_no_list_of_words_is_refused_without_showing_it_back(real, given):
    refused(real.post(f"{ACME}/settings/words", {"words": given}), 400, "INVALID_PARAMS")
    assert words(real) == []


def test_two_pages_that_edit_the_list_at_once_lose_nobodys_words(real):
    said(real.post(f"{ACME}/settings/words", {"words": ["Contoso"], "base": 0}))
    edit = said(real.get(f"{ACME}/settings"))["edit"]
    said(real.post(f"{ACME}/settings/words", {"words": ["Contoso", "ORA7"], "base": edit}))
    late = {"words": ["Contoso", WORD], "base": edit}
    error = refused(real.post(f"{ACME}/settings/words", late), 409, "CHANGED_SINCE")
    assert WORD not in json.dumps(error) and "ORA7" not in json.dumps(error)
    assert words(real) == ["Contoso", "ORA7"]


def test_a_change_is_undone_by_its_run_and_not_once_another_came(real):
    said(real.post(f"{ACME}/settings/words", {"words": ["Contoso"], "base": 0}))
    second = said(real.post(f"{ACME}/settings/words", {"words": [], "base": 1}))
    undone = said(real.post(f"{ACME}/changes/{second['undo']}/undo"))
    assert words(real) == ["Contoso"] and undone["word_count"] == 1
    said(real.post(f"{ACME}/settings/words", {"words": ["ORA7"]}))
    refused(real.post(f"{ACME}/changes/{undone['undo']}/undo"), 409, "CHANGED_SINCE")
    assert words(real) == ["ORA7"]


def test_a_change_from_the_page_is_a_run_of_its_tenant_that_says_how_many(real):
    said(real.post(f"{ACME}/settings/words", {"words": ["Contoso", WORD], "base": 0}))
    (run,) = runs("acme")
    assert (run["operation"], run["opened_by"]) == ("tenant.set_promote_words", "console")
    assert run["params"]["words"] == "<2 not recorded>"
    assert [runs(level) for level in ("personal", "beta")] == [[], []]


def test_the_words_are_in_no_answer_of_another_level_or_of_the_tenants(acme_and_beta):
    """Criterion 3: a word nothing else would hold, looked for in all the console and every
    session of another level says, also while the tenant's own session is open; and in every
    file, once the console has stopped."""
    part = WORD[:6]
    of_a_level = (
        "settings", "runs?all=true", "runs/counts", f"search?text={part}&level=all", "sessions",
        "artifacts?status=all&level=all", "commands", "commands/tenant.settings",
    )  # fmt: skip
    with over_own_sessions() as browser:

        def change(words: list[str], base: int):
            return browser.post(f"{ACME}/settings/words", {"words": words, "base": base})

        replies = [change([WORD], 0), change([WORD, "ORA7"], 1), change([WORD], 0)]
        replies.append(browser.post(f"{ACME}/changes/{replies[1].json()['undo']}/undo"))
        assert [reply.status for reply in replies] == [200, 200, 409, 200]
        assert words(browser) == [WORD]
        addresses = [ALL, "/api/start", f"{ACME}/runs?all=true", f"{ACME}/search?text={part}"]
        addresses += [f"{level}/{of}" for level in (PERSONAL, BETA) for of in of_a_level]
        addresses += [f"{ACME}/runs/{run['run_id']}" for run in runs("acme")]
        replies += [browser.get(address) for address in addresses]
        for act in ("archive", "archive", "unarchive"):
            replies.append(browser.post(f"{ALL}/acme/{act}"))
        replies.append(browser.post(ALL, {"name": "acme"}))
        for reply in replies:
            assert WORD.lower() not in reply.text.lower()
        for level in ("personal", "beta"):
            with Session(level) as s:
                for call in (s.dispatch, s.read):
                    told = call("tenant.settings", name="acme")
                    assert told.errors[0].code == "TENANT_COMMAND_IN_TENANT"
                    assert WORD not in repr(told)
        assert words(browser) == [WORD]
    assert outside_the_list(toft_home(), WORD) == []


def test_a_console_held_to_one_tenant_shows_and_changes_no_other(acme_and_beta, monkeypatch):
    monkeypatch.setenv("TOFT_TENANT", "acme")
    with over_own_sessions() as browser:
        assert [t["name"] for t in said(browser.get(ALL))["tenants"]] == ["personal", "acme"]
        for act in ("archive", "unarchive"):
            refused(browser.post(f"{ALL}/beta/{act}"), 403, "TENANT_LOCKED")
        refused(browser.post(ALL, {"name": "gamma"}), 403, "TENANT_LOCKED")
        refused(browser.get(f"{BETA}/settings"), 404, "LEVEL_NOT_FOUND")
        said(browser.post(f"{ALL}/acme/archive"))
