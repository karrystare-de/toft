"""What a library file is, by the bytes it starts with, never by the ending of its name: that is
only what its name says. A picture, a PDF and a text can be shown on a page; anything else is a
card with its name and size."""

from __future__ import annotations

import codecs
import re
from dataclasses import dataclass
from typing import Literal

HEAD = 64 * 1024  # what is looked at: an SVG may start with a long comment
OTHER = "application/octet-stream"
SVG = "image/svg+xml"
PDF = "application/pdf"
TEXT = "text/plain"  # any text, HTML and code too: it is only ever shown as text
Kind = Literal["image", "pdf", "text", "other"]

# each picture a browser draws in an `<img>`, where nothing in it runs or loads
IMAGES = {
    "image/png": "PNG image",
    "image/jpeg": "JPEG image",
    "image/gif": "GIF image",
    "image/webp": "WebP image",
    "image/avif": "AVIF image",
    "image/bmp": "BMP image",
    SVG: "SVG image",
}
_ENDINGS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".bmp": "image/bmp",
    ".svg": SVG,
    ".pdf": PDF,
}
_STARTS = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
_AVIF = {b"avif", b"avis"}
# the first element is an svg; no part gives back what it took, so a long head takes no long time
_ROOT = re.compile(
    r"\s*+(?:(?><\?.*?\?>|<!--.*?-->|<!DOCTYPE[^>\[]*(?:\[[^\]]*\]\s*)?>)\s*+)*+<(?:\w+:)?svg[\s/>]",
    re.DOTALL,
)
_CONTROL = re.compile("[\x00-\x08\x0b\x0e-\x1a\x1c-\x1f]")  # none is in a text; ESC colours a log


@dataclass(frozen=True)
class FileType:
    """A file's media type, as its bytes say it."""

    media: str

    @property
    def kind(self) -> Kind:
        """How it is shown; also its artifact's kind, which a list is filtered by."""
        if self.media in IMAGES:
            return "image"
        return {PDF: "pdf", TEXT: "text"}.get(self.media, "other")  # type: ignore[return-value]

    def words(self, name: str) -> str:
        """The type for people: `PNG image`. Of a file toft doesn't know, what its name says of
        it (`PPTX file`), unless that is what it would have known."""
        if self.media != OTHER:
            return IMAGES.get(self.media, "PDF" if self.media == PDF else "text")
        ending = ending_of(name)
        if (claimed := _ENDINGS.get(ending.casefold())) is not None:
            return f"not the {FileType(claimed).words('')} its name says"
        return f"{ending[1:].upper()} file" if ending else "file"


def ending_of(name: str) -> str:
    """`.pdf` of `a.b.pdf`; "" for a name with none, or with one no program gives a file."""
    found = re.search(r"(?<=.)\.[^\W_][\w-]{0,11}\Z", name)
    return found[0] if found else ""


def type_of(head: bytes) -> FileType:
    """The type of the file that starts with `head`: its first `HEAD` bytes, or all of it."""
    for start, media in _STARTS:
        if head.startswith(start):
            return FileType(media)
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return FileType("image/webp")
    if head[:2] == b"BM" and head[6:10] == bytes(4):
        return FileType("image/bmp")
    if head[4:8] == b"ftyp" and _AVIF & {head[i : i + 4] for i in (8, *range(16, 40, 4))}:
        return FileType("image/avif")
    if b"%PDF-" in head[:1024]:  # as every reader of one looks for it
        return FileType(PDF)
    text = text_in(head)
    if text is None:
        return FileType(OTHER)
    return FileType(SVG if _ROOT.match(text.text) else TEXT)


@dataclass(frozen=True)
class Decoded:
    """A text as it was read, and the encoding it was read as. `sure` is false for bytes that say
    nothing of theirs, read as Windows-1252, as most old ones are."""

    text: str
    encoding: str
    sure: bool = True


def text_in(head: bytes) -> Decoded | None:
    """The text that a file starting with `head` holds, or None when it is no text. A character
    that `head` stops in the middle of is left out."""
    for mark, encoding in (
        (codecs.BOM_UTF8, "utf-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
    ):
        if head.startswith(mark):
            return _read_as(head.removeprefix(mark), encoding)
    if _CONTROL.search(head.decode("latin-1")):
        return None
    if (found := _read_as(head, "utf-8")) is not None:
        return found
    return Decoded(head.decode("cp1252", "replace"), "windows-1252", sure=False)


def _read_as(data: bytes, encoding: str) -> Decoded | None:
    try:
        text = codecs.getincrementaldecoder(encoding)().decode(data)
    except UnicodeDecodeError:
        return None
    return None if _CONTROL.search(text) else Decoded(text, encoding)
