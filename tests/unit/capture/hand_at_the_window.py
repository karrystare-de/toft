"""The real window with a hand at it: `python hand_at_the_window.py CASE [SCALE]`, run by
`apart.run_apart` on a desktop of its own. The keys are Windows' own messages, as a keyboard's are.
What it sees it prints, one line of JSON at the end.

**No case may paste or copy**: the clipboard of a desktop is that of the user (`clipboard_apart.py`
is for that), so Tk's own is taken away here."""

from __future__ import annotations

import _thread
import ctypes
import json
import os
import subprocess
import sys
import time
import tkinter as tk
from collections.abc import Callable, Iterator
from ctypes import wintypes as w
from typing import Any

from toft.capture import clipboard, drawn, start
from toft.capture.thoughts import File
from toft.core.tenant import toft_home

KEYS = {"enter": 0x0D, "esc": 0x1B, "back": 0x08, "tab": 0x09, "space": 0x20}
CTRL, ALT = 0x11, 0x12
DOWN, UP, CHAR, ALT_DOWN, ALT_UP = 0x100, 0x101, 0x102, 0x104, 0x105
STEP_S = 8.0

type Until = Callable[[], object]


def _never(*_: Any, **__: Any) -> Any:
    raise AssertionError("the clipboard is the user's")


clipboard.read = tk.Misc.clipboard_get = tk.Misc.clipboard_append = _never  # type: ignore
tk.Misc.clipboard_clear = _never  # type: ignore


class Hand:
    def __init__(self, screen: drawn.Drawn) -> None:
        self.screen, self.root = screen, screen.root
        self.user32 = user32 = ctypes.WinDLL("user32")
        user32.GetFocus.restype = w.HWND
        user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        self.saw: dict[str, Any] = {}

    def is_there(self) -> bool:
        """Whether the window shows, and the box has the keys."""
        return bool(self.user32.GetFocus()) and self.screen._box.winfo_viewable() == 1

    @property
    def box(self) -> str:
        return self.screen._box.get("1.0", "end-1c")

    def type(self, text: str) -> None:
        """Each letter as UniKey gives it: a message for each half of UTF-16."""
        units = memoryview(text.encode("utf-16-le")).cast("H")
        for unit in units:
            self.user32.PostMessageW(self.user32.GetFocus(), CHAR, unit, 1)
        self.root.update()

    def press(self, keys: str) -> None:
        *held, key = keys.split("+")
        code = KEYS.get(key) or ord(key.upper())
        state = (ctypes.c_ubyte * 256)()
        for one, name in ((CTRL, "ctrl"), (ALT, "alt")):
            state[one] = 0x80 if name in held else 0
        is_alt = "alt" in held
        self.user32.SetKeyboardState(state)
        hwnd, more = self.user32.GetFocus(), 0x20000000 if is_alt else 0
        self.user32.PostMessageW(hwnd, ALT_DOWN if is_alt else DOWN, code, 1 | more)
        self.root.update()
        self.user32.PostMessageW(hwnd, ALT_UP if is_alt else UP, code, 0xC0000001 | more)
        self.user32.SetKeyboardState((ctypes.c_ubyte * 256)())
        self.root.update()

    def words(self) -> list[str]:
        """All that shows, but the box."""
        said: list[str] = []

        def of(widget: tk.Misc) -> None:
            for child in widget.winfo_children():
                if not child.winfo_ismapped():
                    continue
                if isinstance(child, tk.Canvas):
                    texts = [
                        child.itemcget(one, "text")
                        for one in child.find_all()
                        if child.type(one) == "text"
                    ]
                    said.append(" ".join(texts))
                elif isinstance(child, tk.Label):
                    said.append(child.cget("text"))
                of(child)

        of(self.root)
        return said

    def says(self, text: str) -> bool:
        return any(text in one for one in self.words())

    def cut_off(self) -> list[str]:
        """What is wider or lower than the window lets show."""
        self.root.update()
        wide, high = self.root.winfo_width(), self.root.winfo_height()
        cut = []

        def of(widget: tk.Misc) -> None:
            for child in widget.winfo_children():
                if child.winfo_ismapped():
                    x = child.winfo_rootx() - self.root.winfo_rootx()
                    y = child.winfo_rooty() - self.root.winfo_rooty()
                    if x + child.winfo_width() > wide or y + child.winfo_height() > high:
                        cut.append(str(child))
                    if child.winfo_width() < child.winfo_reqwidth() - 1:
                        cut.append(f"{child} is narrower than it needs")
                    of(child)

        of(self.root)
        if self.screen._around.winfo_ismapped() and self.screen._around.winfo_x() < 0:
            cut = [one for one in cut if "text" not in one]  # the box, out of sight
        return cut


