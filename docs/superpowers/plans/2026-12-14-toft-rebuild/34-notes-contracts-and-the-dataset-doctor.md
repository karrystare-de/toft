# 34: Notes, contracts and the dataset doctor

**What to build:** A lake table can carry a note and a contract: quality rules stored with the
table and checked on every write to it, wherever the write runs, with no way around them. A
failing error-level rule refuses the write and nothing is committed; a warn-level one lets it
through with a warning. `toft dataset doctor` finds drift between lake folders, the dataset
catalog and the `lake_table` artifacts, offline in main, and repairs what it can with
`--repair`; `--deep` opens every table in a runtime.

**Blocked by:** 33 Rules, stats, check and reconcile

**Status:** done

**Design:** "Contracts", "Config, catalog and lakes", "In main", "Settled when it was built
(Task 21a)", "Settled when it was built (Task 21b)", "Doctor"

**Port from:** debox plan Task 21 (built as 21a and 21b); debox
`plugins/dataset/src/debox_dataset/{catalog,contracts,doctor,handlers}.py`,
`types/delta/tables.py` and `plugins/dataset/tests/test_contracts.py` and `test_doctor.py` at
1291f13, changed so a contract is checked in main for a write from main.

## Acceptance criteria

- [x] `toft dataset annotate TABLE "note"` and
  `toft dataset contract TABLE --rules ... | --rules-scope S --rules-file F | --clear` keep the
  note and the rules in `DatasetCatalog`, keyed by the lake's scope id and the table's folder,
  so an alias change or a scope rename keeps them; `toft dataset show` reports them. A missing
  table is `TABLE_NOT_FOUND`, a note over 4000 characters `INVALID_PARAMS`, and a relationship
  target that does not exist is refused when the contract is set.
- [x] Every write to a table with a contract (`dataset.write` from main, or a `fetch_all(to=)`
  child in a job) checks it on the table as the write would leave it (append: existing plus new
  rows; overwrite: the new rows) before committing. An error-level failure is `CONTRACT_FAILED`
  (CONFLICT) with the verdicts in the report and the version unchanged, and a duplicate already
  in the existing rows fails a `unique` rule on append; a warn-level failure is a
  `CONTRACT_WARNING`, and so is a warn-level rule that cannot run *(review)*.
- [x] A relationship rule reads the table it meant when the contract was set, by its lake's
  scope id: once that lake's alias changes or goes to another lake, or the table is dropped,
  writes are refused, and the hint says what puts it right. *(review)*
- [x] A write to a table with no contract opens no DuckDB and waits for no other write, and
  keeps its report and metrics; a checked write adds `verdicts` and the `rules`, `failed` and `warned`
  metrics.
- [x] No write, in main or in a job, commits against rules other than the ones it tested:
  setting or clearing a contract, a drop and a restore wait for the table's writes, then are
  `TABLE_BUSY`, naming the runs; a job whose contract changed between its plan and its write is
  `CONTRACT_CHANGED`; a table dropped as its write begins is `TABLE_GONE`, with nothing
  written. A writer that was killed blocks nothing. *(review)*
- [x] A second checked write waits up to a minute for the first, then gets `TABLE_BUSY`. The
  rows are read once, and the schema compared before any row is staged.
- [x] `toft dataset check TABLE` with no rules checks its contract (`RULES_REQUIRED` only when it
  has none). A dry-run parent's real child write is `DRY_RUN_CHILD_WRITES` before any runtime
  starts. A stored contract that can't be read is `CONTRACT_UNREADABLE`, so writes stay refused
  until it is set again or cleared.
- [x] `toft dataset drop` hides the note and contract (a mark that fails is an
  `ENTRY_NOT_MARKED` warning) and `toft dataset restore` brings them back; a new table under a
  dropped one's name that gets a note or contract warns `DROPPED_ENTRY_REPLACED`, naming
  `toft dataset restore <trash_id>` while that trash item exists.
- [x] `toft dataset doctor [--lake ALIAS]` reports, in main and offline, `STRAY_ENTRY`,
  `BAD_TABLE_NAME`, `LOCKS_BLOCKED`, `LAKE_FOLDER_MISSING`, `LAKE_UNREADABLE`,
  `CONTRACT_ORPHAN`, `ENTRY_TRASH_GONE`, `CONTRACT_TARGET_GONE`, `CONTRACT_UNREADABLE`,
  `ARTIFACT_TRASH_GONE`, `ALIAS_ORPHAN` and `ALIAS_ORPHAN_AMBIGUOUS`, each with a hint saying
  what the repair would do;
  a finding of a lake in the trash is listed without a repair.
- [x] `--repair` removes orphaned and trash-gone entries and trash-gone artifacts, and renames or
  archives alias orphans (a repair that fails is a `REPAIR_FAILED` warning); folders and
  contracts are never repaired, and an archived tenant refuses it with `TENANT_ARCHIVED`.
- [x] `--deep` opens each table through the hidden runtime operation `dataset.inspect_tables`
  (`BAD_TABLE` names the exception's type only). An inspect that never got a worker ends the
  deep pass with `INSPECT_SKIPPED`, and other failures are that lake's `INSPECT_FAILED`; without
  `--deep` the report counts `not_opened` and names `toft dataset doctor --deep`.
- [x] `toft doctor` runs `dataset.doctor` with no params, stays offline, and exits 5 when it
  finds anything.
- [x] The plugin's README and help text describe notes, contracts and the doctor, and the plan's
  ticket status is updated.
