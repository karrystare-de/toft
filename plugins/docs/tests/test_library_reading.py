"""What a page shows of a library file: the file itself, and the start of a text, each by what its
bytes say as it is read."""

from __future__ import annotations

import pytest

from .conftest import ok, refused
from .library import PDF, PNG, SLIDES, folder, put


def opened(s, file: str) -> tuple[dict, bytes]:
    result = s.dispatch("docs.library_open", file=file)
    report = ok(result)
    with result.value.open("rb") as stored:
        return report, stored.read()


def lines(s, data: bytes, name: str = "a.txt") -> dict:
    return ok(s.dispatch("docs.library_text", file=put(s, name, data)["id"]))


@pytest.mark.parametrize(
    ("name", "data", "media", "kind"),
    [
        ("paper.pdf", PDF, "application/pdf", "pdf"),
        ("page.pdf", b"<html><script>1</script></html>", "text/plain", "text"),
        ("photo.html", PNG, "image/png", "image"),
        ("deck.pptx", SLIDES, "application/octet-stream", "other"),
    ],
)
def test_a_file_is_given_with_what_its_bytes_say(s, name, data, media, kind):
    id_ = put(s, name, data)["id"]
    report, stored = opened(s, id_)
    assert stored == data
    assert report == {"id": id_, "name": name, "media": media, "kind": kind, "bytes": len(data)}


def test_a_file_changed_in_its_folder_is_what_it_is_now(s):
    id_ = put(s, "paper.pdf", PDF)["id"]
    (stored,) = folder().rglob("paper.pdf")
    stored.write_bytes(b"<script>")
    report, _ = opened(s, id_)
    assert (report["media"], report["bytes"]) == ("text/plain", 8)


def test_personals_file_is_read_from_a_tenant(s, personal):
    id_ = put(personal, "paper.pdf", PDF)["id"]
    report, stored = opened(s, f"personal:{id_}")
    assert (report["id"], stored) == (f"personal:{id_}", PDF)


@pytest.mark.parametrize("operation", ["docs.library_open", "docs.library_text"])
def test_a_file_that_is_gone_says_how_to_give_it_back(s, operation):
    id_ = put(s, "paper.txt", b"text")["id"]
    for path in folder().rglob("paper.txt"):
        path.unlink()
    e = refused(s.dispatch(operation, file=id_), "LIBRARY_FILE_MISSING")
    assert f"toft docs library-put-back {id_} FILE" in e.hint


def test_the_start_of_a_text_is_its_lines(s):
    assert lines(s, "één\r\ntwee\n\nvier".encode()) == {
        "lines": ["één", "twee", "", "vier"], "cut": 0, "whole": True,
        "encoding": "utf-8", "sure": True,
    }  # fmt: skip
    assert lines(s, "\ufeffa\n".encode("utf-16-le"), "b.txt")["lines"] == ["a"]
    old = lines(s, "Größe".encode("cp1252"), "c.txt")
    assert (old["lines"], old["encoding"], old["sure"]) == (["Größe"], "windows-1252", False)
    assert lines(s, b"", "d.txt")["lines"] == []
    assert lines(s, b"<svg xmlns='http://www.w3.org/2000/svg'/>", "e.svg")["lines"]


def test_a_long_text_stops_at_a_whole_line_and_a_long_line_is_cut(s):
    line = "é" * 40 + "\n"
    said = lines(s, line.encode() * 20_000)
    assert said["whole"] is False and set(said["lines"]) == {line[:-1]}
    assert len(said["lines"]) == 1024 * 1024 // len(line.encode())
    one = lines(s, b"x" * 3_000_000, "b.txt")
    assert (len(one["lines"]), len(one["lines"][0]), one["cut"]) == (1, 2000, 1)


def test_a_text_that_turns_into_something_else_later_is_shown_as_it_began(s):
    data = b"a line\n" * 20_000 + b"\xff\xfe\0\x01" * 100 + b"\nend"
    said = lines(s, data)
    assert said["lines"][0] == "a line" and said["sure"] is False


@pytest.mark.parametrize("data", [PNG, PDF, SLIDES])
def test_what_is_no_text_has_no_lines(s, data):
    file = put(s, "a.txt", data)["id"]
    refused(s.dispatch("docs.library_text", file=file), "NO_PREVIEW")
