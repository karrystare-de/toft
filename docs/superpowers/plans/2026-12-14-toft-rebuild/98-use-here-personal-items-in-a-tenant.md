# 98: Use here: personal items in a tenant

**What to build:** Inside a tenant, the owner sees personal's queries, pipelines, presets,
document templates and kits read-only. To run or change one, they press "Use here" (or run
`toft use personal:NAME`): the tenant gets its own copy, linked `derived_from` the original,
and every run in the tenant uses that copy only. Editing the personal original later never
changes a tenant's results.

**Blocked by:** 51 Documents, 68 Re-run and presets, 72 The query plugin, 78 The toolkit
plugin, 85 Pipeline: handlers, run plan and CLI, 100 The Queries screen, 101 The Tools screen,
102 The Pipelines screen

**Status:** done

**Design:** "Personal, tenant and global", "Artifacts (module `artifacts`)", "Settled while
writing the tickets"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] From a tenant session, "Use here" on a personal query, pipeline, preset, template or kit
      creates the same kind of item in the tenant, with a new id, and links it `derived_from`
      the personal original (`personal:<id>`).
- [x] The copy keeps the original's name unless that name is taken in the tenant; then the
      owner is asked for a new one, with a close-name suggestion.
- [x] Running a personal item directly from a tenant is refused (`PERSONAL_NOT_COPIED`) with a
      hint that names "Use here".
- [x] A tenant run, job or ticket never names a personal path: the copy's own records are used.
- [x] Changing or deleting the personal original leaves the tenant's copy and its results
      unchanged; the `derived_from` link shows where the copy came from.
- [x] A personal session has no "Use here" into a tenant: personal reads no tenant.
- [x] `--json`, shell completion for `personal:` names, and `dry_run=True` (what would be
      copied, and any name clash) work.
- [x] The console shows "Use here" on every personal item of these types inside a tenant. On a
      preset it takes the place of "Copy into <tenant>" (ticket 68), which saves a copy with no
      link to the original.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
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
- 2026-12-25, as it was built (`tenant.use_here`; the rules are under "Copy to use" in the design):
  - *Template.* Personal stores no templates yet, so what is copied is a document: a design is what
    personal has as a template today. Ticket 61 adds stored templates; Use here takes them with one
    more `Kind` in `toft/tenants/written.py`.
  - *Kit.* A toolkit's kit is no thing of personal's: it is the same in every tenant. What the owner
    has of one is a preset of it, and that is copied. `toft use` of a kit says so.
  - The newest saved revision is copied, never a draft. No option replaces what the tenant has, and a
    project is not copied down.
  - The button is on the page of each thing, on its artifact's page and on its card in Tools. A list's
    row opens the page that has it.
  - What a pipeline or a preset names becomes the tenant's own by the same name; the dry run, the box
    and the call say what the tenant lacks. A document's `[[links]]` stay links to personal's.
  - What a pipeline names, the pipeline plugin says (`pipeline.named`), and what an operation's params
    name, their fields say. So a new op or operation is known without a word in `toft/tenants`.
  - No copy keeps to a revision of personal's. The dry run, the box and the call say which one the
    original kept to, that the copy runs the tenant's newest, and how to keep to one of its own.
  - `Alt`+`U` is the button's. On personal's document in a tenant, "show more" in a panel is
    `Alt`+`N`.
