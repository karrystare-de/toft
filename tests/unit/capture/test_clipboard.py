"""What a paste is taken for. No test here looks at the clipboard of who runs it."""

from __future__ import annotations

import json
import struct
import sys
import zlib
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from toft.capture import clipboard, drawn
from toft.capture.clipboard import TEXT_MAX, as_typed, file_at, files_at, png, what_is
from toft.capture.words import name_of_file
from toft.testing import clock_at

from .apart import run_apart


@pytest.mark.parametrize(
    ("there", "what"),
    [
        ([], None),
        (["page"], None),
        (["text"], "text"),
        (["text", "page"], "text"),
        (["text", "page", "picture"], "text"),  # cells of a spreadsheet
        (["picture"], "picture"),
        (["picture", "page"], "picture"),  # a picture copied in a browser
        (["picture", "text"], "picture"),
        (["files", "text"], "files"),
    ],
)
def test_what_a_clipboard_is_taken_for(there, what):
    assert what_is(there) == what


def test_a_picture_is_named_by_the_owner_s_own_time(monkeypatch):
    """The time has a zone since toft's clock gives it, and the name has none."""
    names = []
    monkeypatch.setattr(
        clipboard, "read", lambda _, now: names.append(name_of_file("", True, now)) or ""
    )
    with clock_at(datetime(2031, 5, 6, 23, 45)):  # with no zone: the computer's own
        drawn.Drawn._paste(SimpleNamespace(root=None), None)
    assert names == ["2031-05-06 23.45.png"]


def test_a_text_is_as_the_box_has_it_and_one_too_long_for_a_draft_is_refused():
    assert as_typed("a\r\nb\rc\0") == "a\nb\nc"
    assert as_typed("\ufeffhttps://x") == "https://x"  # as a file of Notepad's begins
    assert as_typed("ế" * (TEXT_MAX // 3)) == "ế" * (TEXT_MAX // 3)
    refused = as_typed("ế" * (TEXT_MAX // 3 + 1))
    assert (refused.code, refused.hint) == (
        "TEXT_TOO_LONG",
        "Save it as a file, and give that.",
    )


def test_files_are_told_from_folders_and_one_that_is_gone_has_no_size(tmp_path):
    (tmp_path / "a.csv").write_bytes(b"abc")
    got = files_at([tmp_path / "a.csv", tmp_path])
    assert ([(one.name, one.size) for one in got.files], got.folders) == ([("a.csv", 3)], 1)
    assert file_at(tmp_path / "gone.csv").size == 0


def dots_of(picture: bytes) -> tuple[int, int, bytes]:
    """The size and the dots of a PNG as `png` writes it, and that each part of it is whole."""
    assert picture.startswith(b"\x89PNG\r\n\x1a\n")
    at, parts = 8, {}
    while at < len(picture):
        (size,) = struct.unpack(">I", picture[at : at + 4])
        kind, body = picture[at + 4 : at + 8], picture[at + 8 : at + 8 + size]
        assert struct.unpack(">I", picture[at + 8 + size : at + 12 + size]) == (
            zlib.crc32(kind + body),
        )
        parts[kind] = body
        at += 12 + size
    wide, high = struct.unpack(">II", parts[b"IHDR"][:8])
    rows = zlib.decompress(parts[b"IDAT"])
    row = wide * 3 + 1
    return wide, high, b"".join(rows[at + 1 : at + row] for at in range(0, len(rows), row))


def test_a_picture_becomes_a_file_with_its_colours_in_their_places():
    blue, red = b"\xff\0\0\x07", b"\0\0\xff\x07"  # as Windows has them, and the fourth says nothing
    assert dots_of(png(2, 1, blue + red)) == (2, 1, b"\0\0\xff" + b"\xff\0\0")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own clipboard")
def test_each_kind_of_a_paste_from_a_clipboard_of_its_own(tmp_path):
    (tmp_path / "Báo cáo.csv").write_bytes(b"abc")
    script = Path(__file__).parent / "clipboard_apart.py"
    code, wrote = run_apart(script, str(tmp_path), own_clipboard=True)
    assert code == 0, wrote
    saw = json.loads(wrote.splitlines()[-1])
    assert (saw["nothing"], saw["text"], saw["cells"]) == ("", "Tiếng Việt 🙂\nhai", "a\tb")
    assert saw["files"] == [["Báo cáo.csv", 3, False], 1, None]
    (name, size, is_picture), folders, data = saw["picture"]
    assert (name, is_picture, folders) == ("2026-12-24 14.05.png", True, 0)
    assert size == len(bytes.fromhex(data))
    blue, white, red, green = b"\0\0\xff", b"\xff" * 3, b"\xff\0\0", b"\0\xff\0"
    assert dots_of(bytes.fromhex(data)) == (2, 2, blue + white + red + green)
    assert bytes.fromhex(saw["png"][-1]) == b"\x89PNG as it is"
    assert (saw["long"], saw["busy"]) == ("TEXT_TOO_LONG", "CLIPBOARD_BUSY")
