# 84: Pipeline: builder API and direct functions

**What to build:** In a notebook the owner builds a pipeline three ways (a list of steps, a
chain, or handles for fan-in and joins), all making the same document, then dry-runs, saves
and runs it from the `Pipeline` object. Every step is also a direct function on an Arrow
table, such as `toft.pipeline.trim(table)`, which shapes data the notebook already holds, in
main, with no process start and no dispatch.

**Blocked by:** 83 Pipeline: the runner

**Status:** ready-for-agent

**Design:** "What a pipeline is", "Direct pipeline functions", "Decided by the owner",
"Running a pipeline: `pipeline.run`"

**Port from:** debox plan Task 40, changed by the design: direct functions skip the Dispatcher
(debox's plan dispatched them as `pipeline.step`).

## Acceptance criteria

- [ ] The three forms in "What a pipeline is" (a `Pipeline` given a list of steps, a chain of
      step methods, and handles kept in variables) give documents with equal canonical JSON
      for the same steps.
- [ ] For every op, `p.<op>(*handles, **args)` returns a handle; with no handle it takes the
      last step's output; a handle has every op as a method, and `handle.pipeline` returns the
      pipeline, so `.dry_run()` and `.save()` work at the end of a chain. Handles allow fan-in
      (a union of two handles) and fan-out.
- [ ] `p.save()`, `p.dry_run(rows=None)` and `p.run(**vars)` dispatch `pipeline.save` and
      `pipeline.run`. With unsaved changes, `p.dry_run()` passes the draft as `document`, and
      `p.run()` on a draft is refused with the hint `p.save()`.
- [ ] `p.dry_run()` returns an `Item` that shows a per-step table in Jupyter (`_repr_html_`),
      and `p.document` is the document.
- [ ] `toft.pipeline.filter(table, "a > 1")` on an Arrow table returns an Arrow table of the
      matching rows. Every registered op has a direct function with a real signature and
      docstring, made from `OPS`; check functions return findings instead of a table.
- [ ] A direct function dispatches nothing, records no run and starts no process: it runs in
      main with DuckDB, pyarrow and defusedxml, and importing the facade imports no DuckDB
      until one runs.
- [ ] A direct function and the same step in a saved pipeline give the same rows, from one
      shared implementation.
- [ ] The plugin's README (below the notes markers) shows the three forms, a dry run and a
      direct function, and this ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, from ticket 82's review: the pipeline operations are made by ticket 85, after this
  one. Until then the tests dispatch `pipeline.save` and `pipeline.run` to stand-in handlers, as
  `plugins/pipeline/tests/operations.py` does, and ticket 85 replaces them.
