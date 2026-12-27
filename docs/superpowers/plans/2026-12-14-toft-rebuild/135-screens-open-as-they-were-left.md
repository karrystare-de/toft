# 135: Screens open as they were left

**What to build:** A screen comes back with the filters, the sort and the view it was left with,
the next day too, and changing the level goes to where the owner was in it.

**Blocked by:** 114 Walk every list by keyboard

**Status:** done

**Design:** "What the screen review settled", "Console QoL"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 18, 63.

## Acceptance criteria

- [x] Picked filters, sort, list or board, and the menu's open groups are kept on the server by
      level and screen; the menu's link opens the screen with them, and "Clear filters" goes
      back to the default.
- [x] Words typed to find something are not kept, and open tabs are not brought back.
- [x] An address with filters in it wins over what was kept. A filter on something that is gone
      is left out, and the page says so.
- [x] Alt+1 to 9 goes to that level's last page of this browser tab, with its place; the key of
      the level one is in goes to the screen's list. A level that was not opened yet starts at
      the same screen.
- [x] Keeping it records no run; a backup has it, promote leaves it out.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: Filters are in the address (`filters.ts`), and the level's tabs are kept in the
  page's memory (`tabs.ts`). Only Artifacts saves views.
- 2026-12-25, from the approved mockup (ticket 112): whether the menu is folded is kept
  too, for all levels.
- 2026-12-26: done in PR #193. The calls are in the design under "A screen opens as it was left", and
  what each screen keeps is in one table, `console/src/keeps.ts`: a new screen needs its line there,
  or its reason for keeping nothing in the table below it, or `console/tests/keeps.test.ts` fails. The catalog of a level gets a table with this
  (`screens`, migration 9), so an older toft can't open it any more.
- 2026-12-27: the screens of tickets 59 to 61, 65, 66 and 96 have their lines. The Inbox and the Review
  queue keep their filter; the schedule keeps week or month, and never which one; Global keeps how its
  trends are looked at. Today, Templates and the weekly review have no filter and keep nothing. A choice
  that a screen has no more, as `due` in Tasks had `overdue`, is left out and said.
- 2026-12-27, after the reviews: the line has Alt+X wherever it stands; Ctrl+K's "Go to LEVEL" does what the
  level's key does; Global's counts lead to all that was counted; a pick that the catalog had no time for goes
  with the next one; a level keeps 60 screens at most. No `toft tenant purge` exists: what is kept goes with the
  level's folder.
