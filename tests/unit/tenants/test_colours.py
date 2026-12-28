"""A tenant's number and colour (ticket 134): given as it is made, kept for good, and the colour
changed by its owner; and how a tenant list that an older toft made gets them."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantCatalog, TenantColour, toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.session import Session, TenantCommands
from toft.tenants import MODULE

SET = "tenant.set_colour"
ORDER = ["blue", "brown", "teal", "pink", "olive", "wine", "navy", "slate"]
NAMES = ["acme", "beta", "cobalt", "dune", "ember", "fjord", "gale", "harbor", "iris", "juno"]


def ok(result: ExecutionResult) -> Mapping[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return result.report


def err(result: ExecutionResult) -> Issue:
    assert result.status is Status.FAILED
    (error,) = result.errors
    assert error.hint  # every refusal says how to fix it
    return error


def listed(d: Dispatcher) -> list[Mapping[str, Any]]:
    return ok(d.dispatch("tenant.list"))["tenants"]


def numbers(d: Dispatcher) -> dict[str, int]:
    return {t["name"]: t["number"] for t in listed(d)}


def colours(d: Dispatcher) -> dict[str, str | None]:
    return {t["name"]: t["colour"] for t in listed(d) if not t["personal"]}


# -- as a tenant is made ---------------------------------------------------------------------------


def test_each_tenant_gets_the_next_number_and_the_next_colour(tenants, create):
    create("cobalt", "acme")
    made = ok(tenants.dispatch("tenant.create", name="beta"))
    assert (made["number"], made["colour"]) == (4, "teal")
    # in the order of their numbers, which is not that of their names
    assert [(t["name"], t["number"], t["colour"]) for t in listed(tenants)] == [
        ("personal", 1, None), ("cobalt", 2, "blue"), ("acme", 3, "brown"), ("beta", 4, "teal"),
    ]  # fmt: skip
    shown = ok(tenants.dispatch("tenant.show", name="acme"))
    assert (shown["number"], shown["colour"]) == (3, "brown")


def test_no_two_are_alike_until_the_set_is_used_up_and_then_they_repeat(tenants, create):
    create(*NAMES)
    assert [*TenantColour] == ORDER
    assert [*colours(tenants).values()] == [*ORDER, "blue", "brown"]
    assert [*numbers(tenants).values()] == list(range(1, 12))


def test_an_archived_tenant_keeps_both_and_a_new_one_gets_neither(tenants, create):
    create("acme", "beta")
    ok(tenants.dispatch("tenant.archive", name="acme"))
    create("cobalt")
    assert numbers(tenants) == {"personal": 1, "acme": 2, "beta": 3, "cobalt": 4}
    assert colours(tenants) == {"acme": "blue", "beta": "brown", "cobalt": "teal"}
    back = ok(tenants.dispatch("tenant.unarchive", name="acme"))
    assert (back["number"], back["colour"]) == (2, "blue")


def test_with_the_set_used_up_the_colour_of_an_archived_one_comes_first(tenants, create):
    """Only the others stand side by side in the switcher."""
    create(*NAMES[:8])
    for name in ("cobalt", "gale"):
        ok(tenants.dispatch("tenant.archive", name=name))
    create(*NAMES[8:])
    assert colours(tenants)["iris"] == "teal" and colours(tenants)["juno"] == "navy"


def test_a_number_nobody_has_any_more_is_given_again_the_lowest_first(tenants, create):
    """toft deletes no tenant: a row can only be taken out by hand."""
    home = create("acme", "beta", "cobalt", "dune")
    with closing(sqlite3.connect(home / "tenants.sqlite", autocommit=True)) as con:
        con.execute("DELETE FROM tenants WHERE name IN ('beta', 'dune')")
    create("ember")
    assert numbers(tenants) == {"personal": 1, "acme": 2, "ember": 3, "cobalt": 4}
    assert colours(tenants)["ember"] == "brown"


def test_no_number_is_ever_that_of_two(tenants, create):
    create("acme", "beta")
    with TenantCatalog.at(toft_home()) as catalog, pytest.raises(HandlerError) as refused:
        catalog.set_number("beta", 2)
    assert refused.value.code == "CATALOG_DUPLICATE"
    assert numbers(tenants) == {"personal": 1, "acme": 2, "beta": 3}


def test_tenants_made_at_once_get_a_number_and_a_colour_each():
    def make(name: str) -> None:
        with Dispatcher(None, {}, NullRunStore()) as d:
            d.register(MODULE)
            d.dispatch("tenant.create", name=name).raise_for_error()

    threads = [threading.Thread(target=make, args=(name,)) for name in NAMES[:8]]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with TenantCommands() as d:
        assert sorted(numbers(d).values()) == list(range(1, 10))
        assert sorted(colours(d).values()) == sorted(ORDER)


# -- a colour that its owner picks -----------------------------------------------------------------


def test_a_colour_that_nobody_has_is_just_taken(tenants, create):
    create("acme", "beta")
    changed = ok(tenants.dispatch(SET, name="acme", colour="slate"))
    assert (changed["colour"], changed["was"]) == ("slate", "blue")
    assert (changed["swapped_with"], changed["changed"]) == (None, True)
    assert colours(tenants) == {"acme": "slate", "beta": "brown"}
    create("cobalt")
    assert colours(tenants)["cobalt"] == "blue"  # it is free again


@pytest.mark.parametrize("archived", [False, True])
def test_a_colour_that_another_tenant_has_is_swapped_with_it(tenants, create, archived):
    create("acme", "beta", "cobalt")
    if archived:
        ok(tenants.dispatch("tenant.archive", name="beta"))
    changed = ok(tenants.dispatch(SET, name="acme", colour="brown"))
    assert (changed["swapped_with"], changed["was"]) == ("beta", "blue")
    assert colours(tenants) == {"acme": "brown", "beta": "blue", "cobalt": "teal"}
    assert numbers(tenants) == {"personal": 1, "acme": 2, "beta": 3, "cobalt": 4}
    # the same again, the other way round, is as it was
    assert ok(tenants.dispatch(SET, name="acme", colour="blue"))["swapped_with"] == "beta"
    assert colours(tenants) == {"acme": "blue", "beta": "brown", "cobalt": "teal"}


def test_a_dry_run_says_what_would_change_and_changes_nothing(tenants, create):
    """A swap is of two tenants, and one of them was not named."""
    create("acme", "beta")
    before = listed(tenants)
    would = ok(tenants.dispatch(SET, name="acme", colour="brown", dry_run=True))
    assert listed(tenants) == before
    e = err(tenants.dispatch(SET, name="acme", colour="brown", swap_with="acme", dry_run=True))
    assert e.code == "COLOUR_NOT_THERE"  # it is refused what the command is
    done = ok(tenants.dispatch(SET, name="acme", colour="brown"))
    assert (would["dry_run"], done["dry_run"]) == (True, False)
    assert {**would, "dry_run": False} == done and done["swapped_with"] == "beta"


def test_what_it_was_and_whom_it_swapped_with_undo_any_swap(tenants, create):
    """With more tenants than colours the colour alone may find another one."""
    create(*NAMES)
    ok(tenants.dispatch("tenant.archive", name="beta"))
    before = colours(tenants)
    for name in NAMES:
        for colour in ORDER:
            done = ok(tenants.dispatch(SET, name=name, colour=colour))
            back = {"colour": done["was"], "swap_with": done["swapped_with"]}
            ok(tenants.dispatch(SET, name=name, **back))
            assert colours(tenants) == before, (name, colour)


def test_a_swap_that_fails_half_way_leaves_both_as_they_were(tenants, create, monkeypatch):
    create("acme", "beta")
    paint = TenantCatalog.set_colour

    def fail_at_the_second(catalog: TenantCatalog, name: str, colour: TenantColour) -> None:
        if name == "beta":
            raise OSError("no room on the disk")
        paint(catalog, name, colour)

    with monkeypatch.context() as patched:
        patched.setattr(TenantCatalog, "set_colour", fail_at_the_second)
        assert tenants.dispatch(SET, name="acme", colour="brown").status is Status.FAILED
    assert colours(tenants) == {"acme": "blue", "beta": "brown"}


def test_an_archived_tenant_can_be_given_another_colour_too(tenants, create):
    create("acme", "beta")
    ok(tenants.dispatch("tenant.archive", name="acme"))
    assert ok(tenants.dispatch(SET, name="acme", colour="brown"))["status"] == "archived"
    assert colours(tenants) == {"acme": "brown", "beta": "blue"}


def test_the_colour_it_has_is_no_change(tenants, create):
    create("acme", "beta")
    same = ok(tenants.dispatch(SET, name="acme", colour="blue"))
    assert (same["changed"], same["swapped_with"], same["was"]) == (False, None, "blue")
    assert colours(tenants) == {"acme": "blue", "beta": "brown"}


def test_of_several_that_have_it_the_first_active_one_swaps_or_the_one_that_is_named(
    tenants, create
):
    create(*NAMES)  # iris is blue as acme is, juno brown as beta is
    ok(tenants.dispatch("tenant.archive", name="beta"))
    assert ok(tenants.dispatch(SET, name="acme", colour="brown"))["swapped_with"] == "juno"
    again = ok(tenants.dispatch(SET, name="acme", colour="blue", swap_with="iris"))
    assert again["swapped_with"] == "iris"
    now = colours(tenants)
    assert (now["acme"], now["iris"], now["juno"], now["beta"]) == (
        "blue",
        "brown",
        "blue",
        "brown",
    )
    assert Counter(now.values()) == Counter([*ORDER, "blue", "brown"])


def test_one_named_to_swap_with_that_has_not_the_colour_is_refused(tenants, create):
    create("acme", "beta", "cobalt")
    for other in ("cobalt", "acme", "personal"):
        e = err(tenants.dispatch(SET, name="acme", colour="brown", swap_with=other))
        assert e.code == "COLOUR_NOT_THERE" and "brown" in e.message, other
    assert colours(tenants) == {"acme": "blue", "beta": "brown", "cobalt": "teal"}


@pytest.mark.parametrize("colour", ["brown", "blue", "olive"], ids=["taken", "its own", "free"])
def test_one_named_to_swap_with_that_is_not_there_is_named_with_the_closest(
    tenants, create, colour
):
    create("acme", "beta", "cobalt")
    before = colours(tenants)
    e = err(tenants.dispatch(SET, name="acme", colour=colour, swap_with="cobolt", dry_run=True))
    assert e.code == "TENANT_NOT_FOUND" and "'cobolt'" in e.message
    assert "Did you mean `cobalt`?" in e.hint
    assert colours(tenants) == before


def test_a_colour_that_only_a_later_toft_has_shuts_nobody_out(tenants, create):
    """A tenant has it by name, as that toft wrote it; every other command goes on, and it is
    swapped as any other is, so that toft finds it again."""
    home = create("acme", "beta", "cobalt")
    with closing(sqlite3.connect(home / "tenants.sqlite", autocommit=True)) as con:
        con.execute("UPDATE tenants SET colour = 'gold' WHERE name = 'acme'")
    assert colours(tenants) == {"acme": "gold", "beta": "brown", "cobalt": "teal"}
    with Session("acme") as gold, Session("beta") as other:
        assert ok(gold.read("runs.list")) and ok(other.read("runs.list"))
    create("dune")
    assert colours(tenants)["dune"] == "blue"
    swapped = ok(tenants.dispatch(SET, name="acme", colour="brown"))
    assert (swapped["was"], swapped["swapped_with"]) == ("gold", "beta")
    assert colours(tenants) == {"acme": "brown", "beta": "gold", "cobalt": "teal", "dune": "blue"}
    assert err(tenants.dispatch(SET, name="acme", colour="gold")).code == "INVALID_PARAMS"


def test_personal_keeps_its_own_colour(tenants, create):
    create("acme")
    e = err(tenants.dispatch(SET, name="personal", colour="blue"))
    assert (e.code, e.category) == ("PERSONAL_HAS_ITS_COLOUR", ErrorCategory.UNSUPPORTED)
    assert colours(tenants) == {"acme": "blue"}


def test_a_colour_there_is_not_and_a_tenant_there_is_not_are_refused(tenants, create):
    create("acme")
    e = err(tenants.dispatch(SET, name="acme", colour="bleu"))
    assert e.code == "INVALID_PARAMS" and all(colour in e.message + e.hint for colour in ORDER)
    assert err(tenants.dispatch(SET, name="acmee", colour="teal")).code == "TENANT_NOT_FOUND"
    assert colours(tenants) == {"acme": "blue"}


def test_a_process_held_to_one_tenant_changes_no_others_colour(tenants, create, monkeypatch):
    create("acme", "beta")
    monkeypatch.setenv("TOFT_TENANT", "acme")
    e = err(tenants.dispatch(SET, name="beta", colour="teal"))
    assert e.code == "TENANT_LOCKED"
    for more in ({}, {"swap_with": "beta"}, {"swap_with": "nobody"}):
        e = err(tenants.dispatch(SET, name="acme", colour="brown", **more))
        assert e.code == "TENANT_LOCKED" and "beta" not in e.message + e.hint
    assert ok(tenants.dispatch(SET, name="acme", colour="teal"))["changed"] is True
    monkeypatch.delenv("TOFT_TENANT")
    assert colours(tenants) == {"acme": "teal", "beta": "brown"}


def test_a_change_stands_in_the_history_of_its_tenant_and_names_no_other(create, monkeypatch):
    """Whom it swapped with, whom it was asked to, and who has the colour: a tenant's history,
    which its backup takes along, says none of it, however the command ended."""
    others = ("zanzibar", "quokkabank")
    home = create("acme", *others)

    def broken(catalog: TenantCatalog, name: str, colour: TenantColour) -> None:
        raise RuntimeError(f"no colour for {name} beside zanzibar")

    with TenantCommands() as d:
        assert ok(d.dispatch(SET, name="acme", colour="brown"))["swapped_with"] == "zanzibar"
        assert ok(d.dispatch(SET, name="acme", colour="teal", swap_with="quokkabank"))
        assert ok(d.dispatch(SET, name="acme", colour="teal", swap_with="zanzibar"))
        refused = err(d.dispatch(SET, name="acme", colour="blue", swap_with="quokkabank"))
        assert refused.code == "COLOUR_NOT_THERE" and "toft tenant list" in str(refused.hint)
        assert not [name for name in others if name in f"{refused.message} {refused.hint}"]
        absent = err(d.dispatch(SET, name="acme", colour="blue", swap_with="zanzibarr"))
        assert absent.code == "TENANT_NOT_FOUND" and "zanzibar" in absent.hint
        for wrong in ({"colour": "zanzibar"}, {"colour": "blue", "swap": "zanzibar"}):
            assert err(d.dispatch(SET, name="acme", **wrong)).code == "INVALID_PARAMS"
        with monkeypatch.context() as patched:
            patched.setattr(TenantCatalog, "set_colour", broken)
            crashed = err(d.dispatch(SET, name="acme", colour="blue", swap_with="zanzibar"))
            assert crashed.code == "UNEXPECTED_ERROR"
        with monkeypatch.context() as patched:
            patched.setenv("TOFT_TENANT", "zanzibar")
            assert err(d.dispatch(SET, name="acme", colour="blue")).code == "TENANT_LOCKED"
    with Session("acme") as s:
        runs = ok(s.read("runs.list", all=True))["runs"]
        shown = ok(s.read("runs.show", run_id=runs[-1]["run_id"]))
        assert {run["operation"] for run in runs} == {SET} and len(runs) >= 5
        assert {"colour": "brown", "was": "blue"}.items() <= shown["result"]["report"].items()
        # and a session, which is in one tenant, changes none
        assert err(s.dispatch(SET, name="acme", colour="teal")).code == "TENANT_COMMAND_IN_TENANT"
    held = [p for p in (home / "tenants" / "acme").rglob("*") if p.is_file()]
    assert b"tenant.set_colour" in (home / "tenants/acme/catalogs/runs.sqlite").read_bytes()
    assert not [(p.name, n) for p in held for n in others if n.encode() in p.read_bytes()]


# -- a home an older toft made ---------------------------------------------------------------------


THEN = "2026-12-01T08:00:00+00:00"
# What the tenants of today get, in their order. Written out, and not `ORDER`: that one goes with
# the colours toft has, and what a migration gave stays what it was when a colour comes or goes.
GIVEN = ["blue", "brown", "teal", "pink", "olive", "wine", "navy", "slate"]


def older_home(names: Sequence[str], archived: Sequence[str] = (), *, version: int = 2) -> Path:
    """A tenant list as toft made it before a tenant had a number (schema version 2), its rows
    in another order than their names', with a promote word in the first."""
    home = toft_home()
    home.mkdir()
    with closing(sqlite3.connect(home / "tenants.sqlite", autocommit=True)) as con:
        con.execute("PRAGMA journal_mode = WAL")
        for migration in TenantCatalog.MIGRATIONS[:version]:
            con.execute(migration)
        con.executemany(
            "INSERT INTO tenants (name, status, created_at, archived_at) VALUES (?, ?, ?, ?)",
            [(name, "archived" if name in archived else "active", THEN,
              THEN if name in archived else None) for name in reversed(names)],
        )  # fmt: skip
        if version > 1:
            con.execute(
                "INSERT INTO settings VALUES (?, 'promote_words', '[\"Contoso\"]', 1, ?, 'R1', '')",
                (next(name for name in names if name != "personal"), THEN),
            )
        con.execute(f"PRAGMA user_version = {version}")
    return home


