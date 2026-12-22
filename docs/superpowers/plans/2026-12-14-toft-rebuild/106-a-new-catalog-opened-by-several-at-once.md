# 106: A new catalog opened by several processes at once

**What to build:** Two notebooks and the console may be the first to save something in a new
tenant at the same moment. None of them waits for a catalog the others are making, however slow
the disk is. Today one of them can wait 5 seconds for it, and fail with `CATALOG_BUSY`. (A first
`pipeline.save` can still fail so on a slow disk, for another reason: ticket 107.)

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
- [x] `plugins/pipeline/tests/test_saved_processes.py` stays as it is. (That it passes 50 times in
      a row on a busy machine moved to ticket 107: 49 of 50 here, and the one failure was
      `pipeline.save` holding its lock over other operations, not the making of a catalog.)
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
- 2026-12-23: **the cause, measured.** The guess above is the smaller part of it. On CI the error
  came from the first saves (run 51105674078, round 0). A first `pipeline.save` holds
  `pipeline.sqlite`'s write lock over its child calls, through 25 to 27 flushes: 16 for run
  history (4 for each start and end), 9 for making `artifacts.sqlite`, the rest its own. With
  0.15 s added to each flush the same error came here. Making a catalog can hold others up as
  well, on a slower disk: storage's flushed 9 times on opening, one with a single migration 5.
- **Ways to make a new catalog**, 4 processes opening storage's at once, the slowest one's time
  with 0.1, 0.6 and 1.5 s added to each flush:

  | Way | Flushes | 0.1 s | 0.6 s | 1.5 s |
  |---|---|---|---|---|
  | in its place, as before | 9 | 1.8 s | 7.1 s | 3 of 4 `CATALOG_BUSY` |
  | all migrations in one transaction | 5 | 1.0 s | 3.3 s | 8.7 s |
  | toft's own lock around it | 9 | 2.0 s | 3 of 4 busy | 3 of 4 busy |
  | **made beside its place, moved in** | 1 | 0.2 s | 0.7 s | 1.6 s |

  Chosen: the last. Nobody waits for another, and a killed process leaves no half-made catalog.
- **Ways to hold `pipeline.sqlite` for less**, the most flushes under one hold of a first save:

  | Before | New catalogs moved in | Run history leaves its `-wal` file for the call's end | Both |
  |---|---|---|---|
  | 27 | **23, kept** | 15 | 11 |

  Leaving the `-wal` file was built and taken out in the review: a call with 1,500 child runs
  grew it to 76 MB and each child from 18 to 273 ms, and after a kill SQLite read it into a
  backup restored beside it.
- **First saves that ended `CATALOG_BUSY`**, 3 processes with 2 saves each, by what was added to
  each flush:

  | | 0.1 s | 0.2 s | 0.3 s |
  |---|---|---|---|
  | before | 1 of 24 | 8 of 24 | 21 of 60 |
  | now | 0 of 24 | 3 of 24 | 16 of 60 |

  **So this ticket fixes the making of a catalog, and first saves only a little.** What is left is
  `pipeline.save` calling other operations while it holds its lock: ticket 107. Until then a CI
  runner whose disk stalls can still fail `test_saved_processes.py` with `CATALOG_BUSY`.
- **One criterion is not met.** `test_saved_processes.py`, unchanged, passed 49 of 50 rounds, four
  at a time on a busy machine. Round 30 ended as CI did: `CATALOG_BUSY` on `pipeline.sqlite` in a
  first save. With run history's `-wal` file left for the call's end it had passed 50 of 50; one
  round is too few to say how much that change was worth. With the trial of ticket 107 on top, no
  save of 24 failed at 0.3 s a flush, and the longest wait was 0.5 s.
