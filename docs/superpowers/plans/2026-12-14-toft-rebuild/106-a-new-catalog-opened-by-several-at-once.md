# 106: A new catalog opened by several processes at once

**What to build:** Two notebooks and the console may be the first to save something in a new
tenant at the same moment. Each of them succeeds, also on a slow disk. Today one of them can
wait 5 seconds for a catalog the others are making, and fail with `CATALOG_BUSY`.

**Blocked by:** none

**Status:** done

**Design:** "Catalogs"

**Port from:** Nothing: a fault in what ticket 03 built.

## Acceptance criteria

- [x] A test first shows the fault without waiting on luck: processes that open one new catalog
      while each flush to disk takes long, so that making it takes longer than
      `BUSY_TIMEOUT_MS`, and at least one ends `CATALOG_BUSY`.
- [x] In that test every process gets the catalog, whole and at the newest version, and each
      migration ran once.
- [x] The cause is measured, not guessed: how often making a new catalog of the largest module
      flushes, and for how long it holds the others up, before and after. The numbers are in this
      ticket's comments.
- [x] A process killed at any moment of making a catalog leaves either no catalog or a whole
      one, and the next one to open it goes on; nothing of a half-made one stays behind.
- [x] A catalog made by an older toft is brought up to date as before: read under the lock, each
      step once, an up-to-date one never waits for a writer, and a power cut loses nothing that
      was committed.
- [x] A write that waits for another process's long write still ends in `CATALOG_BUSY` with its
      hint; this ticket hides no real lock.
- [x] `plugins/pipeline/tests/test_saved_processes.py` stays as it is, and passes 50 times in a
      row while the machine is busy.
- [x] The core README, the design where it says otherwise, and this ticket's status are updated
      (`Status: done`, criteria ticked).

## Comments

- 2026-12-23: seen three times on Windows CI since 2026-12-22 (runs 51039105651, 51078999679 and
  51105674078), never here in 100 rounds. In the third, three processes made `pipeline.sqlite`
  together; one raised `CATALOG_BUSY: pipeline.sqlite is still locked by another process after
  5000 ms`, and the two others then waited 120 s for it. Making a new catalog switches it to WAL
  and runs each migration in a transaction of its own, each flushed (`synchronous = FULL`). That
  a stalled flush holds the lock is the likely cause, not a proven one.
- Options to weigh: make the new file under another name and move it into place, so nobody waits
  for it; run all the migrations of a new file in one transaction; a lock of toft's own
  (`toft.core.locks`) around making one; or only a longer wait, which moves the fault and doesn't
  end it.
- 2026-12-23: **the cause, measured.** The guess above explains little of it. On CI the error came
  from the first saves (run 51105674078, round 0), and a first `pipeline.save` holds
  `pipeline.sqlite`'s write lock over its two child calls. SQLite's own flushes, counted with a
  VFS that logs each one, were 25 to 27 under that lock: 16 for run history (4 for each start
  and end: 2 for the commit into a new `-wal` file, 2 to fold it in at the close), 9 for making
  `artifacts.sqlite`, the rest its own. With 0.15 s added to each flush the same error came
  here: one save gave up after 5.6 s, and another had held the lock for 4.6 s of them.
  Making a catalog can hold others up as well, but needs a slower disk: storage's, the one with
  the most migrations (5), flushed 9 times on opening and twice on closing, one with a single
  migration 5 and 2.
- **Ways to make a new catalog**, 4 processes opening storage's at once, the slowest one's time
  with 0.1, 0.6 and 1.5 s added to each flush:

  | Way | Flushes | 0.1 s | 0.6 s | 1.5 s |
  |---|---|---|---|---|
  | in its place, as before | 9 | 1.8 s | 7.1 s | 3 of 4 `CATALOG_BUSY` |
  | all migrations in one transaction | 5 | 1.0 s | 3.3 s | 8.7 s |
  | toft's own lock around it | 9 | 2.0 s | 3 of 4 busy | 3 of 4 busy |
  | **made beside its place, moved in** | 1 | 0.2 s | 0.7 s | 1.6 s |

  Chosen: the last. Nobody waits for another, and a killed process leaves no half-made catalog.
  One transaction does nothing for a module with one migration, which most have. A longer wait
  only moves the fault. As built: 0.6 s at 0.6, 1.5 s at 1.5, one flush each, none busy.
- **Ways to hold `pipeline.sqlite` for less**, 3 processes with 2 first saves each, the most
  flushes under one hold: 27 before; 23 with new catalogs moved in; 15 with run history leaving
  its `-wal` file for the end of the call; **11 with both, chosen**. Leaving every catalog's
  `-wal` file gave 9, but then a catalog's file alone is never the whole catalog.
- **Saves that ended `CATALOG_BUSY`**, 3 processes with 2 first saves each, by what was added to
  each flush:

  | | 0.1 s | 0.2 s | 0.3 s |
  |---|---|---|---|
  | before | 1 of 24 | 8 of 24 | 21 of 60 |
  | after | 0 of 24 | 0 of 24 | 2 of 66 |

  **So a limit is left.** At 0.3 s a flush, 11 flushes and the saves queued behind them come to
  about the 5 seconds a write waits. What is left under the lock is mostly `pipeline.save`'s: it
  finds and registers its artifact there. A trial that did so before taking the lock held it for
  3 flushes, but a first save that fails could then remove an artifact another save just found.
  That is for a ticket of pipeline's own.
- `test_saved_processes.py`, unchanged, passed 50 of 50 rounds, four at a time (18 s alone, about
  31 s so).