def types_and_saves(hand: Hand) -> Iterator[Until]:
    """Vietnamese as UniKey types it, another level, capture, Undo, and Esc."""
    hand.type("Hỏi Anna về tie")
    yield lambda: hand.box == "Hỏi Anna về tie"
    hand.press("back")
    hand.type("ế")
    hand.type("ng Việt 🙂")
    yield lambda: hand.box == "Hỏi Anna về tiếng Việt 🙂"
    hand.press("alt+1")
    yield lambda: hand.words()[1] == "Personal"
    hand.press("alt+2")
    yield lambda: hand.words()[1] == "acme"
    hand.press("alt+3")  # it is archived
    yield lambda: hand.says("TENANT_ARCHIVED")
    hand.saw["level after"] = hand.words()[1]
    hand.press("alt+t")
    yield lambda: hand.screen.window.thought.kind == "task"
    hand.press("ctrl+enter")
    yield lambda: hand.says("Saved to acme’s Inbox")
    hand.saw["saved"] = hand.words()
    hand.press("ctrl+z")
    yield lambda: not hand.says("Saved to") and hand.box
    hand.saw["after undo"] = hand.box
    hand.type("!")
    hand.press("esc")


def closes_itself(hand: Hand) -> Iterator[Until]:
    hand.type("One")
    hand.press("ctrl+enter")
    yield lambda: hand.says("Saved to")
    hand.saw["at"] = time.monotonic()


def goes_on_typing(hand: Hand) -> Iterator[Until]:
    """Kept open, what is typed while it says that something was saved is the next one."""
    hand.press("alt+k")
    hand.type("One")
    hand.press("ctrl+enter")
    yield lambda: hand.says("Saved to")
    hand.type("Two")
    yield lambda: hand.box == "Two" and hand.says("Capture Ctrl Enter")
    hand.press("ctrl+enter")
    yield lambda: hand.says("Note: Two")
    # small above the next one, with Undo
    yield lambda: hand.says("Saved to acme’s Inbox: Note: Two") and hand.says("Capture Ctrl Enter")
    hand.saw["box"] = hand.box
    hand.press("esc")


def by_tab_alone(hand: Hand) -> Iterator[Until]:
    """Every button is reached by Tab, and pressed by Enter."""
    hand.type("One")
    yield lambda: hand.box == "One"
    reached = []
    for _ in range(40):
        hand.press("tab")
        at = hand.root.focus_get()
        if at is hand.screen._box:
            break
        reached.append(
            " ".join(at.itemcget(n, "text") for n in at.find_all() if at.type(n) == "text")
        )
        if reached[-1].startswith("Idea"):
            hand.press("enter")
            break
    yield lambda: hand.screen.window.thought.kind == "idea"
    hand.saw["reached"] = reached
    hand.saw["focus back"] = hand.root.focus_get() is hand.screen._box
    hand.press("esc")


def pressed_again(hand: Hand) -> Iterator[Until]:
    """A second one started: it ends at once, and this one comes to the front with its text."""
    hand.type("One")
    yield lambda: hand.box == "One"
    began = hand.screen.appeared
    second = subprocess.Popen([sys.executable, "-m", "toft.capture"], stdin=subprocess.DEVNULL)
    yield lambda: second.poll() is not None
    hand.saw["second"] = second.returncode
    yield lambda: hand.screen.appeared > began
    hand.saw["box"] = hand.box
    hand.press("esc")


def says_its_own_error(hand: Hand) -> Iterator[Until]:
    def breaks() -> None:
        raise KeyError("what was typed")

    hand.type("One")
    yield lambda: hand.box == "One"
    hand.root.after(0, breaks)
    yield lambda: hand.says("toft failed: KeyError")
    hand.saw["words"] = hand.words()
    hand.press("esc")


