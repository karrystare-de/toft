# 87: Pipeline: `merge` writes

**What to build:** `dataset.write` gains `mode="merge"`, a Delta upsert by `keys`, so a
pipeline (or any other caller) updates matching rows and inserts new ones in one write. The
table's contract is evaluated on the merged result before anything commits, and the pipeline's
`write` step takes `mode="merge"` and `keys`.

**Blocked by:** 83 Pipeline: the runner

**Status:** ready-for-agent

**Design:** "Contracts", "In main", "In a runtime", "Step catalogue", "Settled when it was built
(Task 18a)"

**Port from:** debox plan Task 44; it replaces the `MERGE_NOT_YET` refusal of `dataset.write`
in debox `plugins/dataset/` at 1291f13.

## Acceptance criteria

- [ ] `dataset.write(table, value, mode="merge", keys=(...))` updates the rows whose keys
      match and inserts the rest (Delta's merge: update all when matched, insert all when not),
      both in main and as a job's step.
- [ ] `mode="merge"` without `keys`, or with a key column missing from either side, is
      `INVALID_PARAMS` with a hint naming `keys`; `keys` with another mode is still refused.
- [ ] Duplicate keys among the new rows are `MERGE_DUPLICATE_KEYS`, naming the key columns and
      never their values, and nothing is written.
- [ ] The contract is evaluated on the table as the merge would leave it (the existing rows no
      new row matches, plus the new rows) before anything commits: an error-level rule gives
      `CONTRACT_FAILED` and nothing commits, and a warn-level rule lets the write through with
      `CONTRACT_WARNING`.
- [ ] A merge into a table with a contract holds the table's write lock, as every write to
      such a table does; a dry run evaluates the contract on the merged result, takes no lock
      and writes nothing.
- [ ] The pipeline's `write` step takes `mode="merge"` and `keys`, and its report names the
      new Delta version.
- [ ] `dataset.history` shows a merge without its predicate, which can hold values.
- [ ] Both plugins' READMEs, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22: this ticket waited for ticket 86, but needs only the `write` step, which ticket 83
  builds.
