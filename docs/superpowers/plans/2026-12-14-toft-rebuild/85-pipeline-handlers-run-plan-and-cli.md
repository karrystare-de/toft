# 85: Pipeline: handlers, run plan and CLI

**What to build:** Pipelines become operations (`pipeline.save`, `load`, `list`, `show`, `diff`
and `run`) from the CLI (`toft pipeline run NAME [--var k=v] [--dry-run [--rows N]]`),
notebooks and the console. `pipeline.run` plans the whole document before it starts, so a run
can reach nothing its document does not name, and each real run records itself once in the
run index as it ends. Its screen is ticket 102.

**Blocked by:** 28 Runtime maintenance, explain and Doctor, 73 The lookups plugin, 84 Pipeline:
builder API and direct functions

**Status:** ready-for-agent

**Design:** "Running a pipeline: `pipeline.run`", "Config, operations and artifacts",
"Execution", "What a pipeline is", "Personal, tenant and global"

**Port from:** debox plan Task 41, changed by the design: `record_run` prunes nothing, because
a failed run keeps nothing.

## Acceptance criteria

- [ ] In main: `pipeline.save` (S1, `document`) validates and saves; `pipeline.load(name,
      rev=None)`, `list`, `show(name)` and `diff(name, a, b)` are S0, and `show` renders the
      step graph as text.
- [ ] `pipeline.rename(name, to)` (S1), and `toft pipeline rename NAME TO`, give a pipeline
      another name in the artifacts catalog, its revisions and runs as they were. A name
      another active pipeline has is `ARTIFACT_EXISTS`, and one of personal's from a tenant
      `PERSONAL_READ_ONLY`.
- [ ] `pipeline.run(name=None, rev=None, vars={}, dry_run=False, document=None, rows=None)`
      (S1) takes exactly one of `name` and `document`. `document` without `dry_run=True` is
      `INVALID_PARAMS` with the hint `p.save()`, and so is `rows`; a dry run stays S1, so an
      archived tenant refuses it with `TENANT_ARCHIVED`.
- [ ] Its plan walks the document: each step's children and answers (`child
      dataset.fetch_all` and `dataset.write`, `ask lookups.get` for lookups in expressions),
      the run's temp scope, and the bookkeeping (`defer pipeline.record_run`, `defer
      artifacts.link(type=produced_by)`). `runtimes.explain` lists them, and anything the
      document doesn't name is `NOT_GRANTED`.
- [ ] `pipeline.record_run` (hidden, child-only) writes the run index once per real run as it
      ends, failed or not, so a run that fails at its first step is still recorded, and each
      lake table a run writes gets a `produced_by` link to the run; a dry run defers nothing
      and records nothing.
- [ ] The CLI: `toft pipeline list|show NAME|diff NAME A B|run NAME [--var k=v] [--rev N]
      [--dry-run [--rows N]]`. `--var` values are read as JSON when valid, else as text, and a
      list only for a variable declared as a list; `--dry-run --rows 2` reads 2 rows from each
      source; `toft pipeline run @last` works, names complete, and an unknown pipeline is
      `PIPELINE_NOT_FOUND` with close names.
- [ ] A pipeline saved in one session reruns from a fresh session with only toft, its lakes,
      profiles and saved queries; a run with `--var since=SECRET123` leaves that value in no
      stored run, error or log.
- [ ] A dry run of a draft that was never saved runs every step, writes nothing and saves no
      revision.
- [ ] From a tenant session, personal's pipelines show read-only with the `personal:` prefix,
      and running one directly is refused with a hint to take a copy into the tenant first.
- [ ] The plugin's README (below the notes markers: the three forms and the dry run), the help
      text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22: the Pipelines screen (screen 22) is now ticket 102, so the pipeline tickets after
  this one do not wait for the mockups.
- 2026-12-22, from ticket 82's review:
  - **Personal pipelines.** `SavedPipelines.load("personal:x")` answers any caller, so it does
    not enforce the owner's rule that a tenant's runs use only its own. `pipeline.run`'s plan
    does: one of personal's is `PERSONAL_NOT_COPIED`, as in lookups. Until ticket 98 makes
    `toft use`, its hint says to load it, change its `name` and save it here.
  - **Run history.** Mark `pipeline.save`'s `document` as unrecorded. Keep `id`, `rev` and
    `sha256` of a run (a name can move to another pipeline, and an id can't), and of a diff
    only how many changes there are: the changes hold what the args do.
  - **The operations.** Ticket 82 tests `SavedPipelines` through stand-ins,
    `plugins/pipeline/tests/operations.py`. This ticket replaces them with the real ones,
    there and in the tests of tickets 83 and 84.
- 2026-12-23, from ticket 83's review:
  - **What run history keeps.** The report's `steps` and `writes` hold no row, no variable's
    value and no rule's own text; `samples` and `verdicts` do. Keep the first two and never the
    others. Run history itself keeps only numbers, yes/no and short text of a report
    (`history_keys`), so naming the two lists there keeps nothing: put them in the run index, or
    let history keep a list. Screen 22 (ticket 102) shows a past run from them.
  - **`rows` below 1** is refused by the first source, in words about its `max_rows`. Refuse it
    before the run starts, as `INVALID_PARAMS` about `rows`.
  - **The plan's children.** `toft_pipeline.ops.child_call` makes the whole call of a source or
    a write step, for the run. Plan with it too: a child with one param more or less is
    `NOT_GRANTED`.
  - **The document's `runtime`** is ignored by the runner. This ticket acts on it, or refuses it
    until something does.
  - **`allow_classification`.** The design promises `p.run(allow_classification=...)`
    ("Classification, sources and limits"), and its signature of `pipeline.run` has no such
    param. Settle which holds. If the param comes, the hint of `CLASSIFICATION_BLOCKED` in a run
    (`toft_pipeline.report`) names it: it says now that a lake of that level is the way.
