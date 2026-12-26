# 61: Templates and the Review queue

**What to build:** The owner shapes their documents and keeps the knowledge base tidy.
Templates (screen 14) edit the template of each document kind: its sections, the kind's fields
and its fill-ins. The Review queue (screen 15) lists unsorted artifacts, documents with open
questions, and artifacts not looked at for a while, each one a click from being opened,
sorted or archived.

**Blocked by:** 52 Document search and mentions, 56 Mockups: tasks, schedule, initiatives,
templates, review queue, 59 Quick capture and the inbox, 114 Walk every list by keyboard

**Status:** done

**Design:** "Documents" (kinds), "The editor" (templates and daily use), "Review queue",
"Personal, tenant and global" (copy to use), "Screens"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Screen 14 lists the template of every document kind and edits one: its sections, the
      kind's fields and the fill-ins (date, title, initiative). Saving it is a recorded
      change.
- [x] A new document of that kind starts from the edited template; existing documents are not
      changed.
- [x] A template that uses an unknown fill-in is refused with a hint that lists the fill-ins.
- [x] A template's `initiative` fill-in offers the level's initiatives (from ticket 64).
- [x] Each level keeps its own templates. Inside a tenant, personal's templates show
      read-only, editing one is refused with `PERSONAL_READ_ONLY`, and "Use here" copies it
      into the tenant, linked `derived_from` the original.
- [x] Template operations take `--json` from the CLI, and every expected error has a hint.
- [x] Screen 15 lists the level's unsorted artifacts, documents with open questions, and
      artifacts not looked at for a while (by `updated_at`, older than an age a config field
      sets).
- [x] Each entry in the Review queue opens its artifact, and can be sorted or archived from
      the list with an Undo notice, after which it leaves the list.
- [x] Loading either screen records no run.
- [x] Alt+Enter opens an entry of the Review queue beside the list and leaves the focus there;
      Up and Down then show the next one, and Space, sort and archive act on the row.
- [x] Matches the approved mockup (ticket 56).
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 56 (the owner approved screens 14 and 15): fill-ins are written
  `{{date}}`; saving a changed built-in template makes it the level's own, and "Back to the
  built-in one" undoes that; "Still right" on a document starts its 90 days again.
- For this ticket to settle: how "still right" is kept, since `updated_at` also says when a
  document changed, and the queue shows that date; where templates live (they are constants in the
  docs plugin's `kinds.py` now) and which fields a kind's own can have (choices only now); how one
  template a kind (screen 14) fits a design's five (ticket 62). Only the design's and the daily
  log's templates have "Open questions" today.
- 2026-12-25, from ticket 64, which built initiatives: `work.initiative_names()` gives those that the
  `initiative` fill-in can offer, the ones that go on first, and personal's as `personal:NAME`. It is
  hidden and records no run. To link the new document to the one that was picked:
  `work.initiative_link(initiative, things)`.
- 2026-12-25, from the screen review: point 56 is a criterion now.
- 2026-12-26, as it was built (the design's "Your own templates" and "Review queue" say why): a level's own
  template is an artifact of type `template`, with every version kept in the docs catalog, and "Still right" is
  kept there too, beside the thing. A design has a line for each of its five templates. Other than the boards:
  "Use here" is refused while the tenant has a template of its own, where the board replaced that one; the
  sections are moved in a list under the text; archiving is Del and filing is Alt+S, where the board had E and
  Ctrl+Enter, which mean something else on the other screens.
