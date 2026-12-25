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
    version. A later commit than the start of that run is told as newer; without one it is "Not
    known: what the last run read of sales.orders", until the pipeline ran once more.
  - What the run wrote itself is not newer. A read of `@3` is newer only when 3 is another version.
  - Nothing is called up to date. The best a pipeline gets is "No input is newer", and only when
    every input is known. Databases, addresses, files, lookups, a damaged table, a dropped one and
    a value that was given to the run are "Not known", and are told beside a newer table too.
  - "Its last good run was of revision 1" when the latest is another. A pipeline that reads what
    another one writes says "Run first", and names that one, while that one has to run itself: an
    input of it is newer, its latest revision has not run well, or its last run did not end well.
    One that nobody ever ran is a draft, and is not named.
  - A table is used through a contract too: a write is refused when its contract looks at a table
    that is gone. The page of that table and the question before its drop name the contract and
    the pipelines that write there, and such a pipeline's own line says "Not known: the contract
    of sales.facts, which can't be tested" once the table is gone.
  - The filter shows what is known to be newer, and says how many it leaves out as not known.
  - A tenant's list says of personal's pipelines that personal has the answer.
  - A table has no rename of its own, but its lake has: a new alias (`storage.mark`) renames all of
    them for a pipeline, and the trash (`storage.trash`) takes all of them away. A query has no
    delete. So the questions are those of `dataset.drop`, `storage.trash`, `storage.mark` and
    `query.rename`, on the server, and of a query's Archive and Supersede on its artifact's page.
  - 200 pipelines over 500 tables, in turns with the code before it, medians of ten: the page's
    list takes 0.66 s at first, as before, and then 0.48 s for 0.67 s. The command line's does not
    keep its speed: `pipeline.list` takes 0.38 s for 0.04 s in an open session, and `toft pipeline
    list` 3.9 s for 3.4 s as it is typed, which is the look at 401 logs and at each step's args.
    With `--no-inputs` it takes as long as before.
