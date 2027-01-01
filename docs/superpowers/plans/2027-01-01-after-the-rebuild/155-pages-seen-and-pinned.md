# 155: Pages seen and pinned

**What to build:** What artifacts keeps for things (the last 20 seen, 12 pins) it keeps for pages too: an address in the console without its level, title,
kind and when. Operations for it, and one list of both for the menu.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "Pinned and recent" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] A page that was open for two seconds counts once, at its newest time; walking through a list leaves no trail.
- [ ] Pins: 12, in the owner's order, with a name of their own if they have one; a filtered list keeps its filter.
- [ ] The last 100 pages can be asked for, by day, with a filter.
- [ ] A thing in the trash leaves both lists and comes back with its Restore; a renamed one has its new name; what is gone for good is taken out at the next look, and a pin of it is kept, marked as gone, until it was opened once.
- [ ] Each level has its own, and no level can ask for another's. Global has none. "Forget recent" empties one level's.
- [ ] It is in the backup and comes back with a restore. No parameter that could hold a value is in an address that is kept (a test reads every screen's addresses).
- [ ] A thirteenth pin is refused with the reason (`PINS_FULL`). Only a filtered list's pin takes a name; else it has its filter's words.
- [ ] The list for the menu leaves out what is pinned. Asking for it is one call, and it says of each pin whether its thing is still there without opening it.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
