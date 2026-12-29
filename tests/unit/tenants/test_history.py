"""Where a tenant command stands in run history (`TenantCommands`): in the history of the tenant
it is about, and nowhere else; and that no promote word gets out of its tenant that way."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import toft_home
from toft.dispatch.dispatcher import Dispatcher
from toft.runs.catalog import RunHistory
from toft.session import Session, TenantCommands

WORD = "Zanzibarium"  # a word nothing else in a home would hold


@pytest.fixture
def commands():
    with TenantCommands(opened_by="cli") as commands:
        yield commands


def runs(name: str) -> list[dict[str, Any]]:
    """The tenant's runs, oldest first, as its own session reads them."""
    with Session(name, record=False, runs=False) as s:
        listed = s.read("runs.list", all=True).raise_for_error().report["runs"]
        ids = [run["run_id"] for run in reversed(listed)]
        return [dict(s.read("runs.show", run_id=id_).raise_for_error().report) for id_ in ids]


def operations(name: str) -> list[str]:
    return [r["operation"] for r in runs(name)]


def holding(home: Path, text: str) -> list[str]:
    """The files of the home whose name or content holds `text`, in any case: as UTF-8, as
    UTF-16 and as JSON writes it. `text` needs an i, l, o or u: an id may hold any other."""
    forms = {text.lower().encode(how) for how in ("utf-8", "utf-16-le")}
    return sorted(
        path.relative_to(home).as_posix()
        for path in home.rglob("*")
        if path.is_file()
        and (
            text.lower() in path.name.lower()
            or any(form in path.read_bytes().lower() for form in forms)
        )
    )


def outside_the_list(home: Path, text: str) -> list[str]:
    """Those of them that are not the tenant list, where a tenant's settings are kept."""
    return [name for name in holding(home, text) if not name.startswith("tenants.sqlite")]


def test_a_tenants_life_stands_in_its_own_history(commands):
    commands.dispatch("tenant.create", name="olive").raise_for_error()
    commands.dispatch("tenant.create", name="lotus").raise_for_error()
    commands.dispatch("tenant.archive", name="olive").raise_for_error()
    assert operations("olive") == ["tenant.create", "tenant.archive"]
    commands.dispatch("tenant.unarchive", name="olive").raise_for_error()
    kept = runs("olive")
    assert [r["operation"] for r in kept] == ["tenant.create", "tenant.archive", "tenant.unarchive"]
    assert {(r["tenant"], r["level"], r["status"], r["opened_by"]) for r in kept} == {
        ("olive", "tenant", "success", "cli")
    }
    commands.dispatch("tenant.unarchive", name="olive").raise_for_error()
    assert [r["result"]["report"] for r in runs("olive")[1:]] == [
        {"already": False, "running": 0, "waiting": 0}, {"already": False}, {"already": True},
    ]  # fmt: skip
    assert operations("lotus") == ["tenant.create"]
    assert operations("personal") == []  # the first tenant's create made it: personal says nothing
    home = toft_home()
    assert not [n for n in holding(home, "lotus") if n.startswith("tenants/olive/")]
    assert not [
        n for n in holding(home, "olive") if n.startswith(("tenants/lotus", "tenants/pers"))
    ]


def test_what_is_read_of_a_tenant_stands_in_its_history_too_and_a_list_in_none(commands):
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    commands.dispatch("tenant.list").raise_for_error()
    commands.dispatch("tenant.show", name="acme").raise_for_error()
    commands.dispatch("tenant.settings", name="acme").raise_for_error()
    commands.dispatch("tenant.show", name="personal").raise_for_error()
    assert operations("acme") == ["tenant.create", "tenant.show", "tenant.settings"]
    (mine,) = runs("personal")
    assert (mine["operation"], mine["level"], mine["tenant"]) == (
        "tenant.show", "personal", "personal",
    )  # fmt: skip


def test_a_read_with_recording_off_leaves_no_run(commands):
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    assert commands.read("tenant.list").raise_for_error().report["tenants"]
    assert commands.read("tenant.settings", name="acme").ok
    assert commands.read("tenant.archive", name="acme").errors[0].code == "NOT_A_READ"
    assert operations("acme") == ["tenant.create"]


def test_a_command_about_no_tenant_there_is_leaves_no_run_and_makes_nothing(commands):
    assert commands.dispatch("tenant.archive", name="olive").errors[0].code == "TENANT_NOT_FOUND"
    for bad in ("No Good", "con", "lpt1"):  # Windows' own names look like good ones
        refused = commands.dispatch("tenant.create", name=bad)
        assert [e.code for e in refused.errors] == ["INVALID_NAME"] and not refused.warnings
    assert not toft_home().exists()
    commands.dispatch("tenant.create", name="olive").raise_for_error()
    commands.dispatch("tenant.create", name="lotus").raise_for_error()
    home = toft_home()
    # its hint lists every tenant: in no history may that stand
    assert "lotus" in commands.dispatch("tenant.archive", name="olivee").errors[0].hint
    assert not (home / "tenants" / "olivee").exists()
    assert outside_the_list(home, "olivee") == []


