# 101: The Tools screen

**What to build:** The console's Tools screen (screen 26): every operation and every kit in one
list, each with a run form built from its typed params, and the presets saved for it.

**Blocked by:** 46 The console, with Runs and jobs, 67 Mockups: lakes, queries, pipelines, tools, 68
Re-run and presets, 78 The toolkit plugin

**Status:** ready-for-agent

**Design:** "How toft runs a kit", "The toolkit plugin (`toft-toolkit`)", "Catalogs", "Screens",
"Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 26 lists every operation (`Dispatcher.operations`) and every kit, each with a run
      form built from its typed params (`params.describe`) with the CLI's defaults, required
      fields and hints; submitting it is a recorded run (or job), its result shown under the
      form with a link to it on screen 28. An operation of tier S2 asks twice. A kit that is not
      ready shows its standalone hint instead of a form.
- [ ] Screen 26 shows the presets saved for each operation or kit, runs one, and saves a
      form's params as a preset (`runs.preset_save`); loading the screen records no run.
- [ ] Matches the approved mockup (ticket 67).
- [ ] The console's docs, the help text and this ticket's status are updated (`Status: done`,
      criteria ticked).

## Comments

- 2026-12-22: split from ticket 78, which keeps the plugin.
  The criteria moved here as they were.
- 2026-12-23: the result under the form, and asking twice, came with the approved mockup (67).
