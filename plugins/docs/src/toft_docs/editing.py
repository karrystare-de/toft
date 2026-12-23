"""`docs.edit`: a document in the person's own editor.

The editor gets a copy in the call's temp scope, which goes with the call. So that nothing the
person saved goes with it, each save is kept as the document's draft while the editor is open; and
a text that can't be kept when it ends (saved in another encoding, say) opens again, until it can
be or the person leaves it."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass

from toft.contracts import Issue
from toft.core.editor import find_editor, run_editor
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.scoped_paths import ScopedPath
from toft.core.terminal import is_terminal
from toft.dispatch import Outcome, Request
from toft.dispatch.calls import own_temp
from toft_docs import outside
from toft_docs.documents import Documents
from toft_docs.handlers import DocsChange, saved
from toft_docs.params import DocParams
from toft_docs.writing import Cut, Text, cut, draft

FILE = "document.md"  # no title: a program's arguments are seen by every other one
AT_ONCE_S = 3.0  # nobody reads a text and closes the editor in less
AT_ONCE = (
    "Your editor ended at once, and nothing changed. If its window is still open, save there "
    "first. Enter goes on: "
)
AGAIN = "Enter opens your text again; Ctrl-C leaves it: "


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

    def __post_init__(self) -> None:
        self.writer, self.number = new_id(), 0
        with self.documents.to_write() as catalog:
            row = catalog.document(self.id_)
            assert row is not None  # it was just looked up
            self.base, self.given = row.edit, catalog.current(row)
        self.last = self.given
        self.file.write_bytes(self.given.encode())

    def read(self) -> str:
        return outside.read(self.file, self.most).text

    def next(self, text: str) -> Text:
        self.number += 1
        return Text(text=text, base=self.base, writer=self.writer, number=self.number)

    def keep_draft(self) -> None:
        """Keep what was saved since the last time. What can't be kept now (a file half
        written, a document someone else writes) is tried again, and told at the end."""
        try:
            text = self.read()
            if text != self.last:
                with self.documents.to_write() as catalog:
                    draft(catalog, self.id_, self.next(text))
                self.last = text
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


class Edit(DocsChange):
    """Open a document in your own editor ($VISUAL, else $EDITOR); what you save is a version."""

    name = "docs.edit"
    params_cls = DocParams
    history_keys = ("id", "version", "new", "bytes", "added", "removed")

    def on_handle(self, request: Request[DocParams]) -> Outcome:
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
        with own_temp(self.context, request, purpose="edit") as temp:
            editing = Editing(documents, found.id, temp.folder / FILE, self.settings.max_text_bytes)
            done = self.edited(editing, editor, temp.folder)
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
                editing.keep_draft()
                raise HandlerError(
                    ErrorCategory.EXTERNAL,
                    "EDITOR_FAILED",
                    f"your editor ended with exit code {code}, so no version was kept",
                    f"What you saved before that is the draft: toft docs show {editing.id_}",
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
        f"Yours is the last version. Compare the two: toft docs diff {id_} {mine - 1} {mine}",
    )