def raw(home: Path) -> tuple[int, list[str], int]:
    """The list's schema version, the columns of a tenant and how many there are."""
    with closing(sqlite3.connect(home / "tenants.sqlite")) as con:
        (version,) = con.execute("PRAGMA user_version").fetchone()
        columns = [row[1] for row in con.execute("PRAGMA table_info(tenants)")]
        (count,) = con.execute("SELECT count(*) FROM tenants").fetchone()
    return version, columns, count


@pytest.mark.parametrize("version", [1, 2])
def test_todays_tenants_get_theirs_in_the_order_they_stood_in(tenants, version):
    """By name, personal first and the archived ones among them, as the console's switcher had
    them: Alt+2 opens what it opened the day before."""
    older_home(["personal", *NAMES], archived=["beta"], version=version)
    assert numbers(tenants) == {"personal": 1, **{name: at for at, name in enumerate(NAMES, 2)}}
    assert [*colours(tenants).values()] == [*GIVEN, "blue", "brown"]
    statuses = {t["name"]: (t["status"], t["archived_at"]) for t in listed(tenants)}
    assert statuses["beta"] == ("archived", THEN) and statuses["acme"] == ("active", None)
    if version > 1:
        settings = ok(tenants.dispatch("tenant.settings", name="acme"))
        assert settings["promote_words"] == ["Contoso"]
    assert ok(tenants.dispatch("tenant.create", name="aa"))["number"] == 12


