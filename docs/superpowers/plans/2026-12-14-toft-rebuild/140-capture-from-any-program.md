# 140: Capture from any program

**What to build:** A thought in Teams or SQL Developer is captured without going to the browser.

**Blocked by:** 59 Quick capture and the inbox, 112 Mockups: what the screen review adds

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Capture, the inbox and the day", "The CLI"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 44.

## Acceptance criteria

- [ ] `toft capture --window` opens a small window in under a second; it takes a text and saves
      with Ctrl+Enter, by the same operation as Quick capture, whether or not a console runs.
- [ ] It names the level it saves to, large and in its colour: the one last worked in. Alt+1 to
      9 change it; an archived one is refused.
- [ ] `toft capture --shortcut` makes a Start-menu entry with a key (Ctrl+Alt+J is offered,
      another can be given) and `--shortcut remove` takes it away. toft makes none by itself. On
      Linux and macOS it says how to do it there.
- [ ] Vietnamese can be typed with UniKey, and a paste, a picture too, is read as in Quick
      capture.
- [ ] After it saved, it says where the thing went, with Undo, and closes itself after 2.5
      seconds; "Keep it open" leaves it there, empty, for the next one.
- [ ] What was typed survives Esc and a crash; a second press brings the open window to the
      front.
- [ ] Matches the approved mockup (ticket 112).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: Windows gives a shortcut Ctrl+Alt+letter and no Space. Tests make no real shortcut
  and open no window on the owner's screen; the report names what the owner should try once.
- 2026-12-25, from the approved mockup (ticket 112, board `Capture`): an archived tenant is shown
  and refused, and the level stays as it was. The letters of the kinds are those of ticket 59.