def test_a_create_that_was_refused_leaves_no_run_in_the_tenant_of_that_name(commands):
    """It meant another tenant: what was typed for it is no business of the one there is."""
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    again = commands.dispatch("tenant.create", name="acme", display_name=WORD)
    assert again.errors[0].code == "TENANT_EXISTS"
    assert operations("acme") == ["tenant.create"]
    assert holding(toft_home(), WORD) == []


def test_a_refused_archive_of_personal_stands_in_personals_history(commands):
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    refused = commands.dispatch("tenant.archive", name="personal")
    assert refused.errors[0].code == "PERSONAL_NOT_ARCHIVABLE"
    (run,) = runs("personal")
    assert (run["operation"], run["status"]) == ("tenant.archive", "failed")


def test_a_process_held_to_one_tenant_writes_in_no_others_history(commands, monkeypatch):
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    commands.dispatch("tenant.create", name="beta").raise_for_error()
    monkeypatch.setenv("TOFT_TENANT", "acme")
    for operation in ("tenant.archive", "tenant.show", "tenant.settings"):
        assert commands.dispatch(operation, name="beta").errors[0].code == "TENANT_LOCKED"
    commands.dispatch("tenant.show", name="acme").raise_for_error()
    # personal it may see, as a session in acme reads it: and change as little there
    commands.dispatch("tenant.show", name="personal").raise_for_error()
    assert commands.dispatch("tenant.archive", name="personal").errors
    monkeypatch.setenv("TOFT_TENANT", "personal")
    commands.dispatch("tenant.settings", name="personal").raise_for_error()
    monkeypatch.delenv("TOFT_TENANT")
    assert operations("beta") == ["tenant.create"]
    assert operations("acme") == ["tenant.create", "tenant.show"]
    assert operations("personal") == ["tenant.settings"]


def test_a_run_history_that_cannot_be_written_never_stops_a_tenant_command(commands):
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    (toft_home() / "tenants" / "acme" / "catalogs" / "runs.sqlite").write_bytes(b"no catalog" * 99)
    done = commands.dispatch("tenant.archive", name="acme")
    assert done.status is Status.SUCCESS and done.report["status"] == "archived"
    # nor can what still runs there be told, which is said too
    assert [w.code for w in done.warnings] == ["RUNS_GO_ON", "SECRETS_STAY", "RUN_NOT_RECORDED"]


@pytest.mark.parametrize("operation,name", [("tenant.create", "beta"), ("tenant.archive", "acme")])
def test_a_run_whose_end_could_not_be_written_is_tried_once_more(
    commands, monkeypatch, operation, name
):
    """As a session's is: a history that another program holds for a moment misses no run."""
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    finished, tries = RunHistory.finished, []

    def busy_once(self: RunHistory, *args: Any, **kwargs: Any) -> None:
        tries.append(1)
        if len(tries) == 1:
            raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "in use", "Try again.")
        finished(self, *args, **kwargs)

    monkeypatch.setattr(RunHistory, "finished", busy_once)
    assert commands.dispatch(operation, name=name).ok
    (*_, last) = runs(name)
    assert (last["operation"], last["status"]) == (operation, "success")


