"""A tenant's settings through the Dispatcher: its promote word list shown, replaced and put
back, kept as records in the tenant list and read by nobody outside the tenant."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Issue, Status
from toft.core import catalog
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory
from toft.core.params import Params
from toft.core.tenant import TenantCatalog, TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.tenants import MODULE
from toft.tenants.words import MOST_WORDS, WORD_MAX

SET, SHOW, UNDO = "tenant.set_promote_words", "tenant.settings", "tenant.undo_settings"
RUN = "01MAENN4PR486KWMXGZ5NGHNR0"  # the id of no run


def ok(result: ExecutionResult) -> Mapping[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return result.report


def err(result: ExecutionResult) -> Issue:
    assert result.status is Status.FAILED
    (error,) = result.errors
    assert error.hint  # every refusal says how to fix it
    return error


def words(d: Dispatcher, name: str = "acme") -> list[str]:
    return ok(d.dispatch(SHOW, name=name))["promote_words"]


def last_change(d: Dispatcher, name: str = "acme") -> Mapping[str, Any]:
    """The last change of the word list, as `tenant.settings` gives it."""
    (change,) = ok(d.dispatch(SHOW, name=name))["changes"]
    assert change["setting"] == "promote_words"
    return change


def rows(home: Path) -> list[dict[str, Any]]:
    """The settings' records, read with sqlite3 itself."""
    with closing(sqlite3.connect(home / "tenants.sqlite")) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute("SELECT * FROM settings")]


def in_level(name: str, **how: Any) -> Dispatcher:
    """A Dispatcher in `name`'s level, as a session in it has."""
    d = Dispatcher(TenantContext.at(toft_home(), name, **how), {}, NullRunStore())
    d.register(MODULE)
    return d


# -- shown and replaced ------------------------------------------------------------------------


def test_a_new_tenant_has_no_words_and_no_record(tenants, create):
    home = create("acme")
    shown = ok(tenants.dispatch(SHOW, name="acme"))
    assert (shown["promote_words"], shown["word_count"]) == ([], 0)
    assert shown["changes"] == [
        {"setting": "promote_words", "changed_at": None, "edit": 0, "undo": None}
    ]
    assert (shown["name"], shown["status"], shown["personal"]) == ("acme", "active", False)
    assert rows(home) == []  # a read makes no record


def test_setting_the_words_replaces_the_list(tenants, create):
    home = create("acme")
    done = tenants.dispatch(SET, name="acme", words=["Acme Retail", "ORA7", "legacy-dw"])
    report = ok(done)
    assert (report["word_count"], report["added"], report["removed"]) == (3, 3, 0)
    assert report["changed"] is True and report["undo"] == done.run_id
    assert words(tenants) == ["Acme Retail", "ORA7", "legacy-dw"]  # in the order given
    again = ok(tenants.dispatch(SET, name="acme", words=["ora7", "Contoso"]))
    assert (again["word_count"], again["added"], again["removed"]) == (2, 1, 2)
    assert words(tenants) == ["ora7", "Contoso"]
    (row,) = rows(home)
    assert (row["tenant"], row["name"], json.loads(row["value"])) == (
        "acme", "promote_words", ["ora7", "Contoso"],
    )  # fmt: skip
    assert not list(home.rglob("*.toml")) + list(home.rglob("*.json"))  # no settings file


def test_the_report_of_a_change_names_the_words_it_took_away_and_no_other(tenants, create):
    """Promote looks for these no more, so whoever took them away has to see which they are."""
    create("acme")
    first = tenants.dispatch(SET, name="acme", words=["Contoso", "Fabrikam", "ORA7"])
    assert ok(first)["taken_away"] == []
    second = tenants.dispatch(SET, name="acme", words=["Northwind", "ora7"])
    assert ok(second)["taken_away"] == ["Contoso", "Fabrikam"]
    said = json.dumps([first.to_dict(), second.to_dict() | {"report": None}])
    assert not [w for w in ("Contoso", "Fabrikam", "Northwind", "ORA7") if w in said]
    assert ok(tenants.dispatch(SET, name="acme", words=[], dry_run=True))["taken_away"] == [
        "Northwind", "ora7",
    ]  # fmt: skip
    undone = ok(tenants.dispatch(UNDO, name="acme", run_id=second.run_id))
    assert undone["taken_away"] == ["Northwind"]


