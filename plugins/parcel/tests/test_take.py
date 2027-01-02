"""`parcel.take`: a parcel's things into a level of another toft, and what stays out of it."""

from __future__ import annotations

import hashlib
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from toft import modules
from toft.core.locks import LockFolder, unlock
from toft.session import Session
from toft.testing import failed, inline_session, ok
from toft_parcel import taking
from toft_parcel.catalog import BEGUN, DONE, ParcelCatalog

from .conftest import PASSWORD, PNG, export, file, note, parcel_of, take, warned
from .hostile import DOCUMENT, GOOD_DOCUMENT, GOOD_HEAD, HEAD, ID, LINE, but, good, packed, zipped

# Vietnamese in both forms, emoji of several parts, a line end of each kind, and none at the end
ODD = "Chào " + unicodedata.normalize("NFD", "Đặng Tuấn") + " 👩‍💻\r\nhai\rba\u2028bốn\n\n\tnăm  "


def rows(s: Session, module: str, sql: str) -> list[tuple[Any, ...]]:
    """What a catalog holds; nothing when there is none: to open it here would make one."""
    path = s.context.catalog_path(module)
    if not path.exists():
        return []
    with closing(sqlite3.connect(path)) as db:
        return db.execute(sql).fetchall()


def documents(s: Session) -> list[str]:
    return sorted(one["title"] for one in ok(s.dispatch("docs.list")).report["documents"])


def everything(s: Session) -> dict[str, Any]:
    """All that docs and artifacts keep of their things, but what is a computer's own (the run that
    made one, a mark for the undo), and the bytes of every library file."""
    files = s.context.root / "files"
    return {
        "versions": rows(s, "docs", "SELECT * FROM versions ORDER BY 1, 2"),
        "library": rows(
            s, "docs", "SELECT id, name, media, bytes, sha256, source, added_at FROM library_files"
        ),
        "artifacts": rows(
            s, "artifacts",
            "SELECT id, type, kind, name, status, tags, description, created_at, updated_at, stage "
            "FROM artifacts WHERE type != 'scope' ORDER BY id",
        ),
        "links": rows(
            s, "artifacts",
            "SELECT source_id, type, target, created_at, written_by, revision FROM links "
            "WHERE target NOT LIKE 'run:%' ORDER BY 1, 2, 3",
        ),
        "bytes": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files.rglob("*.png") if p.is_file()
        },
    }  # fmt: skip


def comes(report: dict[str, Any]) -> dict[str, str]:
    return {one["name"]: one["comes"] for one in report["things"]}


# -- there and back ------------------------------------------------------------------------------


def test_all_comes_out_as_it_went_in_byte_for_byte(work, home, out, clock):
    with work.level() as s:
        file(s, "logo.png")
        first = note(s, "Kafka naming", ODD, tags=["kafka"], description="How topics are called")
        for text in ("![[logo.png]]\r\n" + ODD, "[[Plan]] and ![[logo.png]]" + ODD):
            clock.move(hours=1)
            ok(s.dispatch("docs.save", doc=first, text=text))
        note(s, "Plan", "")
        ok(s.dispatch("docs.save", doc=first, text="[[Plan]], ![[logo.png]]\n" + ODD))
        ok(s.dispatch("artifacts.link", source="Plan", target="Kafka naming", type="related_to"))
        path = export(s, out, "Kafka naming", "Plan")
        before = everything(s)
    clock.move(days=3)
    with home.level() as s:
        dry = ok(take(s, path, dry_run=True)).report
        done = ok(take(s, path))
        assert dry["links"] == done.report["links"]
        for what, was in before.items():
            assert everything(s)[what] == was, what
        assert done.report["new"] == 3 and len(before["versions"]) == 5
        assert done.report["links"] == len(before["links"]) >= 3 and before["bytes"]


def test_the_same_parcel_twice_does_nothing_the_second_time(work, home, out):
    with work.level() as s:
        file(s, "logo.png")
        path = export(s, out, note(s, "Kafka naming", "![[logo.png]]"))
    with home.level() as s:
        first = ok(take(s, path)).report
        before = everything(s)
        second = take(s, path)
        assert warned(second) == [] and everything(s) == before
        assert comes(second.report) == {"logo.png": "here", "Kafka naming": "here"}
        assert first["undo"] and second.report["undo"] is None
        assert (first["links"], second.report["links"]) == (1, 0)
        with ParcelCatalog.for_tenant(s.context) as catalog:
            assert [one.run_id for one in catalog.takes(DONE)] == [first["undo"]]


