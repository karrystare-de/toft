"""The window on the screen, drawn with Tk: it shows what `Window.view` says, and tells the window
what is typed and pressed. It decides nothing else.

The box keeps the focus from the first moment to the last, also while the window says that something
was saved: it is out of sight then, and what is typed begins the next thought (`Window.typed`).

A size here is one of a screen at 100 %, and `px` makes it one of this screen. When the window is
dragged to a screen that wants another size, all of it is drawn again at that (`_resized`)."""

from __future__ import annotations

import struct
import sys
import tkinter as tk
from collections.abc import Callable, Sequence
from pathlib import Path
from tkinter import font
from typing import Any

from toft.capture import clipboard, windows
from toft.capture.levels import Level
from toft.capture.thoughts import File
from toft.capture.window import Saved, View, Window
from toft.capture.words import KEEP_OPEN, KINDS, Why, visible
from toft.core import ages

TITLE = "toft: Quick capture"
WIDTH = 520  # as the board has it
EDGE = 16  # beside what it says
LINES, LINES_MAX = 4, 12  # of the box
AWAY = -20_000  # dots: where the box is while it is out of sight
FRONT_MS = 250  # it lies over all others until it has the front

# the console's own, in its light look (`console/src/style.css`)
WHITE, SOFT, LINE = "#ffffff", "#f1f1ed", "#d6d6cf"
INK, INK_2, MUTED = "#1d1f22", "#3a3c41", "#5e6066"
ACCENT, ACCENT_DARK, BAD, GOOD, WAITS = "#2c5bd8", "#1e44a8", "#b42318", "#1b8a4c", "#8a4b00"
BAD_GROUND, FIX_GROUND, READ_GROUND = "#fff6f5", "#f3f5fb", "#f6f8fd"

KEYS = "toft-keys"  # the bind tag of the window's keys: they come before a box's own
_SHIFT = 0x1  # of an event's state


class Root(tk.Tk):
    """Tk's first window. Tk would run `~/.toft.py` and `~/.Tk.py`, if there are any."""

    def __init__(self) -> None:
        super().__init__(className="toft")

    def readprofile(self, baseName: str, className: str) -> None:  # noqa: N803 (Tk's own names)
        pass


class Button(tk.Canvas):
    """A button: its words, a key beside them, and a level's square before them. Enter and the space
    bar press it, and the focus shows on it.

    Each is one canvas, not a frame with a label for each part: Windows shows three times as many
    windows a sixth of a second later, and this one has to be there at once."""

    def __init__(
        self,
        parent: tk.Misc,
        at: Drawn,
        words: str,
        press: Callable[[], object],
        *,
        key: str = "",
        square: tuple[str, str] | None = None,  # what is on it, and its colour
        ticked: bool | None = None,  # a box to tick, when it is one
        look: str = "plain",
        off: bool = False,
    ) -> None:
        ground, ink, line = {
            "plain": (WHITE, INK, LINE),
            "main": (ACCENT, WHITE, ACCENT),
            "on": (INK, WHITE, INK),
            "read": (READ_GROUND, ACCENT_DARK, "#bfcdf3"),
        }[look]
        super().__init__(
            parent, bg=ground, borderwidth=0, highlightthickness=max(1, at.px(1)),
            highlightbackground=line, highlightcolor=INK if look == "main" else ACCENT,
            takefocus=not off, cursor="" if off else "hand2",
        )  # fmt: skip
        high, x = at.px(26), at.px(9)
        if square is not None:
            number, colour = square
            side = at.px(16)
            top = (high - side) // 2
            self.create_rectangle(x, top, x + side, top + side, fill=colour, outline="")
            self.create_text(
                x + side // 2, high // 2, text=number, fill=WHITE, font=at.fonts["key"]
            )
            x += side + at.px(6)
        if ticked is not None:  # drawn: Tk looks through every font for a sign that this one lacks
            side = at.px(11)
            top, thick = (high - side) // 2, max(1, at.px(1.2))
            self.create_rectangle(x, top, x + side, top + side, outline=ink, width=thick)
            if ticked:
                sign = ((0.2, 0.5), (0.42, 0.74), (0.82, 0.24))
                self.create_line(
                    *(at_ for a, b in sign for at_ in (x + a * side, top + b * side)),
                    fill=ink, width=thick * 1.5,
                )  # fmt: skip
            x += side + at.px(6)
        faint = WHITE if look in ("main", "on") else MUTED
        for text, name, colour in (
            (words, "button", "#6f7177" if off else ink),
            (key, "key", faint),
        ):
            if text:
                self.create_text(
                    x, high // 2, text=text, anchor="w", fill=colour, font=at.fonts[name]
                )
                x += at.fonts[name].measure(text) + at.px(6)
        self.configure(width=x + at.px(3), height=high)
        self._press = press
        if not off:
            for event in ("<ButtonRelease-1>", "<Return>", "<space>"):
                self.bind(event, self._pressed)
        self.bindtags((KEYS, *self.bindtags()))

    def _pressed(self, _: Any = None) -> str:
        self._press()
        return "break"