def test_a_list_without_personal_leaves_it_its_number(tenants):
    older_home(["beta", "acme"])
    assert numbers(tenants) == {"acme": 2, "beta": 3}
    made = ok(tenants.dispatch("tenant.create", name="cobalt"))
    assert made["personal_created"] is True and made["number"] == 4
    assert numbers(tenants)["personal"] == 1


def test_an_empty_list_is_brought_up_to_date_too(tenants):
    home = toft_home()
    older_home_without_rows(home)
    assert listed(tenants) == []
    assert ok(tenants.dispatch("tenant.create", name="acme"))["number"] == 2


def older_home_without_rows(home: Path) -> None:
    home.mkdir()
    with closing(sqlite3.connect(home / "tenants.sqlite", autocommit=True)) as con:
        for migration in TenantCatalog.MIGRATIONS[:2]:
            con.execute(migration)
        con.execute("PRAGMA user_version = 2")


@pytest.mark.parametrize("there", [[], ["personal", "acme", "beta"]])
def test_a_tenant_that_an_older_toft_makes_as_the_list_is_upgraded_has_both_too(tenants, there):
    """It had the list open and waited for the lock, so it writes a row as it always did."""
    if there:
        older_home(there)
    else:
        older_home_without_rows(toft_home())
    listed(tenants)
    late = ["late", "later"] if there else ["personal", "late", "later"]
    with closing(sqlite3.connect(toft_home() / "tenants.sqlite", autocommit=True)) as con:
        con.executemany(
            "INSERT INTO tenants (name, display_name, status, created_at) VALUES (?, ?, ?, ?)",
            [(name, None, "active", THEN) for name in late],
        )
    at = {name: at for at, name in enumerate([*there, *late], 1)}
    assert numbers(tenants) == at
    assert colours(tenants) == {n: GIVEN[i - 2] for n, i in at.items() if n != "personal"}
    assert ok(tenants.dispatch(SET, name="late", colour="slate"))["changed"] is True
    assert ok(tenants.dispatch("tenant.create", name="next"))["number"] == len(at) + 1


