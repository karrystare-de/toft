# 65: The schedule

**What to build:** The owner keeps their meetings, deadlines and time blocks in toft. The
`schedule` plugin keeps each entry with a time, a length, a repeat rule and links; entries are
added by hand or imported from an `.ics` file, with no sync, and the schedule never runs
anything. Task due dates show on it without being entries. The console gets the Schedule
screen (screen 7: week and month, the entry editor, `.ics` import), and Today shows today's
schedule.

**Blocked by:** 56 Mockups: tasks, schedule, initiatives, templates, review queue, 60 Today

**Status:** done

**Design:** "The schedule (`schedule` plugin)", "Capture, the inbox and the day", "The
plugins at a glance", "Non-goals" (not in v1), "Personal, tenant and global", "Screens"

**Port from:** Nothing: new in toft. The plugin's shape follows debox `plugins/README.md` and
`plugins/files/` at 1291f13.

## Acceptance criteria

- [x] The `toft-schedule` plugin exists: its `MODULE` keeps `ScheduleCatalog` and registers the
      `schedule_entry` artifact type, every handler runs in main, its light part imports with
      only `toft` installed, and it is in the `main` extra and `FIRST_PARTY`.
- [x] An entry is a meeting, a deadline or a time block, with a time, a length, a repeat rule
      and links. It can be made by hand from the CLI and the entry editor; an invalid time,
      length or repeat rule is refused with a hint.
- [x] A repeating entry shows on every day it falls on in the week and month views.
- [x] Open tasks with a due date show on the schedule without being entries, and moving a
      task's due date moves it there.
- [x] Importing an `.ics` file adds its entries; `dry_run=True` lists the entries it would add
      and adds nothing. There is no sync, and the schedule never runs anything.
- [x] Today (screen 1) shows today's schedule entries.
- [x] From a tenant session, personal's entries can be read and changing one is refused with
      `PERSONAL_READ_ONLY`; on an archived tenant every change is refused with
      `TENANT_ARCHIVED`.
- [x] Every schedule operation takes `--json`, missing params are asked for in a terminal,
      every expected error has a hint, and loading the screen records no run.
- [x] An entry has Join, in the week, in the editor and on Today, when its text holds a web
      address: it opens the first one, shown whole, `http` and `https` only. Notes makes that
      day's meeting notes, titled, dated and linked to the entry, or opens them when they are
      there.
- [x] Matches the approved mockup (ticket 56).
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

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
- 2026-12-24, from ticket 57's review: the schedule is the third plugin with the owner's things in a
  catalog of its own and their titles in artifacts', so what `docs` and `work` each have a copy of
  moves to core with it, instead of being copied again.
  - **The things a call reaches**: `Documents`/`Document` in `docs`, `Tasks`/`Task` in `work` (a name
    or an id to the one thing, `personal:`, the closest title, titles kept out of history). They
    differ in this: an active document has its title alone, and one may be in the trash; any two tasks may
    share a title, so a title may name several (`TASK_AMBIGUOUS`).
  - **The changes that can be undone** (`Journal`, `keep_change`, `kept_change`, `drop_change`,
    `forget_changes`, `changed_since`): in `artifacts` and in `work`. A change there is of one
    artifact, its columns and links; here of several tasks, their columns, their titles (which are
    another catalog's) and the tasks it made. `artifacts` erases what is over an hour old at any use,
    a read too; `work` at the next change only, so a read waits for no writer: take that one.
  - **A change that stops between the two catalogs**: `toft_docs.making` and `toft_work.halfway`
    (`begun`). Only `work` knows what a killed call was about to do, so its repair takes it back or
    ends it; `docs` finishes what it finds.
- 2026-12-25, from the screen review: point 54 is a criterion now. What an `.ics` import brings
  is somebody else's text: an address in it is shown before it is opened.
- 2026-12-27, when the schedule was built: every criterion is met. What was settled is in the
  design under "Settled when the schedule was built". No package reads the `.ics` file: the design
  says why.
- 2026-12-27: what the reviews found last is mended, with no change of the schedule's catalog: a day
  with a time of its own goes along when every one is changed from it, control and direction marks in a
  file's text are taken out, a file made to be slow takes a second, and a few words are put right.
- 2026-12-27: what `docs`, `work` and the schedule share is in core now, in a pull request of its own:
  `toft.core.undo_store` has the changes that Undo takes back and what a killed one was about to do
  (`work` and the schedule; `docs` keeps a store of its own), and `toft.core.titled` finds a thing by
  its name or id. It is a move: no answer, no catalog and no migration changed.
