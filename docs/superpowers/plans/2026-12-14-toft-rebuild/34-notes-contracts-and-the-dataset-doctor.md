# 34: Notes, contracts and the dataset doctor

**What to build:** A lake table can carry a note and a contract: quality rules stored with the
table and checked on every write to it, wherever the write runs, with no way around them. A
failing error-level rule refuses the write and nothing is committed; a warn-level one lets it
through with a warning. `toft dataset doctor` finds drift between lake folders, the dataset
catalog and the `lake_table` artifacts, offline in main, and repairs what it can with
`--repair`; `--deep` opens every table in a runtime.

**Blocked by:** 33 Rules, stats, check and reconcile

**Status:** ready-for-agent

**Design:** "Contracts", "Config, catalog and lakes", "In main", "Settled when it was built
(Task 21a)", "Settled when it was built (Task 21b)", "Doctor"

**Port from:** debox plan Task 21 (built as 21a and 21b); debox
`plugins/dataset/src/debox_dataset/{catalog,contracts,doctor,handlers}.py`,
`types/delta/tables.py` and `plugins/dataset/tests/test_contracts.py` and `test_doctor.py` at
1291f13, changed so a contract is checked in main for a write from main.

## Acceptance criteria

- [ ] `toft dataset annotate TABLE "note"` and
  `toft dataset contract TABLE --rules ... | --rules-scope S --rules-file F | --clear` keep the
  note and the rules in `DatasetCatalog`, keyed by the lake's scope id and the table's folder,
  so an alias change or a scope rename keeps them; `toft dataset show` reports them. A missing
  table is `TABLE_NOT_FOUND`, a note over 4000 characters `INVALID_PARAMS`, and a relationship
  target that does not exist is refused when the contract is set.
- [ ] Every write to a table with a contract (`dataset.write` from main, or a `fetch_all(to=)`
  child in a job) checks it on the table as the write would leave it (append: existing plus new
  rows; overwrite: the new rows) before committing. An error-level failure is `CONTRACT_FAILED`
  (CONFLICT) with the verdicts in the report and the version unchanged, and a duplicate already
  in the existing rows fails a `unique` rule on append; a warn-level failure is a
  `CONTRACT_WARNING`.
- [ ] A write to a table with no contract opens no DuckDB and takes no lock, and keeps its
  report and metrics; a checked write adds `verdicts` and the `rules`, `failed` and `warned`
  metrics.
- [ ] A checked write holds the table's `_toft_write.lock`, and a second writer waits up to a
  minute, then gets `TABLE_BUSY`; a table dropped while its checked write runs is `TABLE_GONE`,
  with nothing written. The rows are read once, and the schema compared before any row is
  staged.
- [ ] `toft dataset check TABLE` with no rules checks its contract (`RULES_REQUIRED` only when it
  has none). A dry-run parent's real child write is `DRY_RUN_CHILD_WRITES` before any runtime
  starts. A stored contract that can't be read is `CONTRACT_UNREADABLE`, so writes stay refused
  until it is set again or cleared.
- [ ] `toft dataset drop` hides the note and contract (a mark that fails is an
  `ENTRY_NOT_MARKED` warning) and `toft dataset restore` brings them back; a new table under a
  dropped one's name that gets a note or contract warns `DROPPED_ENTRY_REPLACED`, naming
  `toft dataset restore <trash_id>` while that trash item exists.
- [ ] `toft dataset doctor [--lake ALIAS]` reports, in main and offline, `STRAY_ENTRY`,
  `BAD_TABLE_NAME`, `LAKE_FOLDER_MISSING`, `LAKE_UNREADABLE`, `CONTRACT_ORPHAN`,
  `ENTRY_TRASH_GONE`, `CONTRACT_TARGET_GONE`, `CONTRACT_UNREADABLE`, `ARTIFACT_TRASH_GONE`,
  `ALIAS_ORPHAN` and `ALIAS_ORPHAN_AMBIGUOUS`, each with a hint saying what the repair would do;
  a finding of a lake in the trash is listed without a repair.
- [ ] `--repair` removes orphaned and trash-gone entries and trash-gone artifacts, and renames or
  archives alias orphans (a repair that fails is a `REPAIR_FAILED` warning); folders and
  contracts are never repaired, and an archived tenant refuses it with `TENANT_ARCHIVED`.
- [ ] `--deep` opens each table through the hidden runtime operation `dataset.inspect_tables`
  (`BAD_TABLE` names the exception's type only). An inspect that never got a worker ends the
  deep pass with `INSPECT_SKIPPED`, and other failures are that lake's `INSPECT_FAILED`; without
  `--deep` the report counts `not_opened` and names `toft dataset doctor --deep`.
- [ ] `toft doctor` runs `dataset.doctor` with no params, stays offline, and exits 5 when it
  finds anything.
- [ ] The plugin's README and help text describe notes, contracts and the doctor, and the plan's
  ticket status is updated.
