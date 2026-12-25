# 126: Names as you type: the tables and columns of a profile

**What to build:** The SQL box knows the tables and columns of a database once the owner has
loaded their names.

**Blocked by:** 125 Names as you type: SQL words, lake tables, the last columns

**Status:** ready-for-agent

**Design:** "What the screen review settled", "db (`toft-db`)", "Catalogs" (Sources, later
phase)

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 34, second
step.

## Acceptance criteria

- [ ] "Load the names" beside the profile reads its tables' names once, says how many and when,
      and can be run again; a table's columns are read at its first dot. Nothing is loaded that
      was not asked for.
- [ ] The names are kept in the tenant's own catalog with their date, never in personal, Global,
      a promoted copy or run history; backups have them, and one press forgets them.
- [ ] A production profile asks first.
- [ ] A schema of 20,000 tables loads in batches that can be stopped, and offers names as fast
      as before.
- [ ] They hold names and types only: no row, no comment, no setting of the profile.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `db.list` and `db.show` give names and columns. Sources, the later phase, will
  keep more; what is kept here says in the design how Sources takes over.
- 2026-12-25, from the approved mockup (ticket 112): loading the names of a production
  profile asks too, and on the Scratch page it shares the 30 minutes.
