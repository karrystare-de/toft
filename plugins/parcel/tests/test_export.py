"""`parcel.plan` and `parcel.export`: what goes into a parcel, what stays out, and the file."""

from __future__ import annotations

import errno
import os
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from toft.core.locks import LockFolder
from toft.core.scoped_paths import HeldFolder
from toft.dispatch import programs
from toft.testing import failed, ok
from toft_parcel import exporting
from toft_parcel.catalog import ParcelCatalog
from toft_parcel.sealed import open_sealed
from toft_parcel.zipped import ParcelReader

from .conftest import PASSWORD, export, file, note, warned


def names(listed: list[dict]) -> list[str]:
    return [one["name"] for one in listed]


def plan(s, *things, **more):
    return ok(s.dispatch("parcel.plan", things=list(things), **({"for_whom": "me"} | more))).report


# -- what goes in --------------------------------------------------------------------------------


def test_what_a_thing_needs_comes_along_before_it_and_what_it_is_linked_to_is_offered(s):
    file(s, "logo.png")
    note(s, "Other")
    doc = note(s, "Kafka naming", "![[logo.png]]\n\n[[Other]]\n")

    said = plan(s, "Kafka naming")

    assert [(one["name"], one["why"], one["needed_by"]) for one in said["things"]] == [
        ("logo.png", "needed", "Kafka naming"),
        ("Kafka naming", "asked", None),
    ]
    assert names(said["linked"]) == ["Other"] and said["linked"][0]["of"] == "Kafka naming"
    assert said["count"] == 2 and said["left_out"] == []
    assert said["bytes"] == sum(one["bytes"] for one in said["things"]) > len(b"x")
    assert said["things"][1]["id"] == doc


def test_a_thing_is_asked_for_by_its_id_or_name_once_and_what_was_asked_is_no_offer(s):
    first, second = note(s, "First", "[[Second]]"), note(s, "Second")

    said = plan(s, first, "First", second)

    assert names(said["things"]) == ["First", "Second"] and said["linked"] == []


def test_what_cant_go_is_named_with_why_and_an_export_of_it_is_refused(s, out):
    gone = note(s, "Gone")
    ok(s.dispatch("docs.delete", doc=gone))
    ok(s.dispatch("work.add", line="Call Anna"))
    note(s, "Here")

    said = s.dispatch("parcel.plan", things=[gone, "Call Anna", "Here"], for_whom="me")

    assert warned(said) == ["LEFT_OUT"]
    assert {one["name"]: one["why"] for one in said.report["left_out"]} == {
        "Gone": "is in the trash",
        "Call Anna": "is a task, which no parcel holds yet",
    }
    assert names(said.report["things"]) == ["Here"]
    more = {"for_whom": "me", "to": str(out)}
    error = failed(s.dispatch("parcel.export", things=[gone, "Here"], **more), "PARCEL_CANT_HOLD")
    assert "Gone" in error.message and "trash" in error.message
    assert list(out.iterdir()) == []


def test_a_needed_thing_that_cant_go_is_left_out_and_said(s, out):
    logo = file(s, "logo.png")
    note(s, "Kafka naming", "![[logo.png]]\n")
    stored = s.context.root / "files"
    for one in stored.rglob("*logo*.png"):
        one.unlink()

    done = s.dispatch("parcel.export", things=["Kafka naming"], for_whom="me", to=str(out))

    assert warned(done) == ["LEFT_OUT"] and done.report["count"] == 1
    assert done.report["left_out"][0]["id"] == logo


def test_a_name_that_is_close_is_said(s, out):
    note(s, "Kafka naming")
    given = {"things": ["Kafka namin"], "for_whom": "me"}
    assert "Kafka naming" in failed(s.dispatch("parcel.plan", **given), "ARTIFACT_NOT_FOUND").hint
    error = failed(s.dispatch("parcel.plan", things=[], for_whom="me"), "INVALID_PARAMS")
    assert "toft artifacts find" in error.hint


def test_what_is_personals_comes_along_as_personals(work):
    with work.level("personal") as mine:
        file(mine, "logo.png")
    with work.level() as s:
        note(s, "Kafka naming", "![[personal:logo.png]]\n")
        said = plan(s, "Kafka naming", "personal:logo.png")
    assert [(one["name"], one["personal"]) for one in said["things"]] == [
        ("personal:logo.png", True),
        ("Kafka naming", False),
    ]


# -- the file ------------------------------------------------------------------------------------


def test_without_a_password_it_is_a_zip_that_anyone_can_look_into(s, out):
    note(s, "Kafka naming", "Chào\n")

    done = ok(s.dispatch("parcel.export", things=["Kafka naming"], for_whom="me", to=str(out)))

    path = out / "Kafka naming-2026-12-21.toft.zip"
    assert done.report["file"] == str(path) and done.report["sealed"] is False
    assert done.report["size"] and [one.name for one in out.iterdir()] == [path.name]
    with zipfile.ZipFile(path) as opened:
        assert opened.namelist()[0] == "parcel.json" and opened.testzip() is None
    with path.open("rb") as raw, ParcelReader(raw) as reader:
        assert (reader.head.level, reader.head.for_someone) == ("crm", False)


