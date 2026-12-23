# 98: Use here: personal items in a tenant

**What to build:** Inside a tenant, the owner sees personal's queries, pipelines, presets,
document templates and kits read-only. To run or change one, they press "Use here" (or run
`toft use personal:NAME`): the tenant gets its own copy, linked `derived_from` the original,
and every run in the tenant uses that copy only. Editing the personal original later never
changes a tenant's results.

**Blocked by:** 51 Documents, 68 Re-run and presets, 72 The query plugin, 78 The toolkit
plugin, 85 Pipeline: handlers, run plan and CLI, 100 The Queries screen, 101 The Tools screen,
102 The Pipelines screen

**Status:** ready-for-agent

**Design:** "Personal, tenant and global", "Artifacts (module `artifacts`)", "Settled while
writing the tickets"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] From a tenant session, "Use here" on a personal query, pipeline, preset, template or kit
      creates the same kind of item in the tenant, with a new id, and links it `derived_from`
      the personal original (`personal:<id>`).
- [ ] The copy keeps the original's name unless that name is taken in the tenant; then the
      owner is asked for a new one, with a close-name suggestion.
- [ ] Running a personal item directly from a tenant is refused (`PERSONAL_NOT_COPIED`) with a
      hint that names "Use here".
- [ ] A tenant run, job or ticket never names a personal path: the copy's own records are used.
- [ ] Changing or deleting the personal original leaves the tenant's copy and its results
      unchanged; the `derived_from` link shows where the copy came from.
- [ ] A personal session has no "Use here" into a tenant: personal reads no tenant.
- [ ] `--json`, shell completion for `personal:` names, and `dry_run=True` (what would be
      copied, and any name clash) work.
- [ ] The console shows "Use here" on every personal item of these types inside a tenant. On a
      preset it takes the place of "Copy into <tenant>" (ticket 68), which saves a copy with no
      link to the original.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-23, from ticket 56: the approved Templates screen (14) shows personal's own templates
  inside a tenant with "Use here"; ticket 61 builds that button.
- 2026-12-23, from ticket 68's review: a personal preset is copied into a tenant already, by its
  page's button (`POST …/presets` with `of`, a `runs.preset_save`). That copy has no
  `derived_from` link; the operation behind "Use here" makes it.
- 2026-12-22, from ticket 82's review: running a personal thing directly is
  `PERSONAL_NOT_COPIED`, the code lookups gives a tenant's run that asks for one, not
  `PERSONAL_READ_ONLY`, which is for changing one. Its hint names `toft use personal:NAME`.
  `pipeline.run` (ticket 85) says to load, rename and save it until this ticket: change that
  hint here.