def test_words_are_added_to_the_list_there_is(tenants, create):
    create("acme")
    added = ok(tenants.dispatch(SET, name="acme", words=["Contoso"], add=True))
    assert (added["word_count"], added["added"]) == (1, 1)
    ok(tenants.dispatch(SET, name="acme", words=["ORA7", "CONTOSO", "dw 2"], add=True))
    assert words(tenants) == ["Contoso", "ORA7", "dw 2"]
    same = ok(tenants.dispatch(SET, name="acme", words=["ora7"], add=True))
    assert (same["changed"], same["added"], same["taken_away"]) == (False, 0, [])
    none = ok(tenants.dispatch(SET, name="acme", words=[], add=True))
    assert (none["changed"], none["word_count"]) == (False, 3)
    many = [f"w{n:04}" for n in range(998)]
    error = err(tenants.dispatch(SET, name="acme", words=many, add=True))
    assert error.code == "TOO_MANY_WORDS" and "1,001" in error.message
    assert len(words(tenants)) == 3


def test_an_empty_list_clears_the_words(tenants, create):
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso"]))
    report = ok(tenants.dispatch(SET, name="acme", words=[]))
    assert (report["word_count"], report["removed"], report["changed"]) == (0, 1, True)
    assert words(tenants) == []


def test_the_same_list_again_changes_nothing(tenants, create):
    home = create("acme")
    first = tenants.dispatch(SET, name="acme", words=["Contoso", "ORA7"])
    before = rows(home)
    report = ok(tenants.dispatch(SET, name="acme", words=[" Contoso ", "ORA7", "contoso"]))
    assert (report["changed"], report["undo"]) == (False, None)
    assert rows(home) == before  # the first change can still be undone
    ok(tenants.dispatch(UNDO, name="acme", run_id=first.run_id))


def test_a_dry_run_says_what_would_change_and_changes_nothing(tenants, create):
    home = create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso", "ORA7"]))
    before = rows(home)
    report = ok(tenants.dispatch(SET, name="acme", words=["ORA7", "x9", "Dw"], dry_run=True))
    assert (report["dry_run"], report["word_count"]) == (True, 3)
    assert (report["added"], report["removed"], report["undo"]) == (2, 1, None)
    assert rows(home) == before


# -- what a word is ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        (["  Acme Retail  ", "\tORA7\t"], ["Acme Retail", "ORA7"]),
        (["Acme \u00a0 Retail"], ["Acme Retail"]),  # as Word and Teams paste a space
        (["Contoso\nFabrikam\r\nORA7\n"], ["Contoso", "Fabrikam", "ORA7"]),  # a pasted list
        (["", "  ", "\n", "Contoso"], ["Contoso"]),
        (["Contoso", "CONTOSO", "contoso"], ["Contoso"]),
        (["Straße", "STRASSE"], ["Straße"]),
        (["Cafe\u0301", "Caf\u00e9"], ["Caf\u00e9"]),  # composed, as most texts write it
        (["123", "-"], ["123", "-"]),
    ],
)
def test_words_are_cleaned_as_they_are_read(tenants, create, given, kept):
    create("acme")
    report = ok(tenants.dispatch(SET, name="acme", words=given))
    assert words(tenants) == kept and report["word_count"] == len(kept)


def test_a_letter_written_in_two_ways_is_one_letter(tenants, create):
    """An accent of its own or one with its letter, which case folding can take apart again:
    a list with the word written the other way is the same list."""
    create("acme")
    ways = ["Café", "CAFE\u0301", "\u0390ota", "\u03b9\u0308\u0301OTA"]
    report = ok(tenants.dispatch(SET, name="acme", words=ways))
    assert (report["word_count"], report["repeated"]) == (2, 2)
    assert words(tenants) == ["Café", "\u0390ota"]
    again = ok(tenants.dispatch(SET, name="acme", words=["café", "\u0399\u0308\u0301ota"]))
    assert (again["added"], again["removed"]) == (0, 0)


def test_a_word_given_twice_is_kept_once_and_the_report_says_so(tenants, create):
    create("acme")
    report = ok(tenants.dispatch(SET, name="acme", words=["Contoso", "ORA7", "contoso", "ora7"]))
    assert (report["word_count"], report["repeated"]) == (2, 2)


def test_a_short_word_is_kept_with_a_warning_that_names_its_place(tenants, create):
    create("acme")
    done = tenants.dispatch(SET, name="acme", words=["Contoso", "ab", "", "ORA7", "z"])
    assert ok(done)["word_count"] == 4
    (warning,) = done.warnings
    assert warning.code == "WORD_SHORT" and "words 2 and 4" in warning.message
    assert "ab" not in warning.message.split() and "'z'" not in warning.message


