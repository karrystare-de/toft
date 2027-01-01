# 159: A query's rows into a lake table

**What to build:** A statement over the lakes, saved or not, writes its rows into a lake table, batch by batch, as one version.

**Blocked by:** 158 A saved query over lake tables

**Status:** done

**Design:** "Its rows into a lake table" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [x] `dataset.write_query(sql=…, table=…, mode=…)` with `replace`, `append` and `new`, in main or a runtime as `dataset.fetch` has it, with a dry run that says the columns and the table it would change.
- [x] 5 million rows are written within the memory limit that lake queries have, and Ctrl-C leaves the table at its old version.
- [x] The contract is tested as for every write. A table that is read and replaced in one reads its version from before.
- [x] The classification is the strictest of what was read; lowering it needs its own operation, as now.
- [x] The run has the tables and versions it read, so lineage shows them. Undo is the table's own: the version before.
- [x] In a terminal `toft dataset write-query`; the form on a page comes with 171, and there says that what happens every day is a pipeline.
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- 2027-01-02, the memory of 5 million rows, at its highest, in a process of its own (Windows, 16 cores): a narrow table
  (4 columns) 0.4 GB when the query makes the rows itself, 0.6 GB copied from another table, 0.7 GB replaced with its own
  rows; a wide one (60 columns) 0.9 GB, 2.2 GB and 2.2 GB. Lake queries in main have no limit of their own yet (ticket
  173). With that one's 2 GiB and 4 threads set by hand, the process that copied the wide table held 1.8 GB.
- 2027-01-02, for ticket 173: DuckDB does not count what Arrow reads ahead for it. A scan of wide columns whose rows are
  handed on reads less ahead now (`tables.to_filter`'s `few_ahead`), but may still hold some 1 GiB besides the limit; a sum
  or a sort of 60 columns held 1.2 GB, as before.
- 2027-01-02, for ticket 171: the form calls `dataset.write_query(table, mode, sql | saved_query, rev, binds, today)`, first
  with `dry_run=True`: the report has `columns`, `would` (a sentence), `version_before`, `level` and `strictest_lake`.
  Without `mode` it is refused. `TABLE_CHANGED` means that the table changed since the call began: ask again. Scratch's
  button after `READ_ONLY_SQL` on the lakes opens the form of `dataset.write`, which takes no query: this is the one it means.