KILLED = """
import os, sqlite3, sys
con = sqlite3.connect(sys.argv[1], autocommit=True)
con.execute("PRAGMA cache_size = 1")  # so what is not committed goes to the disk
con.execute("BEGIN IMMEDIATE")
con.executescript(sys.stdin.read())
con.execute("CREATE TABLE filler AS SELECT randomblob(900000) AS data")
os._exit(9)
"""


def test_an_upgrade_killed_before_its_end_leaves_the_list_as_it_was_and_the_next_one_does_it(
    tenants,
):
    """All of it is one transaction: a kill leaves none of it, and no open waits for the dead."""
    home = older_home(["personal", "acme", "beta"], archived=["beta"])
    before = raw(home)
    done = subprocess.run(
        [sys.executable, "-c", KILLED, os.fspath(home / "tenants.sqlite")],
        input=TenantCatalog.MIGRATIONS[2], text=True, capture_output=True, timeout=60,
    )  # fmt: skip
    assert done.returncode == 9, done.stderr
    assert raw(home) == before and before[0] == 2 and "number" not in before[1]
    assert numbers(tenants) == {"personal": 1, "acme": 2, "beta": 3}
    assert raw(home)[0] == len(TenantCatalog.MIGRATIONS)


def test_several_that_open_an_old_list_at_once_bring_it_up_to_date_once():
    home = older_home(["personal", *NAMES], archived=["beta"])
    seen: list[dict[str, int]] = []

    def look() -> None:
        with TenantCommands() as d:
            seen.append(numbers(d))

    threads = [threading.Thread(target=look) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(seen) == 6 and all(one == seen[0] for one in seen)
    assert raw(home)[2] == len(NAMES) + 1


def test_an_older_toft_refuses_the_new_list_and_leaves_it_whole(tenants, create):
    """The upgrade goes one way: an older toft says to upgrade, and changes nothing."""
    home = create("acme")

    class Older(TenantCatalog):
        MIGRATIONS = TenantCatalog.MIGRATIONS[:2]

    with pytest.raises(Exception, match="this toft knows 2") as e, Older.at(home):
        pass
    assert e.value.code == "CATALOG_TOO_NEW" and "upgrade toft" in e.value.hint
    assert numbers(tenants) == {"personal": 1, "acme": 2}
