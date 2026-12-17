# 47: Search and commands, and the Artifacts screen

**What to build:** Ctrl+K opens search and commands from anywhere in the console: the owner
types part of a name and gets any artifact and any operation, with recent and pinned
artifacts before they type, then opens an artifact or runs an operation from a form built
from its typed params. Screen 29 lists every artifact of the level with filters and saved
views, and gives every artifact type without its own screen a generic page with its metadata,
links and actions.

**Blocked by:** 14 Artifact search and the graph operation, 46 The console, with Runs and jobs

**Status:** ready-for-agent

**Design:** "Console QoL", "Screens", "Artifacts (module `artifacts`)", "Personal, tenant and
global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Ctrl+K opens from every screen and works from the keyboard alone (arrows to move, Enter
  to open, Esc to close). As the owner types, it shows ranked artifact matches from
  `artifacts.search` with highlighted snippets, and the operations from
  `Dispatcher.operations` whose names match; before any text, the level's recent and pinned
  artifacts (`artifacts.views`). Search as you type dispatches with recording off.
- [ ] From a tenant, personal artifacts appear under their `personal:` name and open
  read-only.
- [ ] Choosing an operation opens its run form, built from `params.describe` with the CLI's
  defaults and validation: a missing or wrong value shows on its field with its hint
  (`INVALID_PARAMS`), and nothing is dispatched until the form is valid. A runtime operation
  started from it shows up as a job on screen 28.
- [ ] Screen 29 lists the level's artifacts in a record table (name, type, tags, stage,
  status, classification, updated) with filters for type, kind, tag, level, stage and date,
  and sorting. Saved views (a name, a filter, columns and a sort) can be saved, applied and
  pinned.
- [ ] The generic artifact page shows the name, type, module, description, tags, stage,
  status, classification and `made_in`, its links in both directions with their types
  (`artifacts.related`), and the runs that touched it, each opening on screen 28.
- [ ] From the page the owner can tag and untag, describe, set the stage (a move never
  blocks), archive or supersede, and link or unlink with a type from the fixed list. Each is a
  recorded run and shows a notice with Undo where it can be undone.
- [ ] Errors show their hint and close-name suggestions as the CLI does; an artifact that no
  longer exists shows an empty state that says what to do next.
- [ ] No search result, form or page shows a secret.
- [ ] Pages open in tabs, and two pages can sit side by side ("Console QoL").
- [ ] Matches the approved mockups (ticket 45 for screen 29; the existing mockup for screen
  4).
- [ ] The README, the help text and the ticket's status are updated (`Status: done`, criteria
  ticked).