@pytest.mark.parametrize(
    ("bad", "says"),
    [
        ("Con\x00toso", "does not show"),
        ("Con\u200btoso", "does not show"),  # a zero-width space: no text would ever match
        ("\u3164", "does not show"),  # a letter by Unicode, and a blank to the eye
        ("Con\u034ftoso", "does not show"),
        ("Con\ud800toso", "does not show"),  # half a character, which SQLite can't keep
        ("x" * (WORD_MAX + 1), f"over {WORD_MAX} characters"),
        ("Server=db1;Password=Hunter2000!", "secret"),
    ],
)
def test_a_word_that_cannot_be_kept_is_refused_by_its_place(tenants, create, bad, says):
    home = create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["ORA7"]))
    before = rows(home)
    e = err(tenants.dispatch(SET, name="acme", words=["Contoso", bad]))
    assert e.code == "INVALID_WORD" and "word 2" in e.message and says in e.message
    assert bad not in e.message + e.hint and "Hunter2000" not in e.message + e.hint
    assert rows(home) == before  # nothing was changed


def test_a_list_too_long_is_refused(tenants, create):
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=[f"word-{n}" for n in range(MOST_WORDS)]))
    e = err(tenants.dispatch(SET, name="acme", words=[f"w-{n}" for n in range(MOST_WORDS + 1)]))
    assert e.code == "TOO_MANY_WORDS" and f"{MOST_WORDS:,}" in e.message
    assert len(words(tenants)) == MOST_WORDS


def test_words_of_another_type_are_refused_without_quoting_one(tenants, create):
    create("acme")
    e = err(tenants.dispatch(SET, name="acme", words=["Contoso", {"Fabrikam": 1}]))
    assert e.code == "INVALID_PARAMS"
    assert "Contoso" not in e.message + e.hint and "Fabrikam" not in e.message + e.hint


# -- undo --------------------------------------------------------------------------------------


def test_undo_puts_back_the_list_from_before_and_can_be_undone(tenants, create):
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso"]))
    change = tenants.dispatch(SET, name="acme", words=["Fabrikam", "ORA7"])
    assert last_change(tenants)["undo"] == change.run_id
    undone = tenants.dispatch(UNDO, name="acme", run_id=change.run_id.lower())
    report = ok(undone)
    assert (report["word_count"], report["added"], report["removed"]) == (1, 1, 2)
    assert (report["undone"], report["setting"]) == (change.run_id, "promote_words")
    assert words(tenants) == ["Contoso"]
    ok(tenants.dispatch(UNDO, name="acme", run_id=undone.run_id))  # taken back too
    assert words(tenants) == ["Fabrikam", "ORA7"]


def test_undoing_the_first_change_leaves_no_words(tenants, create):
    create("acme")
    first = tenants.dispatch(SET, name="acme", words=["Contoso"])
    ok(tenants.dispatch(UNDO, name="acme", run_id=first.run_id))
    assert words(tenants) == []


def test_undo_is_refused_once_the_list_was_changed_again(tenants, create):
    create("acme")
    mine = tenants.dispatch(SET, name="acme", words=["Contoso"])
    ok(tenants.dispatch(SET, name="acme", words=["Contoso", "Fabrikam"]))  # another tab's
    e = err(tenants.dispatch(UNDO, name="acme", run_id=mine.run_id))
    assert (e.code, e.category) == ("CHANGED_SINCE", ErrorCategory.CONFLICT)
    assert words(tenants) == ["Contoso", "Fabrikam"]


def test_undo_is_refused_when_nothing_is_kept_to_put_back(tenants, create):
    create("acme")
    e = err(tenants.dispatch(UNDO, name="acme", run_id=RUN))
    assert e.code == "CHANGE_NOT_FOUND" and "an hour" in e.hint


def age(home: Path, by: str, name: str = "acme") -> None:
    """Make the last change of a tenant's settings one hour (say) older."""
    with closing(sqlite3.connect(home / "tenants.sqlite")) as con, con:
        con.execute(
            "UPDATE settings SET changed_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', changed_at, ?) "
            "WHERE tenant = ?",
            (by, name),
        )


OVER = ["-1 hour", "+1 day"]  # an hour ago; and the clock was set back a day since


@pytest.mark.parametrize("by", OVER)
def test_after_an_hour_no_answer_has_the_list_from_before(tenants, create, by):
    home = create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso", "ORA7"]))
    change = tenants.dispatch(SET, name="acme", words=["ORA7"])
    age(home, by)
    assert last_change(tenants)["undo"] is None
    e = err(tenants.dispatch(UNDO, name="acme", run_id=change.run_id))
    assert e.code == "CHANGE_NOT_FOUND"
    assert words(tenants) == ["ORA7"]


