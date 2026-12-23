# 87: Pipeline: `merge` writes

**What to build:** `dataset.write` gains `mode="merge"`, a Delta upsert by `keys`, so a
pipeline (or any other caller) updates matching rows and inserts new ones in one write. The
table's contract is evaluated on the merged result before anything commits, and the pipeline's
`write` step takes `mode="merge"` and `keys`.

**Blocked by:** 83 Pipeline: the runner

**Status:** done

**Design:** "Contracts", "In main", "In a runtime", "Step catalogue", "Settled when it was built
(Task 18a)"

**Port from:** debox plan Task 44; it replaces the `MERGE_NOT_YET` refusal of `dataset.write`
in debox `plugins/dataset/` at 1291f13.

## Acceptance criteria

- [x] `dataset.write(table, value, mode="merge", keys=(...))` updates the rows whose keys
      match and inserts the rest (Delta's merge: update all when matched, insert all when not),
      both in main and as a job's step.
- [x] `mode="merge"` without `keys`, or with a key column missing from either side, is
      `INVALID_PARAMS` with a hint naming `keys`; `keys` with another mode is still refused.
- [x] Duplicate keys among the new rows are `MERGE_DUPLICATE_KEYS`, naming the key columns and
      never their values, and nothing is written.
- [x] The contract is evaluated on the table as the merge would leave it (the existing rows no
      new row matches, plus the new rows) before anything commits: an error-level rule gives
      `CONTRACT_FAILED` and nothing commits, and a warn-level rule lets the write through with
      `CONTRACT_WARNING`.
- [x] A merge into a table with a contract holds the table's write lock, as every write to
      such a table does; a dry run evaluates the contract on the merged result, takes no lock
      and writes nothing.
- [x] The pipeline's `write` step takes `mode="merge"` and `keys`, and its report names the
      new Delta version.
- [x] `dataset.history` shows a merge without its predicate, which can hold values.
- [x] Both plugins' READMEs, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22: this ticket waited for ticket 86, but needs only the `write` step, which ticket 83
  builds.
- 2026-12-23: built. Null is a key like any other, unlike in SQL's merge, so the same merge twice
  changes nothing. A key the table has twice is updated twice, and the contract is tested on
  both rows. Every merge takes the write lock, contract or not, and begins again when a write
  that takes no lock, or another tool, changed the table meanwhile. deltalake holds in memory
  the rows of every file a key may be in: the numbers are in the dataset plugin's README.
- 2026-12-23, after review: an append goes through whatever another write commits while its rows
  are read, and what can't is `TABLE_CHANGED`. A merge into a damaged or an append-only table
  says what to do about the table, `TABLE_BUSY` names the run it waited for, and a stopped write
  says which version it had committed. DuckDB is opened on a thread of its own, so no Ctrl-C is
  lost there. Files that a lost merge or overwrite wrote stay in the table's folder: the README
  says how to remove them.