def test_with_one_it_is_sealed_and_its_name_says_nothing_of_what_is_in_it(s, out):
    note(s, "Kafka naming", "Chào\n")

    path = export(s, out, "Kafka naming")

    assert path == out / "parcel-2026-12-21.toft"
    data = path.read_bytes()
    assert b"Kafka" not in data and b"parcel.json" not in data and not data.startswith(b"PK")
    with path.open("rb") as raw, ParcelReader(open_sealed(raw, PASSWORD)) as reader:
        assert [line.name for line in reader.head.things] == ["Kafka naming"]


@pytest.mark.parametrize(
    ("name", "given", "file_name"),
    [
        ("for the trip", ["A", "B"], "for the trip-2026-12-21.toft.zip"),
        (None, ["A", "B"], "parcel-2026-12-21.toft.zip"),
        (None, ["Plan: 10/12 <x>"], "Plan_ 10_12 _x_-2026-12-21.toft.zip"),
        (None, ["Tên " + "đ" * 190], None),
    ],
)
def test_how_it_is_called(s, out, name, given, file_name):
    for title in given:
        note(s, title)
    more = {} if name is None else {"name": name}
    path = export(s, out, *given, password=None, **more)
    assert path.is_file() and path.name.endswith("-2026-12-21.toft.zip")
    if file_name is not None:
        assert path.name == file_name
    assert len(path.name.encode()) <= 200


def test_a_name_that_is_there_gets_a_number_and_nothing_is_written_over(s, out):
    note(s, "A")
    (out / "A-2026-12-21.toft.zip").write_bytes(b"mine")
    assert export(s, out, "A", password=None).name == "A-2026-12-21 (2).toft.zip"
    assert export(s, out, "A", password=None).name == "A-2026-12-21 (3).toft.zip"
    assert (out / "A-2026-12-21.toft.zip").read_bytes() == b"mine"


def test_one_that_got_the_name_while_it_was_written_stays(s, out, monkeypatch):
    note(s, "A")
    written = exporting.Export._written

    def taken(self, *args, **more):
        found = written(self, *args, **more)
        (out / "A-2026-12-21.toft.zip").write_bytes(b"mine")
        return found

    monkeypatch.setattr(exporting.Export, "_written", taken)
    assert export(s, out, "A", password=None).name == "A-2026-12-21 (2).toft.zip"
    assert (out / "A-2026-12-21.toft.zip").read_bytes() == b"mine"


def test_of_two_with_one_id_the_second_is_said_to_stay_out(work, out):
    """One of the tenant and the one of personal that was taken in from it: a parcel holds one."""
    with work.level() as s:
        logo = file(s, "logo.png")
        both = note(s, "Both", "![[logo.png]] ![[personal:logo.png]]")
        path = export(s, out, logo)
    with work.level("personal") as mine:
        ok(mine.dispatch("parcel.take", file=str(path), password=PASSWORD))
    with work.level() as s:
        said = s.dispatch("parcel.plan", things=[both], for_whom="me")
        assert warned(said) == ["LEFT_OUT"]
        assert names(said.report["things"]) == ["logo.png", "Both"]
        (left,) = said.report["left_out"]
        assert left["name"] == "personal:logo.png" and "this tenant's" in left["why"]
        given = {"things": [logo, f"personal:{logo}"], "for_whom": "me", "to": str(out)}
        failed(s.dispatch("parcel.export", **given), "PARCEL_CANT_HOLD")


def test_a_draft_goes_to_me_and_not_to_someone_else_which_is_said_before_it_goes(s, out):
    file(s, "typed.png")
    doc = note(s, "Plan", "Saved.")
    ok(s.dispatch("docs.draft", id=doc, text="![[typed.png]] MARKER", base=1))

    for whose, holds, without in (("me", ["typed.png", "Plan"], None),
                                  ("someone", ["Plan"], "its draft")):  # fmt: skip
        planned = s.dispatch("parcel.plan", things=[doc], for_whom=whose)
        done = s.dispatch("parcel.export", things=[doc], for_whom=whose, to=str(out))
        for said in (planned, done):
            assert names(ok(said).report["things"]) == holds
            assert said.report["things"][-1]["without"] == without
            told = [one.message for one in said.warnings if one.code == "PART_LEFT_OUT"]
            assert told == ([] if without is None else [told[0]])
            assert all("Plan (its draft)" in one for one in told)
        with zipfile.ZipFile(done.report["file"]) as opened:
            parts = b"".join(opened.read(one) for one in opened.namelist())
        assert (b"MARKER" in parts) == (whose == "me")


def test_one_for_someone_else_names_no_level_and_warns_that_nobody_looked_through_it(s, out):
    note(s, "A")
    done = s.dispatch("parcel.export", things=["A"], for_whom="someone", to=str(out))
    planned = s.dispatch("parcel.plan", things=["A"], for_whom="someone")
    assert warned(done) == warned(planned) == ["NOT_LOOKED_THROUGH"]
    assert "every version" in done.warnings[0].message
    with Path(done.report["file"]).open("rb") as raw, ParcelReader(raw) as reader:
        assert (reader.head.level, reader.head.for_someone) == (None, True)