def test_a_link_that_the_owner_took_away_stays_away(work, home, out):
    with work.level() as s:
        a, b = note(s, "A"), note(s, "B")
        ok(s.dispatch("artifacts.link", source=a, target=b, type="related_to"))
        path = export(s, out, a, b)
    with home.level() as s:
        ok(take(s, path))
        (link,) = ok(s.dispatch("artifacts.related", id=a)).report["links"]
        ok(s.dispatch("artifacts.unlink", link_id=link["link_id"]))
        before = everything(s)
        ok(take(s, path))
        assert everything(s) == before and before["links"] == []


def test_a_dry_run_says_what_would_become_of_each_and_changes_nothing(work, home, out):
    with work.level() as s:
        path = export(s, out, note(s, "A"), note(s, "B"))
    with home.level() as s:
        note(s, "B", "mine")
        before = everything(s)
        done = take(s, path, dry_run=True)
        assert warned(done) == ["PARCEL_NAME_TAKEN"]
        assert comes(done.report) == {"A": "new", "B": "taken"}
        assert everything(s) == before and done.report["undo"] is None
        assert not s.context.catalog_path("parcel").exists()


# -- what is here already ------------------------------------------------------------------------


def test_one_that_is_here_and_not_the_same_stays_as_it_is_here(work, home, out):
    with work.level() as s:
        doc = note(s, "A", "one")
        first = export(s, out, doc)
        ok(s.dispatch("docs.save", doc=doc, text="two"))
        later = export(s, out, doc, note(s, "B"))
    with home.level() as s:
        ok(take(s, first))
        done = take(s, later)
        assert warned(done) == ["PARCEL_THING_DIFFERS"]
        assert comes(done.report) == {"A": "other", "B": "new"}
        assert ok(s.dispatch("docs.show", doc=doc)).report["text"] == "one"


def test_one_that_is_in_the_trash_comes_back_out_of_it(work, home, out):
    with work.level() as s:
        doc = note(s, "A", "one")
        path = export(s, out, doc)
    with home.level() as s:
        ok(take(s, path))
        ok(s.dispatch("docs.delete", doc=doc))
        done = ok(take(s, path))
        assert comes(done.report) == {"A": "back"} and done.report["undo"]
        assert ok(s.dispatch("docs.show", doc=doc)).report["text"] == "one"


@pytest.mark.parametrize("late", [False, True], ids=["changed since", "too long in it"])
def test_one_that_stays_in_the_trash_is_said_to_be_there(work, home, out, clock, late):
    with work.level() as s:
        doc, logo = note(s, "A", "one"), file(s, "logo.png")
        path = export(s, out, doc, logo)
    with home.level() as s:
        ok(take(s, path))
        if not late:
            ok(s.dispatch("docs.save", doc=doc, text="two"))
            ok(s.dispatch("artifacts.describe", id=logo, text="Changed."))
        ok(s.dispatch("docs.delete", doc=doc))
        ok(s.dispatch("docs.library_delete", file=logo))
        clock.move(days=31 if late else 1)

        for done in (take(s, path, dry_run=True), take(s, path)):
            assert comes(done.report) == {"A": "trash", "logo.png": "trash"}
            assert (done.report["trash"], done.report["other"], done.report["undo"]) == (2, 0, None)
            assert warned(done) == ["PARCEL_THING_IN_TRASH"]
            (told,) = done.warnings
            assert told.message.startswith("2 things of the parcel are in the trash here")
            assert ("toft docs gc" in told.hint) is late
            assert (f"toft docs restore {doc}." in told.hint) is not late
        if late:  # and what it says helps
            ok(s.dispatch("docs.gc"))
            assert comes(ok(take(s, path)).report) == {"A": "new", "logo.png": "new"}