def test_an_interrupted_command_is_recorded_as_cancelled(commands, monkeypatch):
    commands.dispatch("tenant.create", name="acme").raise_for_error()

    def stopped(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as stopping:  # never `undo()`: it takes TOFT_HOME back too
        stopping.setattr(Dispatcher, "_outcome", stopped)
        with pytest.raises(KeyboardInterrupt):
            commands.dispatch("tenant.archive", name="acme")
        with pytest.raises(KeyboardInterrupt):  # no tenant of it: no run
            commands.dispatch("tenant.create", name="gamma")
    assert [(r["operation"], r["status"]) for r in runs("acme")] == [
        ("tenant.create", "success"),
        ("tenant.archive", "cancelled"),
    ]
    assert not (toft_home() / "tenants" / "gamma").exists()


# -- the promote words stay in their tenant ----------------------------------------------------


def test_the_words_are_in_no_file_but_the_tenant_list(commands):
    """After each operation that handles them: not in a run's params, result or log, in the
    tenant's own history either (it says how many there were)."""
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    commands.dispatch("tenant.create", name="beta").raise_for_error()
    home = toft_home()
    given = [WORD, f"{WORD}-dwh", "ab"]
    change = commands.dispatch("tenant.set_promote_words", name="acme", words=given)
    assert change.ok and holding(home, WORD)  # it is there to be found
    assert outside_the_list(home, WORD) == []
    calls: list[tuple[str, dict[str, Any]]] = [
        ("tenant.settings", {"name": "acme"}),
        ("tenant.list", {}),
        ("tenant.show", {"name": "acme"}),
        ("tenant.set_promote_words", {"name": "acme", "words": given, "dry_run": True}),
        ("tenant.set_promote_words", {"name": "acme", "words": [WORD], "base": 7}),
        ("tenant.set_promote_words", {"name": "acme", "words": [WORD, f"{WORD}\x00"]}),
        ("tenant.set_promote_words", {"name": "acme", "words": f"{WORD}"}),
        ("tenant.set_promote_words", {"name": "acme", "words": [{WORD: WORD}]}),
        ("tenant.set_promote_words", {"name": "acme", "word": WORD}),
        ("tenant.set_promote_words", {"name": "personal", "words": given}),
        ("tenant.set_promote_words", {"name": "acmee", "words": given}),
        ("tenant.undo_settings", {"name": "acme", "run_id": change.run_id}),
        ("tenant.archive", {"name": "acme"}),
        ("tenant.set_promote_words", {"name": "acme", "words": given}),
        ("tenant.unarchive", {"name": "acme"}),
    ]
    for operation, params in calls:
        result = commands.dispatch(operation, **params)
        assert outside_the_list(home, WORD) == [], (operation, params)
        told = dict(result.report)
        if operation == "tenant.undo_settings":  # which words went, to whoever took them away
            assert told.pop("taken_away") == given
        if operation != "tenant.settings":
            assert WORD not in repr(replace(result, report=told)), (operation, params)
    kept = [r for r in runs("acme") if r["operation"] == "tenant.set_promote_words"]
    assert kept[0]["params"] == {
        "name": "acme", "words": "<3 not recorded>", "base": None, "add": False, "dry_run": False,
    }  # fmt: skip


def test_no_other_level_is_told_a_word(commands):
    """The third criterion: from beta's session, from personal's, and through personal read from
    beta, no operation that reads the tenants or searches gives a word of acme's."""
    for name in ("acme", "beta"):
        commands.dispatch("tenant.create", name=name).raise_for_error()
    commands.dispatch("tenant.set_promote_words", name="acme", words=[WORD]).raise_for_error()
    calls: list[tuple[str, dict[str, Any]]] = [
        ("tenant.settings", {"name": "acme"}),
        ("tenant.set_promote_words", {"name": "acme", "words": []}),
        ("tenant.undo_settings", {"name": "acme", "run_id": "01MAENN4PR486KWMXGZ5NGHNR0"}),
        ("tenant.list", {}),
        ("tenant.show", {"name": "acme"}),
        ("runs.list", {"all": True, "wide": True}),
        ("artifacts.search", {"text": WORD[:-1]}),
    ]
    for level in ("beta", "personal"):
        with Session(level, record=False) as s:
            for operation, params in calls:
                for at in (s, s.personal):
                    result = at.dispatch(operation, **params)
                    assert WORD.lower() not in repr(result.to_dict()).lower(), (level, operation)
    assert outside_the_list(toft_home(), WORD) == []
    assert WORD in str(commands.read("tenant.settings", name="acme").report)


def test_a_word_taken_off_the_list_is_gone_once_its_undo_is(commands):
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    for words in ([WORD], ["one"], ["two"]):  # the last change keeps what it replaced: "one"
        commands.dispatch("tenant.set_promote_words", name="acme", words=words).raise_for_error()
    assert holding(toft_home(), WORD) == []


def test_a_tenants_own_session_records_a_change_of_its_words_as_any_other(commands):
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    with Session("acme", record=False, opened_by="console") as s:
        assert s.read("tenant.settings", name="acme").ok
        assert s.read("tenant.set_promote_words", name="acme", words=[WORD]).errors
        done = s.dispatch("tenant.set_promote_words", name="acme", words=[WORD]).raise_for_error()
        s.dispatch("tenant.undo_settings", name="acme", run_id=done.run_id).raise_for_error()
    kept = runs("acme")
    assert [(r["operation"], r["opened_by"]) for r in kept[1:]] == [
        ("tenant.set_promote_words", "console"),
        ("tenant.undo_settings", "console"),
    ]
    assert outside_the_list(toft_home(), WORD) == []


def test_a_change_of_the_tenant_list_holds_up_no_read_of_a_tenant(commands):
    """The store looks the tenant up without the write lock, as the read does."""
    commands.dispatch("tenant.create", name="acme").raise_for_error()
    with closing(sqlite3.connect(toft_home() / "tenants.sqlite", autocommit=True)) as con:
        con.execute("BEGIN IMMEDIATE")
        assert commands.dispatch("tenant.show", name="acme").ok
        con.execute("ROLLBACK")
    assert operations("acme") == ["tenant.create", "tenant.show"]
