"""toft at work for the window: its operations, in a session of each level that is used, on one
thread beside the one that draws (`Worker`). toft's code is read there too, by the first call: that
takes a second or two, in which the window shows and is typed in already.

**It saves by the console's own operation**, `inbox.capture`, and keeps what is typed as the draft
of that operation, as a page's capture on its way is kept (`sent:` and the thought's own word,
`toft.console.screens.inbox`). So the console lists one that was never captured, whatever became of
this window. Whoever captures it says the same word for it (`Thought.once`), so it is there
once."""

from __future__ import annotations

import contextlib
import queue
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from toft.capture.levels import Level, levels_of, why
from toft.capture.thoughts import Captured, File, Kept, Line, Thought, Toft, new_id
from toft.capture.words import Kind, Why, human_size
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import read_tenants, tenant_not_found, worked_in
from toft.core.terminal import unattended

if TYPE_CHECKING:
    from toft.dispatch import ModuleSpec
    from toft.session import Session

CAPTURE = "inbox.capture"
ASKS_ABOVE = 1 << 30  # bytes of a file: as `StorageConfig.copy_warn_bytes` has it
OURS = "sent:window-"  # what a draft of a window's is of, before the id of its thought


class Home:
    """toft in one home, with the modules `specs` (toft's own by default). Only the thread that
    made the first call may make the others."""

    def __init__(self, home: Path, specs: Sequence[ModuleSpec] | None = None) -> None:
        self._home, self._specs = home, specs
        self._sessions: dict[str, Session] = {}
        # how often the draft of a thought was changed when it was looked at last, by whomever
        self._edits: dict[tuple[str, str], int] = {}

    def levels(self) -> list[Level]:
        return levels_of(self._home)

    def read(self, level: str, text: str, kind: Kind, keep: Sequence[str]) -> Line:
        said = self._session(level).read("inbox.read", text=text, kind=kind, keep=tuple(keep))
        report = said.raise_for_error().report
        return Line(report["title"], report["read"], report["left"], report["read_on"])

    def keep(self, level: str, thought: Thought) -> Kept:
        texts: dict[str, Any] | None = None
        if thought.text.strip():
            picked = None if thought.kind == "file" else thought.picked
            given = {"kind": picked, "keep": list(thought.keep), "read_on": thought.read_on}
            texts = {"text": thought.text} | {name: said for name, said in given.items() if said}
        before = self._edits.get((level, thought.id))
        try:
            report = self._draft(level, thought, thought.number, texts)
        except HandlerError as exc:
            if exc.code != "DRAFT_STALE":
                raise
            return Kept(ours=False)
        # whoever captures or discards it changes its draft, and leaves the place free
        ours = report["kept"] and (before is None or report["edit"] <= before + 1)
        return Kept(whole=report["left_out"] is None, ours=ours)

    def drop(self, level: str, thought: Thought) -> None:
        # what stays there, in a level that was archived meanwhile say, is found again as left
        with contextlib.suppress(HandlerError):
            self._draft(level, thought, thought.number + 1, None)

    def left(self, level: str) -> list[Thought]:
        is_used = level in self._sessions
        try:
            drafts = self._read(level, "artifacts.drafts", save=CAPTURE)["drafts"]
            return [
                self._thought(level, one)
                for one in reversed(drafts)
                if one["of"].startswith(OURS) and (one["texts"] or {}).get("text")
            ]
        finally:
            if not is_used:  # it was looked at: a restore of it needn't wait for this window
                self._close(level)

    def _thought(self, level: str, draft: dict[str, Any]) -> Thought:
        texts = draft["texts"]
        now = self._read(level, "artifacts.typed", save=CAPTURE, of=draft["of"])
        id_ = draft["of"].removeprefix(OURS)
        self._edits[level, id_] = now["edit"]
        return Thought(
            id=id_,
            text=texts["text"],
            picked=texts.get("kind"),
            keep=tuple(texts.get("keep", ())),
            read_on=texts.get("read_on"),
            number=now["number"] or 1,
            typed_at=datetime.fromisoformat(draft["typed_at"]).astimezone().replace(tzinfo=None),
            undoes=now["run_id"],
        )

    def capture(self, level: str, thought: Thought, *, confirm: bool = False) -> Captured:
        if thought.undoes is not None:  # its window ended as it undid that, or before
            self._undo_first(level, thought.undoes)
        file, text = thought.file, thought.text.strip()
        given: dict[str, Any] = {"once": thought.once}
        if file is None:
            given |= {"text": text, "kind": thought.kind, "keep": thought.keep}
            if thought.kind == "task":
                given["read_on"] = thought.read_on
            done = self._session(level).dispatch(CAPTURE, **given)
        elif file.path is not None:
            if not confirm:
                _refuse_large(file)
            title = None if file.name == file.path.name else file.name
            given |= {"file": str(file.path), "text": text or None, "title": title}
            done = self._session(level).dispatch(CAPTURE, confirm=confirm, **given)
        else:
            given |= {"name": file.name, "text": text or None, "confirm": confirm}
            done = self._session(level).dispatch("inbox.capture_file", file.data, **given)
        report = done.raise_for_error().report
        captured = Captured(
            report, report.get("undo"), tuple(warning.message for warning in done.warnings)
        )
        if report.get("already") and self._is_gone(level, captured):
            # it was captured in the console, and undone there: here it is asked for again
            self.drop(level, thought)
            return self.capture(level, replace(thought, id=new_id()), confirm=confirm)
        if not captured.was_there:
            self.drop(level, thought)
            worked_in(self._home, level)
        return captured

    def undo(self, level: str, captured: Captured) -> None:
        try:
            self._undo(level, str(captured.run_id))
        except HandlerError:
            if not self._is_gone(level, captured):  # it is what was asked for, whoever did it
                raise

    def _undo(self, level: str, run_id: str) -> None:
        self._session(level).dispatch("inbox.undo", run_id=run_id).raise_for_error()

    def _undo_first(self, level: str, run_id: str) -> None:
        """Undo a capture whose undo this home may have seen begun, and not done."""
        try:
            self._undo(level, run_id)
        except HandlerError as exc:  # it was done, or the capture was changed since: that stays
            if exc.code not in ("CHANGE_NOT_FOUND", "CHANGED_SINCE"):
                raise

    def _is_gone(self, level: str, captured: Captured) -> bool:
        """Whether a capture is not there any more, or in the trash. A day's log is there whichever
        of its lines are."""
        if captured.report.get("kind") == "log":
            return False
        try:
            found = self._read(level, "artifacts.get", id=captured.report["id"])
        except HandlerError as exc:
            return exc.code == "ARTIFACT_NOT_FOUND"
        return found["archived_because"] == "gone"

    def close(self) -> None:
        for level in list(self._sessions):
            self._close(level)

    def _close(self, level: str) -> None:
        """What it can't put away, the level's next session does."""
        if (session := self._sessions.pop(level, None)) is not None:
            with contextlib.suppress(HandlerError, OSError):
                session.close()

    def _draft(
        self, level: str, thought: Thought, number: int, texts: dict[str, Any] | None
    ) -> dict[str, Any]:
        of = f"{OURS}{thought.id}"
        writing = {"writer": of.removeprefix("sent:"), "number": number}
        if texts is not None:
            writing["run_id"] = thought.undoes
        done = self._session(level).dispatch(
            "artifacts.draft", save=CAPTURE, of=of, texts=texts, **writing
        )
        report = done.raise_for_error().report
        self._edits[level, thought.id] = report["edit"]
        return report

    def _read(self, level: str, operation: str, **params: Any) -> dict[str, Any]:
        return self._session(level).read(operation, **params).raise_for_error().report

    def _session(self, level: str) -> Session:
        """The level's session. It keeps to the status that the level had as it was opened, so the
        level is looked at before each call: one that is archived by now refuses it."""
        from toft.session import Session  # the most of toft: see the module

        records = read_tenants(self._home)
        record = next((one for one in records if one.name == level), None)
        if record is None:
            raise tenant_not_found(level, [one.name for one in records])
        session = self._sessions.get(level)
        if session is not None and session.context.archived != record.archived:
            self._close(level)
            session = None
        if session is None:
            session = self._sessions[level] = Session(level, record=False, specs=self._specs)
        return session