def test_a_read_erases_nothing_and_waits_for_no_writer(tenants, create, monkeypatch):
    """What Undo kept for its hour is erased by who changes the list next, never by a read: it
    would be refused while another writes, or where the file can only be read."""
    home = create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso", "ORA7"]))
    ok(tenants.dispatch(SET, name="acme", words=["ORA7"]))
    age(home, "-1 hour")
    monkeypatch.setattr(catalog, "BUSY_TIMEOUT_MS", 0)
    with closing(sqlite3.connect(home / "tenants.sqlite", autocommit=True)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        for operation, params in (("tenant.list", {}), ("tenant.show", ACME), (SHOW, ACME)):
            ok(tenants.dispatch(operation, **params))
        writer.execute("ROLLBACK")
    assert b"Contoso" in on_disk(home)


ACME = {"name": "acme"}
MADE_BY_BETA = "the run that made beta's list"
CHANGES: list[tuple[str, dict[str, Any]]] = [
    ("tenant.create", {"name": "gamma"}),
    ("tenant.archive", {"name": "beta"}),
    ("tenant.unarchive", {"name": "old"}),
    (SET, {"name": "beta", "words": ["Kontor"]}),
    (SET, {"name": "acme", "words": ["Kontor"]}),
    (UNDO, {"name": "beta", "run_id": MADE_BY_BETA}),
]


@pytest.mark.parametrize("by", OVER)
@pytest.mark.parametrize("operation,params", CHANGES)
def test_the_next_change_erases_the_list_from_before(tenants, create, operation, params, by):
    """Whatever it changes in the tenant list: where the words lay in the file, and in SQLite's
    log, which stays while another program (a console, say) has the list open."""
    home = create("acme", "beta", "old")
    ok(tenants.dispatch("tenant.archive", name="old"))
    ok(tenants.dispatch(SET, name="acme", words=[f"Contoso-{n}" for n in range(300)]))
    ok(tenants.dispatch(SET, name="acme", words=["ORA7"]))
    made = tenants.dispatch(SET, name="beta", words=["Fabrikam"])
    assert b"Contoso" in on_disk(home)  # kept for Undo
    age(home, by, "acme")
    if operation == UNDO:
        params = {**params, "run_id": made.run_id}
    with held_open(home):
        ok(tenants.dispatch(operation, **params))
        assert b"Contoso" not in on_disk(home)


def test_a_list_is_gone_once_no_undo_can_put_it_back(tenants, create):
    """The second change after it, with no hour to wait for."""
    home = create("acme")
    with held_open(home):
        for given in ([f"Contoso-{n}" for n in range(300)], ["ORA7"], ["Kontor"]):
            ok(tenants.dispatch(SET, name="acme", words=given))
        assert b"Contoso" not in on_disk(home)


@contextmanager
def held_open(home: Path) -> Iterator[None]:
    """The tenant list open in another program too, so that SQLite's log stays beside it."""
    with closing(sqlite3.connect(home / "tenants.sqlite")) as other:
        other.execute("SELECT name FROM tenants").fetchall()
        yield


def on_disk(home: Path) -> bytes:
    return b"".join(p.read_bytes() for p in sorted(home.glob("tenants.sqlite*")))


# -- two at once -------------------------------------------------------------------------------


def test_a_list_made_from_an_older_one_is_refused(tenants, create):
    """Two tabs edit the list: the second to save says so, and nobody's words are lost."""
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso"]))
    base = last_change(tenants)["edit"]
    ok(tenants.dispatch(SET, name="acme", words=["Contoso", "Fabrikam"], base=base))
    e = err(tenants.dispatch(SET, name="acme", words=["Contoso", "ORA7"], base=base))
    assert (e.code, e.category) == ("CHANGED_SINCE", ErrorCategory.CONFLICT)
    assert "Fabrikam" not in e.message + e.hint
    assert words(tenants) == ["Contoso", "Fabrikam"]
    now = last_change(tenants)["edit"]
    ok(tenants.dispatch(SET, name="acme", words=["Contoso", "Fabrikam", "ORA7"], base=now))
    assert len(words(tenants)) == 3


def test_an_undo_makes_a_list_read_before_it_an_older_one(tenants, create):
    create("acme")
    change = tenants.dispatch(SET, name="acme", words=["Contoso"])
    base = last_change(tenants)["edit"]
    ok(tenants.dispatch(UNDO, name="acme", run_id=change.run_id))
    e = err(tenants.dispatch(SET, name="acme", words=["Contoso", "ORA7"], base=base))
    assert e.code == "CHANGED_SINCE"


def test_the_first_list_of_two_tabs_is_not_replaced_by_the_second(tenants, create):
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso"], base=0))
    assert err(tenants.dispatch(SET, name="acme", words=["ORA7"], base=0)).code == "CHANGED_SINCE"


def test_the_same_list_is_no_conflict_whatever_it_was_made_from(tenants, create):
    """Both tabs want what is there by now: nothing is lost, so nothing is refused."""
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso"], base=0))
    report = ok(tenants.dispatch(SET, name="acme", words=["Contoso"], base=0))
    assert (report["changed"], report["edit"]) == (False, 1)


@pytest.mark.parametrize("operation", [SET, UNDO])
def test_no_change_comes_between_what_another_reads_and_writes(
    tenants, create, monkeypatch, operation
):
    """Two saves, or an undo and a save, that overlap: the second is refused, or says what came
    before it. Were both done, the first one's words would be gone without a word."""
    create("acme")
    made = tenants.dispatch(SET, name="acme", words=["Contoso"])
    monkeypatch.setattr(catalog, "BUSY_TIMEOUT_MS", 50)
    others: list[ExecutionResult] = []

    def save() -> None:
        with Dispatcher(None, {}, NullRunStore()) as d:
            d.register(MODULE)
            others.append(d.dispatch(SET, name="acme", words=["theirs"], base=1))

    def once(read: Callable[..., Any]) -> Callable[..., Any]:
        """`read`, and as its first answer is there, a whole save by another program."""

        def reading(self: TenantCatalog, *args: Any) -> Any:
            found = read(self, *args)
            if not others and threading.current_thread() is threading.main_thread():
                other = threading.Thread(target=save)
                other.start()
                other.join()
            return found

        return reading

    for name in ("setting", "setting_changed_by"):
        monkeypatch.setattr(TenantCatalog, name, once(getattr(TenantCatalog, name)))
    if operation == SET:
        ok(tenants.dispatch(SET, name="acme", words=["mine"], base=1))
    else:
        ok(tenants.dispatch(UNDO, name="acme", run_id=made.run_id))
    assert err(others[0]).code == "CATALOG_BUSY"
    assert words(tenants) == (["mine"] if operation == SET else [])


def test_lists_saved_at_once_from_one_base_keep_one(create):
    create("acme")
    results: list[ExecutionResult] = []

    def save(word: str) -> None:
        with Dispatcher(None, {}, NullRunStore()) as d:
            d.register(MODULE)
            results.append(d.dispatch(SET, name="acme", words=[word], base=0))

    threads = [threading.Thread(target=save, args=(f"word-{n}",)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r.errors[0].code if r.errors else "ok" for r in results) == (
        ["CHANGED_SINCE"] * 3 + ["ok"]
    )


# -- which tenants -----------------------------------------------------------------------------


def test_an_unknown_tenant_is_not_found_with_the_close_name(tenants, create):
    create("acme", "beta")
    calls = {SHOW: {}, SET: {"words": ["Contoso"]}, UNDO: {"run_id": RUN}}
    for operation, params in calls.items():
        e = err(tenants.dispatch(operation, name="acmee", **params))
        assert e.code == "TENANT_NOT_FOUND" and e.hint.startswith("Did you mean `acme`?")
        assert "Contoso" not in e.message + e.hint


def test_nothing_is_made_where_there_is_no_tenant_list(tenants):
    assert err(tenants.dispatch(SET, name="acme", words=["x"])).code == "TENANT_NOT_FOUND"
    assert not toft_home().exists()


def test_an_archived_tenants_words_can_be_read_and_not_changed(tenants, create):
    home = create("acme")
    change = tenants.dispatch(SET, name="acme", words=["Contoso"])
    ok(tenants.dispatch("tenant.archive", name="acme"))
    before = rows(home)
    assert words(tenants) == ["Contoso"]
    for operation, params in ((SET, {"words": []}), (UNDO, {"run_id": change.run_id})):
        e = err(tenants.dispatch(operation, name="acme", **params))
        assert e.code == "TENANT_ARCHIVED" and "unarchive acme" in e.hint
    assert rows(home) == before


def test_personal_has_no_word_list(tenants, create):
    home = create("acme")
    shown = ok(tenants.dispatch(SHOW, name="personal"))
    assert (shown["promote_words"], shown["personal"]) == ([], True)
    for operation, params in ((SET, {"words": ["Contoso"]}), (UNDO, {"run_id": RUN})):
        e = err(tenants.dispatch(operation, name="personal", **params))
        assert (e.code, e.category) == ("PERSONAL_HAS_NO_WORDS", ErrorCategory.UNSUPPORTED)
        assert "promoted" in e.hint
    assert rows(home) == []


def test_toft_tenant_holds_the_settings_to_its_tenant(tenants, create, monkeypatch):
    create("acme", "beta")
    ok(tenants.dispatch(SET, name="beta", words=["Contoso"]))
    monkeypatch.setenv("TOFT_TENANT", "acme")
    ok(tenants.dispatch(SET, name="acme", words=["ORA7"]))
    calls = {SHOW: {}, SET: {"words": ["x"]}, UNDO: {"run_id": RUN}}
    for operation, params in calls.items():
        assert err(tenants.dispatch(operation, name="beta", **params)).code == "TENANT_LOCKED"
        assert err(tenants.dispatch(operation, name="nope", **params)).code == "TENANT_LOCKED"


def test_the_list_of_tenants_says_how_many_words_each_has(tenants, create):
    create("acme", "beta")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso", "ORA7"]))
    listed = tenants.dispatch("tenant.list")
    counts = {t["name"]: t["word_count"] for t in ok(listed)["tenants"]}
    assert counts == {"personal": 0, "acme": 2, "beta": 0}
    shown = tenants.dispatch("tenant.show", name="acme")
    assert ok(shown)["word_count"] == 2
    assert "Contoso" not in json.dumps([listed.to_dict(), shown.to_dict()])


# -- a tenant's own session --------------------------------------------------------------------


def test_a_tenants_own_session_reads_and_changes_its_settings(create):
    create("acme", "beta")
    with in_level("acme") as acme:
        change = acme.dispatch(SET, name="acme", words=["Contoso"])
        ok(change)
        assert words(acme) == ["Contoso"]
        ok(acme.dispatch(UNDO, name="acme", run_id=change.run_id))
        assert words(acme) == []


@pytest.mark.parametrize(("level", "how"), [("beta", {}), ("personal", {})])
def test_another_levels_session_reaches_no_settings_of_the_tenant(tenants, create, level, how):
    home = create("acme", "beta")
    change = tenants.dispatch(SET, name="acme", words=["Contoso"])
    before = rows(home)
    calls = {SHOW: {}, SET: {"words": ["x"]}, UNDO: {"run_id": change.run_id}}
    with in_level(level, **how) as d:
        for operation, params in calls.items():
            e = err(d.dispatch(operation, name="acme", **params))
            unknown = err(d.dispatch(operation, name="nope", **params))
            assert (e.code, e.category) == ("TENANT_COMMAND_IN_TENANT", ErrorCategory.PERMISSION)
            assert unknown.message == e.message.replace("acme", "nope")  # not even that it is there
            assert "Contoso" not in e.message + e.hint
        assert ok(d.dispatch(SHOW, name=level))["promote_words"] == []
    assert rows(home) == before


def test_personal_read_from_a_tenant_changes_nothing(create):
    create("acme")
    with in_level("personal", read_only=True) as d:
        assert ok(d.dispatch(SHOW, name="personal"))["word_count"] == 0
        assert err(d.dispatch(SET, name="personal", words=["x"])).code == "PERSONAL_READ_ONLY"


# -- a home an older toft made -----------------------------------------------------------------


def older_home(home: Path) -> None:
    """A tenant list as toft made it before tenants had settings (schema version 1)."""
    home.mkdir()
    with closing(sqlite3.connect(home / "tenants.sqlite", autocommit=True)) as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.execute(TenantCatalog.MIGRATIONS[0])
        con.executemany(
            "INSERT INTO tenants (name, display_name, status, created_at, archived_at) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                ("personal", None, "active", "2026-12-01T08:00:00+00:00", None),
                ("acme", "Acme Retail", "active", "2026-12-01T08:00:00+00:00", None),
                (
                    "old", None, "archived",
                    "2026-01-01T08:00:00+00:00", "2026-11-30T17:00:00+00:00",
                ),
            ],
        )  # fmt: skip
        con.execute("PRAGMA user_version = 1")


def test_a_home_made_before_there_were_settings_is_taken_over(tenants):
    home = toft_home()
    older_home(home)
    listed = ok(tenants.dispatch("tenant.list"))["tenants"]
    assert [(t["name"], t["status"], t["word_count"]) for t in listed] == [
        ("personal", "active", 0), ("acme", "active", 0), ("old", "archived", 0),
    ]  # fmt: skip
    assert listed[1]["display_name"] == "Acme Retail"
    ok(tenants.dispatch(SET, name="acme", words=["Contoso"]))
    assert words(tenants) == ["Contoso"] and words(tenants, "old") == []


def test_an_older_toft_refuses_the_new_list_and_leaves_it_whole(tenants, create):
    """An older toft knows one migration: it says to upgrade, and changes nothing."""
    home = create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["Contoso"]))

    class Older(TenantCatalog):
        MIGRATIONS = TenantCatalog.MIGRATIONS[:1]

    with pytest.raises(Exception, match="this toft knows 1") as e, Older.at(home):
        pass
    assert e.value.code == "CATALOG_TOO_NEW"
    assert words(tenants) == ["Contoso"]


