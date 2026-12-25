# 135: Screens open as they were left

**What to build:** A screen comes back with the filters, the sort and the view it was left with,
the next day too, and changing the level goes to where the owner was in it.

**Blocked by:** 114 Walk every list by keyboard

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Console QoL"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 18, 63.

## Acceptance criteria

- [ ] Picked filters, sort, list or board, and the menu's open groups are kept on the server by
      level and screen; the menu's link opens the screen with them, and "Clear filters" goes
      back to the default.
- [ ] Words typed to find something are not kept, and open tabs are not brought back.
- [ ] An address with filters in it wins over what was kept. A filter on something that is gone
      is left out, and the page says so.
- [ ] Alt+1 to 9 goes to that level's last page of this browser tab, with its place; the key of
      the level one is in goes to the screen's list. A level that was not opened yet starts at
      the same screen.
- [ ] Keeping it records no run; a backup has it, promote leaves it out.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: Filters are in the address (`filters.ts`), and the level's tabs are kept in the
  page's memory (`tabs.ts`). Only Artifacts saves views.
- 2026-12-25, from the approved mockup (ticket 112): whether the menu is folded is kept
  too, for all levels.
