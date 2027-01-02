"""`parcel.look`: what a file holds, read from its head alone, and who it is from."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from toft.testing import failed, ok
from toft_parcel.sealed import sealing_into
from toft_parcel.zipped import ParcelReader, ParcelWriter

from .conftest import PASSWORD, export, file, note, parcel_of, warned
from .hostile import GOOD_HEAD, LINE, but


def look(s, path: Path, **more: Any) -> dict[str, Any]:
    return ok(s.dispatch("parcel.look", file=str(path), **more)).report


def test_it_says_what_it_is_for_whom_how_large_and_which_toft_made_it(s, out):
    file(s, "logo.png")
    note(s, "Kafka naming", "![[logo.png]]\n")
    path = export(s, out, "Kafka naming")

    said = look(s, path, password=PASSWORD)

    assert [(one["type"], one["name"], one["kind"]) for one in said["things"]] == [
        ("library_file", "logo.png", "image"),
        ("document", "Kafka naming", "note"),
    ]
    assert said["count"] == 2 and said["bytes"] == sum(one["bytes"] for one in said["things"])
    assert said["file_bytes"] == path.stat().st_size and said["sealed"] is True
    assert (said["for_whom"], said["from"], said["level"]) == ("me", "me", "crm")
    assert said["made_by"] and said["made_at"].startswith("2026-12-21T")


@pytest.mark.parametrize(
    ("more", "told"),
    [
        ({}, ("me", "me", "crm")),
        ({"password": None}, ("me", "someone", None)),  # anyone can write that it is for me
        ({"for_whom": "someone"}, ("someone", "someone", None)),
        ({"for_whom": "someone", "password": None}, ("someone", "someone", None)),
    ],
)
def test_who_it_is_from_is_told_by_how_it_came(s, out, more, told):
    """A file without a password is someone else's, whatever it says of itself."""
    note(s, "A")
    path = Path(ok_but_warned(s, out, **({"password": PASSWORD} | more)))
    password = {} if "password" in more else {"password": PASSWORD}
    said = look(s, path, **password)
    assert (said["for_whom"], said["from"], said["level"]) == told


def ok_but_warned(s, out, **more: Any) -> str:
    given = {"things": ["A"], "for_whom": "me", "to": str(out)} | more
    done = s.dispatch("parcel.export", **given)
    warned(done)
    return str(done.report["file"])


def test_a_level_that_a_file_without_a_password_names_is_not_shown(s, out):
    path = parcel_of(out, but(level="other-customer"))
    assert "other-customer" not in str(look(s, path))


def test_before_the_password_is_known_only_its_size_and_its_toft_are_told(s, out):
    note(s, "Kafka naming")
    path = export(s, out, "Kafka naming")
    error = failed(s.dispatch("parcel.look", file=str(path)), "PARCEL_PASSWORD_NEEDED")
    assert "toft " in error.message and "KiB" in error.message or " B" in error.message
    assert "Kafka" not in str(error)
    wrong = {"file": str(path), "password": "another password"}
    assert "Capital" in failed(s.dispatch("parcel.look", **wrong), "PARCEL_NOT_OPENED").hint


def test_a_password_for_one_that_has_none_is_said(s, out):
    note(s, "A")
    path = export(s, out, "A", password=None)
    done = s.dispatch("parcel.look", file=str(path), password=PASSWORD)
    assert warned(done) == ["PASSWORD_NOT_NEEDED"] and done.report["sealed"] is False


def test_the_rest_of_it_is_not_read(s, out, monkeypatch):
    note(s, "A")
    path = export(s, out, "A", password=None)
    monkeypatch.setattr(ParcelReader, "contents", property(lambda _: pytest.fail("it was read")))
    assert look(s, path)["count"] == 1


@pytest.mark.parametrize(
    ("more", "why"),
    [
        ({"schemas": {"document": 2}}, "a later version"),
        ({"things": [LINE | {"type": "hologram"}], "schemas": {"hologram": 1}}, "hologram"),
    ],
)
def test_a_part_that_a_later_toft_wrote_is_named_and_the_rest_is_shown(s, out, more, why):
    done = s.dispatch("parcel.look", file=str(parcel_of(out, but(**more))))
    assert warned(done) == ["PARCEL_TOO_NEW"]
    (told,) = done.warnings
    assert why in told.message and "Update toft" in told.hint
    assert [one["readable"] for one in done.report["things"]] == [False]


@pytest.mark.parametrize(
    ("name", "code"), [("nowhere.toft", "FILE_NOT_FOUND"), ("", "FILE_NOT_FOUND")]
)
def test_a_file_that_is_not_there(s, out, name, code):
    failed(s.dispatch("parcel.look", file=str(out / name)), code)


def test_a_head_with_fields_that_this_toft_does_not_know_is_read(s, out):
    path = parcel_of(out, but(colour="red", things=[LINE | {"mood": "good"}]))
    assert look(s, path)["things"][0]["name"] == LINE["name"]
    assert GOOD_HEAD["level"]


def test_one_that_was_never_ended_is_damaged_however_well_it_is_sealed(s, out):
    plain = export(s, out, note(s, "A"), password=None)
    with (
        plain.open("rb") as raw,
        ParcelReader(raw) as reader,
        (out / "b.toft").open("wb") as to,
        sealing_into(to, PASSWORD) as sealed,
        ParcelWriter(sealed, reader.head, lambda _: None),
    ):
        pass
    failed(s.dispatch("parcel.look", file=str(out / "b.toft"), password=PASSWORD), "PARCEL_DAMAGED")