# -- a copy for a backup, and back -----------------------------------------------------------------

COPY, BACK = "tenant.copy_settings", "tenant.restore_settings"


@dataclass(frozen=True, kw_only=True)
class PassOnParams(Params):
    op: str
    name: str
    given: Mapping[str, Any] = dataclasses.field(default_factory=dict)


class AsBackup(Handler):
    """What a backup does with the settings: it runs `op` as a child, with the call's value."""

    name = "backup.pass_on"
    module = "backup"
    safety_tier = "S1"
    params_cls = PassOnParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        got = self.context.dispatch(p.op, request.value, name=p.name, **p.given)
        return Outcome(value=got.value, report=dict(got.report), warnings=got.warnings)


def as_backup(name: str = "acme", **how: Any) -> Dispatcher:
    d = in_level(name, **how)
    d.register(ModuleSpec("backup", ModuleConfig, (AsBackup,)))
    return d


def copied(name: str = "acme") -> ExecutionResult:
    with as_backup(name) as d:
        return d.dispatch(AsBackup.name, op=COPY, name=name)


def put_back(
    copy: Any, name: str = "acme", archived: bool = False, **given: Any
) -> ExecutionResult:
    with as_backup(name, archived=archived) as d:
        return d.dispatch(AsBackup.name, copy, op=BACK, name=name, given=given)


