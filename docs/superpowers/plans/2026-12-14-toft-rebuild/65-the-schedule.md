# 65: The schedule

**What to build:** The owner keeps their meetings, deadlines and time blocks in toft. The
`schedule` plugin keeps each entry with a time, a length, a repeat rule and links; entries are
added by hand or imported from an `.ics` file, with no sync, and the schedule never runs
anything. Task due dates show on it without being entries. The console gets the Schedule
screen (screen 7: week and month, the entry editor, `.ics` import), and Today shows today's
schedule.

**Blocked by:** 56 Mockups: tasks, schedule, initiatives, templates, review queue, 60 Today

**Status:** ready-for-agent

**Design:** "The schedule (`schedule` plugin)", "Capture, the inbox and the day", "The
plugins at a glance", "Non-goals" (not in v1), "Personal, tenant and global", "Screens"

**Port from:** Nothing: new in toft. The plugin's shape follows debox `plugins/README.md` and
`plugins/files/` at 1291f13.

## Acceptance criteria

- [ ] The `toft-schedule` plugin exists: its `MODULE` keeps `ScheduleCatalog` and registers the
      `schedule_entry` artifact type, every handler runs in main, its light part imports with
      only `toft` installed, and it is in the `main` extra and `FIRST_PARTY`.
- [ ] An entry is a meeting, a deadline or a time block, with a time, a length, a repeat rule
      and links. It can be made by hand from the CLI and the entry editor; an invalid time,
      length or repeat rule is refused with a hint.
- [ ] A repeating entry shows on every day it falls on in the week and month views.
- [ ] Open tasks with a due date show on the schedule without being entries, and moving a
      task's due date moves it there.
- [ ] Importing an `.ics` file adds its entries; `dry_run=True` lists the entries it would add
      and adds nothing. There is no sync, and the schedule never runs anything.
- [ ] Today (screen 1) shows today's schedule entries.
- [ ] From a tenant session, personal's entries can be read and changing one is refused with
      `PERSONAL_READ_ONLY`; on an archived tenant every change is refused with
      `TENANT_ARCHIVED`.
- [ ] Every schedule operation takes `--json`, missing params are asked for in a terminal,
      every expected error has a hint, and loading the screen records no run.
- [ ] Matches the approved mockup (ticket 56).
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 56 (the owner approved screen 7): changing, moving or removing a
  repeating entry asks whether it is only this one or every one, so an entry needs a way to keep
  one changed day. Free hours are looked for Monday to Friday, 09:00 to 17:00, by a config field.
  An entry can last all day, or several. Times are the computer's own, and a length is real hours:
  across a clock change an entry ends an hour earlier or later by the clock, and the editor and
  the week say so.
- The import's dry run lists what would be added, what is here already (left as it is, also when
  the file says another time) and what is left out with the reason (a repeat rule toft has not
  got, a cancelled event, no start). It says what it does not keep: alarms and guests. Overlapping
  entries stand side by side in the week view; in a narrow window (1024) the mockup still breaks a
  word in the middle, which the screen should not.
- 2026-12-17, from ticket 10's review: the `.ics` file to import is an `OutsidePath` param; add
  the field to `OUTSIDE_FIELDS` in `scripts/architecture.py`, keyed by module, then by params
  class (ticket 10 keyed it by class, so a field of another class is refused), and declare what
  it reaches in its metadata, `field(metadata={"outside": Outside(...)})`
  (`toft.core.scoped_paths.Outside`: a file to read by default; `folder=True` for a folder and
  what is inside it; `write=True` only if the operation writes or removes it). It is only read:
  `Outside()`.
