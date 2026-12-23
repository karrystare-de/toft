# 56: Mockups: tasks, schedule, initiatives, templates, review queue

**What to build:** Clickable mockups of five console screens that have none yet, reviewed and
approved by the owner before their build tickets start: 6 Tasks, 7 Schedule, 8 Initiatives,
14 Templates and 15 Review queue. They are throwaway (the console is built in Vue), but they
are the reference for the layout and content of these screens, and the design text wins
where the two differ.

**Blocked by:** None (can start immediately)

**Status:** done

**Design:** "Screens", "Console QoL", "Tasks and initiatives (`work` plugin)", "The schedule
(`schedule` plugin)", "The editor" (templates), "Review queue", "Personal, tenant and global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Screen 6 Tasks has a board, a list and a task page, showing a task's title, status
      (`open`, `in_progress`, `waiting`, `done`, `dropped`), due date, priority, repeat rule,
      one level of subtasks, links, level and description.
- [x] Screen 7 Schedule has week and month views, the entry editor (a meeting, deadline or
      time block, with a time, a length, a repeat rule and links) and `.ics` import, and shows
      task due dates apart from entries.
- [x] Screen 8 Initiatives has a list and an initiative page with its goal, status, dates and
      level, gathering the tasks, documents, designs, projects, lake tables and runs linked to
      it, and no milestones, timelines or risk registers.
- [x] Screen 14 Templates edits a kind's template: its sections, the kind's fields and the
      fill-ins (date, title, initiative).
- [x] Screen 15 Review queue lists unsorted artifacts, documents with open questions, and
      artifacts not looked at for a while (by `updated_at`).
- [x] All five use the console's shared layout and navigation and its shared parts (record
      table, artifact page frame, board, calendar, Markdown editor), as the existing mockups
      for screens 1–5, 9–13 and 16–18 do, with the level switcher.
- [x] They show the console's QoL: Ctrl+K, quick capture, Undo notices, keyboard hints on
      buttons, empty states that say what to do next, and personal's artifacts read-only
      inside a tenant.
- [x] The owner approves each screen; any difference from the design text found in review is
      recorded, and the design is fixed where it is the one that is wrong.
- [x] The mockup link is recorded under a `## Comments` heading in this ticket, and this
      ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, the owner approved all five screens as shown:
  https://claude.ai/artifact/6NsgLbA6AkrbxShSzUjZ67 (version `1798019716-9adf`; private to the
  owner). One page per screen: `Main` is 6 Tasks, `Schedule` 7, `Initiatives` 8, `Templates` 14
  and `Review` 15.
- **Approved with them:**
  - Cards and entries are moved by keyboard with Space, the arrows, and Space again.
  - Setting a task to `waiting` asks what it waits for, and the task keeps that as a line of its
    own.
  - Changing or moving a repeating entry asks "only this one, or every one".
  - Free hours are looked for Monday to Friday, 09:00 to 17:00; a config field changes that.
  - An initiative shows when it moved last and what moved it, in amber after 7 quiet days.
  - Setting an initiative `done` while tasks are open warns, and does not stop it.
  - A template's fill-ins are written `{{date}}`, `{{title}}` and `{{initiative}}`.
  - Saving a changed built-in template makes it the level's own; the built-in one can be brought
    back.
  - "Still right" in the Review queue starts the 90 days again.
  - Importing an `.ics` file again leaves the entries that are here already as they are.
- **Where the design was wrong or silent.** "Not looked at" said "opened or changed", but opening
  records nothing: it is now "changed, or said to be still right". Times are local to the
  computer, an entry can last all day, and the import says what it leaves out. `done` is a status
  and stays in the list; archiving takes an initiative out of it. The design now says each of
  these. Not settled here: whether a design has one template or five (61 and 62), and the kind
  `review`, which is not among the 15 built kinds (66).
- **What these screens need that no operation gave when they were drawn,** by the ticket that
  builds it: tasks (57), sorting (59), templates and the Review queue (61), initiatives (64),
  entries and the import (65), "Use here" (98). The operations' names in the mockups are the
  designer's: the real operations win.
