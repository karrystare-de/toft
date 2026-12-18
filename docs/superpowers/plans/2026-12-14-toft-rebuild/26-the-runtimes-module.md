# 26: The runtimes module

**What to build:** The `runtimes` module keeps a catalog of the tenant's runtimes and lets the
owner make and fill one by hand: `toft runtimes create NAME`, then
`toft runtimes install NAME db[oracle] dataset --kit fixedwidth --package requests`.
`toft runtimes plugins` lists every plugin and kit with its features, read from the checkout.
Every change goes through storage's runtime operations, so the module itself never starts a
process or touches a runtime's files, and each runtime is an artifact of type `runtime`.

**Blocked by:** 13 Artifacts, 25 Environment operations

**Status:** done

**Design:** "The `runtimes` module (main)", "Config, catalog and artifacts", "Made by hand",
"Operations", "Settled when it was built (Task 14)", "The plugin catalog"

**Port from:** debox plan Task 14; debox `src/debox/runtimes/{catalog,configs,plugins,handlers,common}.py`
and `tests/unit/runtimes/test_manual.py`, `test_plugin_catalog.py` and `test_configs.py` at
1291f13.

## Acceptance criteria

- [x] `RuntimesConfig` has the design's defaults; a `busy_wait_s` or `cursor_idle_s` of 0 or
  less, or above `threading.TIMEOUT_MAX`, is `INVALID_CONFIG` with that range in its hint.
- [x] `RuntimeCatalog` keeps one row per runtime: name, scope, status
  (`building|ready|broken|expired`), how it was made (`auto`, `manual` or `pipeline`, with
  `made_for`), features, packages, toft version, `built_at`, `expires_at`, `created_at`,
  `last_used_at` and `last_error_code`.
- [x] `toft runtimes plugins` lists the plugins (from `[tool.toft]`) and kits (from
  `[tool.kit]`) with their features and one-line help; one whose `pyproject.toml` can't be used
  is left out with a `BAD_PROCESSOR` warning. A kit, or a plugin uv can read but which lacks
  `[tool.toft]`, blocks only itself: only installing that one fails. A plugin whose
  `pyproject.toml` uv can't read stops every change with `BAD_PROCESSOR`, before anything
  changes, and a ready runtime stays ready.
- [x] `toft runtimes create NAME [--features F ...] [--expires-after DAYS]` validates the name
  (the scope segment rule; `store` and Windows device names are `INVALID_NAME` with a name to
  try), the expiry and the features first, then makes the store if missing, `runtimes/NAME`, the
  row (`building`), the `runtime` artifact, and installs. A left-over artifact of that name is
  archived (`ARTIFACT_REPLACED`) and a left-over scope taken over (`RUNTIME_ADOPTED`).
- [x] `toft runtimes install NAME db[oracle] dataset --kit fixedwidth --package requests`
  installs through `storage.env_add` and marks the features and the kit (`toolkit[fixedwidth]`)
  as runnable, the plain package not; `--expires-after DAYS` sets the expiry later (`0`: none).
  An unknown feature or kit is `FEATURE_UNKNOWN` with close names, and a kit before the toolkit
  plugin exists is `KIT_NOT_READY`, hinting how to run the kit on its own.
- [x] `toft runtimes uninstall NAME [FEATURES...] [--kit ...] [--package ...]` removes them
  through `storage.env_remove`.
- [x] A change marks the runtime `building`, then reads it back from `storage.env_status`.
  Storage refusing before it changes anything (`ENV_CONFLICT`, `PACKAGES_UNAVAILABLE`,
  `INVALID_PARAMS`, `FEATURE_UNKNOWN`, `NOT_IN_RUNTIME`) keeps the status; any other failure, or
  Ctrl-C, marks it `broken` with the code in `last_error_code`. A failed `create` keeps the
  runtime, broken, and its hint names the `toft runtimes install` command that finishes it.
- [x] `toft runtimes list` and `toft runtimes show NAME` (with `--json`) show the catalog,
  `runtime.toml` and the installed versions, with packages outside the lock marked "not pinned";
  when storage can't answer, `show` is PARTIAL with the row and storage's error as a warning.
- [x] A list param takes several values in the CLI (`install default db[oracle] dataset`,
  `--features F --features G`, or one JSON list), and a required param left out is asked for in
  a terminal.
- [x] Nothing in the module starts a process: with `subprocess.Popen`, `os.system` and
  `os.startfile` made to raise, every change still goes through storage, and `TOFT_HOME` and the
  checkout are unchanged apart from the module's own catalog and the artifact catalog it
  registers each runtime in.
- [x] The runtimes README and help text describe making runtimes by hand, and the plan's ticket
  status is updated.

## Comments

- 2026-12-18, from ticket 22's review: the worker's `--doctor` cannot answer when a plugin's
  import calls `os._exit`: the process ends before it writes its report. So `runtimes.doctor`
  (through `storage.env_doctor`, ticket 25) treats a doctor whose stdout is not exactly one
  JSON object as a failed doctor, whatever its exit code; the design's `env_doctor` line says
  so. `failed` maps each name to the error's type only (`ModuleNotFoundError: <module>` names
  what to install; `NO_MODULE_SPEC` for a plugin without a spec).
- 2026-12-18, from this ticket's review: criterion 3 holds for kits and for a plugin uv can
  still read (one that lacks only `[tool.toft]`): it blocks only itself. It can't hold for a
  plugin folder whose `pyproject.toml` uv can't read (missing, not TOML, no `[project]` with a
  name and a version). A runtime installs toft from the checkout, a uv workspace whose members
  are every plugin, and uv 0.13 reads every member's `pyproject.toml` whatever it installs;
  only `--no-sources`, which drops the editable installs, avoids it (tried offline with real uv:
  `uv add`, `uv lock` and `uv sync` all fail with "Failed to parse ... plugins/bad"). main's own
  `uv sync` and `uv run` fail the same way. So such a plugin stops every change: `create`,
  `install`, `uninstall`, `reset` and `download` (and storage's `env_*`) refuse with
  `BAD_PROCESSOR`, naming the file and `git checkout -- FILE`, before anything changes, and a
  ready runtime stays ready. Criterion 3 was reworded to say so, as the design does; both
  halves are tested with real uv in `tests/integration/test_runtimes_uv.py`.
- 2026-12-18, from this ticket's review: criterion 10 names the artifact catalog
  (`catalogs/artifacts.sqlite`) as well: each runtime is an artifact of type `runtime`, so
  making or changing one writes that catalog too.
- 2026-12-18, from this ticket's review: `runtimes reset NAME [--dry-run]` and `runtimes
  download [FEATURES...] [--kit ...] [--package ...]` are built here, as thin calls to
  `storage.env_reset` and `storage.env_download`, so the hints that name them work; ticket 28
  keeps the rest of its scope. A test (`tests/unit/runtimes/test_hints.py`) parses every
  `toft ...` command the runtimes module and storage's `env_*` operations can show with the
  real CLI parser; `runtimes test` is listed there as not built yet (ticket 28).