def test_one_in_personals_trash_is_said_to_be_there_and_not_to_be_personals(work, home, out, clock):
    with work.level() as s:
        doc, other = note(s, "A"), note(s, "B")
        path = export(s, out, doc, other)
    with home.level("personal") as mine:
        ok(take(mine, path))
        ok(mine.dispatch("docs.delete", doc=doc))
    for late in (False, True):
        with home.level() as s:
            for done in (take(s, path, dry_run=True), take(s, path)):
                assert comes(done.report) == {"personal:A": "trash", "personal:B": "personal"}
                assert warned(done) == ["PARCEL_THING_IN_TRASH"]
                (told,) = done.warnings
                assert told.message.startswith("one thing of the parcel is in personal's trash")
                how = "docs gc" if late else f"docs restore {doc}"
                assert f"toft --tenant personal {how}" in told.hint
        clock.move(days=31)


def test_no_command_is_named_that_the_things_module_doesn_t_have(work, out, clock):
    """`gc` is docs' own: another module may keep a trash and have none."""
    without = [
        replace(one, handlers=tuple(h for h in one.handlers if h.name != "docs.gc"))
        for one in modules.MODULES
    ]
    with work.level() as s:
        doc = note(s, "A")
        path = export(s, out, doc)
        ok(s.dispatch("docs.delete", doc=doc))
    clock.move(days=31)
    with inline_session("crm", specs=without) as s:
        done = take(s, path)
        assert warned(done) == ["PARCEL_THING_IN_TRASH"]
        assert "for good" in done.warnings[0].hint and " gc" not in done.warnings[0].hint


def test_when_personals_trash_can_t_be_read_the_take_says_so(work, home, out):
    with work.level() as s:
        path = export(s, out, note(s, "A"))
    with home.level("personal") as mine:
        ok(take(mine, path))
        catalog = mine.context.catalog_path("docs")
    with closing(sqlite3.connect(catalog)) as db:
        db.execute("PRAGMA user_version = 1")
    with home.level() as s:
        done = ok(take(s, path))
        assert comes(done.report) == {"personal:A": "personal"}
        assert warned(done) == ["CATALOG_OUTDATED"]


def test_a_name_that_is_taken_refuses_it_all_until_it_gets_another(work, home, out):
    with work.level() as s:
        path = export(s, out, note(s, "A", "[[B]]"), note(s, "B", "theirs"), note(s, "C"))
    with home.level() as s:
        mine = note(s, "B", "mine")
        before = everything(s)
        refused = take(s, path)
        error = failed(refused, "PARCEL_NAME_TAKEN")
        assert "--names" in error.hint and "B" not in error.message.split()
        assert comes(refused.report)["B"] == "taken" and everything(s) == before

        done = take(s, path, names={"B": "B of work"})
        assert warned(done) == ["NAMES_IN_TEXTS"]
        assert comes(done.report)["B of work"] == "new"
        assert ok(s.dispatch("docs.show", doc="B of work")).report["text"] == "theirs"
        assert ok(s.dispatch("docs.show", doc=mine)).report["text"] == "mine"


def broken(s: Session, doc: str) -> list[str]:
    """What the text of a document names and doesn't find."""
    return [one["link"] for one in ok(s.dispatch("docs.broken_links", doc=doc)).report["places"]]


def test_a_text_whose_picture_personal_has_is_said_to_have_lost_it(work, home, out):
    """`![[logo.png]]` means the tenant's own one, and the picture stays where it is."""
    with work.level() as s:
        logo = export(s, out, file(s, "logo.png"))
        plan = note(s, "Plan", "![[logo.png]]")
        path = export(s, out, plan)
    with home.level("personal") as mine:
        ok(take(mine, logo))
    with home.level() as s:
        for done in (take(s, path, dry_run=True), take(s, path)):
            assert comes(done.report) == {"personal:logo.png": "personal", "Plan": "new"}
            assert warned(done) == ["NAMES_IN_TEXTS"] and "`personal:`" in done.warnings[0].hint
            assert done.report["links"] == 0
        assert broken(s, plan) == ["![[logo.png]]"]
        assert warned(take(s, path)) == []  # no text came


def test_a_text_still_finds_one_that_was_renamed_here(work, home, out):
    with work.level() as s:
        logo = file(s, "logo.png")
        first = export(s, out, logo)
        plan = note(s, "Plan", "![[logo.png]]")
        path = export(s, out, plan)
    with home.level() as s:
        ok(take(s, first))
        ok(s.dispatch("docs.library_rename", file=logo, to="mine.png"))
        for done in (take(s, path, dry_run=True), take(s, path)):
            assert comes(done.report) == {"mine.png": "here", "Plan": "new"}
            assert warned(done) == []
        assert broken(s, plan) == []


