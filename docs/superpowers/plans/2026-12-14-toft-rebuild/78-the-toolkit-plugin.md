# 78: The toolkit plugin

**What to build:** toft runs every kit that fits a flow as an operation of its own,
`toolkit.<kit>` (`toft toolkit csvdoctor landing in/orders.csv --to-scope clean`): storage
reads its inputs and moves its outputs into place, a vault profile fills its config, and it
runs in main when main has its dependencies, otherwise as a job. The `toolkit` plugin also
keeps the toolkit's catalog operations. Its screen is ticket 101.

**Blocked by:** 77 The kit interface in the toolkit

**Status:** done

**Design:** "How toft runs a kit", "The main notebook's kits", "Special file handling is a
kit", "The toolkit plugin (`toft-toolkit`)", "The plugin catalog", "Catalogs"

**Port from:** debox plan Task 33; the old catalog operations at
`git show dc3289409f21:src/debox/toolkit/`, and debox `toolkit/src/debox_kit/` at 1291f13.

## Acceptance criteria

- [x] The catalog operations run in main: `toolkit.list`, `show`, `bundle` (the old `fetch`;
      it builds zips for other machines and is not a runtime install), `verify`, `cache` and
      `doctor`, which `toft doctor` runs. The cache (`TOFT_KIT_CACHE`) is `cache/` in the
      `toolkit` module scope, and bundles go to `dist/` there or to a user scope through
      `storage.write_file`.
- [x] Every kit has an operation `toolkit.<kit>`, built from `[tool.kit]` read with
      `tomllib`. After `toolkit.list` and `toft --help`, no kit's script has been imported; a
      kit's `Params` are loaded only when its operation is described, planned or run.
- [x] A kit's params are parsed like any toft `Params` (`INVALID_PARAMS`, prompts,
      completion). Each `file: input` field becomes a `FileSource`, resolved through
      `ask storage.path`; the outputs become one `FileTarget`, written into the temp scope and
      moved into place by a deferred `storage.write_file`. The result is the kit's report as an
      `Item` plus the files written.
- [x] With `profile=`, the kit's `Config` is filled from the profile by field name
      (`[tool.kit]` maps names that differ), and secret fields come from the `vault.secret`
      answer and are never recorded. The plugin declares the kits' platforms in
      `connector_configs`; a kit with several secret fields takes them from a JSON secret,
      else `KIT_NOT_READY`.
- [x] A kit with no outputs is S0, one with outputs S1.
- [x] A kit whose dependencies are all ones main has (the standard library, requests,
      cryptography, defusedxml, DuckDB, pyarrow) runs in main; any other runs as a job with the
      feature `toolkit[<kit>]`. Where each runs is worked out from the kit's dependencies, none
      hard-coded, and a test covers every kit.
- [x] A kit without the interface yet is listed, and calling it fails with `KIT_NOT_READY` and
      the hint to run it standalone with `uv run`.
- [x] Every kit has an extra in the plugin, kept in step with the kits by a generator whose
      `--check` runs in CI; kits' dependencies are in the repository's `uv.lock`, clashing kit
      extras are declared in the root `[tool.uv] conflicts`, storage accepts
      `toolkit[<kit>]` for every kit `runtimes.plugins` lists, and
      `toft runtimes install NAME --kit fixedwidth` works.
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22: the Tools screen (screen 26) is now ticket 101, so this plugin waits for neither
  the mockups nor presets (ticket 68), which only the screen uses.
- 2026-12-23, as built (the design's "Settled when it was built (ticket 78)" has the reasons):
  - A kit's first `file: input` is a `FileSource`. A second, and each file of a field that takes
    several, is one text, `SCOPE:DIR/NAME` or a path outside toft: a source each would give a kit
    params such as `layout_scope`, `layout_dir` and `layout_name`.
  - In main there is no ticket to defer to, so a kit's files are moved by one
    `storage.write_files`. A job defers a `storage.write_file` for each.
  - A job can't defer one `storage.write_files` instead. Only the kit knows its files' names, so
    the plan can't grant them one by one, and a grant for a folder (`path_under`) allows
    `storage.write_file` alone and is matched file by file. To allow more is to change what a
    job may ask main to do, which is worth a ticket of its own. Measured: 100 files take 1.4 s in
    main and 14.6 s as a job, 0.13 s a file (up to 0.4 s on a busy machine), two thirds of it
    recording each write as a run.
  - toft starts from one index, `toolkit/kits.json`, not from 183 `pyproject.toml` files. The
    kits' part of a command's start fell from about 80 ms of processor time to 14. A kit
    edited since is caught when it is used (its file's hash), by `toolkit.list` and by
    `toft doctor`.
  - The console (ticket 47) lists every kit, and reads a kit's params when its form is opened. A
    kit that isn't ready says so there, with the command that runs it on its own. A kit asks
    nothing first of its own: `if_exists` does, for what it would write over.
  - An input the kit changed is found out after the run, not prevented: on neither system can
    toft give a script it imports a file that it may read and not write.
  - `TOFT_KIT_CACHE` moves the cache of the `kit` command alone. Through toft it is always
    `toolkit:cache`.
  - No two kits clash today, so `[tool.uv] conflicts` is empty. The generator fills it.
  - 9 of the 183 kits have the interface (ticket 77). The others are `KIT_NOT_READY` until they
    gain it, and need no change here.
- Found when the finished ticket was tried with the reviewers' kits again (2026-12-23), both there
  before it: a secret with a backslash or a quote stayed readable in a run's log when a kit
  printed its settings, since `repr` and JSON escape it (`toft.core.redact.forms` knows both
  spellings now); and `splitfile --by` stopped on Windows and macOS on values that differ only in
  case (`A`, `a`), which get `~2` now.