class Drawn:
    """A `Screen` (`toft.capture.window`) of Tk's."""

    def __init__(self, root: tk.Tk, scale: float | None = None) -> None:
        self.root = root
        self._fixed = scale is not None  # else it is the screen's own
        self.scale = scale or windows.scale_at(root.winfo_id()) or 1.0
        self.window: Window | None = None
        self.is_over = False
        self.fonts = {
            name: font.Font(root, family=_family(root, mono), weight=weight)
            for name, (_, weight, mono) in _FONTS.items()
        }
        self._view: View | None = None
        self._shown: dict[str, object] = {}  # what each row was drawn from
        self._rows: dict[str, tk.Frame] = {}
        self._is_pasting = False
        self._high = 0
        root.withdraw()
        root.title(TITLE)
        root.configure(bg=WHITE)
        root.resizable(False, False)
        root.tk_strictMotif(True)  # else Ctrl+K cuts a line and Ctrl+D a letter, as in Emacs
        root.protocol("WM_DELETE_WINDOW", self._close)
        root.bind_class(KEYS, "<Escape>", lambda _: self._do(self._window.close))
        root.bind_class(KEYS, "<Control-Return>", lambda _: self._do(self._window.save))
        root.bind_class(KEYS, "<Control-KP_Enter>", lambda _: self._do(self._window.save))
        root.bind_class(KEYS, "<Alt-KeyPress>", self._alt)
        root.bind_class(KEYS, "<Control-KeyPress>", self._ctrl)
        # both are AltGr. A letter that it types comes as itself, and any other is no key of ours,
        # nor of Tk's, which takes it as Ctrl and that letter
        root.bind_class(KEYS, "<Control-Alt-KeyPress>", lambda _: "break")
        root.bind("<Configure>", self._moved)
        self._signs = _signs(root)
        root.iconphoto(True, *self._signs)
        self._build("")

    @property
    def _window(self) -> Window:
        assert self.window is not None
        return self.window

    def px(self, size: float) -> int:
        return round(size * self.scale)

    # -- its parts -------------------------------------------------------------------------------

    def _build(self, text: str) -> None:
        """All of it, at the size that this screen wants."""
        for name, (size, _, _) in _FONTS.items():
            self.fonts[name].configure(size=-self.px(size))
        self._shown.clear()
        self._rows.clear()
        self._all = all_ = tk.Frame(self.root, bg=WHITE)
        all_.pack(fill="both", expand=True)
        self._edge = tk.Frame(all_, height=self.px(4), width=self.px(WIDTH))
        self._edge.grid(row=0, column=0, sticky="ew")
        for row, name in enumerate(_ROWS, 1):
            if name == "box":
                self._make_box(all_, row, text)
            else:
                self._rows[name] = tk.Frame(all_, bg=WHITE)
                self._rows[name].grid(
                    row=row, column=0, sticky="ew", padx=self.px(EDGE), pady=(self.px(9), 0)
                )
        end = tk.Frame(all_, height=self.px(14), bg=WHITE)
        end.grid(row=len(_ROWS) + 1, column=0)

    def _make_box(self, all_: tk.Frame, row: int, text: str) -> None:
        self._around = tk.Frame(all_, bg=WHITE)
        self._box_row = row
        self._box = box = tk.Text(
            self._around, font=self.fonts["text"], fg=INK, bg=WHITE, height=LINES, width=1,
            wrap="word", undo=True, maxundo=1000, relief="flat", borderwidth=0,
            padx=self.px(8), pady=self.px(6), insertbackground=INK,
            insertwidth=max(1, self.px(1)), highlightthickness=max(1, self.px(1)),
            highlightbackground=LINE, highlightcolor=ACCENT,
        )  # fmt: skip
        box.pack(fill="both", expand=True)
        self._hint = tk.Label(box, font=self.fonts["text"], fg=MUTED, bg=WHITE)
        self._hint.bind("<Button-1>", lambda _: box.focus_set())
        box.bindtags((KEYS, *box.bindtags()))
        box.bind("<<Modified>>", self._typed)
        box.bind("<<Paste>>", self._paste)
        box.bind("<Tab>", lambda e: self._to(e.widget.tk_focusNext()))
        box.bind("<Shift-Tab>", lambda e: self._to(e.widget.tk_focusPrev()))
        self.write(text)

    @staticmethod
    def _to(widget: tk.Misc | None) -> str:
        if widget is not None:
            widget.focus_set()
        return "break"

    # -- what the window tells it ----------------------------------------------------------------

    def draw(self, view: View) -> None:
        self._view = view
        ink = view.saved.ink if view.saved is not None else view.level.ink
        self._edge.configure(bg=ink)
        for name, part in _PARTS.items():
            said = part(view)
            if name in self._shown and self._shown[name] == said:
                continue
            self._shown[name] = said
            frame = self._rows[name]
            for child in frame.winfo_children():
                child.destroy()
            if said is None:
                frame.grid_remove()
            else:
                getattr(self, f"_draw_{name}")(frame, said)
                frame.grid()
        self._place_box(view)

    def _place_box(self, view: View) -> None:
        """The box in its row; or out of sight, with the focus, while something else shows."""
        if view.saved is None:
            self._around.place_forget()
            self._around.grid(
                row=self._box_row, column=0, sticky="ew", padx=self.px(EDGE), pady=(self.px(9), 0)
            )
            self._hint.configure(text=view.hint)
        else:
            self._around.grid_forget()
            self._around.place(x=AWAY, y=0, width=self.px(WIDTH - 2 * EDGE), height=self.px(90))
        self._show_hint()

    def _show_hint(self) -> None:
        if self._text():
            self._hint.place_forget()
        else:
            self._hint.place(x=self.px(1), y=0)

    def write(self, text: str) -> None:
        self._box.delete("1.0", "end")
        self._box.insert("1.0", text)
        self._box.edit_reset()
        self._box.mark_set("insert", "end-1c")
        self._box.see("insert")
        self._show_hint()
        self._fit()

    def clear(self) -> None:
        self._box.edit_separator()
        self._box.delete("1.0", "end")
        self._box.edit_separator()
        self._box.focus_set()

    def choose_file(self) -> None:
        from tkinter import filedialog  # when it is wanted: the window has to be there at once

        path = filedialog.askopenfilename(parent=self.root, title="toft: a file to capture")
        self._box.focus_set()
        if path:
            self._window.take([clipboard.file_at(Path(path))])

    def hide(self) -> None:
        self.root.withdraw()

    def appear(self) -> None:
        """In front of what is there, on the screen on which its user works."""
        if self.root.state() == "withdrawn":
            self._to_place()
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()
        self.root.focus_force()
        self._box.focus_set()
        # over all others only until it has the front: one may want to read in the other program
        self.root.after(FRONT_MS, lambda: self.root.attributes("-topmost", False))

    def _to_place(self) -> None:
        self.root.update_idletasks()
        width = self.px(WIDTH)
        area = windows.area_at() or self._whole_screen()
        left = area.left + max(0, (area.right - area.left - width) // 2)
        top = area.top + (area.bottom - area.top) // 6
        self.root.geometry(f"+{left}+{top}")

    def _whole_screen(self) -> windows.Area:
        return windows.Area(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())

    def _stay_on_screen(self) -> None:
        """Go up as far as its lower end, where Capture is, would be below the screen."""
        if self.root.state() != "normal":
            return
        area = windows.area_at(self.root.winfo_id()) or self._whole_screen()
        over = self.root.winfo_rooty() + self.root.winfo_height() - area.bottom
        if over > 0:
            top = max(area.top, self.root.winfo_y() - over)
            self.root.geometry(f"+{self.root.winfo_x()}+{top}")

    def end(self) -> None:
        self.is_over = True
        self.root.quit()

    def after(self, ms: int, work: Callable[[], None]) -> object:
        return self.root.after(ms, work)

    def cancel(self, timer: object) -> None:
        self.root.after_cancel(str(timer))

    # -- what its user tells the window ----------------------------------------------------------

    def _do(self, work: Callable[[], object]) -> str:
        work()
        return "break"

    def _close(self) -> None:
        self._window.close()

    def _text(self) -> str:
        return self._box.get("1.0", "end-1c")

    def _typed(self, _: Any) -> None:
        if self._box.edit_modified():
            self._box.edit_modified(False)
            self._window.typed(self._text(), pasted=self._is_pasting)
            self._show_hint()
            self._fit()

    def _fit(self) -> None:
        """As many lines as the text takes, within bounds."""
        lines = int((self._box.count("1.0", "end", "displaylines") or (1,))[0])
        lines = min(max(lines, LINES), LINES_MAX)
        if int(self._box.cget("height")) != lines:
            self._box.configure(height=lines)

    def _paste(self, _: Any) -> str:
        """What the clipboard has: a file, a picture, or a text."""
        got = clipboard.read(self.root, ages.now().astimezone())
        if isinstance(got, Why):
            self._window.cant_take(got)
        elif isinstance(got, clipboard.Files):
            self._window.take(got.files, got.folders)
        elif got:
            self._is_pasting = True
            try:
                self._box.edit_separator()
                if self._box.tag_ranges("sel"):
                    self._box.delete("sel.first", "sel.last")
                self._box.insert("insert", got)
                self._box.edit_separator()
                self._box.see("insert")
                self._typed(None)
            finally:
                self._is_pasting = False
        return "break"

    def _alt(self, event: Any) -> str | None:
        """Alt and a letter or a number. Not with Shift, by which Windows changes the keyboard."""
        letter = _letter(event)
        if event.state & _SHIFT or not letter:
            return None
        if letter.isdigit():
            self._window.pick_number(int(letter))
        elif letter == KEEP_OPEN:
            self._window.toggle_stays_open()
        elif (kind := next((one.kind for one in KINDS if one.letter == letter), None)) is not None:
            self._window.pick_kind(kind)
        else:
            return None
        self._box.focus_set()
        return "break"

    def _ctrl(self, event: Any) -> str | None:
        """Ctrl+Z: what the window did last, else what was typed in the box."""
        is_undo = _letter(event) == "Z" and not event.state & _SHIFT
        return "break" if is_undo and self._window.undo() else None

    def _moved(self, event: Any) -> None:
        if event.widget is not self.root:
            return
        if event.height != self._high:  # and not when its user moves it
            self._high = event.height
            self.root.after_idle(self._stay_on_screen)
        if not self._fixed:
            scale = windows.scale_at(self.root.winfo_id())
            if scale is not None and scale != self.scale:
                self.root.after_idle(self._resized, scale)

    def _resized(self, scale: float) -> None:
        if scale == self.scale:
            return
        self.scale = scale
        text, at = self._text(), self._box.index("insert")
        self._all.destroy()
        self._build(text)
        self._box.mark_set("insert", at)
        if self._view is not None:
            self.draw(self._view)
        # Tk gives the keys to nothing that is not there yet: what is typed now would be lost
        self.root.update_idletasks()
        self._box.focus_set()

    # -- its rows --------------------------------------------------------------------------------

    def _words(self, parent: tk.Misc, text: str, name: str = "text", **more: Any) -> tk.Label:
        given = {"bg": WHITE, "fg": INK, "justify": "left", "anchor": "w"} | more
        return tk.Label(parent, text=text, font=self.fonts[name], **given)

    def _line(self, frame: tk.Frame, words: str, *buttons: Button, **more: Any) -> None:
        """Words, which wrap, and the buttons that go with them at the right."""
        for one in reversed(buttons):
            one.pack(side="right", padx=(self.px(8), 0))
        room = self.px(WIDTH - 2 * EDGE)
        if buttons:
            room -= sum(one.winfo_reqwidth() + self.px(8) for one in buttons)
        self._words(frame, words, "small", wraplength=room, **more).pack(side="left", fill="x")

    def _flow(self, frame: tk.Frame, items: Sequence[tk.Widget]) -> None:
        """Beside each other, in as many lines as they take."""
        gap, room = self.px(5), self.px(WIDTH - 2 * EDGE)
        x = y = tall = 0
        for one in items:
            wide, high = one.winfo_reqwidth(), one.winfo_reqheight()
            if x and x + wide > room:
                x, y, tall = 0, y + tall + gap, 0
            one.place(x=x, y=y)
            x, tall = x + wide + gap, max(tall, high)
        frame.configure(height=y + tall, width=room)

    def _button(
        self, parent: tk.Misc, words: str, press: Callable[[], object], **more: Any
    ) -> Button:
        """One that gives the box the focus back once it is pressed."""

        def pressed() -> None:
            press()
            self._box.focus_set()

        return Button(parent, self, words, pressed, **more)

    def _draw_level(self, frame: tk.Frame, said: tuple[str, Level]) -> None:
        to, level = said
        self._words(frame, to, fg=MUTED).pack(side="left", anchor="s", pady=(0, self.px(5)))
        room = self.px(WIDTH - 2 * EDGE - 130)
        name = self._words(
            frame, visible(level.label), "level", fg=level.ink, wraplength=room, pady=0
        )
        name.pack(side="left", padx=(self.px(8), 0))

    def _draw_levels(self, frame: tk.Frame, said: tuple[tuple[Level, ...], str]) -> None:
        levels, on = said
        items: list[tk.Widget] = [self._words(frame, "Alt +", "small", fg=MUTED)]
        for one in levels:
            items.append(
                self._button(
                    frame,
                    f"{visible(one.label)}{' archived' if one.archived else ''}",
                    lambda level=one: self._window.pick_level(level),
                    square=(str(one.number), one.ink),
                    look="on" if one.name == on else "plain",
                )
            )
        self._flow(frame, items)

    def _draw_asked(self, frame: tk.Frame, said: tuple[str, Level]) -> None:
        words, level = said
        key = f"Alt {level.number}" if level.number < 10 else ""
        take = self._button(
            frame, f"Take it to {visible(level.label)}", lambda: self._window.pick_level(level),
            key=key,
        )  # fmt: skip
        self._line(frame, words, take)

    def _draw_refused(self, frame: tk.Frame, why: Why) -> None:
        self._error(frame, why)

    def _draw_kinds(self, frame: tk.Frame, said: tuple[str, bool]) -> None:
        on, is_fixed = said
        items: list[tk.Widget] = [self._words(frame, "Alt +", "small", fg=MUTED)]
        for one in KINDS:
            is_on = one.kind == on
            items.append(
                self._button(
                    frame,
                    one.label,
                    lambda kind=one.kind: self._window.pick_kind(kind),
                    key=one.letter,
                    look="on" if is_on else "plain",
                    off=is_fixed and not is_on,
                )
            )
        self._flow(frame, items)

    def _draw_file(self, frame: tk.Frame, said: tuple[File | None, str]) -> None:
        file, says = said
        if file is None:
            choose = self._button(frame, "Choose one", self.choose_file, key="Alt F")
            self._line(frame, "Paste a file here, or choose one.", choose)
            return
        self._button(frame, "Take it out", self._window.take_out).pack(
            side="right", padx=(self.px(8), 0)
        )
        name = tk.Entry(
            frame, font=self.fonts["text"], fg=INK, bg=WHITE, relief="flat",
            highlightthickness=max(1, self.px(1)), highlightbackground=LINE,
            highlightcolor=ACCENT,
        )  # fmt: skip
        name.insert(0, file.name)
        name.bindtags((KEYS, *name.bindtags()))
        name.bind("<KeyRelease>", lambda _: self._window.rename_file(name.get()))
        name.pack(side="top", fill="x")
        self._words(frame, says, "small", fg=MUTED).pack(side="top", fill="x")

    def _draw_left(self, frame: tk.Frame, said: str) -> None:
        self._line(frame, said, self._button(frame, "Empty it", self._window.empty), fg=MUTED)

    def _draw_took(self, frame: tk.Frame, said: tuple[str, bool]) -> None:
        words, can_untake = said
        self._line(frame, f"{words} Ctrl+Z takes it out." if can_untake else words)

    def _draw_read(self, frame: tk.Frame, read: tuple[tuple[str, str], ...]) -> None:
        items: list[tk.Widget] = [self._words(frame, "Read at the line’s end:", "small", fg=MUTED)]
        for said, words in read:
            back = self._button(
                frame, f"{said}  ↩", lambda words=words: self._window.put_back(words), look="read"
            )
            items.append(back)
        self._flow(frame, items)

    def _draw_stays(self, frame: tk.Frame, said: str) -> None:
        task = self._button(
            frame, "Make it a task", lambda: self._window.pick_kind("task"), key="Alt T"
        )
        self._line(frame, said, task)

    def _draw_title(self, frame: tk.Frame, said: tuple[str, str]) -> None:
        self._words(frame, said[0], "small", fg=MUTED).pack(side="left", anchor="n")
        room = self.px(WIDTH - 2 * EDGE - 70)
        self._words(frame, said[1], "small", wraplength=room).pack(side="left", padx=self.px(4))

    def _draw_wrong(self, frame: tk.Frame, said: tuple[Why, bool]) -> None:
        why, can_confirm = said
        self._error(frame, why)
        if can_confirm:
            all_the_same = self._button(
                frame, "Keep it all the same", lambda: self._window.save(confirm=True)
            )
            all_the_same.pack(side="top", anchor="w", pady=(self.px(6), 0))

    def _draw_note(self, frame: tk.Frame, said: str) -> None:
        self._line(frame, said, fg=WAITS)

    def _draw_others(self, frame: tk.Frame, said: str) -> None:
        self._line(frame, said, self._button(frame, "Open it", self._window.open_left), fg=WAITS)

    def _draw_told(self, frame: tk.Frame, said: tuple[str, bool]) -> None:
        words, can_undo = said
        undo = self._button(frame, "Undo", self._window.take_back)
        self._line(frame, words, *([undo] if can_undo else []), fg=MUTED)
        if not can_undo:
            undo.destroy()

    def _draw_end(self, frame: tk.Frame, stays_open: bool) -> None:
        window = self._window
        keep = self._button(
            frame,
            "Keep it open",
            window.toggle_stays_open,
            key=f"Alt {KEEP_OPEN}",
            ticked=stays_open,
        )
        keep.pack(side="left")
        capture = Button(frame, self, "Capture", window.save, key="Ctrl Enter", look="main")
        capture.pack(side="right", padx=(self.px(8), 0))
        Button(frame, self, "Close", window.close, key="Esc").pack(side="right")

    def _draw_saved(self, frame: tk.Frame, saved: Saved) -> None:
        window, room = self._window, self.px(WIDTH - 2 * EDGE)
        said = tk.Frame(frame, bg=WHITE)
        said.pack(side="top", fill="x")
        if saved.is_done:
            self._words(said, "✓", "saved", fg=GOOD).pack(side="left", padx=(0, self.px(6)))
        self._words(
            said, saved.said, "saved", fg=saved.ink, wraplength=room - self.px(30)
        ).pack(side="left")  # fmt: skip
        if saved.what:
            what = f"{saved.what}{f'  ·  {saved.due}' if saved.due else ''}"
            self._words(frame, what, wraplength=room).pack(
                side="top", fill="x", pady=(self.px(8), 0)
            )
        for warning in saved.warnings:
            self._words(frame, visible(warning), "small", fg=WAITS, wraplength=room).pack(
                side="top", fill="x", pady=(self.px(6), 0)
            )
        if saved.wrong is not None:
            wrong = tk.Frame(frame, bg=WHITE)
            wrong.pack(side="top", fill="x", pady=(self.px(8), 0))
            self._error(wrong, saved.wrong)
        end = tk.Frame(frame, bg=WHITE)
        end.pack(side="top", fill="x", pady=(self.px(10), 0))
        buttons = [Button(end, self, "Close", window.close, key="Esc")]
        if saved.can_undo:
            undo = self._button(end, "Undo", window.take_back, key="Ctrl Z")
            for event, is_held in _HOLDS.items():
                undo.bind(event, lambda _, held=is_held: window.held(held), add="+")
            buttons.insert(0, undo)
        self._line(end, saved.soon, *buttons, fg=MUTED)

    def _error(self, frame: tk.Frame, why: Why) -> None:
        box = tk.Frame(
            frame, bg=BAD_GROUND, highlightthickness=max(1, self.px(1)),
            highlightbackground="#f3c9c4",
        )  # fmt: skip
        box.pack(side="top", fill="x")
        room = self.px(WIDTH - 2 * EDGE - 28)
        for text, name, ink in (
            (why.code, "code", BAD),
            (visible(why.message), "text", INK),
            (f"How to fix: {visible(why.hint)}" if why.hint else "", "small", INK_2),
        ):
            if text:
                self._words(box, text, name, fg=ink, bg=BAD_GROUND, wraplength=room).pack(
                    side="top", fill="x", padx=self.px(10), pady=(self.px(4), self.px(2))
                )


# what each row is drawn from: None when it isn't there. While something was saved, that alone shows
_ROWS = (
    "level", "levels", "asked", "refused", "kinds", "file", "box", "left", "took", "read", "stays",
    "title", "wrong", "note", "others", "told", "end", "saved",
)  # fmt: skip


def _typing(part: Callable[[View], object]) -> Callable[[View], object]:
    return lambda view: None if view.saved is not None else part(view)


_PARTS: dict[str, Callable[[View], object]] = {
    "level": _typing(lambda v: (v.to, v.level)),
    "levels": _typing(lambda v: (v.levels, v.level.name)),
    "asked": _typing(lambda v: v.asked),
    "refused": _typing(lambda v: v.refused),
    "kinds": _typing(lambda v: (v.kind, v.file is not None)),
    # its name is typed there, so that alone draws nothing anew
    "file": _typing(lambda v: _File(v.file, v.file_says) if v.kind == "file" else None),
    "left": _typing(lambda v: v.still_here),
    "took": _typing(lambda v: (v.took, v.can_untake) if v.took else None),
    "read": _typing(lambda v: v.read or None),
    "stays": _typing(lambda v: v.stays),
    "title": _typing(lambda v: v.title),
    "wrong": _typing(lambda v: (v.wrong, v.can_confirm) if v.wrong else None),
    "note": _typing(lambda v: v.note),
    "others": _typing(lambda v: v.others),
    "told": _typing(lambda v: (v.told, v.can_undo) if v.told else None),
    "end": _typing(lambda v: v.stays_open),
    "saved": lambda v: v.saved,
}


class _File(tuple):
    """A file and what is said of it: the same one under another name is the same."""

    def __new__(cls, file: File | None, says: str) -> _File:
        return super().__new__(cls, (file, says))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _File) or (self[0] is None) is not (other[0] is None):
            return False
        return self[0] is None or (self[0].path, self[0].data) == (other[0].path, other[0].data)

    __hash__ = None  # type: ignore[assignment]


