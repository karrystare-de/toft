# 136: Tasks: words at a line's end, and many at once

**What to build:** "Ask the DBA fri !high #oracle" becomes a task with its day, priority and
tag; and many tasks get a day in one step.

**Blocked by:** None (can start at once)

**Status:** done

**Design:** "What the screen review settled", "Tasks", "Capture, the inbox and the day"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 48, 51.

## Acceptance criteria

- [x] One reader takes a day, `!high` (and the other priorities) and `#tag` off a line's end:
      English words only, in any order, and nothing from the middle of the line. What it can't
      read stays in the title.
- [x] Both one-line adds (subtasks, Next) and `toft work add` use it; the console shows what it
      read as chips while typing, and one press puts each back into the title.
- [x] `work` gives up to 500 tasks a day, a priority or a status in one recorded change with
      `dry_run=True` and one Undo; a repeating task moves by its own rule.
- [x] The list's bar has "Day", and Next has "All late to" with a day.
- [x] A task that changed meanwhile is told, and the rest goes through.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `SubtasksCard.vue` and `NextCard.vue` send the line as the title. `core/days.py`
  `parse_day` reads "24 Dec" and "fri". `work.update` takes one task; the list's bar sets a
  status only. Capture (ticket 59) uses the same reader.
- Where the reader lives is this ticket's to settle; a new module in `toft.core` needs the
  owner's yes first.
- 2026-12-25, as built: the day is `day_at_end` of `core/days.py`, and the rest `work.read_line`, a
  hidden read. Capture asks it with `leave=("day", "priority")` for a note: it is told of them, and
  the words stay in the title. `work.create` still takes a title as it is; `work.add` reads a line.
  What stays in the title, and why, is a table in the work plugin's README.
