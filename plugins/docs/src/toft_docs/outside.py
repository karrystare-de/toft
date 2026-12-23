"""A text file from outside toft: read whole, as the UTF-8 it must be, and deleted only when a
move asked for it, once the document is known to hold what the file does."""

from __future__ import annotations

import codecs
from dataclasses import dataclass

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import OutsidePath, ScopedPath
from toft_docs.writing import too_large

ASIDE = len(".toft-") + 26  # how a file moved aside ends: `.toft-` and an id
MARK = "\ufeff"  # the byte order mark, as a character


@dataclass(frozen=True)
class FileText:
    """What was read of a file: its text, without the byte order mark a Windows editor starts
    UTF-8 with, and its bytes."""

    text: str
    data: bytes


def read(file: OutsidePath | ScopedPath, most: int, *, was: str = "") -> FileText:
    """The file's text, at most `most` bytes. FILE_NOT_UTF8 for another encoding: read as UTF-8,
    or as a guess, it would be kept as another text. `was`: the text it held before someone
    edited it. A byte order mark that text starts with, or a NUL it holds, is the text's own."""
    try:
        if not file.is_file():
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "FILE_NOT_FOUND",
                "`file` names no file",
                "Check the path; a relative one is taken from the folder you run toft in.",
            )
        data = _bytes(file, most)
    except OSError as exc:  # its text names the file, and so the title: its type only
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "FILE_NOT_READ",
            f"could not read `file` ({type(exc).__name__})",
            "Check that you can read it: a file another program holds open can refuse it.",
        ) from None
    body = data if was.startswith(MARK) else data.removeprefix(codecs.BOM_UTF8)
    if len(body) > most:
        raise too_large(most)
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is None or ("\0" in text and "\0" not in was):  # UTF-16 without its mark has NULs
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "FILE_NOT_UTF8",
            "`file` is no UTF-8 text",
            "Save it as UTF-8 and run this again: an editor's Save As asks for the encoding, and "
            "Windows PowerShell's `>` writes another one (Set-Content -Encoding utf8 is right).",
        )
    return FileText(text, data)


def _bytes(file: OutsidePath | ScopedPath, most: int) -> bytes:
    with file.open("rb", shared=True) as opened:  # an editor may save, so replace it, now
        return opened.read(most + len(codecs.BOM_UTF8) + 1)


def refuse_link(file: OutsidePath) -> None:
    """MOVE_SOURCE_HAS_LINKS: deleting a link would leave the file it leads to, and say it moved."""
    if file.is_link():
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "MOVE_SOURCE_HAS_LINKS",
            "`file` is a link, so moving it would leave the file it leads to",
            "Pass the file itself, or leave out --mode move to add a copy.",
        )


def delete(file: OutsidePath, was: FileText, held: str | None) -> Issue | None:
    """Delete a moved file, when the document holds its text (`held`, read back from the
    catalog) and the file still has the bytes that were read; else leave it, and say why. What
    another program saves in its place meanwhile is never deleted."""
    more = len(was.data) + 1  # no more: another file may be any size
    fix = "Compare the two, then delete the file yourself."
    try:
        if held != was.text:
            why = "the document does not hold its text"
        elif (left := file.unlink_if(lambda opened: opened.read(more) == was.data)) is None:
            if not file.lexists():
                return None
            why = "another program saved it again meanwhile"
        else:
            why = "it changed after it was read"
            if left != file.name:  # which a title may be: its new ending says enough
                fix = (
                    "Another program saved a file under its name meanwhile, so the one that was "
                    f"read is beside it, its name ending in {left[-ASIDE:]}. {fix}"
                )
    except (OSError, HandlerError) as exc:
        name = exc.code if isinstance(exc, HandlerError) else type(exc).__name__
        why = f"it could not be deleted ({name}: in use, or read-only)"
    return Issue(
        "ORIGINAL_KEPT",
        f"the document is made, but the file is still where it was: {why}",
        fix,
        ErrorCategory.CONFLICT,
    )
