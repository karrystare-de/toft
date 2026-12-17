# 78: The toolkit plugin and the Tools screen

**What to build:** toft runs every kit that fits a flow as an operation of its own,
`toolkit.<kit>` (`toft toolkit csvdoctor landing in/orders.csv --to-scope clean`): storage
reads its inputs and moves its outputs into place, a vault profile fills its config, and it
runs in main when main has its dependencies, otherwise as a job. The `toolkit` plugin also
keeps the toolkit's catalog operations, and the console's Tools screen (screen 26) lists every
operation and kit with a run form and its presets.

**Blocked by:** 67 Mockups: lakes, queries, pipelines, tools, 68 Re-run and presets, 77 The kit
interface in the toolkit

**Status:** ready-for-agent

**Design:** "How toft runs a kit", "The main notebook's kits", "Special file handling is a
kit", "The toolkit plugin (`toft-toolkit`)", "The plugin catalog", "Catalogs", "Screens",
"Console QoL"

**Port from:** debox plan Task 33; the old catalog operations at
`git show dc3289409f21:src/debox/toolkit/`, and debox `toolkit/src/debox_kit/` at 1291f13.

## Acceptance criteria

- [ ] The catalog operations run in main: `toolkit.list`, `show`, `bundle` (the old `fetch`;
      it builds zips for other machines and is not a runtime install), `verify`, `cache` and
      `doctor`, which `toft doctor` runs. The cache (`TOFT_KIT_CACHE`) is `cache/` in the
      `toolkit` module scope, and bundles go to `dist/` there or to a user scope through
      `storage.write_file`.
- [ ] Every kit has an operation `toolkit.<kit>`, built from `[tool.kit]` read with
      `tomllib`. After `toolkit.list` and `toft --help`, no kit's script has been imported; a
      kit's `Params` are loaded only when its operation is described, planned or run.
- [ ] A kit's params are parsed like any toft `Params` (`INVALID_PARAMS`, prompts,
      completion). Each `file: input` field becomes a `FileSource`, resolved through
      `ask storage.path`; the outputs become one `FileTarget`, written into the temp scope and
      moved into place by a deferred `storage.write_file`. The result is the kit's report as an
      `Item` plus the files written.
- [ ] With `profile=`, the kit's `Config` is filled from the profile by field name
      (`[tool.kit]` maps names that differ), and secret fields come from the `vault.secret`
      answer and are never recorded. The plugin declares the kits' platforms in
      `connector_configs`; a kit with several secret fields takes them from a JSON secret,
      else `KIT_NOT_READY`.
- [ ] A kit with no outputs is S0, one with outputs S1.
- [ ] A kit whose dependencies are all ones main has (the standard library, requests,
      cryptography, defusedxml, DuckDB, pyarrow) runs in main; any other runs as a job with the
      feature `toolkit[<kit>]`. Where each runs is worked out from the kit's dependencies, none
      hard-coded, and a test covers every kit.
- [ ] A kit without the interface yet is listed, and calling it fails with `KIT_NOT_READY` and
      the hint to run it standalone with `uv run`.
- [ ] Every kit has an extra in the plugin, kept in step with the kits by a generator whose
      `--check` runs in CI; kits' dependencies are in the repository's `uv.lock`, clashing kit
      extras are declared in the root `[tool.uv] conflicts`, storage accepts
      `toolkit[<kit>]` for every kit `runtimes.plugins` lists, and
      `toft runtimes install NAME --kit fixedwidth` works.
- [ ] Screen 26 lists every operation (`Dispatcher.operations`) and every kit, each with a run
      form built from its typed params (`params.describe`) with the CLI's defaults, required
      fields and hints; submitting it is a recorded run (or job) that opens on screen 28, and
      a kit that is not ready shows its standalone hint instead of a form.
- [ ] Screen 26 shows the presets saved for each operation or kit, runs one, and saves a
      form's params as a preset (`runs.preset_save`); loading the screen records no run.
- [ ] Matches the approved mockup (ticket 67).
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
