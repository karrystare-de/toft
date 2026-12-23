# 64: Initiatives

**What to build:** The owner groups a piece of work with a goal (a migration, a report series)
as an initiative in the `work` plugin, with a goal, a status, dates and a level. Its page
gathers the tasks, documents, designs, projects, lake tables and runs linked to it. Everywhere
else an initiative is named (sorting the inbox, the design library's filter, the templates'
`initiative` fill-in), the owner can pick one. The console gets the Initiatives screen
(screen 8): a list and an initiative page.

**Blocked by:** 57 Tasks

**Status:** ready-for-agent

**Design:** "Tasks and initiatives (`work` plugin)", "Capture, the inbox and the day",
"Design space" (design library), "The editor" (fill-ins), "Non-goals" (not in v1),
"Personal, tenant and global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] The `work` plugin registers the `initiative` artifact type. Creating an initiative needs
      a name and a goal; it has a status, dates and a level.
- [ ] Tasks, documents, designs, projects, lake tables and runs can be linked to an
      initiative, and its page gathers them by type.
- [ ] An initiative has no milestones, timelines or risk registers.
- [ ] Initiatives can be listed by status from the CLI and the list screen, with `--json`, and
      archived; an archived one leaves the default list.
- [ ] Sorting an inbox artifact into an initiative links it and clears its `unsorted` flag,
      with an Undo notice.
- [ ] The design library filters by initiative, and a template's `initiative` fill-in offers
      the level's initiatives.
- [ ] From a tenant session, personal's initiatives can be read, and changing one is refused
      with `PERSONAL_READ_ONLY`; on an archived tenant every change is refused with
      `TENANT_ARCHIVED`.
- [ ] A missing name or goal is asked for in a terminal, every expected error has a hint, and
      loading the screens records no run.
- [ ] Matches the approved mockup (ticket 56).
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 56 (the owner approved screen 8): the list and the page show when an
  initiative moved last and what moved it (a task, a document or a run linked to it), in amber
  after 7 quiet days. Setting it `done` while tasks are open warns, with how many. A done one
  stays in the list until it is archived; archiving keeps its links.