def _refuse_large(file: File) -> None:
    """The copy of a large file asks in a terminal, and where there is none it goes on: this window
    is looked at, so it asks."""
    if file.size > ASKS_ABOVE:
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "COPY_NOT_CONFIRMED",
            f"the file has {human_size(file.size)}, and all of it is copied to the Library",
            "Keep it all the same, or take it out and say in a note where it is.",
        )


class Worker:
    """The thread that works for the window. What came of a call is given back on the thread that
    asks for it (`answers`): the one that draws."""

    def __init__(self, toft: Toft, close: Callable[[], None] = lambda: None) -> None:
        self.toft = toft
        self._close = close
        self._asked: queue.SimpleQueue[tuple[Any, Any, Any] | None] = queue.SimpleQueue()
        self._done: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._thread = threading.Thread(target=self._run, name="toft-capture", daemon=True)
        self._waiting = 0

    @property
    def is_busy(self) -> bool:
        """Whether an answer is on its way."""
        return self._waiting > 0

    def start(self) -> None:
        self._thread.start()

    def ask[T](
        self, work: Callable[[], T], then: Callable[[T], None], failed: Callable[[Why], None]
    ) -> None:
        self._waiting += 1
        self._asked.put((work, then, failed))

    def answers(self) -> None:
        """Tell the window what is done by now."""
        with contextlib.suppress(queue.Empty):
            while True:
                answer = self._done.get_nowait()
                self._waiting -= 1
                answer()

    def _run(self) -> None:
        with unattended():
            while (asked := self._asked.get()) is not None:
                work, then, failed = asked
                try:
                    got = work()
                except HandlerError as exc:
                    self._done.put(lambda failed=failed, exc=exc: failed(why(exc)))
                except Exception as exc:  # the boundary: the window says it, and keeps the text
                    self._done.put(lambda failed=failed, exc=exc: failed(bug(exc)))
                else:
                    self._done.put(lambda then=then, got=got: then(got))
            self._close()

    def stop(self, wait_s: float) -> None:
        """Do what was asked so far, close the sessions, and end; wait for that a while."""
        if self._thread.ident is None:  # it never started
            return
        self._asked.put(None)
        self._thread.join(wait_s)


def bug(exc: Exception) -> Why:
    """An error that is none of toft's own: its kind alone, as its text may hold what was typed."""
    return Why(
        "INTERNAL_ERROR",
        f"toft failed: {type(exc).__name__}",
        "Your text stays here. The same in a terminal shows more: toft doctor.",
    )
