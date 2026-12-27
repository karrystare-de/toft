# 140: Capture from any program

**What to build:** A thought in Teams or SQL Developer is captured without going to the browser.

**Blocked by:** 59 Quick capture and the inbox, 112 Mockups: what the screen review adds

**Status:** done

**Design:** "What the screen review settled", "Capture, the inbox and the day", "The CLI"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 44.

## Acceptance criteria

- [x] `toft capture --window` opens a small window in under a second; it takes a text and saves
      with Ctrl+Enter, by the same operation as Quick capture, whether or not a console runs.
- [x] It names the level it saves to, large and in its colour: the one last worked in. Alt+1 to
      9 change it; an archived one is refused.
- [x] `toft capture --shortcut` makes a Start-menu entry with a key (Ctrl+Alt+J is offered,
      another can be given) and `--shortcut remove` takes it away. toft makes none by itself. On
      Linux and macOS it says how to do it there.
- [x] Vietnamese can be typed with UniKey, and a paste, a picture too, is read as in Quick
      capture.
- [x] After it saved, it says where the thing went, with Undo, and closes itself after 2.5
      seconds; "Keep it open" leaves it there, empty, for the next one.
- [x] What was typed survives Esc and a crash; a second press brings the open window to the
      front.
- [x] Matches the approved mockup (ticket 112).
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: Windows gives a shortcut Ctrl+Alt+letter and no Space. Tests make no real shortcut
  and open no window on the owner's screen; the report names what the owner should try once.
- 2026-12-25, from the approved mockup (ticket 112, board `Capture`): an archived tenant is shown
  and refused, and the level stays as it was. The letters of the kinds are those of ticket 59.
- 2026-12-27, what shows each criterion: the tests in `tests/unit/capture`, which draw the window itself
  on a desktop that nobody sees. And, where that is not all:
  - *Under a second:* 0.42 s until the window is seen, in the middle of seven starts, and 0.66 s while other
    builds kept the processor 94 % busy. The first start after toft's files changed took 1.4 s; the first one
    after the computer was started was not measured.
  - *A paste* of a text, a picture and a file is tested on a clipboard of the test's own. Vietnamese is tested
    with the messages that UniKey sends. **Only the owner can see** that UniKey itself types there.
  - *The shortcut* is tested in a folder that stands for the Start menu, with the key as Windows reads it from
    the file. **Only the owner can see** that Windows opens the window by the key, and that it has the focus.
  - *The mockup:* compared with the board at the sizes of a 100 % and a 150 % screen. It has the light look
    alone, and takes no file that is dropped on it. The design says why ("Capture, the inbox and the day").
- 2026-12-27, after two reviews: the level last worked in is the one where its owner did something, which the
  console's page says; a second start with `--tenant` tells the open window; the draft is written before a
  capture is undone; the window and the console capture one draft by the same word; a file that was undone
  comes back out of the trash; and what goes wrong with no terminal is said in a box. The design has each
  under "The window".