def test_a_text_that_did_not_come_is_not_said_to_miss_anything(work, home, out):
    with work.level() as s:
        a = note(s, "A", "[[B]]")
        alone = export(s, out, a)
        path = export(s, out, a, note(s, "B"))
    with home.level() as s:
        ok(take(s, alone))
        ok(s.dispatch("docs.save", doc=a, text="[[B]], changed"))
        ok(s.dispatch("docs.delete", doc=a))
        note(s, "B", "mine")
        done = take(s, path, names={"B": "B of work"})
        assert comes(done.report) == {"A": "trash", "B of work": "new"}
        assert warned(done) == ["PARCEL_THING_IN_TRASH"]


def test_in_personal_a_text_finds_what_was_personals_there(work, home, out):
    """`personal:` means personal's own there, in personal too."""
    with work.level("personal") as mine:
        file(mine, "logo.png")
    with work.level() as s:
        plan = note(s, "Plan", "![[personal:logo.png]]")
        path = export(s, out, plan)
    with home.level("personal") as mine:
        done = take(mine, path)
        assert comes(done.report) == {"logo.png": "new", "Plan": "new"}
        assert broken(mine, plan) == []
        assert warned(done) == ["PARCEL_FROM_ANOTHER_TENANT"]


def test_a_dry_run_promises_the_links_that_the_take_makes(work, home, out):
    with work.level("personal") as mine:
        file(mine, "shared.png")
        shared = export(mine, out, "shared.png")
    with work.level() as s:
        b = note(s, "B", "[[C]]")
        c = note(s, "C", "[[B]]")
        d = note(s, "D")
        a = note(s, "A", "[[B]] [[C]] [[D]] ![[personal:shared.png]]")
        for source, target in ((d, b), (b, a)):  # B stays personal's, and so do its links
            ok(s.dispatch("artifacts.link", source=source, target=target, type="supports"))
        in_personal = export(s, out, b, c)
        in_trash = export(s, out, d)
        path = export(s, out, a, b, c, d)
    with home.level("personal") as mine:
        ok(take(mine, shared))
        ok(take(mine, in_personal))
    with home.level() as s:
        ok(take(s, in_trash))
        ok(s.dispatch("docs.save", doc=d, text="changed"))
        ok(s.dispatch("docs.delete", doc=d))
        dry, done = take(s, path, dry_run=True), take(s, path)
        assert comes(done.report) == {
            "personal:B": "personal", "personal:C": "personal", "D": "trash",
            "personal:shared.png": "personal", "A": "new",
        }  # fmt: skip
        # to D, which the level has in its trash, and to the one that its text names as personal's
        assert dry.report["links"] == done.report["links"] == 2


def test_two_of_one_name_in_the_parcel_are_told_before_anything_is_taken(work, home, out):
    """One of personal's and one of the tenant's may have the same name there, and not here."""
    with work.level("personal") as mine:
        note(mine, "Plan", "personal's")
    with work.level() as s:
        path = export(s, out, note(s, "Plan", "the tenant's"), "personal:Plan")
    with home.level() as s:
        refused = take(s, path)
        failed(refused, "PARCEL_NAME_TAKEN")
        second = refused.report["things"][1]
        assert second["comes"] == "taken"
        assert warned(take(s, path, names={second["id"]: "Plan of mine"})) == []


@pytest.mark.parametrize(
    ("names", "said"),
    [
        ({"Kafka namin": "X"}, "Did you mean `Kafka naming`?"),
        ({"01KBXH5T3M8C1R9YQ2VZ7WEAFX": "X"}, "toft parcel look"),
    ],
)
def test_a_name_for_something_that_is_not_in_it(s, out, names, said):
    path = parcel_of(out, zipped(good()))
    assert said in failed(take(s, path, names=names), "INVALID_PARAMS").hint


def test_a_name_that_holds_a_secret_is_refused_by_the_dry_run_too(work, home, out):
    with work.level() as s:
        doc, logo = note(s, "A"), file(s, "logo.png")
        path = export(s, out, doc, logo)
    with home.level() as s:
        for one in (doc, logo):
            for more in ({"dry_run": True}, {}):
                done = take(s, path, names={one: "password=Xk3marker9QzT"}, **more)
                error = failed(done, "SECRET_IN_TEXT")
                assert error.message.startswith("`names` ") and "marker" not in str(error)
                assert "marker" not in str(ok(s.dispatch("runs.show", run_id=done.run_id)).report)
        assert documents(s) == []


