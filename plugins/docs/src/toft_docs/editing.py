"""`docs.edit`: a document in the person's own editor.

The editor gets a copy in the call's temp scope, which goes with the call. So that nothing the
person saved goes with it, each save is kept as the document's draft while the editor is open. A
text that can't be kept when it ends (saved in another encoding, say) opens again, until it can
be or the person leaves it. However the call ends without a version of it, `Editing.leave` keeps
what was typed all the same, and says where."""

from __future__ import annotations

import contextlib
import sys
import time
from dataclasses import dataclass

from toft.contracts import Issue
from toft.core.editor import find_editor, run_editor
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.interrupts import finishes
from toft.core.paths import at_rest
from toft.core.scoped_paths import ScopedPath
from toft.core.terminal import is_terminal
from toft.dispatch import Outcome, Request
from toft.dispatch.calls import own_temp
from toft_docs import outside
from toft_docs.base import DocsChange
from toft_docs.documents import Documents
from toft_docs.params import DocParams
from toft_docs.unsaved import Unsaved
from toft_docs.writing import Cut, Text, cut, draft, saved

FILE = "document.md"  # no title: a program's arguments are seen by every other one
AT_ONCE_S = 3.0  # nobody reads a text and closes the editor in less
AT_ONCE = (
    "Your editor ended at once, and nothing changed. If its window is still open, save there "
    "first. Enter goes on: "
)
AGAIN = "Enter opens your text again; Ctrl-C leaves it in a file: "


def at_terminal() -> bool:
    return is_terminal(sys.stdin) and is_terminal(sys.stdout)


def answer(question: str) -> str:
    """Ask on stderr, as stdout is the result's; "" at the end of input."""
    print(question, end="", file=sys.stderr, flush=True)
    return sys.stdin.readline()


@dataclass
class Editing:
    """A document's text in a file an editor has open, and what was kept of it."""

    documents: Documents
    id_: str
    file: ScopedPath
    most: int
    unsaved: Unsaved

    def __post_init__(self) -> None:
        self.writer, self.number = new_id(), 0
        with self.documents.to_write() as catalog:
            now = catalog.current(self.id_)
        assert now is not None  # it was just looked up
        self.base, self.given = now.row.edit, now.text
        self.last = self.given
        self.file.write_bytes(self.given.encode())
        self.seen = self.stamp()

    def stamp(self) -> tuple[int, ...] | None:
        """What changes when the file is saved, however soon after the last time (`at_rest`);
        None when it can't be looked at, as while an editor puts another in its place: on Windows
        the path of one that is being deleted leads to NTFS's own folder of deleted files, so out
        of the scope (PATH_OUTSIDE_SCOPE)."""
        try:
            now = at_rest(self.file.stat)
        except (OSError, HandlerError):
            return None
        return *now.which, now.size, now.modified_ns

    def read(self) -> str:
        return outside.read(self.file, self.most, was=self.given).text

    def next(self, text: str) -> Text:
        self.number += 1
        return Text(text=text, base=self.base, writer=self.writer, number=self.number)

    def keep_draft(self) -> None:
        """Keep what was saved since the last time. What can't be kept now (a file half
        written, a document someone else writes) is tried again, and told at the end: so is an
        empty file, as an editor empties it to write it. The file is read only after a save: on
        Windows an editor can't replace one that is being read."""
        stamp = self.stamp()
        if stamp is not None and stamp == self.seen:
            return
        try:
            text = self.read()
            if not text and self.last:
                return
            if text != self.last:
                with self.documents.to_write() as catalog:
                    draft(catalog, self.id_, self.next(text))
                self.last = text
            self.seen = stamp
        except HandlerError:
            return

    def unchanged(self) -> bool:
        """Whether nothing was saved, or the same text."""
        return not self.number and self.read() == self.given

    def finish(self) -> tuple[Cut, bool]:
        """Keep the text as a version, and whether someone else wrote the document meanwhile:
        theirs is a version too then."""
        text = self.read()
        with self.documents.to_write() as catalog:
            try:
                return cut(catalog, self.id_, self.next(text), None), False
            except HandlerError as exc:
                if exc.code != "DRAFT_STALE":
                    raise
            return cut(catalog, self.id_, Text(text=text), None), True

    @finishes
    def leave(self) -> str:
        """Keep what the editor saved when the call ends with no version of it: as the draft;
        as a version after someone else's text; else as the file it is. Says which."""
        try:
            text = self.read()
            if text == self.given and not self.number:
                return "Nothing was changed."
            if not text and self.last:  # it ended halfway through a save, say
                return f"Your editor left an empty file, which was not kept.{self.before()}"
            with self.documents.to_write() as catalog:
                try:
                    row = draft(catalog, self.id_, self.next(text)).row
                except HandlerError as exc:
                    if exc.code != "DRAFT_STALE":
                        raise
                    mine = cut(catalog, self.id_, Text(text=text), None).version.version
                    row = None
            if row is None:
                return (
                    "Someone else changed the document meanwhile. What you saved is a version "
                    f"after theirs: {compare(self.id_, mine)}."
                )
        except HandlerError as exc:
            return self.set_aside(exc)
        where = "the draft" if row.draft_at is not None else "what the document holds"
        return f"What you saved is {where}: toft docs show {self.id_}."

    def set_aside(self, why: HandlerError) -> str:
        """The text can't be kept in the document, for the reason `why`: its file stays."""
        if not self.file.is_file():
            return f"Your editor left no file.{self.before()}"
        path = self.unsaved.take(self.file, self.id_)
        if path is None:
            return f"What you saved is lost ({why.message}): save it again from your editor."
        return (
            f"What you saved is in the file {path} ({why.message}). toft never deletes that "
            f"file: open it there, and delete it when you have what you need.{self.before()}"
        )

    def before(self) -> str:
        """That an earlier save is the document's draft, when it is."""
        with contextlib.suppress(HandlerError):
            row = self.documents.row(self.id_)
            if row is not None and row.writer == self.writer and row.draft_at is not None:
                return f" What you saved before that is the draft: toft docs show {self.id_}."
        return ""