def test_a_copy_has_the_tenant_s_words_alone_and_none_that_an_undo_keeps(tenants, create):
    create("acme"), create("beta")
    ok(tenants.dispatch(SET, name="acme", words=["taken off", "ORA7"]))
    ok(tenants.dispatch(SET, name="acme", words=["ORA7", "Straße"]))
    ok(tenants.dispatch(SET, name="beta", words=["Beta Bank"]))
    got = copied()
    assert ok(got)["settings"] == {"promote_words": 2}  # how many, never which
    assert json.loads(got.value) == {"promote_words": ["ORA7", "Straße"]}
    assert json.loads(copied("beta").value) == {"promote_words": ["Beta Bank"]}
    create("gamma")
    assert (ok(copied("gamma"))["settings"], copied("gamma").value) == ({}, b"{}")


def test_what_a_copy_has_is_put_back_and_can_be_undone(tenants, create):
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["ORA7", "Acme"]))
    copy = copied().value
    ok(tenants.dispatch(SET, name="acme", words=["acme", "newer", "newest"]))
    would = ok(put_back(copy, dry_run=True))
    assert (would["word_count"], would["added"], would["removed"]) == (2, 1, 2)
    assert (would["changed"], would["undo"]) == (["promote_words"], None)
    assert words(tenants) == ["acme", "newer", "newest"]  # a dry run

    edit = last_change(tenants)["edit"]
    done = ok(put_back(copy))
    assert words(tenants) == ["ORA7", "Acme"]
    assert last_change(tenants)["edit"] == edit + 1  # a page that edits the list is told
    assert done == {**would, "dry_run": False, "undo": last_change(tenants)["undo"]}
    ok(tenants.dispatch(UNDO, name="acme", run_id=done["undo"]))
    assert words(tenants) == ["acme", "newer", "newest"]


