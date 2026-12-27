# capture: quick capture from any program

`toft capture --window` opens a small window over the program you are in. Type a thought, press
`Ctrl`+`Enter`, and it waits in the Inbox of the level that the window names. It needs no console, and
is there in about half a second.

```sh
toft capture --window                    # begins in the level you last worked in
toft capture --window --tenant acme      # or in this one
toft capture --shortcut                  # Windows: Ctrl+Alt+J opens it from any program
toft capture --shortcut Ctrl+Alt+K       # another letter or number
toft capture --shortcut remove           # take the shortcut away again
toft capture --shortcut --dry-run        # say what it would make, and make nothing
```

toft makes no shortcut by itself. On Linux and macOS `--shortcut` says how you make one there.

## In the window

| Key | What it does |
|---|---|
| `Ctrl`+`Enter` | Captures it |
| `Alt`+`1` to `9` | Saves to another level: the numbers are those of the console |
| `Alt`+`N` `T` `E` `L` `F` `G` | Note, task, idea, link, file, a line in today's log. `Alt`+`F` again chooses a file |
| `Ctrl`+`V` | Pastes a text, a picture, or a file that was copied in Explorer |
| `Ctrl`+`Z` | Takes back what was just captured; else undoes what you typed |
| `Alt`+`K` | Keeps the window open for the next one |
| `Esc` | Closes it. What you typed is kept |

- **Which level.** The large name, in the level's colour, is the one it saves to. It is the one you last
  worked in: where you last opened a page of the console, changed something, or came back to its window;
  typed a command in a terminal; opened a notebook; or captured something here. What a page asks by itself
  doesn't count, nor a script, nor a command that runs where nobody sees it (Task Scheduler). One that a
  program runs in a terminal you look at counts as typed. With nothing to go by it is your only tenant,
  else Personal. An archived tenant is shown and refused, and the level stays as it was.
- **It reads as quick capture in the console does,** because it is the same operation
  ([how](../../../plugins/inbox/README.md)): an address alone is a link, a day, `!high` and `#tags` at the
  end of the line are read, and a press on one puts its words back.
- **After it saved** it says where the thing went, with **Undo**, and closes itself after 2.5 seconds. It
  waits while the pointer or the focus is on Undo, and while there is a warning to read.
- **What you typed is not lost.** It is a draft of its level a second after you typed it (up to a few more
  while toft is still being read, just after the window opened), and there again the next time: after
  `Esc`, a refused capture, or a computer that went off. Two things are only in the window, and it says so
  before it closes: a picture or a file, and a line that looks like a password.
- **`Ctrl`+`Z` while it still saves** is about that one: it is taken back as soon as it is there.
- **A file you took back** is in the Library's trash. Captured again it comes out of it.
- **A second press** of the key brings the window that is open to the front. With `--tenant northwind` it
  goes there, too, while nothing is typed in it. What is typed stays in its level: the window says so, and
  one key takes it along.

What it can't do: files are not dropped on it (paste or choose them); a picture and a copied file are
pasted on Windows only; it has the light look alone; and a screen reader hears little of it, so use the
console's box or `toft capture "text"` with one.

## When something is wrong

| It says | Do this |
|---|---|
| `KEY_TAKEN` | Another shortcut has the key. Give another letter |
| `WINDOW_NOT_ANSWERING` | Press the key again in a moment; then end the process that it names |
| `TOFT_HOME_NOT_FOUND` | The folder that the shortcut names is gone: connect its drive, or make the shortcut again |
| `WINDOW_LOCK_REFUSED` | Delete the file that it names: it holds nothing |
| `COPY_NOT_CONFIRMED` | A file above 1 GiB: say that you want it all the same |
| `SHORTCUT_PATH_REFUSED` | A folder with `%NAME%` in its name: give it another one |
| `NO_WINDOW` | There is no screen, or this Python has no Tk (on Debian: `apt install python3-tk`) |
| `SHORTCUT_NOT_FOUND` | toft made none for this `TOFT_HOME`, or you moved it |

When the key opens a box with an error instead of the window, that box names your `TOFT_HOME`. For all that toft
says of it, run `toft capture --window` in a terminal.

If the key does nothing after the shortcut was made, sign out of Windows and in again: that is when it reads
them all. When toft or your `TOFT_HOME` moved to another folder, run `toft capture --shortcut` again.

## How it is built

The window shows first, and toft's operations are read behind it. That is why it is a root of its own
(`toft.ROOTS`): `toft.cli` and `toft.session` take a second or two to read, and nothing here imports
them at its top.

| File | What it does |
|---|---|
| `__main__.py` | `python -m toft.capture`, which the shortcut runs. It says what goes wrong when there is no terminal, so it reads toft last. |
| `start.py` | The window from its start to its end. |
| `window.py` | What each key and each answer does. It knows no Tk and no toft, so it is tested without a screen. |
| `drawn.py` | Draws it with Tk, and hands on the keys. |
| `work.py` | toft at work: `inbox.capture` and the drafts, in a session of each level that is typed in, on one thread beside the one that draws. |
| `thoughts.py`, `levels.py`, `words.py` | What is typed and what comes of it; which levels there are and which is first; what the window says. The console says the same (`console/tests/capture.json` is read by both tests). |
| `clipboard.py` | What a paste is: a file, a picture or a text. |
| `one.py` | One window for each `TOFT_HOME`: a lock, and a note that wakes the one that is open. |
| `shortcut.py` | The shortcut in the Start menu. |
| `command.py` | `--window` and `--shortcut`, which `toft capture` has beside its operation. |
| `windows.py` | What Windows itself is asked for: the size of things on a screen, the front, its folders. |
| `toft.ico` | toft's sign, from `console/public/icon.svg`. |

**Tests** draw the real window on a desktop of its own (`tests/unit/capture/apart.py`): none shows on your
screen, takes a key or reads your clipboard, and no test makes a shortcut in your Start menu. The scripts that
do this look where they are first, and end on any other desktop.
