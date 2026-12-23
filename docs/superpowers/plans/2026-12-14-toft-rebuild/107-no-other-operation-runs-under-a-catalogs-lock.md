# 107: No other operation runs under a catalog's lock

**What to build:** Two notebooks and the console save a pipeline each, the first of their tenant,
at the same moment, and each save succeeds, also on a slow disk. Today one of them can wait 5
seconds and fail with `CATALOG_BUSY`: `pipeline.save` takes its catalog's write lock, and then
runs `artifacts.find` and `artifacts.register` under it. Each of the two writes to catalogs of its
own and is recorded in run history, and every one of those writes is flushed to disk while the
others wait. It finds and registers its artifact first, and takes the lock only to keep the
revision.

**Blocked by:** 83 Pipeline: the runner

**Status:** done

**Design:** "Pipeline (`toft-pipeline`)" ("The artifact first, then the revision", which changes),
"Catalogs"

**Port from:** Nothing: a fault in what ticket 82 built (`SavedPipelines.save` and `_unregister`
in `plugins/pipeline/src/toft_pipeline/saved.py`).

## Acceptance criteria

- [x] A test first shows the fault without waiting on luck: processes that each make their first
      save at once, while every flush to disk takes long, and at least one ends `CATALOG_BUSY`.
      (`tests/unit/core/test_catalog.py` has such a disk: `OPENER`.) Then every save succeeds.
- [x] `pipeline.save` runs no other operation while it holds its catalog's lock. The most flushes
      under one hold are counted before and after, and are in this ticket's comments: 25 to 26
      before ticket 106, 22 since, and no more than its own few after.
- [x] Two first saves of one name at once still end with one artifact and one pipeline: the one
      that finds the name taken when it registers uses the artifact that is there.
- [x] A first save that fails, or is stopped, takes back only an artifact no other save has kept a
      revision under. Tested with another save that finds the artifact, and keeps its revision,
      between the failure and the taking back: no revision is ever left under a removed artifact.
      (Built: no save takes an artifact back at all. See the comments.)
- [x] A save whose process dies after it registered leaves an artifact with no revision, listed as
      such and completed by the next save of that name, as today.
- [x] No other operation dispatches inside `transaction()`: every module and plugin is looked
      through again, and what keeps it so (a rule of `scripts/architecture.py`, or a refusal when
      it happens) is chosen, with the reason in the comments.
- [x] The same holds for `query.save`, which registered its artifact under the query catalog's
      lock, and for `query.rename`, which renamed it there. *(added while it was built)*
- [x] `plugins/pipeline/tests/test_saved_processes.py` stays as it is and passes 50 times in a row
      while the machine is busy.
- [x] The design, the core README's "Keep a transaction short" and the pipeline README say what is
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
- **What a failed first save does with its artifact.** Each order in which saves of two names, a
  rename from one to the other and an archive can go, with a failure or a kill at any step, was
  tried in a model of the two catalogs, for 3 and for 4 calls at once. "Wrong" is a state with a
  revision under a removed artifact.

  | | States, 3 calls | Wrong | States, 4 calls | Wrong | What it needs |
  |---|---|---|---|---|---|
  | A. look under the lock, let go, remove | 28,950 | 539 | 588,307 | 23,300 | nothing new |
  | B. mark it "taken back" in the plugin's catalog first | 52,540 | 0 | 1,571,056 | 0 | a table and a migration in each plugin, and each save helps an unfinished taking back |
  | C. never take it back (built) | 15,178 | 0 | 229,549 | 0 | nothing new |

  Not modelled: a removal in the artifacts catalog that asks whether the artifact was found since
  (each finder would write there), and a lock per name held over the operations (saves of one name
  would wait for each other as before).

  C is built. An artifact with no revision has to be possible anyway, since a process can die
  there, and it is listed and completed already. What makes a save fail (a full disk, a busy or
  damaged catalog) would often make B's undo fail too. The cost: a first save that failed leaves
  its name in the list. The list says so, and so does the refusal of the save that made the name,
  with how to complete it. The README says how to drop it.
  B can still be added later: nothing C keeps is in its way.
- **What the plugins share** is `NamedArtifacts.for_save` in `toft.dispatch.named`: the artifact of
  a name, found or registered, and the hint when a first save fails. `describe` beside it changes
  the description after the save, where a failure is a warning, as the text is kept already. It
  compares with what the description is then, so of two saves at once the last description given
  wins, whichever text is the latest. A bad description is refused before anything is written, and
  now also before `ENGINE_MISMATCH` and before a name that looks like a secret. Its rule moved,
  unchanged, from the artifacts module to `toft.core.descriptions`.
- **Two renames of one query, or one pipeline, at once** both reported success once the lock was
  gone from `query.rename` (`pipeline.rename` never had one). `artifacts.rename` takes the name its
  caller found the artifact by (`expected`) and looks at it in its own write, so the second gets
  the plugin's not-found refusal. With two processes, 25 of 25 rounds end so; in the review, which
  found it, 23 of 25 had reported two successes.
- **On a slowed disk a save can end with the warning `RUN_NOT_RECORDED`:** run history is one
  catalog for all of them, and it is busy then itself. The save is kept all the same.
- **What keeps it so: a refusal when it happens** (`DISPATCH_IN_TRANSACTION`), in
  `Dispatcher._child`. A rule of `scripts/architecture.py` reads one file at a time, so it misses a
  call through another file, a base class or a callback, and the one found below is of that kind.
  The refusal costs about 0.2 microseconds a child call. It is raised, also with `check=False`. It
  knows the calling thread's transactions only. A transaction still does not nest in another of the
  same catalog object (`NESTED_TRANSACTION`, as before); in one of another catalog it does.
- **Looked through again**, by reading every `transaction()` block, and by the whole suite with a
  refusal that also wrote itself to a file, so that none a handler caught could be missed:
  of 11,316 tests it recorded the refusal's own five cases and no other. Ticket 104's kill tests
  and the toolkit plugin's (ticket 78) are among them; the integration and end-to-end tests are
  not.
  Reading had found one more, new with ticket 47: `artifacts.link` to a run asked run history
  (`runs.show`) inside the transaction that `undo` needs. It asks before it now.
- **First saves at once**, 3 processes, 0.3 s added to each flush, 3 rounds, on a busy machine;
  the old and the new code by the same script:

  | | Ended `CATALOG_BUSY` | Most flushes under the lock | Longest hold |
  |---|---|---|---|
  | `pipeline.save`, before | 4 of 9 | 20 (22 at 0.2 s) | 7.4 s |
  | `pipeline.save`, now | 0 of 9 | 2 | 0.6 s |
  | `query.save`, before | 1 of 9 | 20 | 7.9 s |
  | `query.save`, now | 0 of 9 | 2 | 0.6 s |
  | `query.rename`, before | 3 of 9 | 19 | 6.6 s |
  | `query.rename`, now | 0 of 9 | none, it takes no lock | |

  A call takes about as long as before (the slowest first save of a pipeline 13.1 s, 15.8 s
  before): it makes the same flushes, and nobody waits for them under this lock.
- `test_saved_processes.py`, unchanged: 50 runs in a row passed, all but the last few beside three
  test processes that ran the whole suite.
