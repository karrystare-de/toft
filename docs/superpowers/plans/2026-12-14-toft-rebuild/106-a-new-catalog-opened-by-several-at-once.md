# 106: A new catalog opened by several processes at once

**What to build:** Two notebooks and the console may be the first to save something in a new
tenant at the same moment. Each of them succeeds, also on a slow disk. Today one of them can
wait 5 seconds for a catalog the others are making, and fail with `CATALOG_BUSY`.

**Blocked by:** none

**Status:** ready-for-agent

**Design:** "Catalogs"

**Port from:** Nothing: a fault in what ticket 03 built.

## Acceptance criteria

- [ ] A test first shows the fault without waiting on luck: processes that open one new catalog
      while each flush to disk takes long, so that making it takes longer than
      `BUSY_TIMEOUT_MS`, and at least one ends `CATALOG_BUSY`.
- [ ] In that test every process gets the catalog, whole and at the newest version, and each
      migration ran once.
- [ ] The cause is measured, not guessed: how often making a new catalog of the largest module
      flushes, and for how long it holds the others up, before and after. The numbers are in this
      ticket's comments.
- [ ] A process killed at any moment of making a catalog leaves either no catalog or a whole
      one, and the next one to open it goes on; nothing of a half-made one stays behind.
- [ ] A catalog made by an older toft is brought up to date as before: read under the lock, each
      step once, an up-to-date one never waits for a writer, and a power cut loses nothing that
      was committed.
- [ ] A write that waits for another process's long write still ends in `CATALOG_BUSY` with its
      hint; this ticket hides no real lock.
- [ ] `plugins/pipeline/tests/test_saved_processes.py` stays as it is, and passes 50 times in a
      row while the machine is busy.
- [ ] The core README, the design where it says otherwise, and this ticket's status are updated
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