def test_a_dry_run_says_it_all_and_writes_nothing(s, out):
    note(s, "A")
    given = {"things": ["A"], "for_whom": "me", "to": str(out), "dry_run": True}
    done = ok(s.dispatch("parcel.export", **given))
    assert done.report["file"] == str(out / "A-2026-12-21.toft.zip")
    assert done.report["count"] == 1 and list(out.iterdir()) == []


@pytest.mark.parametrize(
    ("more", "code"),
    [
        ({"password": "eleven char"}, "PASSWORD_TOO_SHORT"),
        ({"password": ""}, "PASSWORD_TOO_SHORT"),
        ({"to": "{out}/nowhere"}, "FOLDER_NOT_FOUND"),
        ({"to": "{out}/a.txt"}, "NOT_A_FOLDER"),
        ({"name": "a/b"}, "INVALID_NAME"),
        ({"name": "CON"}, None),
        ({"name": " "}, "INVALID_NAME"),
        ({"for_whom": "anyone"}, "INVALID_PARAMS"),
    ],
)
def test_what_is_wrong_is_refused_before_anything_is_written(s, out, more, code):
    note(s, "A")
    (out / "a.txt").write_text("x", encoding="utf-8")
    more = {k: v.replace("{out}", str(out)) for k, v in more.items()}
    given = {"things": ["A"], "for_whom": "me", "to": str(out)} | more
    done = s.dispatch("parcel.export", **given)
    if code is None:  # `CON-2026-12-21.toft.zip` is no device
        assert ok(done).report["file"].endswith("CON-2026-12-21.toft.zip")
    else:
        failed(done, code)
        assert [one.name for one in out.iterdir()] == ["a.txt"]


# -- what is left when it stops ------------------------------------------------------------------


def nothing_left(s, out) -> None:
    assert list(out.iterdir()) == []
    with ParcelCatalog.for_tenant(s.context) as catalog:
        assert catalog.exports() == []
    assert LockFolder.of(s.context, *exporting.LOCKS).uses() == []


def test_a_disk_that_is_full_leaves_nothing(s, out, monkeypatch):
    note(s, "A", "x" * 100_000)
    create = HeldFolder.create

    class Full:
        def __init__(self, file) -> None:
            self.file = file

        def __enter__(self):
            return self

        def __exit__(self, *_) -> None:
            self.file.close()

        def write(self, _) -> int:
            raise OSError(errno.ENOSPC, "No space left on device")

        def __getattr__(self, name):
            return getattr(self.file, name)

    with monkeypatch.context() as full:
        full.setattr(HeldFolder, "create", lambda self, name: Full(create(self, name)))
        given = {"things": ["A"], "for_whom": "me", "to": str(out)}
        failed(s.dispatch("parcel.export", **given), "DISK_FULL")
    nothing_left(s, out)


def test_no_room_is_said_before_it_is_begun(s, out, monkeypatch):
    note(s, "A")
    monkeypatch.setattr(exporting, "free_at", lambda _: 10)
    given = {"things": ["A"], "for_whom": "me", "to": str(out)}
    assert "room" in failed(s.dispatch("parcel.export", **given), "DISK_FULL").message
    nothing_left(s, out)


def test_a_cancel_between_two_pieces_leaves_nothing(s, out, monkeypatch):
    note(s, "A")

    wrote = exporting.Export._wrote

    def cancelled(self, count: int) -> None:
        runs = ok(s.dispatch("runs.list", operation="parcel.export")).report["runs"]
        assert programs.cancel(runs[0]["run_id"]) is not None
        wrote(self, count)

    monkeypatch.setattr(exporting.Export, "_wrote", cancelled)
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("parcel.export", things=["A"], for_whom="me", to=str(out))
    nothing_left(s, out)


@pytest.mark.parametrize(
    "change", ["DELETE FROM artifacts", "UPDATE artifacts SET name = 'B'"],
    ids=["deleted", "renamed"],
)  # fmt: skip
def test_something_changed_while_it_is_written_leaves_nothing(s, out, monkeypatch, change):
    """One that was renamed would be called otherwise in the head, and be refused as damaged."""
    a = note(s, "A")
    gathered = exporting.Export.gathered

    def changed(self, *args):
        found = gathered(self, *args)
        with closing(sqlite3.connect(s.context.catalog_path("artifacts"))) as db, db:
            db.execute(f"{change} WHERE id = ?", (a,))
        return found

    monkeypatch.setattr(exporting.Export, "gathered", changed)
    given = {"things": ["A"], "for_whom": "me", "to": str(out)}
    failed(s.dispatch("parcel.export", **given), "CHANGED_MEANWHILE")
    nothing_left(s, out)


def test_it_is_read_by_its_owner_alone(s, out):
    note(s, "A")
    path = export(s, out, "A")
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0
    assert path.read_bytes().startswith(b"TFTPARCL")
