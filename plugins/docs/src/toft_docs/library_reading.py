"""What a page shows of a library file: the file itself, to draw or to save, and the start of a
text. What it is, its bytes say as it is read, whatever it was as it was added: a page trusts it
with no more than that."""

from __future__ import annotations

import io
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import Outcome, Request
from toft_docs.library import WORDS, LibraryFile, LibraryRead, Shelf
from toft_docs.library_params import ReadLibraryParams
from toft_docs.library_types import HEAD, Decoded, FileType, text_in, type_of

SHOWN = 1024 * 1024  # bytes of a text that are read to show it
LINE_MAX = 2000  # characters of a line that are shown


class _Reading(LibraryRead):
    """Base of what reads a stored file."""

    hidden = True

    def there(self, ref: str) -> tuple[LibraryFile, ScopedPath]:
        """The library file `ref` names and its stored file; LIBRARY_FILE_MISSING without one."""
        found = self.library.named(ref)
        file = Shelf(self.context, personal=found.personal).file(found.whole.stored)
        if file is None:
            raise WORDS.error(
                ErrorCategory.NOT_FOUND,
                "MISSING",
                "that library file's own file is missing",
                f"Give it back from a copy you have: toft docs library-put-back {found.id} FILE",
            )
        return found, file


class LibraryOpen(_Reading):
    """Give a library file's own file, to read, with what its first bytes say it is."""

    name = "docs.library_open"
    params_cls = ReadLibraryParams

    def on_handle(self, request: Request[ReadLibraryParams]) -> Outcome:
        found, file = self.there(request.params.file)
        type_ = type_of(head_of(file))
        report = {
            "id": found.about["id"],
            "name": found.whole.name,
            "media": type_.media,
            "kind": type_.kind,
            "bytes": file.stat().st_size,
        }
        return Outcome(report=report, value=file)


class LibraryText(_Reading):
    """Give the start of a library file that is a text, line by line."""

    name = "docs.library_text"
    params_cls = ReadLibraryParams

    def on_handle(self, request: Request[ReadLibraryParams]) -> Outcome:
        _, file = self.there(request.params.file)
        size, data = file.stat().st_size, head_of(file, SHOWN)
        said = decoded(data, type_of(data[:HEAD]))
        if said is None:
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "NO_PREVIEW",
                "that library file is no text",
                "Download it, and open it with its own program.",
            )
        whole = size <= len(data)
        return Outcome(report={**lines_of(said.text, whole=whole), "whole": whole,
                               "encoding": said.encoding, "sure": said.sure})  # fmt: skip


def head_of(file: ScopedPath, size: int = HEAD) -> bytes:
    with file.open("rb", shared=True) as opened:
        return opened.read(size)


def decoded(data: bytes, type_: FileType) -> Decoded | None:
    """`data`, the start of a file of this type, as text; None when it is no text."""
    head = text_in(data[:HEAD])
    if head is None or type_.kind not in ("text", "image"):  # an SVG is one too
        return None
    return text_in(data) or Decoded(data.decode(head.encoding, "replace"), head.encoding, False)


def lines_of(text: str, *, whole: bool) -> dict[str, Any]:
    """The lines of a text, each no longer than a page shows; the last one of a text that goes on
    is left out, as it may be half a line."""
    lines = [line.rstrip("\r\n") for line in io.StringIO(text, newline=None)]
    if not whole and len(lines) > 1:
        lines.pop()
    cut = sum(len(line) > LINE_MAX for line in lines)
    return {"lines": [line[:LINE_MAX] for line in lines], "cut": cut}


HANDLERS = (LibraryOpen, LibraryText)
