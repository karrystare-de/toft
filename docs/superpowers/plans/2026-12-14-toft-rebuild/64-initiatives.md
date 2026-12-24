# 64: Initiatives

**What to build:** The owner groups a piece of work with a goal (a migration, a report series)
as an initiative in the `work` plugin, with a goal, a status, dates and a level. Its page
gathers the tasks, documents, designs, projects, lake tables and runs linked to it. Everywhere
else an initiative is named (sorting the inbox, the design library's filter, the templates'
`initiative` fill-in), the owner can pick one. The console gets the Initiatives screen
(screen 8): a list and an initiative page.

**Blocked by:** 57 Tasks

**Status:** done

**Design:** "Tasks and initiatives (`work` plugin)", "Capture, the inbox and the day",
"Design space" (design library), "The editor" (fill-ins), "Non-goals" (not in v1),
"Personal, tenant and global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] The `work` plugin registers the `initiative` artifact type. Creating an initiative needs
      a name and a goal; it has a status, dates and a level.
- [x] Tasks, documents, designs, projects, lake tables and runs can be linked to an
      initiative, and its page gathers them by type.
- [x] An initiative has no milestones, timelines or risk registers.
- [x] Initiatives can be listed by status from the CLI and the list screen, with `--json`, and
      archived; an archived one leaves the default list.
- [x] Sorting an inbox artifact into an initiative links it and clears its `unsorted` flag,
      with an Undo notice.
- Moved, as neither place was built yet: the design library's filter by initiative goes to
  whichever of this ticket and 62 is merged second, and a template's `initiative` fill-in, which
  offers the level's initiatives, is a criterion of ticket 61 now.
- [x] From a tenant session, personal's initiatives can be read, and changing one is refused
      with `PERSONAL_READ_ONLY`; on an archived tenant every change is refused with
      `TENANT_ARCHIVED`.
- [x] A missing name or goal is asked for in a terminal, every expected error has a hint, and
      loading the screens records no run.
- [x] Matches the approved mockup (ticket 56).
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 56 (the owner approved screen 8): the list and the page show when an
  initiative moved last and what moved it (a task, a document or a run linked to it), in amber
  after 7 quiet days. Setting it `done` while tasks are open warns, with how many. A done one
  stays in the list until it is archived; archiving keeps its links.
- 2026-12-25, built. There is no design library (62) and no template (61) yet to pick an
  initiative in: those two went to their own tickets (see the criteria). How the rest was settled is
  in the design ("Settled when initiatives were built"). The places that are not built yet find what
  they need here:
  - **59, the inbox:** `work.initiative_link(initiative, things)` links what is sorted, clears
    its `unsorted` flag, and `work.undo` takes both back. The page's part is `InitiativeField`
    (`console/src/screens/initiatives/load.ts`), which a task's and an artifact's page show.
  - **61, a template's `{{initiative}}`:** `work.initiative_names()` gives the level's initiatives that
    can be picked, those that go on first, and personal's as `personal:NAME`; it is hidden and
    records no run.
  - **62, the design library's filter:** `work.initiative_things(initiative, type="document")` gives
    the ids that belong to one, and `work.initiatives_of(things)` the initiatives of each thing of
    a list. The filter shows as the tasks' does.
- 2026-12-24: the mockup's card "In the schedule" on an initiative's page is for 65, which makes
  the entries: one that is `part_of` the initiative belongs to it already.
