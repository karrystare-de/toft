# 155: Pages seen and pinned

**What to build:** What artifacts keeps for things (the last 20 seen, 12 pins) it keeps for pages too: an address in the console without its level, title,
kind and when. Operations for it, and one list of both for the menu.

**Blocked by:** nothing

**Status:** done

**Design:** "Pinned and recent" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [x] A page that was open for two seconds counts once for each day of its owner's own time, at its newest time of that day; the list for the menu has it once, at its newest time of all. Walking through a list leaves no trail.
- [x] Pins: 12, in the owner's order, with a name of their own if they have one; a filtered list keeps its filter.
- [x] The last 100 can be asked for, by day, with a filter: a page that was open on two days is two of them.
- [x] A thing in the trash leaves both lists and comes back with its Restore; a renamed one has its new name; what is gone for good is taken out at the next look, and a pin of it is kept, marked as gone, until it was opened once.
- [x] Each level has its own, and no level can ask for another's. Global has none. "Forget recent" empties one level's: in the console without a question and with an Undo for an hour, in a terminal with a question, as nothing there takes it back.
- [x] It is in the backup and comes back with a restore. No parameter that could hold a value is in an address that is kept (a test reads every screen's addresses).
- [x] A thirteenth pin is refused with the reason (`PINS_FULL`). Only a filtered list's pin takes a name; else it has its filter's words.
- [x] The list for the menu leaves out what is pinned. Asking for it is one call, and it says of each pin whether its thing is still there without opening it.
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

**What is not asked for, when a list says whether a thing is still there** (each other kind is asked of its module, in one call for
all of a module's things):

- **A screen, a day, a week and a level** are always there. A run is marked once run history has lost it.
- **A query, a pipeline and a preset** have no trash, and no command removes one: their artifact says all there is to say. One that was
  archived stays in both lists, and opens on its artifact's page.
- **A notebook** is as its module last saw it (`notebook sync`, or a start of JupyterLab): until then a pin of one whose file was deleted
  by hand opens on a page that says so.
- **The folder of a table in one of personal's lakes, seen from a tenant.** To look for it a tenant would read the files of
  personal's lake for each menu. A drop is seen, and so is its lake in the trash. Of a folder that was deleted by hand the pin stays as it
  was, and its page says `TABLE_NOT_FOUND`. In personal itself it is marked.