_HOLDS = {"<Enter>": True, "<Leave>": False, "<FocusIn>": True, "<FocusOut>": False}
_FONTS = {
    "text": (13, "normal", False), "small": (12, "normal", False), "button": (12, "normal", False),
    "key": (11, "normal", True), "code": (11, "bold", True), "level": (30, "bold", False),
    "saved": (17, "bold", False),
}  # fmt: skip


def _family(root: tk.Misc, is_mono: bool) -> str:
    wanted = ("Cascadia Mono", "Consolas") if is_mono else ("Segoe UI",)
    there = set(font.families(root))
    kept = font.nametofont("TkFixedFont" if is_mono else "TkDefaultFont", root).actual("family")
    return next((one for one in wanted if one in there), kept)


def _letter(event: Any) -> str:
    """The key of an event, whatever its keyboard makes of it with Alt or Caps Lock: a letter or a
    number of the upper row; empty for any other."""
    if sys.platform == "win32":  # there it is the key's own code, which these are the letters of
        code = event.keycode
        return chr(code) if 0x30 <= code <= 0x39 or 0x41 <= code <= 0x5A else ""
    said = event.keysym.upper()
    return said if len(said) == 1 and said.isascii() and said.isalnum() else ""


def _signs(root: tk.Misc) -> list[tk.PhotoImage]:
    """toft's own sign in each size that its icon has, for the title bar and the taskbar."""
    held = windows.ICON.read_bytes()
    (count,) = struct.unpack_from("<H", held, 4)
    places = [struct.unpack_from("<II", held, 6 + 16 * n + 8) for n in range(count)]
    return [tk.PhotoImage(master=root, data=held[at : at + size]) for size, at in places]
