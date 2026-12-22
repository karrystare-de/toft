# 107: No other operation runs under a catalog's lock

**What to build:** Two notebooks and the console save a pipeline each, the first of their tenant,
at the same moment, and each save succeeds, also on a slow disk. Today one of them can wait 5
seconds and fail with `CATALOG_BUSY`: `pipeline.save` takes its catalog's write lock, and then
runs `artifacts.find` and `artifacts.register` under it. Each of the two writes to catalogs of its
own and is recorded in run history, and every one of those writes is flushed to disk while the
others wait. It finds and registers its artifact first, and takes the lock only to keep the
revision.

**Blocked by:** 83 Pipeline: the runner

**Status:** ready-for-agent

**Design:** "Pipeline (`toft-pipeline`)" ("The artifact first, then the revision", which changes),
"Catalogs"

**Port from:** Nothing: a fault in what ticket 82 built (`SavedPipelines.save` and `_unregister`
in `plugins/pipeline/src/toft_pipeline/saved.py`).

## Acceptance criteria

- [ ] A test first shows the fault without waiting on luck: processes that each make their first
      save at once, while every flush to disk takes long, and at least one ends `CATALOG_BUSY`.
      (`tests/unit/core/test_catalog.py` has such a disk: `OPENER`.) Then every save succeeds.
- [ ] `pipeline.save` runs no other operation while it holds its catalog's lock. The most flushes
      under one hold are counted before and after, and are in this ticket's comments: 25 to 26
      before ticket 106, 22 since, and no more than its own few after.
- [ ] Two first saves of one name at once still end with one artifact and one pipeline: the one
      that finds the name taken when it registers uses the artifact that is there.
- [ ] A first save that fails, or is stopped, takes back only an artifact no other save has kept a
      revision under. Tested with another save that finds the artifact, and keeps its revision,
      between the failure and the taking back: no revision is ever left under a removed artifact.
- [ ] A save whose process dies after it registered leaves an artifact with no revision, listed as
      such and completed by the next save of that name, as today.
- [ ] No other operation dispatches inside `transaction()`: every module and plugin is looked
      through again, and what keeps it so (a rule of `scripts/architecture.py`, or a refusal when
      it happens) is chosen, with the reason in the comments.
- [ ] `plugins/pipeline/tests/test_saved_processes.py` stays as it is and passes 50 times in a row
      while the machine is busy.
- [ ] The design, the core README's "Keep a transaction short" and the pipeline README say what is
      built, and this ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 106 and its review. First saves at once, 3 processes with 2 saves each
  in every round, by what is added to each flush. "Before" is main before ticket 106, "now" is
  with it; the last row has 6 processes.

  | | Added | Ended `CATALOG_BUSY` | Most flushes under the lock | Longest hold |
  |---|---|---|---|---|
  | before | 0.3 s | 9 of 24 | 25 | 11.7 s |
  | now | 0.1 s | 0 of 24 | 22 | 4.9 s |
  | now | 0.2 s | 3 of 24 | 22 | 6.6 s |
  | now | 0.3 s | 4 of 24 | 19 | 8.7 s |
  | now, 6 processes | 0.1 s | 3 of 48 | 14 | 2.1 s |

  Of the 22, run history's are 15, `artifacts.sqlite`'s 5 (one is making it) and pipeline's own 2.
- A trial that found and registered before taking the lock held it for 3 flushes: no save of 24
  failed at 0.3 s, and the longest wait was 0.5 s. It took no failed save's artifact back, so the
  fourth criterion is still to solve: a first save that fails must not remove the artifact another
  one has just found.
- `test_saved_processes.py` failed 1 round of 50 with ticket 106 (`CATALOG_BUSY` on
  `pipeline.sqlite` in a first save), on a busy machine and with no flush made slower.
- `pipeline.save` is the only operation found that dispatches inside `transaction()` (2026-12-23),
  by a search that follows calls within one file, not into another.
