# 33: Rules, stats, check and reconcile

**What to build:** Lake tables get the owner's management reports.
`toft dataset stats TABLE` summarizes every column; `toft dataset check TABLE --rules ...` runs
quality rules (inline JSON, or a TOML file in a scope) and returns each rule's verdict with
violating sample rows; `toft dataset reconcile LEFT RIGHT --keys id` compares two tables, or
two versions of one. The rule engine and the expression language live in `toft.core` with no
driver, so the pipeline's `check` step can use the same rules later.

**Blocked by:** 31 Lake tables, read and written in main

**Status:** ready-for-agent

**Design:** "Stats, check and reconcile", "Quality rules", "`toft.core`" (`toft.core.dsl`,
`toft.core.rules`), "Settled when it was built (Task 20a)", "Settled when it was built (Task
20b)", "Settled when it was built (Task 20c)"

**Port from:** debox plan Task 20 (built as 20a, 20b and 20c; its `dataset.profile` is
`dataset.stats`); debox `src/debox/core/{dsl,rules,ages}.py`,
`plugins/dataset/src/debox_dataset/quality.py`, `types/duckdb/` and
`plugins/dataset/tests/test_quality.py`, `test_reconcile.py`, `tests/unit/core/test_dsl.py` and
`test_rules.py` at 1291f13.

## Acceptance criteria

- [ ] The ten rule types (`not_null`, `unique`, `accepted_values`, `range`, `relationship`,
  `freshness`, `sql`, `row_count`, `columns`, `expect`), each with `level` `error` (the default)
  or `warn`, load from inline JSON or `[[rules]]` TOML. A bad rule is `INVALID_RULES` naming it,
  a TOML error names the file and the line, and a bad `expect` expression is
  `EXPRESSION_INVALID` with the allowed functions or the close column names.
- [ ] `toft.core.rules` and `toft.core.dsl` import no driver, and the same rules compile to the
  same SQL for a lake table's view and a pipeline step's view, apart from the view name;
  `freshness` takes ages in seconds too (`90s`).
- [ ] `toft dataset stats TABLE[@N]` reports each column's type, nulls, distinct count, minimum
  and maximum over every row.
- [ ] `toft dataset check TABLE --rules '[...]'` (or `--rules-scope S --rules-file F`) returns a
  verdict per rule with up to `sample_rows` violating rows. A failed error-level rule is
  returned, not raised: FAILED with `RULE_FAILED` naming rule labels and counts only, the
  verdicts kept in the report, printed by the CLI, which exits 1. A failed warn-level rule is a
  `RULE_WARNING` and the call succeeds.
- [ ] Inline rules and a file together are `INVALID_PARAMS`, one half of the file pair alone is
  `INVALID_PARAMS` naming the other, and neither is `RULES_REQUIRED`. Inline rules are validated
  while planning, so a bad rule starts no runtime; the hidden main-side `dataset.read_rules`
  reads a file and refuses one over 1 MiB (`RULES_TOO_LARGE`) or missing or not UTF-8
  (`RULES_UNREADABLE`).
- [ ] A `sql` rule sees only the table (as `data`) and its relationship targets, through the
  same sandbox and single-`SELECT` test (`INVALID_RULES`); a check's classification is the
  strictest of the table's lake and its targets' lakes.
- [ ] `toft dataset reconcile sales.orders@3 sales.orders --keys id` reports `matched`,
  `summary`, `duplicate_keys`, `mismatches` and, with `--group-by` and `--measures`, exact group
  sums. Any difference, duplicate keys included, is returned as `TABLES_DIFFER` (CONFLICT), whose
  message holds numbers only.
- [ ] Reconcile refuses empty `keys`, `group_by` without `measures` and a non-finite or negative
  `float_tolerance` with `INVALID_PARAMS` while planning, and a missing column with
  `UNKNOWN_COLUMNS` and a close name; an `exclude` name that is no column is an
  `EXCLUDE_NOT_FOUND` warning; a failed comparison is `SQL_ERROR` naming the type only, hint
  naming `exclude`.
- [ ] Samples are JSON-safe (decimals as text, dates as ISO text, bytes as hex) and no message
  quotes a value. From Python, a failed check raises an error whose
  `.result.report["verdicts"]` holds the verdicts, and the facade returns rows over them.
- [ ] The plugin's README and help text describe the rules, `stats`, `check` and `reconcile`, and
  the plan's ticket status is updated.

## Comments

- 2026-12-21, from ticket 31's review: `DatasetConfig.sample_rows` is not there yet. Ticket 31
  removed it, since nothing used it. Add it here with the check (default 20, 0 to 1000,
  `INVALID_CONFIG` outside), with its test in `plugins/dataset/tests/`.
