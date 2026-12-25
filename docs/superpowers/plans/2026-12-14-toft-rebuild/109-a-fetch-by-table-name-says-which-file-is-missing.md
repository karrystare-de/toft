# 109: A fetch of a table by name says that its files are gone

**What to build:** `dataset.fetch_one`, `fetch_all` and `fetch_many` of a table whose data file
was removed outside toft answer `TABLE_UNREADABLE`, with how many files are missing and what to do.
Today they answer `UNEXPECTED_ERROR`, "a bug in toft or its plugin", though the same table read
with `sql=` is skipped with a warning that names it.

**Blocked by:** 87 Pipeline: merge writes

**Status:** done

**Design:** "Dataset (`toft-dataset`)"

**Port from:** Nothing: a fault in what was built.

## Acceptance criteria

- [x] A test first shows the fault: a table is written, its data file is deleted, and each of the
      three fetches with `table=` answers `TABLE_UNREADABLE`, for the latest version and for
      `@N`, from Python and from the CLI.
- [x] A file that is there but can't be read (cut short, not Parquet, locked by another program on
      Windows) has an answer of its own that says so, never `UNEXPECTED_ERROR`. No message holds
      a driver's text, which can hold a value.
- [x] A file that goes while `fetch_many`'s cursor is open ends the cursor with the same error.
- [x] Every other dataset operation that reads data files is tried on the same damaged tables
      (`check`, `show`, `write` in each mode, `annotate`, a pipeline's source), and none answers
      `UNEXPECTED_ERROR`.
- [x] A fetch of a whole table is no slower than before by more than one look at each file:
      measured on a table of 1,000 files, with the numbers in this ticket's comments.
- [x] The dataset README and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, seen on main 4c2b25d0: `FileNotFoundError in dataset.fetch_all` for all three. With
  `sql=` the table is skipped (`TABLE_SKIPPED`). `refuse_missing_files` in
  `plugins/dataset/src/toft_dataset/types/delta/tables.py` already gives the right answer; the
  fetches by name don't call it.
- 2026-12-23, measured on a table of 1,000 files of 1,000 rows, on Windows, on a computer other
  work was using. The look alone (`refuse_lost_files`) takes 45 to 50 ms (30 at best). Each fetch
  with and without it, taking turns in one process, in rounds of 25, 25 and 40 pairs:

  | | Median difference of a pair, each round | Median without and with, last round |
  |---|---|---|
  | `fetch_one` | 23, 28 and 51 ms | 861 and 872 ms |
  | `fetch_all` | -13, 56 and 67 ms | 1,525 and 1,581 ms |
  | `fetch_many` | (not in the first) 6 and 55 ms | 1,731 and 1,786 ms |

  So a fetch costs about the one look at each file more, and nothing else that shows: the fastest
  `fetch_all` of the last round took 1,000 ms without it and 997 ms with it.
- 2026-12-23, measured again after the review, which made the look tell links too and added one at
  the log. On the same computer, medians of two runs: 43 and 47 ms for 1,000 files in one folder,
  53 and 56 ms for 1,000 files in 1,000 partition folders. For a log of 5,000 entries 25 and 30 ms
  without checkpoints and 14 and 17 ms with them, where deltalake's own opening takes 4,100 to
  5,200 ms and 61 to 74 ms. The fetches as a whole were not measured again.
- 2026-12-23, a limit that stays: deltalake's merge takes a path like `order:id=1/part-0.parquet`
  for a URL. So a merge into a table partitioned by a column with a `:` in its name is
  `TABLE_NOT_WRITTEN` and says why. Reading, appending and overwriting work.
- 2026-12-23, for a later ticket, not fixed here. `dataset.drop` of a table whose `_delta_log` is
  locked or may not be listed is `TABLE_UNREADABLE` now, with the words of a read. The same for a
  partition's folder in it is still `UNEXPECTED_ERROR` (`PermissionError in storage.trash`): the
  fault is storage's `tree_size`, which measures what is moved, so any folder in a scope has it.
  To see it on Windows, with a table in the lake `work/sales` that is partitioned by `p`: `icacls
  <the lake's folder>\t\p=1 /deny "*S-1-1-0:(RD)"`, then `toft dataset drop sales.t --dry-run`,
  then `icacls <the same folder> /remove:d "*S-1-1-0"`.
  2026-12-25: mended. `storage.trash` refuses such a folder with `FOLDER_UNREADABLE`, and
  `dataset.drop` passes that on.
- 2026-12-23, for a later ticket, seen once by a reviewer: `fetch_one` of a table that was being
  dropped answered `PATH_OUTSIDE_SCOPE` ("leads out of it through a link"). It is from
  `toft.core.scoped_paths`, which takes a folder that goes between two looks for a link. It should
  be `TABLE_NOT_FOUND` or `TABLE_GONE`.
