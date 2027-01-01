# 159: A query's rows into a lake table

**What to build:** A statement over the lakes, saved or not, writes its rows into a lake table, batch by batch, as one version.

**Blocked by:** 158 A saved query over lake tables

**Status:** ready-for-agent

**Design:** "Its rows into a lake table" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `dataset.write_query(sql=…, table=…, mode=…)` with `replace`, `append` and `new`, in main or a runtime as `dataset.fetch` has it, with a dry run that says the columns and the table it would change.
- [ ] 5 million rows are written within the memory limit that lake queries have, and Ctrl-C leaves the table at its old version.
- [ ] The contract is tested as for every write. A table that is read and replaced in one reads its version from before.
- [ ] The classification is the strictest of what was read; lowering it needs its own operation, as now.
- [ ] The run has the tables and versions it read, so lineage shows them. Undo is the table's own: the version before.
- [ ] In a terminal `toft dataset write-query`; the form on a page comes with 171, and there says that what happens every day is a pipeline.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
