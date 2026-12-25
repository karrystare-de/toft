# 129: What reads a table, and which pipelines are behind

**What to build:** A lake table says which pipelines read it, and a pipeline says when its input
tables are newer than its last good run.

**Blocked by:** 108 The pipeline plugin takes its names from `toft.dispatch.named`

**Status:** ready-for-agent

**Design:** "Pipeline (`toft-pipeline`)", "What the screen review settled", "Dataset"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 7, 42.

## Acceptance criteria

- [ ] "What uses it" on a table names each pipeline whose newest revision reads or writes it,
      with the step; the same on a query's page and in the question before a rename or a delete.
- [ ] The Pipelines list says "Inputs newer: sales.orders, 09:02" and has a filter for those;
      `toft pipeline list` says it too.
- [ ] A pipeline that reads a database, an address or a file says that this is not known; one
      that never ran says so.
- [ ] It starts nothing. The list of 200 pipelines over 500 tables loads as fast as before.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `TableSide.vue` reads artifact links only; `pipeline.overview` has `reads`,
  `writes` and `last`; `dataset.facts` knows when a table was last written. The list on Today
  comes with ticket 60.