def test_the_same_settings_put_back_are_no_change(tenants, create):
    home = create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["ORA7"]))
    before = rows(home)
    done = ok(put_back(copied().value))
    assert (done["changed"], done["undo"], rows(home)) == ([], None, before)


def test_a_tenant_that_had_no_words_has_none_again(tenants, create):
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["ORA7"]))
    assert ok(put_back(b"{}"))["removed"] == 1
    assert words(tenants) == []


@pytest.mark.parametrize(
    "copy", [b"", b"[]", b'{"promote_words": "ORA7"}', b'{"promote_words": [7]}', b"\xff", None]
)
def test_a_copy_that_is_none_changes_nothing_and_is_not_quoted(tenants, create, copy):
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["ORA7"]))
    refused = err(put_back(copy))
    assert refused.code == "SETTINGS_UNREADABLE" and "ORA7" not in str(refused)
    assert words(tenants) == ["ORA7"]


def mark(tenants: Dispatcher, name: str = "acme") -> tuple[int, str | None]:
    shown = ok(tenants.dispatch("tenant.show", name=name))
    return shown["number"], shown["colour"]


def test_a_copy_says_the_number_and_the_colour_beside_the_settings(tenants, create):
    create("acme")
    assert ok(copied()) == {"settings": {}, "number": 2, "colour": "blue"}
    # personal's are the same everywhere
    assert ok(copied("personal")) == {"settings": {}, "number": None, "colour": None}


