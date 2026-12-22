# 103: Pipeline: sources

**What to build:** The steps that bring data in: `source` through `db.fetch_all`, `api` through
`httpapi.fetch_all` and `file` through `files.fetch_all`. Saved queries are pinned to their
revision when the pipeline is saved, so a changed query never changes a rerun. A pipeline with
a source step runs as one job; one without still runs in main.

**Blocked by:** 36 Showing, writing and packing files, 71 db: `fetch_*` and `download`, 72 The query
plugin, 74 The httpapi plugin, 85 Pipeline: handlers, run plan and CLI

**Status:** ready-for-agent

**Design:** "Step catalogue", "The pipeline document", "Locality (decided by the owner)",
"Classification, sources and limits", "Running a pipeline: `pipeline.run`"

**Port from:** debox plan Task 42.

## Acceptance criteria

- [ ] Sources: `file(scope, path, format)` plans `child files.fetch_all` with `path` split into
      `dir` and `name`, so a path that leaves its scope is refused (`PATH_OUTSIDE_SCOPE`);
      `source(profile, query | saved_query, binds)` plans the profile and `child
      db.fetch_all`; `api(profile, ...)` plans the profile and `child httpapi.fetch_all`.
      Binds are saved constants or scalar `p.run` overrides only.
- [ ] `pipeline.save` pins each saved query: a child `query.show(name)` gives its current
      revision, stored in the step as `saved_query` and `rev`, and the plan reads the SQL with
      `ask query.text(name, rev=<pinned rev>)`. A query changed after the save doesn't change
      the rerun; a draft's dry run reads the current revision.
- [ ] A pinned revision that is gone fails the plan with `QUERY_NOT_FOUND`; the hint names the
      pipeline, the step and the revision, and says to save the pipeline again.
- [ ] A truncated source fails the run with `SOURCE_TRUNCATED` unless its step sets
      `max_rows`; a dry run's own sampling cap is exempt.
- [ ] A pipeline with a `source`, `api` or `file` step is planned as one runtime call (one
      job, one ticket, its writes planned children in the same runtime); one without such a
      step still runs in main.
- [ ] The plugin's README lists the sources with an example each, and this ticket's status in
      the plan is updated.

## Comments

- 2026-12-22: split from ticket 86, which keeps the steps that reshape rows.
  The criteria moved here as they were.
- 2026-12-22, from ticket 82's review: an option block's own keys are not validated when a
  pipeline is saved. An arg typed `CsvOptions | dict` takes `csv: {"delimeter": ";"}` without
  a word, and the misspelt key shows only when it runs, or never. This ticket's ops validate
  the block when the pipeline is saved, naming the close key; a test saves one.
