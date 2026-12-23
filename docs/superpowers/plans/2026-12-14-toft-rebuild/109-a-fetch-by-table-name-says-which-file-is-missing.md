# 109: A fetch of a table by name says that its files are gone

**What to build:** `dataset.fetch_one`, `fetch_all` and `fetch_many` of a table whose data file
was removed outside toft answer `TABLE_UNREADABLE`, with how many files are missing and what to do.
Today they answer `UNEXPECTED_ERROR`, "a bug in toft or its plugin", though the same table read
with `sql=` is skipped with a warning that names it.

**Blocked by:** 87 Pipeline: merge writes

**Status:** ready-for-agent

**Design:** "Dataset (`toft-dataset`)"

**Port from:** Nothing: a fault in what was built.

## Acceptance criteria

- [ ] A test first shows the fault: a table is written, its data file is deleted, and each of the
      three fetches with `table=` answers `TABLE_UNREADABLE`, for the latest version and for
      `@N`, from Python and from the CLI.
- [ ] A file that is there but can't be read (cut short, not Parquet, locked by another program on
      Windows) has an answer of its own that says so, never `UNEXPECTED_ERROR`. No message holds
      a driver's text, which can hold a value.
- [ ] A file that goes while `fetch_many`'s cursor is open ends the cursor with the same error.
- [ ] Every other dataset operation that reads data files is tried on the same damaged tables
      (`check`, `show`, `write` in each mode, `annotate`, a pipeline's source), and none answers
      `UNEXPECTED_ERROR`.
- [ ] A fetch of a whole table is no slower than before by more than one look at each file:
      measured on a table of 1,000 files, with the numbers in this ticket's comments.
- [ ] The dataset README and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, seen on main 4c2b25d0: `FileNotFoundError in dataset.fetch_all` for all three. With
  `sql=` the table is skipped (`TABLE_SKIPPED`). `refuse_missing_files` in
  `plugins/dataset/src/toft_dataset/types/delta/tables.py` already gives the right answer; the
  fetches by name don't call it.
