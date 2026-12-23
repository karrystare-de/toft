# 85: Pipeline: handlers, run plan and CLI

**What to build:** Pipelines become operations (`pipeline.save`, `load`, `list`, `show`, `diff`
and `run`) from the CLI (`toft pipeline run NAME [--var k=v] [--dry-run [--rows N]]`),
notebooks and the console. `pipeline.run` plans the whole document before it starts, so a run
can reach nothing its document does not name, and each real run records itself once in the
run index as it ends. Its screen is ticket 102.

**Blocked by:** 28 Runtime maintenance, explain and Doctor, 73 The lookups plugin, 84 Pipeline:
builder API and direct functions

**Status:** claimed

**Design:** "Running a pipeline: `pipeline.run`", "Config, operations and artifacts",
"Execution", "What a pipeline is", "Personal, tenant and global"

**Port from:** debox plan Task 41, changed by the design: `record_run` prunes nothing, because
a failed run keeps nothing.

## Acceptance criteria

- [x] In main: `pipeline.save` (S1, `document`) validates and saves; `pipeline.load(name,
      rev=None)`, `list`, `show(name)` and `diff(name, a, b)` are S0, and `show` renders the
      step graph as text.
- [x] `pipeline.rename(name, to)` (S1), and `toft pipeline rename NAME TO`, give a pipeline
      another name in the artifacts catalog, its revisions and runs as they were. A name
      another active pipeline has is `ARTIFACT_EXISTS`, and one of personal's from a tenant
      `PERSONAL_READ_ONLY`.
- [x] `pipeline.run(name=None, rev=None, vars={}, dry_run=False, document=None, rows=None)`
      (S1) takes exactly one of `name` and `document`. `document` without `dry_run=True` is
      `INVALID_PARAMS` with the hint `p.save()`, and so is `rows`; a dry run stays S1, so an
      archived tenant refuses it with `TENANT_ARCHIVED`.
- [x] Its plan walks the document: each step's children and answers (`child
      dataset.fetch_all` and `dataset.write`, `ask lookups.get` for lookups in expressions),
      the run's temp scope, and the bookkeeping (`defer pipeline.record_run`, `defer
      artifacts.link(type=produced_by)`). `runtimes.explain` lists them, and anything the
      document doesn't name is `NOT_GRANTED`.
- [x] `pipeline.record_run` (hidden, child-only) writes the run index once per real run as it
      ends, failed or not, so a run that fails at its first step is still recorded, and each
      lake table a run writes gets a `produced_by` link to the run; a dry run defers nothing
      and records nothing.
- [x] The CLI: `toft pipeline list|show NAME|diff NAME A B|run NAME [--var k=v] [--rev N]
      [--dry-run [--rows N]]`. `--var` values are read as JSON when valid, else as text, and a
      list only for a variable declared as a list; `--dry-run --rows 2` reads 2 rows from each
      source; `toft pipeline run @last` works, names complete, and an unknown pipeline is
      `PIPELINE_NOT_FOUND` with close names.
- [x] A pipeline saved in one session reruns from a fresh session with only toft, its lakes,
      profiles and saved queries; a run with `--var since=SECRET123` leaves that value in no
      stored run, error or log.
- [x] A dry run of a draft that was never saved runs every step, writes nothing and saves no
      revision.
- [x] From a tenant session, personal's pipelines show read-only with the `personal:` prefix,
      and running one directly is refused with a hint to take a copy into the tenant first.
- [x] The plugin's README (below the notes markers: the three forms and the dry run), the help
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
- 2026-12-23, from ticket 84's review:
  - **A dry run takes no variables.** `p.dry_run(rows=None)` has no way to give one, so in a
    pipeline with a null variable every comparison with it is null, and a filter on it keeps 0
    rows, always. Let a dry run take values (`p.dry_run(rows=100, vars={"since": ...})`, and on
    the command line), or warn that a null variable was not given. A real run that is not given
    one goes the same way, and writes what is left: settle that here too.
  - **What `p.run()` sends** is a name and a revision (`Pipeline._what_runs`). When the pipeline
    was renamed since and another one took its name, that one's revision of this number would run.
    Have `pipeline.save` and `pipeline.load` give the id (and the sha256) and `pipeline.run` take
    it, and refuse a name that is another pipeline's now.
  - **An unknown variable** is refused by `p.run(sinse=...)`, with the closest one. Refuse it in
    the operation too: a script, a session and the command line reach that directly, and a name
    dropped in silence is a run with the wrong rows.
  - **What `toft.pipeline` needs of the operations** is `toft_pipeline.builder.Operations`:
    `save(document=)` gives `rev`, `load(name=, rev=)` gives `document` and `rev`, and `run` takes
    `document` or `name` and `rev`, with `vars`, `dry_run` and `rows`. `tables = report.TABLES`
    on `run` is what shows a dry run's steps as a table.
- 2026-12-23, settled when it was built (the design's "Running a pipeline: `pipeline.run`" says
  how):
  - **From ticket 82's review.** One of personal's is `PERSONAL_NOT_COPIED`, run history keeps
    `id`, `rev` and `sha256`, a diff's only the number of changes, and the stand-ins are gone.
  - **From ticket 83's.** `steps` and `writes` are in the run index (`pipeline.runs`), `samples`
    and `verdicts` nowhere. `rows` below 1 is `INVALID_PARAMS`. The plan and the run make each
    call with `child_call`. A document's `runtime` is refused (`RUNTIME_NOT_USED`).
    `allow_classification` is a param of the run, and the hint of `CLASSIFICATION_BLOCKED` names
    it.
  - **From ticket 84's.** A dry run takes variables. One with no value is `VARIABLE_NOT_GIVEN` in
    both kinds of run, and a null that is given is a warning, `NULL_VARIABLE`. `p.run()` sends the
    id too, and a name that is another pipeline's is `PIPELINE_RENAMED`. An unknown variable is
    `UNKNOWN_VARIABLE`, by its place.
  - **The spill test that failed once.** DuckDB fails a query when another program holds a spill
    file open as it deletes it. The step is run again, twice at most, then it is
    `SPILL_FILE_IN_USE`.
- 2026-12-23, from this ticket's review:
  - **A run is in the index from the moment its document is known,** before its plan asks
    anything, so one killed while it is planned is there. One killed before that has no row, and
    `sessions.finish` says so (`RUN_NOT_INDEXED`).
  - **`steps[].error` in the run index is `{"code": ...}` alone.** A step's message may quote a
    secret. The run's own `error` has the message, with the secrets out.
  - **A write that was committed as Ctrl-C came** is the run's, in the index and by its link. The
    first write of a new table can miss its link: the table is no artifact yet.
  - **A plan holds run history open,** as each of its questions is a run of its own: 49 reads and
    49 writes were planned in 11 to 16 s, and are in 3 to 8 s, on a busy machine.
  - **A thread of a handler** that has not its call's context is refused while a planned call of
    its module is in progress beside another (`THREAD_HAS_NO_CALL`).
