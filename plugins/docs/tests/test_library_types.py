"""What a file is, by its bytes: the types a page can show, and what is said of the others."""

from __future__ import annotations

import pytest

from toft_docs.library_types import HEAD, text_in, type_of

PNG = b"\x89PNG\r\n\x1a\n" + bytes(8)


@pytest.mark.parametrize(
    ("head", "media", "kind"),
    [
        (PNG, "image/png", "image"),
        (b"\xff\xd8\xff\xe0\0\x10JFIF", "image/jpeg", "image"),
        (b"GIF89a\1\0\1\0", "image/gif", "image"),
        (b"RIFF\x24\0\0\0WEBPVP8 ", "image/webp", "image"),
        (b"\0\0\0\x1cftypavif\0\0\0\0mif1", "image/avif", "image"),
        (b"\0\0\0\x1cftypmif1\0\0\0\0avif", "image/avif", "image"),
        (b"BM\x3a\0\0\0\0\0\0\0\x36\0", "image/bmp", "image"),
        (b"%PDF-1.7\n%\xe2\xe3\xcf\xd3", "application/pdf", "pdf"),
        (b"\xef\xbb\xbf\n%PDF-1.4", "application/pdf", "pdf"),
        (b"\n" * 1019 + b"%PDF-1.4", "application/pdf", "pdf"),
        (b"\n" * 1020 + b"%PDF-1.4", "text/plain", "text"),  # it only names one, as a viewer has it
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml", "image"),
        (b"<?xml version='1.0'?>\n<!-- a\n<b> -->\n<!DOCTYPE svg [<!ENTITY a 'b'>]>\n<s:svg >",
         "image/svg+xml", "image"),
        ("\ufeff<svg>".encode("utf-16-le"), "image/svg+xml", "image"),
        (b"", "text/plain", "text"),
        (b"a,b\r\n1,2\r\n", "text/plain", "text"),
        (b"<html><svg></svg></html>", "text/plain", "text"),
        (b"\x1b[31mred\x1b[0m", "text/plain", "text"),
        ("\ufeffcaf\u00e9".encode("utf-16-be"), "text/plain", "text"),
        (b"PK\3\4\x14\0\6\0", "application/octet-stream", "other"),
        (b"RIFF\x24\0\0\0WAVEfmt ", "application/octet-stream", "other"),
        (b"\0\0\0\x18ftypmp42\0\0\0\0", "application/octet-stream", "other"),
        (b"\xff\xfe\0\xdc\0\0", "application/octet-stream", "other"),
    ],
)  # fmt: skip
def test_the_bytes_say_what_a_file_is(head, media, kind):
    found = type_of(head)
    assert (found.media, found.kind) == (media, kind)


@pytest.mark.parametrize(
    ("head", "name", "words"),
    [
        (PNG, "photo.jpg", "PNG image"),
        (b"%PDF-1.7", "a.txt", "PDF"),
        (b"plain", "a.pdf", "text"),
        (b"PK\3\4\0", "Slides Q3.pptx", "PPTX file"),
        (b"MZ\0", "photo.PNG", "not the PNG image its name says"),
        (b"MZ\0", "paper.pdf", "not the PDF its name says"),
        (b"MZ\0", "setup", "file"),
        (b"MZ\0", ".hidden", "file"),
        (b"MZ\0", "minutes. of the meeting", "file"),
    ],
)
def test_the_words_never_take_the_names_word_for_what_toft_knows(head, name, words):
    assert type_of(head).words(name) == words


@pytest.mark.parametrize(
    ("data", "text", "encoding", "sure"),
    [
        ("Đà Nẵng".encode(), "Đà Nẵng", "utf-8", True),
        ("\ufeffĐà".encode(), "Đà", "utf-8", True),
        ("\ufeffĐà".encode("utf-16-le"), "Đà", "utf-16-le", True),
        ("\ufeffĐà".encode("utf-16-be"), "Đà", "utf-16-be", True),
        (b"caf\xe9 \x80", "café €", "windows-1252", False),
        ("Đ".encode()[:1] + b" x", "Ä x", "windows-1252", False),
    ],
)
def test_a_text_is_read_in_its_encoding_and_a_guess_is_called_one(data, text, encoding, sure):
    found = text_in(data)
    assert found is not None
    assert (found.text, found.encoding, found.sure) == (text, encoding, sure)


def test_a_character_cut_in_half_at_the_end_is_left_out():
    data = b"a" * (HEAD - 1) + "Đ".encode()
    found = text_in(data[:HEAD])
    assert found is not None and found.sure and found.text == "a" * (HEAD - 1)


@pytest.mark.parametrize("head", [b" " * HEAD, b"<!-- -->" * (HEAD // 8), b"<?a?> " * (HEAD // 6)])
def test_a_long_start_of_no_svg_is_read_at_once(head):
    assert type_of(head).media == "text/plain"  # a pattern that goes back would never end
