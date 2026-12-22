# 68: Re-run and presets

**What to build:** The owner can run any past run again, and keep a named set of params to run
later. `runs.rerun` dispatches a recorded run's operation again with its saved params, asking
only for what run history never keeps (secrets, bound values, unrecorded items).
`runs.preset_save` and `runs.preset_run` keep and run presets, which are `preset` artifacts,
from the CLI, a notebook and screen 28 Runs and jobs.

**Blocked by:** 46 The console, with Runs and jobs

**Status:** ready-for-agent

**Design:** "Runs (module `runs`)", "Artifacts (module `artifacts`)", "Personal, tenant and
global", "Screens", "Console QoL"

**Port from:** Nothing at debox 1291f13 (its `src/debox/runs/` has no re-run or presets). The
old `runs.retry` (`git show dc3289409f21:src/debox/runs/handlers.py`) is the reference for
re-run.

## Acceptance criteria

- [ ] `toft runs rerun RUN_ID` (and `toft runs rerun @last-run`) dispatches the run's
      operation again with its saved params as a new recorded run, and its report names the
      run it repeats. An unknown id is `RUN_NOT_FOUND`, and a run that is still running is
      refused with a hint to wait for it or cancel it.
- [ ] What the record dropped (secret fields, bind values, the items of an `unrecorded`
      field) is asked for again: prompted in a terminal (a secret typed hidden), a form in the
      console, and elsewhere `MISSING_PARAMS` naming the fields, never a value.
- [ ] A re-run carries its operation's own tier: re-running an S1 operation on an archived
      tenant is refused with `TENANT_ARCHIVED`.
- [ ] `runs.preset_save(name, operation, params)` parses the params against the operation's
      `Params` (`INVALID_PARAMS` with its hint; an unknown operation gets close names) and
      keeps them sanitized as run history is: a preset never holds a secret or a bound value,
      and a dropped field is asked for when the preset runs, as for `rerun`.
- [ ] `runs.preset_run(name, **overrides)` runs the preset, each override replacing the saved
      value and parsed like any param; an unknown preset name is refused with close-name
      suggestions.
- [ ] Presets are `preset` artifacts owned by `runs`: they show in `artifacts.find` and
      Ctrl+K, their names complete in the shell, and `@last` names the last one.
- [ ] From a tenant session, personal's presets are listed read-only with the `personal:`
      prefix; running one directly is refused with a hint to take a copy into the tenant
      first, so a tenant's runs depend only on its own presets.
- [ ] No secret or bound value is stored: a test re-runs a call that had a secret and a bind,
      saves a preset from it, and finds neither in the new run, the preset, an error or a log.
- [ ] Screen 28: each run offers Re-run (a form asks only for the dropped fields) and Save as
      preset (prefilled with the run's operation and params), and the presets list runs one
      through its form. Re-runs and preset runs are recorded runs; loading the list records
      none.
- [ ] Screen 28: each run offers its command line to copy (Copy as command, Alt+G, which ticket
      46 shows as not built yet): the `toft` command that makes the same call, quoted for a
      shell, with what the record dropped shown as a placeholder (`--password <password>`),
      never a value.
- [ ] Matches the approved mockup (ticket 45).
- [ ] The runs README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
