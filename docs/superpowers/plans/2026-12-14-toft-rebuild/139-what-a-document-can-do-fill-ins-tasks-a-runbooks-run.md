# 139: What a document can do: fill-ins, tasks, a runbook's Run

**What to build:** A document fills in its template, turns a line into a task when asked, and
lets a runbook start its steps.

**Blocked by:** 58 The editor's full QoL

**Status:** ready-for-agent

**Design:** "The editor" (Templates and daily use), "What the screen review settled", "Runs
(module `runs`)"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 59; split from
58.

## Acceptance criteria

- [ ] A new document fills its template's fill-ins (date, title, initiative). "Add missing
      sections" brings an older document up to its kind's template without changing its text;
      its dry run lists them.
- [ ] A checklist line becomes a real task, linked both ways, only when the owner asks; saving a
      document never makes one.
- [ ] `![[preset:NAME]]` alone on a line draws a card with the preset's name, its last run and
      Run, which opens the form, filled in; it never starts by itself, and production asks. The
      text stays as typed.
- [ ] In a tenant, personal's preset is refused with the way to copy it first; a preset that is
      gone is a line that says so.
- [ ] Any document can be printed (and so saved as PDF), and a link to it copied.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `![[name]]` shows a library file today (ticket 53). These were ticket 58's, but
  for the runbook.
