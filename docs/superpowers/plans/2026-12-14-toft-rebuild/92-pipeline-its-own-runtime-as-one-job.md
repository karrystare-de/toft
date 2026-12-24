# 92: Pipeline: its own runtime, as one job

**What to build:** A pipeline with a step main can't run (a database, API or file source) runs
as one job in its own runtime, `pipeline-<name>`, which holds exactly the features its saved
document needs and which nothing else uses, so a change to `default` or to another pipeline
never changes what it runs with. `toft pipeline prepare NAME` builds that runtime before the
first run. A pipeline whose every step runs in main still runs in main and gets no runtime.

**Blocked by:** 28 Runtime maintenance, explain and Doctor, 30 Jobs outlive their kernel, 85
Pipeline: handlers, run plan and CLI, 103 Pipeline: sources

**Status:** done

**Design:** "Each pipeline's own runtime", "Locality (decided by the owner)", "Choosing a
runtime", "Expiry", "Operations", "Sessions", "Planning a call: features and the ticket"

**Port from:** debox plan Task 49, changed by the design: only a pipeline with a step main
can't run gets a runtime. The runtime side extends debox `src/debox/runtimes/` at 1291f13
(`ensure_runtime` with `made_for`).

## Acceptance criteria

- [x] A pipeline with a source step runs in `pipeline-<name>` (its plan names it with
      `use_runtime(..., made_for=...)`), never in `default`; the whole pipeline is one ticket,
      one job and one recorded run, and selection never picks a pipeline's runtime for any
      other call.
- [x] A pipeline whose every step runs in main runs in main, and no runtime is built for it;
      `toft pipeline prepare NAME` says there is nothing to build.
- [x] `pipeline.prepare(name, rev=None, dry_run=False)` (S1, main) child-dispatches the hidden,
      child-only `runtimes.ensure`, which builds or updates the runtime without running the
      pipeline; `dry_run=True` lists what it would install.
- [x] A new revision that needs more features updates the runtime before the next run
      (`env_add`), waiting for running calls; a revision with the same features leaves it alone.
      What it no longer needs goes (`env_remove`) at a run that has the runtime to itself, or at
      `prepare`: it is never what a run waits for, nor what refuses one.
- [x] `pipeline.save` plans the revision in explain mode and refuses features that can't
      install together (declared in the root `[tool.uv] conflicts`, read by the hidden
      `runtimes.conflicts`) with `ENV_CONFLICT`, naming them, before anything runs; there is
      no `auto-*` runtime for a pipeline.
- [x] A document that names another runtime (`runtime = "erp-legacy"`, made by hand) runs
      there only when it has every planned feature, else `FEATURE_MISSING` with the
      `toft runtimes install` command in the hint.
- [x] A dry run uses the same runtime and writes nothing.
- [x] An expired pipeline runtime is rebuilt before the next run, two runs of one pipeline
      share it, and `toft runtimes gc` removes the runtime of a pipeline that no longer exists
      while an archived pipeline keeps its own.
- [x] A pipeline's job keeps running when the notebook that started it restarts: the resuming
      session gets its result and applies its effects (the run index, the `produced_by`
      links) once.
- [x] The plugin's README, the runtimes README, the help text and this ticket's status in the
      plan are updated.

## Comments

- 2026-12-22, from ticket 82's review:
  - **The runtime's name.** `pipeline-<name>` breaks the scope name rule for some names a
    pipeline may have: one of more than 91 characters (the prefix takes 9 of the 100), and
    one that ends in a dot. Say what the runtime is called then, and test both.
  - **A rename.** The runtime is made for `pipeline:<name>`, and a pipeline can be renamed
    (`pipeline.rename`, ticket 85). Say what becomes of its runtime: renamed with it, made
    again under the new name with the old one left to `runtimes gc`, or named by the
    pipeline's id.
- 2026-12-24, as it was built (the design, "Each pipeline's own runtime", has the rules):
  - **The runtime's name** is cut at 100 characters and loses a dot at its end: a pipeline of 92
    letters has the runtime of its first 91, `orders.` has `pipeline-orders`. Where another
    runtime has the name, it is `pipeline-orders-2`.
  - **A rename** changes nothing: the runtime is found by the pipeline's id (`made_for` is
    `pipeline:<id>`), and keeps its first name. `runtimes list` shows whose it is now.
  - **A dry run of a pipeline that was never saved** has no id to go by. Its runtime is made for
    the name (`draft:<name>`), and is the pipeline's once that is saved and run.
  - **Taking a feature away** is for the real runs of the latest revision and for `prepare` of it.
    It comes last, waits for nobody (but at `prepare`) and refuses no run: a removal that fails is
    a warning. The first build had it the other way round, and an upgrade of toft with a new
    dependency then refused every run.
  - **One runtime for each pipeline**: the catalog takes no second one with the same `made_for`
    (its migration 2), so an older toft refuses the catalog once this one opened it.