def test_the_number_and_the_colour_come_back_and_each_change_is_said(tenants, create):
    """Before it and after: from then on another key opens the tenant in the console."""
    create("acme")
    would = put_back(b"{}", number=7, colour="olive", dry_run=True)
    assert mark(tenants) == (2, "blue")
    done = put_back(b"{}", number=7, colour="olive")
    assert mark(tenants) == (7, "olive")
    for said, verb in ((would, "would"), (done, "has the number 7 again")):
        number, colour = said.warnings
        assert (number.code, colour.code) == ("NUMBER_CHANGED", "COLOUR_CHANGED")
        assert verb in number.message and "7" in number.message and "2" in number.message
        assert "olive" in colour.message and "blue" in colour.message
        assert "Alt+7" in str(number.hint) and "set-colour acme blue" in str(colour.hint)
    assert put_back(b"{}", number=7, colour="olive").warnings == ()  # nothing to say
    (far, _) = put_back(b"{}", number=12, colour="blue").warnings
    assert "Ctrl+K" in str(far.hint) and "Alt+12" not in str(far.hint)
    assert put_back(b"{}").warnings == () and mark(tenants) == (12, "blue")  # an older toft's
    assert put_back(b"{}", "personal", number=9, colour="wine").warnings == ()
    assert mark(tenants, "personal") == (1, None)


def test_what_another_tenant_has_stays_with_it(tenants, create):
    create("acme", "beta")
    for how in ({"dry_run": True}, {}):
        said = put_back(b"{}", number=3, colour="brown", **how)
        assert [w.code for w in said.warnings] == ["NUMBER_KEPT", "COLOUR_KEPT"], how
        assert "beta" not in str(said)
    assert (mark(tenants), mark(tenants, "beta")) == ((2, "blue"), (3, "brown"))


@pytest.mark.parametrize("number", [0, 1, -2, 1_000_000, 99999999999999999999])
def test_a_number_or_a_colour_that_is_none_leaves_the_tenant_its_own(tenants, create, number):
    """A later toft may have more colours, and a file may say anything: the rest comes back."""
    create("acme")
    ok(tenants.dispatch(SET, name="acme", words=["ORA7"]))
    for how in ({"dry_run": True}, {}):
        said = put_back(b'{"promote_words": ["Acme"]}', number=number, colour="gold", **how)
        assert [w.code for w in said.warnings] == ["NUMBER_KEPT", "COLOUR_KEPT"], how
        assert "keeps its number 2" in said.warnings[0].message
        assert "stays blue" in said.warnings[1].message and "gold" not in str(said)
    assert mark(tenants) == (2, "blue") and words(tenants) == ["Acme"]


def test_only_the_backup_module_copies_settings_and_only_its_own_level_s(tenants, create):
    create("acme"), create("beta")
    for op in (COPY, BACK):
        with in_level("acme") as d:
            assert err(d.dispatch(op, name="acme")).code == "CHILD_ONLY"
        with as_backup("acme") as d:
            refused = err(d.dispatch(AsBackup.name, b"{}", op=op, name="beta"))
            assert refused.code == "TENANT_COMMAND_IN_TENANT"
    assert err(put_back(b"{}", archived=True)).code == "TENANT_ARCHIVED"


class AsAnother(AsBackup):
    name = "another.pass_on"
    module = "another"


@pytest.mark.parametrize("op", [COPY, BACK])
def test_no_other_module_copies_a_tenant_s_settings_or_puts_them_back(tenants, create, op):
    create("acme")
    with in_level("acme") as d:
        d.register(ModuleSpec("another", ModuleConfig, (AsAnother,)))
        assert err(d.dispatch(AsAnother.name, b"{}", op=op, name="acme")).code == "NOT_FOR_CALLER"