def ctrl_c_while_it_waits(hand: Hand) -> Iterator[Until]:
    """Between two events: Tk calls C's own function, so no line of Python's runs in which the
    interrupt could be raised."""
    hand.type("One")
    yield lambda: hand.box == "One"
    hand.root.tk.createcommand("ctrl_c", _thread.interrupt_main)
    hand.root.tk.call("after", 50, "ctrl_c")


def ctrl_c_while_it_works(hand: Hand) -> Iterator[Until]:
    def comes() -> None:
        raise KeyboardInterrupt

    hand.type("One")
    yield lambda: hand.box == "One"
    hand.root.after(0, comes)


def goes_to_another_screen(hand: Hand) -> Iterator[Until]:
    """One that wants things half as large again, and is low: all of it is drawn again, and fits.
    No larger, as Windows lets no window be wider than the screen, and CI's has 1024 pixels."""
    text = "One\n" * 20
    hand.type(text)
    yield lambda: hand.box == text
    before = hand.words()
    area = drawn.windows.Area(0, 0, 4000, 760)
    drawn.windows.scale_at = lambda _: 1.5  # type: ignore[assignment]
    drawn.windows.area_at = lambda _=None: area  # type: ignore[assignment]
    hand.screen._fixed = False
    hand.root.geometry("+20+300")
    yield lambda: hand.screen.scale == 1.5
    hand.type("!")  # at once
    yield lambda: hand.root.winfo_width() == 780
    yield lambda: hand.root.winfo_rooty() + hand.root.winfo_height() <= area.bottom
    hand.saw |= {"same words": hand.words() == before, "box": hand.box}
    hand.press("esc")


def shows_all(hand: Hand) -> Iterator[Until]:
    """Each of its states, and whether any part of it is cut off."""
    window = hand.screen.window
    cut: dict[str, list[str]] = {}

    def look(name: str) -> None:
        if wrong := hand.cut_off():
            cut[name] = wrong

    look("empty")
    hand.type("Compare the row counts with the warehouse tomorrow #oracle #load !high")
    hand.press("alt+t")
    yield lambda: hand.says("Read at the line")
    look("a task")
    window.pick_number(3)
    look("an archived level")
    window.pick_kind("note")
    yield lambda: hand.says("stays in the title") or hand.says("stay in the title")
    look("what stays")
    window.empty()
    window.take([File("a very long name of a file " * 4 + ".png", 1, True, data=b"x")])
    look("a file")
    window.take([File("b.csv", 1)])
    look("two files")
    window.take_out()
    hand.type("One")
    hand.press("alt+k")
    hand.press("ctrl+enter")
    yield lambda: hand.says("Saved to")
    look("saved")
    hand.saw |= {"cut": cut, "wide": hand.root.winfo_width()}
    hand.press("esc")


def main(case: str, scale: float | None) -> None:
    hands: list[Hand] = []
    steps: Iterator[Until] | None = None

    def step(until: Until | None = None, by: float = 0.0) -> None:
        hand = hands[0]
        if until is not None and not until():
            if time.monotonic() > by:
                frame = getattr(steps, "gi_frame", None)
                at = f"at line {frame.f_lineno}" if frame else "at its start"
                print("waited in vain", at, "of", case, hand.root.geometry(), hand.screen.scale)
                print("it says:", hand.words(), repr(hand.box), flush=True)
                os._exit(3)
            # Tk draws when nothing else is due: a look every 10 ms alone keeps a slow computer
            # from ever doing it
            hand.root.after_idle(hand.root.after, 10, step, until, by)
        elif (until := next(steps, None)) is not None:
            hand.root.after(1, step, until, time.monotonic() + STEP_S)

    class Held(drawn.Drawn):
        def __init__(self, root: tk.Tk) -> None:
            super().__init__(root, scale)
            self.appeared = 0

        def appear(self) -> None:
            nonlocal steps
            super().appear()
            self.appeared += 1
            if steps is None:
                hands.append(Hand(self))
                steps = globals()[case](hands[0])
                self.root.after(1, step, hands[0].is_there, time.monotonic() + STEP_S)

    drawn.Drawn = Held  # type: ignore[misc]
    start.run(toft_home())
    print(json.dumps(hands[0].saw | {"ended": time.monotonic()}))


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else None)
