"""What the window does, apart from its drawing (`toft.capture.drawn`) and from toft's own work
(`toft.capture.work`): so it is tested without a screen.

**A typed thought is never lost, and never lands in another level than the one that shows.** The
level that shows changes only when its reader picks another, and what is sent takes the level along
that showed then. From its first letter a thought is a draft of that level (`Toft.keep`), written
once a second at most while one types. It leaves the box when it is sent, for the next one to be
typed there at once, and comes back when it is refused. What its reader has to know before the
window closes, it says first (`_why_not_kept`).

**The draft comes first**, whatever is done: before a thought is captured, and before its capture is
undone. So whenever this process is ended, a thought is captured, or a draft, or both: and a draft
of one that is captured is found by the word that both have (`Thought.once`), so that it is there
once. That word is for one text only. One that may be captured as it is, and is changed then, gets
another (`_anew`): the capture doesn't have the change."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, Literal, Protocol

from toft.capture.levels import Level, archived
from toft.capture.thoughts import (
    Asks,
    Captured,
    File,
    Kept,
    Line,
    Thought,
    Toft,
    is_whole,
    new_id,
    why_not_kept,
)
from toft.capture.words import (
    OF_KIND,
    Kind,
    Why,
    human_size,
    lines_of,
    many,
    missing,
    moment,
    said_of_read,
    saved_to,
    saved_what,
    shortly,
    stay_words,
    visible,
)
from toft.core import ages

KEEP_MS = 1000  # after a change that is no draft yet
AGAIN_MS = 5000  # after a draft that could not be written
READ_MS = 120  # without a letter: then it is asked what the line says
READ_MAX = 4000  # characters: only the first line is read, which is cut long before
REST_S = 0.4  # the second of two quick presses is of the same hand
CLOSES_MS = 2500  # after it saved
NEXT_MS = 1500  # and when it stays open

type Came = Literal["lines", "picture", "file"]


class Screen(Protocol):
    """What draws the window, and has its clock."""

    def draw(self, view: View) -> None: ...

    def write(self, text: str) -> None:
        """Have the box say this from now on, with the cursor at its end."""
        ...

    def clear(self) -> None:
        """Empty the box as its reader would: Ctrl+Z has the text again."""
        ...

    def choose_file(self) -> None: ...

    def hide(self) -> None: ...

    def appear(self) -> None:
        """Show it, in front of what is there."""
        ...

    def end(self) -> None: ...

    def after(self, ms: int, work: Callable[[], None]) -> object: ...

    def cancel(self, timer: object) -> None: ...


@dataclass(frozen=True)
class Saved:
    """What became of the last one that was sent."""

    ink: str
    said: str  # large: `Saved to acme’s Inbox`
    what: str = ""
    due: str | None = None
    soon: str = ""  # what happens next
    can_undo: bool = False
    is_done: bool = True  # else it is on its way
    warnings: tuple[str, ...] = ()
    wrong: Why | None = None


@dataclass(frozen=True)
class View:
    """All that the window shows but the text in its box, which is the box's own."""

    level: Level
    to: str  # what the level's name stands after: `to the Inbox of`
    levels: tuple[Level, ...]
    kind: Kind
    hint: str
    saved: Saved | None = None  # in place of all that follows
    asked: tuple[str, Level] | None = None  # a level that a second start named, and what it says
    refused: Why | None = None  # a level that was picked
    file: File | None = None
    file_says: str = ""
    still_here: str | None = None  # of a text from an earlier time
    took: str | None = None  # what a paste was taken for
    can_untake: bool = False
    read: tuple[tuple[str, str], ...] = ()  # what a chip says, and the words it puts back
    stays: str | None = None  # in the title, as only a task has it
    title: tuple[str, str] | None = None
    wrong: Why | None = None
    can_confirm: bool = False
    note: str | None = None
    others: str | None = None  # another one that was not captured
    told: str | None = None  # of the one before, while the next is typed
    can_undo: bool = False  # that one
    stays_open: bool = False