@pytest.mark.parametrize("name", ["", "  ", "n" * 300, "@last", "personal:X", "a\nb"], ids=repr)
def test_a_name_that_nothing_can_have_is_refused_in_the_parcels_own_words(s, out, name):
    path = parcel_of(out, zipped(good()))
    for more in ({"dry_run": True}, {}):
        error = failed(take(s, path, names={ID: name}, **more), "INVALID_PARAMS")
        assert "`names`" in error.message and "docs" not in error.hint
    assert documents(s) == []


def test_a_name_for_something_that_is_here_already_is_not_ignored_in_silence(s, out):
    path = parcel_of(out, zipped(good()))
    ok(take(s, path))
    for more in ({"dry_run": True}, {}):
        done = take(s, path, names={ID: "Another"}, **more)
        assert warned(done) == ["PARCEL_NAME_NOT_USED"]
        assert comes(done.report) == {"Kafka naming": "here"}
    assert warned(take(s, path, names={ID: "Kafka naming"})) == []  # it is called that


def test_a_name_for_something_in_the_trash_or_in_personal_is_said_to_change_nothing(work, out):
    """Neither is here, where somebody would look for it: the words are true of both."""
    path = parcel_of(out, zipped(good()))
    with work.level() as s:
        ok(take(s, path))
        ok(s.dispatch("docs.save", doc=ID, text="changed"))
        ok(s.dispatch("docs.delete", doc=ID))
        in_trash = take(s, path, names={ID: "Another"})
        assert warned(in_trash) == ["PARCEL_THING_IN_TRASH", "PARCEL_NAME_NOT_USED"]
    with work.level("personal") as mine:
        ok(take(mine, path))
    with work.level("acme") as s:
        in_personal = take(s, path, names={ID: "Another"})
        assert comes(in_personal.report) == {"personal:Kafka naming": "personal"}
        told = next(one for one in in_personal.warnings if one.code == "PARCEL_NAME_NOT_USED")
        assert told == in_trash.warnings[1]
        assert "(here, in the trash or in personal)" in told.message


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "n" * 300},
        {"name": "two\nlines"},
        {"name": "password=Xk3marker9QzT"},
        {"description": "d" * 2001},
        {"description": "password=Xk3marker9QzT"},
        {"tags": ["a//b"]},
        {"versions": [GOOD_DOCUMENT["versions"][0] | {"name": "v" * 300}]},
    ],
    ids=["long name", "two lines", "secret name", "long description", "secret", "tag", "version"],
)
def test_what_the_take_would_refuse_the_dry_run_refuses_in_the_same_words(s, out, changes):
    line = LINE | {"name": changes.get("name", LINE["name"])}
    files = good() | {
        DOCUMENT: packed(GOOD_DOCUMENT | changes),
        HEAD: packed(GOOD_HEAD | {"things": [line]}),
    }
    path = parcel_of(out, zipped(files))
    dry = failed(take(s, path, dry_run=True), "PARCEL_THING_INVALID")
    done = failed(take(s, path), "PARCEL_THING_INVALID")
    assert dry.message == done.message and "marker" not in f"{dry.message} {dry.hint}"
    assert documents(s) == []


@pytest.mark.parametrize("changes", [{"name": "Another"}, {"kind": "design"}], ids=repr)
def test_a_head_that_says_other_than_the_document_is_damaged(s, out, changes):
    """A look reads the head alone: what it showed must be what comes."""
    path = parcel_of(out, but(things=[LINE | changes]))
    for more in ({"dry_run": True}, {}):
        failed(take(s, path, **more), "PARCEL_DAMAGED")
    assert documents(s) == []


