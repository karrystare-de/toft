"""The password of a parcel, looked for everywhere that it could stay: each file of toft's home and
of the folder that the parcel went to, what a call says, what is logged, and each process that is
started. And nobody asks for it where nobody needs it."""

from __future__ import annotations

import json
import logging
import os
import subprocess
from pathlib import Path

import pytest

from toft.testing import failed, ok

from .conftest import export, file, note
from .test_killed import killed

MARKER = "zq-planted-horse-battery-wurzel"  # no hex in it, so that no digest can look like it
WRONG = "zq-another-horse-battery-wurzel"
FORMS = tuple(one.encode(code) for one in (MARKER, WRONG) for code in ("utf-8", "utf-16-le"))


def kept_in(*folders: Path) -> list[str]:
    """The files that have it, a catalog's -wal too."""
    files = [path for folder in folders for path in folder.rglob("*") if path.is_file()]
    assert files
    return [
        str(path)
        for path in files
        if path.suffix != ".lock" and any(form in path.read_bytes() for form in FORMS)
    ]


@pytest.fixture
def started(monkeypatch) -> list[str]:
    """What every process is started with: its words, its environment and what it is fed."""
    seen: list[str] = []
    real = subprocess.Popen.__init__

    def init(self, args, *more, **given):
        seen.append(repr((args, more, given, dict(os.environ))))
        real(self, args, *more, **given)

    monkeypatch.setattr(subprocess.Popen, "__init__", init)
    return seen


def test_it_is_kept_nowhere_whatever_is_done_with_it(
    work, home, out, tmp_path, caplog, capfd, started
):
    caplog.set_level(logging.DEBUG)
    said = []
    with work.level() as s:
        file(s, "logo.png")
        doc = note(s, "Plan", "![[logo.png]]")
        given = {"things": [doc], "for_whom": "me", "to": str(out), "password": MARKER}
        said += [
            s.dispatch("parcel.export", **given, dry_run=True),
            s.dispatch("parcel.export", **given | {"to": str(out / "nowhere")}),
            s.dispatch("parcel.export", **given | {"things": ["nothing"]}),
            s.dispatch("parcel.export", **given | {"passwort": MARKER}),
            s.dispatch("parcel.export", **given),
        ]
        path = said[-1].report["file"]
    with home.level() as s:
        said += [
            s.dispatch(f"parcel.{one}", file=path, password=word)
            for one in ("look", "take", "take")
            for word in (WRONG, MARKER)
        ]
        said.append(s.dispatch("parcel.undo", run_id=said[-3].run_id))
        ran = [one["run_id"] for one in s.dispatch("runs.list", limit=100).report["runs"]]
        said += [s.dispatch("runs.show", run_id=one) for one in ran]
    assert [one.ok for one in said[:12]] == [
        True, False, False, False, True, False, True, False, True, False, True, True,
    ]  # fmt: skip

    answers = [json.dumps(one.to_dict()) for one in said]
    told = "\n".join([*answers, caplog.text, *capfd.readouterr()])
    assert MARKER not in told and WRONG not in told
    assert MARKER not in "\n".join(started) and WRONG not in "\n".join(started)
    assert kept_in(work.home, home.home, out, tmp_path) == []


def test_an_error_that_nobody_foresaw_says_nothing_of_it(s, work, out, monkeypatch, caplog):
    def breaks(raw, password):
        raise RuntimeError(f"cannot use {password}")

    doc = note(s, "Plan")
    monkeypatch.setattr("toft_parcel.exporting.sealing_into", breaks)
    done = s.dispatch("parcel.export", things=[doc], for_whom="me", to=str(out), password=MARKER)
    failed(done, "UNEXPECTED_ERROR")
    assert MARKER not in json.dumps(done.to_dict()) + caplog.text
    assert kept_in(work.home) == [] and list(out.iterdir()) == []


@pytest.mark.parametrize("step", ["a thing", "on the disk"])
def test_a_process_that_died_leaves_none_of_it(work, home, out, clock, step):
    with work.level() as s:
        doc = note(s, "Plan")
        path = export(s, out, doc, password=MARKER)
    killed(
        work, clock, "parcel.export", step,
        things=[doc], for_whom="me", to=str(out), password=MARKER,
    )  # fmt: skip
    with home.level() as s:
        ok(s.dispatch("parcel.look", file=str(path), password=MARKER))
    killed(home, clock, "parcel.take", "all things", 2, file=str(path), password=MARKER)
    assert kept_in(work.home, home.home, out) == []


def test_what_an_encrypted_one_holds_lies_nowhere_in_the_clear_beside_it(work, out, clock):
    """A half one too: it is encrypted as it is written."""
    text = "zq-planted-text-wurzel"
    with work.level() as s:
        doc = note(s, "Zq planted title wurzel", text)
    for step in ("a thing", "done"):
        killed(
            work, clock, "parcel.export", step,
            things=[doc], for_whom="me", to=str(out), password=MARKER,
        )  # fmt: skip
    files = [one.read_bytes() for one in out.iterdir()]
    assert len(files) == 2
    for data in files:
        assert text.encode() not in data and b"planted title" not in data and b"crm" not in data


def test_half_a_character_is_no_password_and_opens_nothing(s, out):
    """What a program cut in the middle of an emoji: no one could ever type it."""
    half = "correct horse battery \ud83d"
    given = {"things": [note(s, "A")], "for_whom": "me", "to": str(out)}
    failed(s.dispatch("parcel.export", **given, password=half), "PASSWORD_NOT_WHOLE")
    assert list(out.iterdir()) == []
    path = export(s, out, "A")
    for operation in ("look", "take"):
        done = s.dispatch(f"parcel.{operation}", file=str(path), password=half)
        failed(done, "PARCEL_NOT_OPENED")
