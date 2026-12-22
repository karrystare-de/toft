# 102: The Pipelines screen

**What to build:** The console's Pipelines screen (screen 22): the list of pipelines with their last
run, the chosen revision's step diagram, each run step by step, and forms for Run and Dry run.

**Blocked by:** 46 The console, with Runs and jobs, 67 Mockups: lakes, queries, pipelines, tools, 85
Pipeline: handlers, run plan and CLI

**Status:** ready-for-agent

**Design:** "What a pipeline is", "Running a pipeline: `pipeline.run`", "Personal, tenant and
global", "Screens", "Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 22 lists the pipelines (name, latest revision, last run and its status), draws
      the chosen revision's step diagram, and for each run shows every step's rows, timing and
      findings, with the failed step's error. Run and Dry run open a run form (variables,
      rows) whose run opens on screen 28; loading the screen records no run.
- [ ] Inside a tenant, personal's pipelines show read-only with the `personal:` prefix.
- [ ] Matches the approved mockup (ticket 67).
- [ ] The console's docs, the help text and this ticket's status are updated (`Status: done`,
      criteria ticked).

## Comments

- 2026-12-22: split from ticket 85, which keeps the operations and the CLI.
  The criteria moved here as they were;
  the one on personal's items is ticket 85's, said for the screen.
- 2026-12-22, from ticket 82's review: the run index has `add_run` and `runs(pipeline_id,
  limit)`. "Last run and its status" for every pipeline needs a query of its own there.
