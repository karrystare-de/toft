# 129: What reads a table, and which pipelines are behind

**What to build:** A lake table says which pipelines read it, and a pipeline says when its input
tables are newer than its last good run.

**Blocked by:** 108 The pipeline plugin takes its names from `toft.dispatch.named`

**Status:** done

**Design:** "Pipeline (`toft-pipeline`)", "What the screen review settled", "Dataset"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 7, 42.

## Acceptance criteria

- [x] "What uses it" on a table names each pipeline whose newest revision reads or writes it,
      with the step; the same on a query's page and in the question before a rename or a delete.
- [x] The Pipelines list says "Inputs newer: sales.orders, 09:02" and has a filter for those;
      `toft pipeline list` says it too.
- [x] A pipeline that reads a database, an address or a file says that this is not known; one
      that never ran says so.
- [x] It starts nothing. The list of 200 pipelines over 500 tables loads as fast as before.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `TableSide.vue` reads artifact links only; `pipeline.overview` has `reads`,
  `writes` and `last`; `dataset.facts` knows when a table was last written. The list on Today
  comes with ticket 60.
- 2026-12-26, built. The calls:
  - The latest revision counts, as a run by name runs that one; an archived pipeline is left out.
    A pipeline or a step that can't be read "may use" the table, and is named as that.
  - Newer goes by version, not by the clock: each step of a run keeps which version of its table
    it read, and what is there now is compared with that, for the last run that ended well. So a
    dry run, a failed run and a wrong clock change nothing. A run of an older toft kept no
    version: there the table's last commit is compared with the start of the run.
  - What the run wrote itself is not newer. A read of `@3` is newer only when 3 is another version.
  - Nothing is called up to date. The best a pipeline gets is "No input is newer", and only when
    every input is known. Databases, addresses, files, lookups, a damaged table, a dropped one and
    a value that was given to the run are "Not known", and are told beside a newer table too.
  - A new revision that has not run says so. A pipeline that reads what another one writes says
    "Run first", and names that one, while that one has to run itself.
  - The filter shows what is known to be newer, and says how many it leaves out as not known.
  - A tenant's list says of personal's pipelines that personal has the answer.
  - A table has no rename and a query no delete. The questions are those of `dataset.drop` and
    `query.rename`, on the server, and of a query's Archive and Supersede on its artifact's page.
  - 200 pipelines over 500 tables: the page's answer took 500 to 624 ms and takes 275 to 323 ms;
    `toft pipeline list` took 2.65 s and takes 2.47 s as it is typed. In a session that is open
    `pipeline.list` took 30 ms and takes 258 ms; `inputs=False` is as fast as it was.
