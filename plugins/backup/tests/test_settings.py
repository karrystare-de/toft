"""A level's settings, which are in the tenant list and not in its folder: its promote word list
is in its backup, comes back with it, and is told to nobody."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantCatalog, toft_home
from toft.session import Session, TenantCommands
from toft.tenants import settings
from toft.testing import make_tenants

from .conftest import back_up, failed, level, ok, place, restore, session

THEN, NOW = ["Acme Retail", "ORA7"], ["acme retail", "NEWER-HOST", "NEWEST-HOST"]


def words(s: Session, name: str = "t") -> list[str]:
    return ok(s.dispatch("tenant.settings", name=name))["promote_words"]


def set_words(s: Session, *given: str, name: str = "t") -> None:
    assert s.dispatch("tenant.set_promote_words", name=name, words=list(given)).ok


def codes(result: ExecutionResult) -> list[str]:
    return [w.code for w in result.warnings]


@pytest.fixture
def name(filled) -> str:
    """A backup of a level whose promote words changed since."""
    set_words(filled, *THEN)
    made = back_up(filled)
    set_words(filled, *NOW)
    return made


def test_a_backup_has_the_level_s_own_words_and_says_only_how_many(filled):
    make_tenants("beta")
    with TenantCommands() as tenants:
        given: dict[str, Any] = {"name": "beta", "words": ["BETA-BANK"]}
        ok(tenants.dispatch("tenant.set_promote_words", **given))
    set_words(filled, "TAKEN-OFF", *THEN)
    set_words(filled, *THEN)  # an undo still knows the first
    would = ok(filled.dispatch("backup.create", dry_run=True))
    made = filled.dispatch("backup.create", passphrase="a passphrase")
    assert would["holds"]["settings"] == ok(made)["holds"]["settings"] == {"promote_words": 2}
    folder = place() / made.report["name"]
    # just so: a toft from before there were numbers and colours takes all in it for settings
    assert (folder / "settings.json").read_bytes() == b'{"promote_words": ["Acme Retail", "ORA7"]}'

    files = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*.*")}
    for word in ("BETA-BANK", "TAKEN-OFF"):
        assert [f for f, data in files.items() if word.encode() in data] == []
    assert [f for f, data in files.items() if b"ORA7" in data] == ["settings.json"]
    assert "ORA7" not in str(made) and "ORA7" not in str(filled.dispatch("backup.list"))
    done = str(restore(filled, made.report["name"]))
    runs = b"".join(p.read_bytes() for p in (level() / "catalogs").glob("runs.sqlite*"))
    assert "ORA7" not in done and b"ORA7" not in runs


def test_a_restore_brings_the_words_back_and_says_how_many_go(filled, name):
    would = restore(filled, name, dry_run=True)
    assert ok(would)["holds"]["settings"] == {"promote_words": 2}
    (warning,) = would.warnings
    assert warning.code == "PROMOTE_WORDS_TAKEN_OFF" and warning.message.startswith("2 ")
    assert "once it is restored" in warning.message  # it is not yet
    assert words(filled) == NOW

    done = restore(filled, name)
    assert words(filled) == THEN and codes(done) == ["PROMOTE_WORDS_TAKEN_OFF"]
    aside = level() / "replaced" / ok(done)["replaced_level"]
    assert json.loads((aside / "settings.json").read_bytes()) == {"promote_words": NOW}
    # the hint gives the command that has today's list back
    undo = done.warnings[0].hint.split("toft tenant undo-settings t ")[1].split()[0]
    ok(filled.dispatch("tenant.undo_settings", name="t", run_id=undo))
    assert words(filled) == NOW


def test_the_level_that_was_replaced_brings_its_words_back_too(filled, name):
    aside = ok(restore(filled, name))["replaced_level"]
    result = restore(filled, aside)
    assert words(filled) == NOW and codes(result) == ["PROMOTE_WORDS_TAKEN_OFF"]  # ORA7


def test_words_that_only_come_are_no_warning(filled, name):
    set_words(filled)
    assert codes(restore(filled, name)) == [] and words(filled) == THEN


def old_list() -> None:
    """Make the tenant list one that an earlier toft made, with no settings, number or colour."""
    with closing(sqlite3.connect(toft_home() / "tenants.sqlite")) as con, con:
        con.execute("DROP TABLE settings")
        con.execute("DROP TRIGGER tenants_marked")
        con.execute("DROP INDEX tenants_number")
        for column in ("number", "colour"):
            con.execute(f"ALTER TABLE tenants DROP COLUMN {column}")
        con.execute("PRAGMA user_version = 1")
    assert len(TenantCatalog.MIGRATIONS) == 3


def test_a_home_whose_tenant_list_an_earlier_toft_made_takes_the_words(filled, name):
    filled.close()
    old_list()
    with session() as s:
        ok(restore(s, name))
        assert words(s) == THEN


def test_a_level_backed_up_before_there_were_settings_has_none_again(s):
    s.close()
    old_list()
    with session() as again:
        name = back_up(again)
        assert (place() / name / "settings.json").read_bytes() == b"{}"
        set_words(again, *THEN)
        assert codes(restore(again, name)) == ["PROMOTE_WORDS_TAKEN_OFF"]
        assert words(again) == []


@pytest.mark.parametrize("bad", [b"", b"{}", None])
def test_settings_that_are_not_the_ones_backed_up_restore_nothing(filled, name, bad):
    file = place() / name / "settings.json"
    file.unlink() if bad is None else file.write_bytes(bad)
    failed(restore(filled, name), "BACKUP_DAMAGED")
    failed(restore(filled, name, dry_run=True), "BACKUP_DAMAGED")
    assert words(filled) == NOW and not (level() / "replaced").exists()


def test_settings_that_are_refused_leave_the_level_restored_and_say_so(filled, name, monkeypatch):
    real = settings.put_back

    def refuse(*args: Any, **how: Any) -> Any:
        if how["dry_run"]:
            return real(*args, **how)
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "locked", "Try again.")

    with monkeypatch.context() as mp:
        mp.setattr(settings, "put_back", refuse)
        result = restore(filled, name)
    assert result.status is Status.PARTIAL and result.report["secrets"] == 1
    (error,) = result.errors
    assert error.code == "CATALOG_BUSY" and "settings" in error.hint
    assert ok(filled.dispatch("lookups.get", name="currency"))["value"] == "VND"
    (warning,) = filled.dispatch("backup.doctor").warnings
    assert warning.code == "RESTORE_UNFINISHED" and "settings" in warning.message
    restore(filled, name).raise_for_error()
    assert words(filled) == THEN and filled.dispatch("backup.doctor").warnings == ()


# -- the tenant's number and colour ----------------------------------------------------------------


def mark(name: str = "t") -> tuple[int, str]:
    with TenantCommands() as tenants:
        shown = ok(tenants.dispatch("tenant.show", name=name))
    return shown["number"], shown["colour"]


def set_colour(name: str, colour: str) -> None:
    with TenantCommands() as tenants:
        ok(tenants.dispatch("tenant.set_colour", name=name, colour=colour))


def manifest(name: str) -> dict[str, Any]:
    return json.loads((place() / name / "backup.json").read_bytes())


def says(name: str, **changes: Any) -> None:
    """Have the manifest of the backup say something else; `...` takes the field out."""
    body = {k: v for k, v in (manifest(name) | changes).items() if v is not ...}
    (place() / name / "backup.json").write_text(json.dumps(body), encoding="utf-8")


def test_the_colour_it_had_comes_back_with_the_level_and_goes_with_it_again(filled):
    made = back_up(filled)
    assert (manifest(made)["number"], manifest(made)["colour"]) == (2, "blue")
    set_colour("t", "wine")
    assert codes(restore(filled, made, dry_run=True)) == ["COLOUR_CHANGED"] and mark() == (
        2,
        "wine",
    )
    done = restore(filled, made)
    assert codes(done) == ["COLOUR_CHANGED"] and mark() == (2, "blue")
    ok(restore(filled, ok(done)["replaced_level"]))
    assert mark() == (2, "wine")


def test_a_colour_that_another_tenant_has_by_then_stays_with_it_and_that_is_said(filled):
    make_tenants("beta")
    made = back_up(filled)
    set_colour("t", "brown")  # beta's, which is blue from now on
    would = restore(filled, made, dry_run=True)
    done = restore(filled, made)
    assert codes(would) == codes(done) == ["COLOUR_KEPT"]
    (kept,) = done.warnings
    assert "stays brown" in kept.message and "toft tenant set-colour t blue" in kept.hint
    assert "beta" not in str(done)  # a level is told of no other
    assert (mark(), mark("beta")) == ((2, "brown"), (3, "blue"))


def test_a_level_brought_to_another_home_has_its_number_and_colour_again(filled, monkeypatch):
    """The tenants were made there in another order, so one has the number that another had here."""
    make_tenants("beta", "cobalt")
    set_colour("t", "navy")
    made = back_up(filled)
    filled.close()
    monkeypatch.setenv("TOFT_HOME", str(toft_home().parent / "another"))
    make_tenants("beta", "t")
    assert (mark("beta"), mark()) == ((2, "blue"), (3, "brown"))
    with session() as s:
        result = restore(s, made)
        assert result.ok, result.errors
    assert {"NUMBER_KEPT", "COLOUR_CHANGED"} <= {*codes(result)}
    assert not {"NUMBER_CHANGED", "COLOUR_KEPT"} & {*codes(result)}
    assert (mark("beta"), mark()) == ((2, "blue"), (3, "navy"))


def test_a_backup_of_a_toft_that_had_no_colours_leaves_the_tenant_its_own(filled):
    made = back_up(filled)
    says(made, number=..., colour=...)
    set_colour("t", "wine")
    assert codes(restore(filled, made)) == [] and mark() == (2, "wine")


@pytest.mark.parametrize(
    ("number", "colour"), [(0, "gold"), ("2", ["blue"]), (True, 7), (10**30, "blue " * 50)]
)
def test_a_number_or_colour_that_is_none_keeps_nothing_else_from_coming_back(
    filled, name, number, colour
):
    """A later toft may have more colours, and the file may say anything."""
    says(name, number=number, colour=colour)
    set_colour("t", "wine")
    for how in ({"dry_run": True}, {}):
        said = restore(filled, name, **how)
        assert codes(said) == ["PROMOTE_WORDS_TAKEN_OFF", "NUMBER_KEPT", "COLOUR_KEPT"], how
        assert "gold" not in str(said) and "blue" not in str(said)
    assert mark() == (2, "wine") and words(filled) == THEN


def test_a_backup_names_no_other_tenant(filled):
    """The history in it has each call that changed the tenant's colour."""
    others = ("zanzibar", "quokkabank")
    make_tenants(*others)
    with TenantCommands() as tenants:
        for colour, other, went in (
            ("brown", "zanzibar", True),
            ("teal", "quokkabank", True),
            ("blue", "quokkabank", False),
        ):
            given = {"name": "t", "colour": colour, "swap_with": other}
            assert tenants.dispatch("tenant.set_colour", **given).ok is went
    ok(restore(filled, back_up(filled)))
    made = place() / back_up(filled)
    files = [p for p in made.rglob("*") if p.is_file()]
    assert [p.name for p in files if b"tenant.set_colour" in p.read_bytes()] == ["runs.sqlite"]
    assert not [(p.name, n) for p in files for n in others if n.encode() in p.read_bytes()]
