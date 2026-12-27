# 126: Names as you type: the tables and columns of a profile

**What to build:** The SQL box knows the tables and columns of a database once the owner has
loaded their names.

**Blocked by:** 125 Names as you type: SQL words, lake tables, the last columns

**Status:** done

**Design:** "What the screen review settled", "db (`toft-db`)", "Catalogs" (Sources, later
phase)

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 34, second
step.

## Acceptance criteria

- [x] "Load the names" beside the profile reads its tables' names once, says how many and when,
      and can be run again; a table's columns are read at its first dot. Nothing is loaded that
      was not asked for.
- [x] The names are kept in the tenant's own catalog with their date, never in personal, Global,
      a promoted copy or run history; backups have them, and one press forgets them.
- [x] A production profile asks first.
- [x] A schema of 20,000 tables loads in batches that can be stopped, and offers names as fast
      as before.
- [x] They hold names and types only: no row, no comment, no setting of the profile.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `db.list` and `db.show` give names and columns. Sources, the later phase, will
  keep more; what is kept here says in the design how Sources takes over.
- 2026-12-25, from the approved mockup (ticket 112): loading the names of a production
  profile asks too, and on the Scratch page it shares the 30 minutes.
- 2026-12-28, as it was built: the key is Alt+K, as Alt+L discards the edit on a query's page; "Forget them"
  is a button beside "Load them again" and no menu; a dot on production reads nothing and says that
  Ctrl+Space asks. The reasons stand in the design, "The names of a profile's tables".
- 2026-12-28, after its review: a question goes with the profile it was asked about; of two loads the one that was
  planned later is kept; a cancelled load is no failure. A wish that is left: the synonyms of Oracle and the
  foreign tables of PostgreSQL are not among the names.