@dataclass(eq=False)
class _Item:
    """A thought, the level it goes to, and what became of it: it is in the `box`, was `sent`, is
    `left` below the box as not captured, comes `back` once its capture is undone, or is `gone`:
    emptied, and only its draft is there yet."""

    level: Level
    thought: Thought = field(default_factory=Thought)
    state: Literal["box", "sent", "left", "back", "gone"] = "box"
    kept: tuple[str, str, int] | None = None  # what the draft has: level, id and number
    is_writing: bool = False  # the draft
    whole: bool = True  # that has all of it
    unkept: Why | None = None  # why the last one was not written
    before: list[tuple[str, Thought]] = field(default_factory=list)  # drafts that this one follows
    refused: Why | None = None
    is_out: bool = False  # it may be captured as it is: it was sent, or an earlier window's
    was_taken: bool = False  # what was typed before it was captured, or discarded, elsewhere
    confirm: bool = False  # a file that is large, all the same
    is_unwanted: bool = False  # Ctrl+Z was pressed before it was captured
    captured: Captured | None = None  # what of it is being undone

    @property
    def now(self) -> tuple[str, str, int]:
        return self.level.name, self.thought.id, self.thought.number

    @property
    def is_kept(self) -> bool:
        return not self.before and (self.kept == self.now or not self.thought.number)

    def why_not_kept(self) -> Why | None:
        """What of it is lost when the window closes. The draft of what was typed last may not be
        there yet, or not be tried: what it will leave out is known all the same."""
        whole = self.whole if self.is_kept else is_whole(self.thought.text)
        return why_not_kept(self.thought, whole, self.unkept)