class Edit(DocsChange):
    """Open a document in your own editor ($VISUAL, else $EDITOR); what you save is a version."""

    name = "docs.edit"
    params_cls = DocParams
    history_keys = ("id", "version", "new", "bytes", "added", "removed")
    needs_terminal = True

    def change(self, request: Request[DocParams]) -> Outcome:
        documents = self.documents
        if not at_terminal():
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NO_TERMINAL",
                "docs edit opens your editor, which needs a terminal",
                "Give the text instead: toft docs save DOC --file FILE, or --text - to read stdin.",
            )
        editor = find_editor()
        found = documents.to_change(request.params.doc, self.name)
        found.whole  # noqa: B018 - refused before an editor opens
        unsaved = Unsaved(self.context)
        with own_temp(self.context, request, purpose="edit") as temp:
            most = self.settings.max_text_bytes
            editing = Editing(documents, found.id, temp.folder / FILE, most, unsaved)
            try:
                done = self.edited(editing, editor, temp.folder)
            except HandlerError as exc:
                hint = f"{editing.leave()} {exc.hint or ''}".strip()
                raise HandlerError(exc.category, exc.code, exc.message, hint) from None
            except BaseException:  # Ctrl-C, say: no result will tell it
                print(editing.leave(), file=sys.stderr)
                raise
        if done is None:
            report = {"id": found.id, "title": found.title, "version": found.whole.latest}
            return Outcome(report=report | {"new": False}, warnings=temp.left)
        made, meanwhile = done
        warnings = temp.left
        if made.new:
            warnings += documents.tell(found.id)
        if made.new and meanwhile:
            warnings += (changed_meanwhile(found.id, made.version.version),)
        return Outcome(report=saved(found, made), warnings=warnings, artifacts=(found.id,))

    @staticmethod
    def edited(editing: Editing, editor: list[str], folder: ScopedPath) -> tuple[Cut, bool] | None:
        """Run the editor until its text can be kept; None when nothing was changed."""
        while True:
            began = time.monotonic()
            code = run_editor(editor, FILE, folder.os_path_to_write(), editing.keep_draft)
            if code:
                raise HandlerError(
                    ErrorCategory.EXTERNAL,
                    "EDITOR_FAILED",
                    f"your editor ended with exit code {code}, so your text was not taken as done",
                    "",
                )
            try:
                if editing.unchanged() and time.monotonic() - began < AT_ONCE_S:
                    answer(AT_ONCE)
                return None if editing.unchanged() else editing.finish()
            except HandlerError as exc:
                if not answer(f"{exc.message}\n{exc.hint}\n{AGAIN}"):  # the end of input
                    raise


def changed_meanwhile(id_: str, mine: int) -> Issue:
    return Issue(
        "CHANGED_MEANWHILE",
        "someone else changed the document while you edited it: both texts are kept",
        f"Yours is the last version. Compare the two: {compare(id_, mine)}",
    )


def compare(id_: str, mine: int) -> str:
    return f"toft docs diff {id_} {mine - 1} {mine}"
