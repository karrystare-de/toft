# 56: Mockups: tasks, schedule, initiatives, templates, review queue

**What to build:** Clickable mockups of five console screens that have none yet, reviewed and
approved by the owner before their build tickets start: 6 Tasks, 7 Schedule, 8 Initiatives,
14 Templates and 15 Review queue. They are throwaway (the console is built in Vue), but they
are the reference for the layout and content of these screens, and the design text wins
where the two differ.

**Blocked by:** None (can start immediately)

**Status:** ready-for-human

**Design:** "Screens", "Console QoL", "Tasks and initiatives (`work` plugin)", "The schedule
(`schedule` plugin)", "The editor" (templates), "Review queue", "Personal, tenant and global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 6 Tasks has a board, a list and a task page, showing a task's title, status
      (`open`, `in_progress`, `waiting`, `done`, `dropped`), due date, priority, repeat rule,
      one level of subtasks, links, level and description.
- [ ] Screen 7 Schedule has week and month views, the entry editor (a meeting, deadline or
      time block, with a time, a length, a repeat rule and links) and `.ics` import, and shows
      task due dates apart from entries.
- [ ] Screen 8 Initiatives has a list and an initiative page with its goal, status, dates and
      level, gathering the tasks, documents, designs, projects, lake tables and runs linked to
      it, and no milestones, timelines or risk registers.
- [ ] Screen 14 Templates edits a kind's template: its sections, the kind's fields and the
      fill-ins (date, title, initiative).
- [ ] Screen 15 Review queue lists unsorted artifacts, documents with open questions, and
      artifacts not looked at for a while (by `updated_at`).
- [ ] All five use the console's shared layout and navigation and its shared parts (record
      table, artifact page frame, board, calendar, Markdown editor), as the existing mockups
      for screens 1–5, 9–13 and 16–18 do, with the level switcher.
- [ ] They show the console's QoL: Ctrl+K, quick capture, Undo notices, keyboard hints on
      buttons, empty states that say what to do next, and personal's artifacts read-only
      inside a tenant.
- [ ] The owner approves each screen; any difference from the design text found in review is
      recorded, and the design is fixed where it is the one that is wrong.
- [ ] The mockup link is recorded under a `## Comments` heading in this ticket, and this
      ticket's status is updated (`Status: done`, criteria ticked).