class Window:
    """The window's state, and what each key and click does to it."""

    def __init__(
        self,
        screen: Screen,
        asks: Asks,
        toft: Toft,
        level: Level,
        levels: Sequence[Level],
        now: Callable[[], datetime] = lambda: ages.now().astimezone(),
    ) -> None:
        self.stays_open = False
        self._screen, self._asks, self._toft, self._now = screen, asks, toft, now
        self._levels = tuple(levels)
        self._box = _Item(level)
        self._others: list[_Item] = []  # those that are not in the box, the last first
        self._sent_at: datetime | None = None
        self._saved: Saved | None = None
        self._told: str | None = None  # of the last one, while the next is typed
        self._unsaid: tuple[str, ...] = ()  # what to tell of one, once the next is saved too
        self._back: tuple[_Item, Captured] | None = None  # what Undo takes back
        self._refused = archived(level, None) if level.archived else None
        self._asked: Level | None = None  # the level that a second start was to begin in
        self._is_for_next = False  # its key was pressed since the last one was sent
        self._wrong: Why | None = None
        self._line = Line()
        self._came: Came | None = None
        self._question = 0  # what an answer of `read` is to
        self._warned = False  # it said what is lost when it closes
        self._lets_go = False  # and its reader closed it all the same
        self._held = False  # its reader is at Undo
        self._hidden = False
        self._timers: dict[str, object] = {}

    def begin(self) -> None:
        """Draw it, and look for what was left."""
        self._draw()
        self._look_for_left()

    @property
    def level(self) -> Level:
        """The one that shows, and that what is typed goes to."""
        return self._box.level

    @property
    def thought(self) -> Thought:
        return self._box.thought

    def _of(self, state: str) -> list[_Item]:
        return [one for one in self._others if one.state == state]

    # -- what was left --------------------------------------------------------------------------

    def _look_for_left(self) -> None:
        """Ask every level for what was typed there in a window and not captured, the one that
        shows first."""
        for one in sorted(self._levels, key=lambda one: one.name != self.level.name):
            if not one.archived:
                self._asks(
                    lambda name=one.name: self._toft.left(name),
                    lambda left, level=one: self._found(level, left),
                    lambda why, level=one: self._cant_look(level, why),
                )

    def _found(self, level: Level, left: list[Thought]) -> None:
        mine = {one.thought.id for one in (self._box, *self._others)}
        for thought in left:
            if thought.id not in mine:
                item = _Item(level, thought, "left", is_out=True)
                item.kept = item.now
                self._others.append(item)
        self._take_up_left()
        self._draw()

    def _cant_look(self, level: Level, why: Why) -> None:
        # another level says it when something is to be saved in it
        if level.name == self.level.name and self._wrong is None:
            self._wrong = why
            self._draw()

    def _take_up_left(self) -> None:
        """Have in the box what was left in this level, while nothing else is typed there."""
        here = [one for one in self._of("left") if one.level.name == self.level.name]
        if here and self.thought.is_empty and not self._of("sent") and self._saved is None:
            self._put_in(here[0])

    def _put_in(self, item: _Item) -> None:
        """Have `item` in the box, with what is wrong with it. What was there waits below, or is
        gone when it says nothing."""
        self._stop("read")
        self._stop("keep")
        self._question += 1
        before, self._box = self._box, item
        if before is not item and before.state == "box":
            before.state = "gone" if before.thought.is_empty else "left"
            if before.state == "left" or not before.is_kept or before.is_writing:
                self._others.insert(0, before)
                self._keep(before)
        if item in self._others:
            self._others.remove(item)
        item.state = "box"
        self._line, self._came = Line(), None
        self._warned = False
        self._refused, self._wrong, item.refused = None, item.refused, None
        self._asked = None
        self._screen.write(item.thought.text)
        self._read()
        if not item.is_kept:
            self._start("keep", KEEP_MS, self._keep)

    def open_left(self) -> None:
        """Have the one that `View.others` names in the box, in its own level."""
        if (item := self._first_left()) is not None:
            self._leave_saved()
            self._put_in(item)
            self._draw()

    def _first_left(self) -> _Item | None:
        left = sorted(self._of("left"), key=lambda one: one.level.name != self.level.name)
        return left[0] if left else None

    # -- what is typed --------------------------------------------------------------------------

    def typed(self, text: str, *, pasted: bool = False) -> None:
        """The box says `text` now."""
        if text == self.thought.text:
            return
        if text.strip():
            self._leave_saved()
        if pasted and lines_of(text) > 1:
            self._came = "lines"
        elif self._came == "lines":
            self._came = None
        keep = tuple(one for one in self.thought.keep if _as_words(one) in _as_words(text))
        self._change(text=text, keep=keep, typed_at=None)
        self._stop("read")
        self._question += 1
        self._line = Line()
        if re.search(r"\s", text.strip()):  # one word is a title
            self._start("read", READ_MS, self._read)
        self._draw()

    def _change(self, **now: Any) -> None:
        self._anew(self._box)
        self._box.thought = self.thought.changed(**now)
        self._wrong = self._refused = None
        self._warned = False
        if "keep" not in self._timers:
            self._start("keep", KEEP_MS, self._keep)

    @staticmethod
    def _anew(item: _Item, *, even: bool = False) -> None:
        """Have `item` be another thought from here on, with a word and a draft of its own, when it
        may be captured as it is; or `even` when it is not."""
        if not item.is_out and not even:
            return
        if item.is_writing or (item.kept or ("",) * 3)[:2] == item.now[:2]:
            item.before.append((item.level.name, item.thought))
        item.thought = replace(item.thought, id=new_id(), number=0)
        item.is_out = False

    def _read(self) -> None:
        """Ask toft what the line says."""
        thought, self._question = self.thought, self._question + 1
        if thought.kind in ("log", "file") or not thought.text.strip():
            self._line = Line()
            return
        mine, level, text = self._question, self.level.name, thought.text.strip()[:READ_MAX]

        def said(line: Line) -> None:
            if mine == self._question:
                self._line = line
                self._box.thought = replace(self.thought, read_on=line.read_on)
                self._draw()

        self._asks(
            lambda: self._toft.read(level, text, thought.kind, thought.keep),
            said,
            lambda why: None,  # it is read again as it is saved, and that says what is wrong
        )

    def put_back(self, words: str) -> None:
        """Have the words that were read off the line in the title again."""
        self._change(keep=(*self.thought.keep, words))
        rest = [one for one in self._line.read if one["words"] != words]
        self._line = replace(self._line, read=rest)
        self._read()
        self._draw()

    def pick_kind(self, kind: Kind) -> None:
        now = self.thought
        if now.file is not None:
            return  # it is one, until that is taken out
        if kind == "file" and now.kind == "file":  # its key again
            self._screen.choose_file()
            return
        self._leave_saved()
        self._change(picked=kind)
        self._read()
        self._draw()

    def pick_level(self, level: Level) -> None:
        """Save to `level` from now on. What is typed goes along; nothing goes to one that is
        archived, and the level that showed stays."""
        self._leave_saved()
        self._asked = None
        item = self._box
        if level.archived:
            self._refused = archived(level, None if self.level.archived else self.level)
        elif level.name == self.level.name:
            self._refused = None
        else:
            self._refused = self._wrong = None
            if is_typed := item.thought.number > 0:
                self._anew(item, even=True)
                item.thought = item.thought.changed()
            item.level = level
            if is_typed:
                self._keep()
            self._take_up_left()
        self._draw()

    def pick_number(self, number: int) -> None:
        for one in self._levels:
            if one.number == number:
                self.pick_level(one)

    def empty(self) -> None:
        self.take_out()
        self._screen.clear()

    # -- a file ----------------------------------------------------------------------------------

    def take(self, files: Sequence[File], folders: int = 0) -> None:
        """Capture a file: one that was pasted, or chosen."""
        self._leave_saved()
        why = None
        if folders:
            why = Why(
                "NOT_A_FILE",
                "a folder can’t be captured",
                "Give a file in it, or link the folder in a note.",
            )
        elif len(files) > 1:
            why = Why(
                "ONE_FILE",
                f"{many(len(files), 'file')} are more than one capture takes",
                "Give them one by one, or all at once to the Library, which takes many.",
            )
        elif files and self.thought.file is not None:
            why = Why(
                "ONE_FILE",
                f"there is a file already: {visible(self.thought.file.name)}",
                "Capture that one first, or take it out.",
            )
        elif files:
            self._change(file=files[0])
            self._came = "picture" if files[0].is_picture else "file"
            self._read()
        self._wrong = why
        self._draw()

    def cant_take(self, why: Why) -> None:
        """What was pasted can't be read."""
        self._leave_saved()
        self._wrong = why
        self._draw()

    def take_out(self) -> None:
        if self.thought.file is not None:
            picked = None if self.thought.picked == "file" else self.thought.picked
            self._change(file=None, picked=picked)
            self._came = None
            self._read()
            self._draw()

    def rename_file(self, name: str) -> None:
        if (file := self.thought.file) is not None and name != file.name:
            self._anew(self._box)
            self._box.thought = self.thought.changed(file=replace(file, name=name))
            if "keep" not in self._timers:
                self._start("keep", KEEP_MS, self._keep)

    # -- its draft -------------------------------------------------------------------------------

    def _keep(self, item: _Item | None = None) -> None:
        """Write the draft of `item` (the one in the box), in the level that it goes to; and only
        then drop those that it follows."""
        item = item or self._box
        if item is self._box:
            self._stop("keep")
        if item.is_writing or item.is_kept:
            return
        item.is_writing = True
        now, thought, before = item.now, item.thought, tuple(item.before)

        def work() -> Kept:
            kept = self._toft.keep(now[0], thought)
            for level, old in before:
                self._toft.drop(level, old)
            return kept

        def then(kept: Kept) -> None:
            item.is_writing, item.unkept, item.kept = False, None, now
            item.before = [one for one in item.before if one not in before]
            item.whole = kept.whole
            if not kept.ours and not item.thought.is_empty:
                # the draft of before was captured or discarded elsewhere, without this change
                self._anew(item, even=True)
                item.thought, item.was_taken = item.thought.changed(), True
            self._was_written(item)

        def failed(why: Why) -> None:
            item.is_writing, item.unkept = False, why
            self._was_written(item)

        self._asks(work, then, failed)

    def _was_written(self, item: _Item) -> None:
        """The draft of `item` was written, or was not."""
        if item.state in ("sent", "back"):
            if item.unkept is None and not item.is_kept:
                self._keep(item)
            else:  # without a draft too: what is wrong with it is said by that
                self._go_on(item)
            return
        if item.unkept is not None:
            why = item.why_not_kept()
            if self._hidden and why is not None and not self._lets_go:
                self._warned = True
                self._show_again(why)
            elif item is self._box and not self._hidden:
                self._start("keep", AGAIN_MS, self._keep)
        elif not item.is_kept:
            if item is self._box and not self._hidden:
                if "keep" not in self._timers:
                    self._start("keep", KEEP_MS, self._keep)
            else:
                self._keep(item)
        elif item.state == "gone":
            self._others.remove(item)
        self._draw()
        self._end_if_done()

    # -- capture it ------------------------------------------------------------------------------

    def save(self, *, confirm: bool = False) -> None:
        """Send what is typed, to the level that shows. The box is the next one's from then on, and
        so is Ctrl+Z."""
        item, thought, level, now = self._box, self.thought, self.level, self._now()
        if thought.is_empty and self._sent_at and (now - self._sent_at).total_seconds() < REST_S:
            return
        self._leave_saved()
        self._wrong = missing(thought.kind, thought.text, thought.file is not None)
        if self._wrong is None and level.archived:
            self._wrong = archived(level, None)
        if self._wrong is not None:
            self._draw()
            return
        self._sent_at, self._back, self._is_for_next = now, None, False
        item.state, item.confirm, item.is_out = "sent", confirm, True
        self._others.insert(0, item)
        self._put_in(_Item(level))
        name = thought.file.name if thought.file else thought.text
        self._saved = Saved(level.ink, f"Saving to {level.label}…", shortly(name), is_done=False)
        if item.is_kept:
            self._go_on(item)
        else:
            self._keep(item)
        self._draw()

    def _go_on(self, item: _Item) -> None:
        """The draft of `item` is there: capture it, or undo its capture."""
        level, thought = item.level.name, item.thought
        if (captured := item.captured) is not None:
            self._asks(
                lambda: self._toft.undo(level, captured),
                lambda _: self._was_undone(item),
                lambda why: self._was_not_undone(item, why),
            )
            return
        self._asks(
            lambda: self._toft.capture(level, thought, confirm=item.confirm),
            lambda captured: self._was_captured(item, captured),
            lambda why: self._was_refused(item, why),
        )

    def _was_captured(self, item: _Item, captured: Captured) -> None:
        level, thought, report = item.level, item.thought, captured.report
        if captured.was_there:
            self._was_there(item, captured)
            return
        self._others.remove(item)
        what, due = saved_what(report, thought.text), report.get("due")
        if report.get("already"):  # in the console, or just as a window before this one ended
            what += ". It was captured already, and is there once"
        on = _day(thought.read_on) or self._now().date()
        saved = Saved(
            level.ink,
            saved_to(report, level.name),
            what,
            said_of_read({"what": "day", "value": str(due)}, on) if due else None,
            warnings=captured.warnings,
        )
        back = None if captured.run_id is None else (item, captured)
        if item.is_unwanted and back is not None:
            self._saved = saved if self.thought.is_empty else None
            self._take_back(*back)
        elif self._of("sent"):  # the next one is on its way, and shows: Ctrl+Z is about that
            self._unsaid += tuple(f"{saved.what}: {one}" for one in saved.warnings)
            self._draw()
        else:
            self._back = back
            self._say_saved(saved)

    def _was_there(self, item: _Item, captured: Captured) -> None:
        """The Library has the file already, so nothing took the text that was typed with it. Its
        own words say where it is."""
        name = visible(str(captured.report.get("name", "")))
        said = " ".join(f"{one.removesuffix('.')}." for one in captured.warnings)
        said = said or f"{name} is in the Library already."
        if item.thought.text.strip():
            self._anew(item)
            item.thought = item.thought.changed(file=None, picked=None)
            hint = "Capture it as a note, or empty it."
            why = Why("LIBRARY_FILE_THERE", f"nothing took this text: {_begun(said)}", hint)
            self._was_refused(item, why)
            return
        self._others.remove(item)
        self._say_saved(Saved(item.level.ink, "Nothing was captured", name, warnings=(said,)))

    def _say_saved(self, saved: Saved) -> None:
        saved, self._unsaid = replace(saved, warnings=(*self._unsaid, *saved.warnings)), ()
        self._told = " ".join((f"{saved.said}{': ' if saved.what else ''}{saved.what}",
                               *saved.warnings))  # fmt: skip
        # large, and then it closes: but for one who is at the next one by now
        self._saved = saved if self.thought.is_empty and not self._is_for_next else None
        self._clock()
        self._draw()
        self._end_if_done()

    def _was_refused(self, item: _Item, why: Why) -> None:
        """It goes back into the box, in the level that it was sent to; or waits below it, when
        something else is typed there by now."""
        if why.code == "TENANT_ARCHIVED":  # since the window was opened
            item.level = replace(item.level, archived=True)
            self._levels = tuple(
                item.level if one.name == item.level.name else one for one in self._levels
            )
        item.state, item.refused, item.is_unwanted = "left", why, False
        if self.thought.is_empty:
            self._saved = None
            self._put_in(item)
        elif not item.is_kept:
            self._keep(item)
        self._show_again(self._wrong)

    def _show_again(self, wrong: Why | None) -> None:
        self._wrong = wrong
        if self._hidden:
            self._hidden = self._lets_go = False
            self._screen.appear()
        self._draw()

    # -- after it saved --------------------------------------------------------------------------

    def _clock(self) -> None:
        """Close, or be ready for the next one, in a moment: but not while its reader is at Undo, or
        has something to read."""
        self._stop("next")
        if self._saved is None or not self._saved.is_done or self._held:
            return
        if self._saved.warnings or self._saved.wrong:
            return
        if self.stays_open:
            self._start("next", NEXT_MS, self._next)
        else:
            self._start("next", CLOSES_MS, self.close)

    def _leave_saved(self) -> None:
        """Something is done in the window: it is the next one's."""
        self._stop("next")
        self._saved = None
        self._held = False  # that Undo is gone, and nobody says so of a pointer that stays

    def _next(self) -> None:
        self._leave_saved()
        self._take_up_left()
        self._draw()

    def held(self, is_held: bool) -> None:
        """The pointer or the focus is on Undo: the window waits."""
        if is_held != self._held:
            self._held = is_held
            self._clock()

    def undo(self) -> bool:
        """Ctrl+Z: take back what was captured, while that shows, or what is on its way, as soon as
        it is there; or a file that was pasted. False when it is nothing of the window's, but of
        the text in the box."""
        if self._saved is not None:
            if sent := self._of("sent"):
                sent[0].is_unwanted = True
                self._draw()
            else:
                self.take_back()
            return True
        if self.thought.file is None or self._came not in ("picture", "file"):
            return False
        self.take_out()
        return True

    def take_back(self) -> None:
        """Undo the last capture, and have what was typed for it in the box again."""
        if self._back is not None:
            self._take_back(*self._back)

    def _take_back(self, item: _Item, captured: Captured) -> None:
        self._back = None
        self._stop("next")
        # another capture, when it is captured again. Until the undo is done, its draft says so
        thought = replace(item.thought, id=new_id(), number=1, undoes=captured.run_id)
        back = _Item(item.level, thought, "back", captured=captured)
        self._others.insert(0, back)
        self._keep(back)
        self._draw()

    def _was_undone(self, item: _Item) -> None:
        item.state, item.captured = "left", None
        item.thought = item.thought.changed(undoes=None)
        self._leave_saved()
        self._told = None
        if self.thought.is_empty:
            self._put_in(item)
        self._keep(item)
        self._draw()

    def _was_not_undone(self, item: _Item, why: Why) -> None:
        """It is captured still, so its text is not to be captured again."""
        self._others.remove(item)
        self._asks(
            lambda: self._toft.drop(item.level.name, item.thought),
            lambda _: self._end_if_done(),
            lambda _: self._end_if_done(),
        )
        if self._saved is not None and not self._hidden:
            self._saved = replace(self._saved, wrong=why)
            self._draw()
        else:
            self._show_again(why)

    def toggle_stays_open(self) -> None:
        self.stays_open = not self.stays_open
        self._clock()
        self._draw()

    # -- close it --------------------------------------------------------------------------------

    def close(self) -> None:
        """Esc. The window goes at once, and its process once what was typed is kept and what was
        sent is captured. What would be lost, it says first: the second Esc lets it go."""
        if self._hidden:
            return
        why = self._why_not_kept()
        if why is not None and not self._warned:
            self._leave_saved()
            self._wrong, self._warned = why, True
            self._draw()
            return
        self._stop("next")
        self._hidden, self._lets_go = True, why is not None
        self._screen.hide()
        for one in (self._box, *self._others):
            self._keep(one)
        self._end_if_done()

    def _why_not_kept(self) -> Why | None:
        whys = (one.why_not_kept() for one in (self._box, *self._of("left"), *self._of("back")))
        return next((why for why in whys if why is not None), None)

    def _end_if_done(self) -> None:
        if self._hidden and not any(
            one.state in ("sent", "back") or one.is_writing for one in (self._box, *self._others)
        ):
            self._screen.end()

    def pressed_again(
        self, level: Level, levels: Sequence[Level], *, is_asked: bool = False
    ) -> None:
        """Its key was pressed while it is open: it comes to the front, ready to type. With nothing
        in it, it begins in `level`, as a new one would. What is typed stays, and where it goes:
        when `is_asked`, as that start named the level, the window says so."""
        self._levels = tuple(levels)
        self._leave_saved()
        self._hidden = self._lets_go = self._warned = False
        self._is_for_next = True
        if self.thought.is_empty and (is_asked or not self._of("sent")):
            if level.name == self.level.name:
                self._box.level = level
            else:
                self._put_in(_Item(level))
            self._refused = archived(level, None) if level.archived else None
        elif is_asked and level.archived:
            self._refused = archived(level, None if self.level.archived else self.level)
        elif is_asked:
            self._asked = level
        self._screen.appear()
        self._take_up_left()
        self._draw()

    # -- what shows ------------------------------------------------------------------------------

    def _draw(self) -> None:
        self._screen.draw(self.view())

    def view(self) -> View:
        thought, kind = self.thought, self.thought.kind
        saved = self._saved
        if saved is not None and saved.is_done:
            saved = replace(saved, soon=self._soon(saved), can_undo=self._back is not None)
        elif saved is not None and any(one.is_unwanted for one in self._of("sent")):
            saved = replace(saved, soon="It is taken back as soon as it is there.")
        return View(
            level=self.level,
            to="to today’s log of" if kind == "log" else "to the Inbox of",
            levels=self._levels,
            kind=kind,
            hint=OF_KIND[kind].hint,
            saved=saved,
            asked=self._of_asked(),
            refused=self._refused,
            file=thought.file,
            file_says=_file_says(thought.file),
            still_here=self._still_here(),
            took=self._took(),
            can_untake=self._came in ("picture", "file"),
            read=self._chips(),
            stays=stay_words(self._line.left) if kind in ("note", "idea") else None,
            title=self._title(),
            wrong=self._wrong,
            can_confirm=self._wrong is not None and self._wrong.code == "COPY_NOT_CONFIRMED",
            note=self._note(),
            others=self._of_others(),
            told=self._of_before(),
            can_undo=self._back is not None,
            stays_open=self.stays_open,
        )

    def _of_before(self) -> str | None:
        if self._of("back"):
            return "The one before is being taken back."
        if self._of("sent"):
            return "The one before is still being saved."
        return self._told

    def _of_asked(self) -> tuple[str, Level] | None:
        asked, now = self._asked, self.level
        if asked is None or asked.name == now.name or self.thought.is_empty:
            return None
        return f"This still goes to {now.label}. You asked for {asked.label} since.", asked

    def _soon(self, saved: Saved) -> str:
        if self._of("back"):
            return "It is being taken back…"
        if saved.warnings or saved.wrong:
            return ""
        if self.stays_open:
            return "Ready for the next one in a moment."
        return "It closes by itself, and you are back where you were."

    def _still_here(self) -> str | None:
        at = self.thought.typed_at
        if at is None or self.thought.is_empty:
            return None
        return f"Still here from {moment(at, self._now())}: it was not captured."

    def _took(self) -> str | None:
        kind = self.thought.kind
        if self._came == "lines":
            what, first = ("entry", "beginning") if kind == "log" else (kind, "title")
            lines = lines_of(self.thought.text)
            return f"{lines} lines, so it stays one {what}: the first line is its {first}."
        if self._came == "picture":
            return "A picture, so it is a file now, named by its time."
        if self._came == "file":
            return "A file, so it is one here too, with its own name."
        if kind == "link" and self.thought.picked is None:
            return "A web address alone, so it is a link. Alt+N keeps it as a note."
        return None

    def _chips(self) -> tuple[tuple[str, str], ...]:
        if self.thought.kind in ("file", "log"):
            return ()
        on = _day(self._line.read_on) or self._now().date()
        return tuple((visible(said_of_read(one, on)), one["words"]) for one in self._line.read)

    def _title(self) -> tuple[str, str] | None:
        """What the capture will be called, when that is not just what is typed."""
        thought, kind, text = self.thought, self.thought.kind, self.thought.text.strip()
        if not text:
            return None
        if kind == "log":
            return "The line:", f"{self._now():%H:%M} {shortly(text, 200)}"
        lines = lines_of(text)
        if not self._line.title or not (
            kind == "link" or lines > 1 or self._line.read or thought.keep
        ):
            return None
        more = f" (and {many(lines - 1, 'more line')})" if lines > 1 and kind != "link" else ""
        return "Title:", visible(self._line.title) + more

    def _note(self) -> str | None:
        if self._box.unkept is not None and self.thought.text.strip():
            return f"Not kept yet, only in this window: {self._box.unkept.message}"
        if not self._box.whole:
            return "A line looks as if it holds a password, so it is in this window only."
        if self._box.was_taken:
            return (
                "What you typed before was captured or discarded in the console. This is a new one."
            )
        return None

    def _of_others(self) -> str | None:
        if (item := self._first_left()) is None:
            return None
        where = "" if item.level.name == self.level.name else f" in {item.level.label}"
        many_more = len(self._of("left")) - 1
        more = f", and {many_more} more" if many_more else ""
        because = f": {item.refused.message}" if item.refused else ""
        what = item.thought.text.strip() or (item.thought.file.name if item.thought.file else "")
        return f"Not captured{where}: “{shortly(what, 40)}”{more}{because}"

    # -- its clock -------------------------------------------------------------------------------

    def _start(self, name: str, ms: int, work: Callable[[], None]) -> None:
        self._stop(name)

        def now() -> None:
            self._timers.pop(name, None)
            work()

        self._timers[name] = self._screen.after(ms, now)

    def _stop(self, name: str) -> None:
        if (timer := self._timers.pop(name, None)) is not None:
            self._screen.cancel(timer)


def _begun(sentence: str) -> str:
    """`sentence` as what follows a colon."""
    return sentence[:1].lower() + sentence[1:].rstrip(".")


def _as_words(text: str) -> str:
    """A text as words are looked for in it: which space or comma is between two says nothing. A
    space at both ends, so that no part of a word counts."""
    return f" {re.sub(r'[\s,;.]+', ' ', unicodedata.normalize('NFC', text).lower()).strip()} "


def _day(said: str | None) -> date | None:
    return datetime.fromisoformat(said).date() if said else None


def _file_says(file: File | None) -> str:
    if file is None:
        return ""
    if file.path is None:
        return f"{human_size(file.size)}. It is in this window only until it is captured."
    return f"{human_size(file.size)}. It is copied, and stays where it is."