# -- whose it is ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("level", "lock"), [("acme", None), ("acme", "acme"), ("personal", None)],
    ids=["a tenant", "TOFT_TENANT", "personal"],
)  # fmt: skip
def test_a_take_looks_into_no_other_tenant(work, out, monkeypatch, level, lock):
    """So what one has comes as new: the owner said where the parcel goes."""
    with work.level() as s:
        path = export(s, out, note(s, "Plan", "![[logo.png]]"), file(s, "logo.png"))
        before = everything(s)
    opened, real = list[str](), sqlite3.connect

    def connect(database: Any, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        opened.append(str(database).replace("\\", "/"))
        return real(database, *args, **kwargs)

    if lock is not None:
        monkeypatch.setenv("TOFT_TENANT", lock)
    with work.level(level) as s:
        note(s, "Of its own")
        with monkeypatch.context() as patched:
            patched.setattr(sqlite3, "connect", connect)
            dry, done = take(s, path, dry_run=True), take(s, path)

    assert warned(dry) == warned(done) == ["PARCEL_FROM_ANOTHER_TENANT"]  # told by the head alone
    assert comes(dry.report) == comes(done.report) == {"logo.png": "new", "Plan": "new"}
    assert any(f"/tenants/{level}/" in one for one in opened)
    assert not [one for one in opened if "/tenants/crm/" in one]
    monkeypatch.delenv("TOFT_TENANT", raising=False)
    with work.level() as s:
        assert everything(s) == before


def test_what_personal_has_here_is_personals_and_is_not_taken_twice(work, home, out):
    with work.level("personal") as mine:
        file(mine, "logo.png")
        logo = export(mine, out, "logo.png")
    with work.level() as s:
        path = export(s, out, note(s, "Plan", "![[personal:logo.png]]"))
    with home.level("personal") as mine:
        ok(take(mine, logo))
    with home.level() as s:
        done = ok(take(s, path))
        assert comes(done.report) == {"personal:logo.png": "personal", "Plan": "new"}
        shown = ok(s.dispatch("artifacts.related", id="Plan", direction="out")).report["links"]
        assert [one["name"] for one in shown if one["end_type"] != "run"] == ["personal:logo.png"]


def test_of_one_id_in_personal_and_here_the_levels_own_one_is_meant(work, out):
    """A thing of the tenant that was taken into personal too is two things from then on."""
    with work.level() as s:
        plan = note(s, "Plan", "of the tenant")
        path = export(s, out, plan)
    with work.level("personal") as mine:
        assert comes(ok(take(mine, path)).report) == {"Plan": "new"}
        ok(mine.dispatch("docs.save", doc=plan, text="of personal"))
        before = everything(mine)
    with work.level() as s:
        assert comes(ok(take(s, path)).report) == {"Plan": "here"}
        ok(s.dispatch("docs.delete", doc=plan))
        done = ok(take(s, path)).report
        assert comes(done) == {"Plan": "back"}
        ok(s.dispatch("parcel.undo", run_id=done["undo"]))
        shown = {ref: ok(s.dispatch("docs.show", doc=ref)).report for ref in
                 (plan, f"personal:{plan}")}  # fmt: skip
        assert [one["text"] for one in shown.values()] == ["of the tenant", "of personal"]
        assert [one["status"] for one in shown.values()] == ["trashed", "active"]
    with work.level("personal") as mine:
        assert everything(mine) == before


def test_when_personal_can_t_be_read_the_take_says_so(work, home, out):
    with work.level() as s:
        path = export(s, out, note(s, "Plan"))
    with home.level("personal") as mine:
        note(mine, "Of personal")
    with closing(sqlite3.connect(mine.context.catalog_path("artifacts"))) as db:
        db.execute("PRAGMA user_version = 1")
    with home.level() as s:
        done = take(s, path)
        assert warned(done) == ["CATALOG_OUTDATED"] and done.report["new"] == 1
        assert "personal" in done.warnings[0].message


def test_what_was_personals_there_and_is_not_here_becomes_the_levels_own(work, home, out):
    with work.level("personal") as mine:
        file(mine, "logo.png")
    with work.level() as s:
        path = export(s, out, note(s, "Plan", "![[personal:logo.png]]"))
    with home.level() as s:
        done = take(s, path)
        assert warned(done) == ["NAMES_IN_TEXTS"]
        assert comes(done.report) == {"logo.png": "new", "Plan": "new"}


# -- what it refuses -----------------------------------------------------------------------------


def nothing_came(s: Session) -> None:
    """No thing, no row of a take, no file, and nobody holds the gate."""
    assert rows(s, "artifacts", "SELECT id FROM artifacts") == []
    assert not [p for p in (s.context.root / "files").rglob("*") if p.is_file()]
    with ParcelCatalog.for_tenant(s.context) as catalog:
        assert catalog.takes(BEGUN) == catalog.takes(DONE) == []
    gate = LockFolder.of(s.context, *taking.LOCKS).take_gate()
    assert gate is not None
    unlock(gate)


@pytest.mark.parametrize(
    "more",
    [
        {"format": 2},
        {"schemas": {"document": 2}},
        {"things": [LINE | {"type": "hologram"}], "schemas": {"hologram": 1}},
    ],
)
def test_one_that_is_too_new_is_refused_before_anything_is_copied(s, out, more, monkeypatch):
    monkeypatch.setattr(taking.Take, "_copied", lambda *_: pytest.fail("it was copied"))
    error = failed(take(s, parcel_of(out, but(**more))), "PARCEL_TOO_NEW")
    assert "Update toft" in error.hint
    nothing_came(s)


def test_a_document_with_fields_that_this_toft_does_not_know_is_taken(s, out):
    more = {f"things/document/{ID}.json": packed(GOOD_DOCUMENT | {"mood": "good"})}
    path = parcel_of(out, zipped(good() | more))
    assert ok(take(s, path)).report["new"] == 1
    assert comes(ok(take(s, path)).report) == {"Kafka naming": "here"}


def test_a_document_that_is_wrong_leaves_nothing_of_the_others(s, out):
    other = "01KBXH5T3M8C1R9YQ2VZ7WEAFE"
    lines = [LINE, LINE | {"id": other, "name": "Other", "kind": "no kind"}]
    wrong = GOOD_DOCUMENT | {"name": "Other", "kind": "no kind"}
    files = good() | {
        "parcel.json": packed(GOOD_HEAD | {"things": lines}),
        f"things/document/{other}.json": packed(wrong),
        f"things/document/{other}/texts.jsonl": b'"Hi"\n',
    }
    failed(take(s, parcel_of(out, zipped(files))), "PARCEL_THING_INVALID")
    nothing_came(s)


def test_a_file_that_is_not_the_one_it_says_is_taken_back_with_all_the_rest(work, home, out):
    with work.level() as s:
        file(s, "logo.png")
        path = export(s, out, note(s, "First"), "logo.png", password=None)
    data = path.read_bytes()
    at = data.index(PNG[:40])
    path.write_bytes(data[: at + 100] + bytes([data[at + 100] ^ 1]) + data[at + 101 :])
    with home.level() as s:
        failed(take(s, path, password=None), "PARCEL_DAMAGED")
        nothing_came(s)


def test_no_room_is_said_before_it_is_begun(s, out, monkeypatch):
    monkeypatch.setattr(taking, "free_at", lambda _: 10)
    failed(take(s, parcel_of(out, zipped(good()))), "DISK_FULL")
    nothing_came(s)


def test_one_at_a_time(s, out):
    path = parcel_of(out, zipped(good()))
    gate = LockFolder.of(s.context, *taking.LOCKS).take_gate()
    assert gate is not None
    try:
        failed(take(s, path), "PARCEL_BUSY")
        assert ok(take(s, path, dry_run=True)).report["new"] == 1  # it changes nothing
    finally:
        unlock(gate)
    assert ok(take(s, path)).report["new"] == 1


def test_a_cancel_between_two_things_takes_back_what_came(s, out, work, monkeypatch):
    with work.level("acme") as other:
        path = export(other, out, *(note(other, f"Note {n}") for n in range(3)))
    with work.level("other") as s:
        given, count = taking.Take._given, 0

        def stopped(self, *args):
            nonlocal count
            for thing in given(self, *args):
                count += 1
                if count == 5:  # the second of those that are taken, after three that are looked at
                    self._stopped.set()
                yield thing

        monkeypatch.setattr(taking.Take, "_given", stopped)
        with pytest.raises(KeyboardInterrupt):
            take(s, path)
        assert count == 5
        nothing_came(s)


def test_a_file_path_stays_out_of_the_run(s, out):
    path = parcel_of(out, zipped(good()), "a-very-odd-name.toft.zip")
    done = ok(take(s, path))
    kept = ok(s.dispatch("runs.show", run_id=done.run_id)).report
    assert "a-very-odd-name" not in str(kept) and "Kafka" not in str(kept)
    assert Path(path).exists() and PASSWORD not in str(kept)
