# 136: Tasks: words at a line's end, and many at once

**What to build:** "Ask the DBA fri !high #oracle" becomes a task with its day, priority and
tag; and many tasks get a day in one step.

**Blocked by:** None (can start at once)

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Tasks", "Capture, the inbox and the day"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 48, 51.

## Acceptance criteria

- [ ] One reader takes a day, `!high` (and the other priorities) and `#tag` off a line's end:
      English words only, in any order, and nothing from the middle of the line. What it can't
      read stays in the title.
- [ ] Both one-line adds (subtasks, Next) and `toft work add` use it; the console shows what it
      read as chips while typing, and one press puts each back into the title.
- [ ] `work` gives up to 500 tasks a day, a priority or a status in one recorded change with
      `dry_run=True` and one Undo; a repeating task moves by its own rule.
- [ ] The list's bar has "Day", and Next has "All late to" with a day.
- [ ] A task that changed meanwhile is told, and the rest goes through.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `SubtasksCard.vue` and `NextCard.vue` send the line as the title. `core/days.py`
  `parse_day` reads "24 Dec" and "fri". `work.update` takes one task; the list's bar sets a
  status only. Capture (ticket 59) uses the same reader.
- Where the reader lives is this ticket's to settle; a new module in `toft.core` needs the
  owner's yes first.
