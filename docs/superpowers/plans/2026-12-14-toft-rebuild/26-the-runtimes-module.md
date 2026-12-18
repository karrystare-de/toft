# 26: The runtimes module

**What to build:** The `runtimes` module keeps a catalog of the tenant's runtimes and lets the
owner make and fill one by hand: `toft runtimes create NAME`, then
`toft runtimes install NAME db[oracle] dataset --kit fixedwidth --package requests`.
`toft runtimes plugins` lists every plugin and kit with its features, read from the checkout.
Every change goes through storage's runtime operations, so the module itself never starts a
process or touches a runtime's files, and each runtime is an artifact of type `runtime`.

**Blocked by:** 13 Artifacts, 25 Environment operations

**Status:** ready-for-agent

**Design:** "The `runtimes` module (main)", "Config, catalog and artifacts", "Made by hand",
"Operations", "Settled when it was built (Task 14)", "The plugin catalog"

**Port from:** debox plan Task 14; debox `src/debox/runtimes/{catalog,configs,plugins,handlers,common}.py`
and `tests/unit/runtimes/test_manual.py`, `test_plugin_catalog.py` and `test_configs.py` at
1291f13.

## Acceptance criteria

- [ ] `RuntimesConfig` has the design's defaults; a `busy_wait_s` or `cursor_idle_s` of 0 or
  less, or above `threading.TIMEOUT_MAX`, is `INVALID_CONFIG` with that range in its hint.
- [ ] `RuntimeCatalog` keeps one row per runtime: name, scope, status
  (`building|ready|broken|expired`), how it was made (`auto`, `manual` or `pipeline`, with
  `made_for`), features, packages, toft version, `built_at`, `expires_at`, `created_at`,
  `last_used_at` and `last_error_code`.
- [ ] `toft runtimes plugins` lists the plugins (from `[tool.toft]`) and kits (from
  `[tool.kit]`) with their features and one-line help; one whose `pyproject.toml` can't be read
  is left out with a `BAD_PROCESSOR` warning, and only installing that one fails.
- [ ] `toft runtimes create NAME [--features F ...] [--expires-after DAYS]` validates the name
  (the scope segment rule; `store` and Windows device names are `INVALID_NAME` with a name to
  try), the expiry and the features first, then makes the store if missing, `runtimes/NAME`, the
  row (`building`), the `runtime` artifact, and installs. A left-over artifact of that name is
  archived (`ARTIFACT_REPLACED`) and a left-over scope taken over (`RUNTIME_ADOPTED`).
- [ ] `toft runtimes install NAME db[oracle] dataset --kit fixedwidth --package requests`
  installs through `storage.env_add` and marks the features and the kit (`toolkit[fixedwidth]`)
  as runnable, the plain package not; `--expires-after DAYS` sets the expiry later (`0`: none).
  An unknown feature or kit is `FEATURE_UNKNOWN` with close names, and a kit before the toolkit
  plugin exists is `KIT_NOT_READY`, hinting how to run the kit on its own.
- [ ] `toft runtimes uninstall NAME [FEATURES...] [--kit ...] [--package ...]` removes them
  through `storage.env_remove`.
- [ ] A change marks the runtime `building`, then reads it back from `storage.env_status`.
  Storage refusing before it changes anything (`ENV_CONFLICT`, `PACKAGES_UNAVAILABLE`,
  `INVALID_PARAMS`, `FEATURE_UNKNOWN`, `NOT_IN_RUNTIME`) keeps the status; any other failure, or
  Ctrl-C, marks it `broken` with the code in `last_error_code`. A failed `create` keeps the
  runtime, broken, and its hint names the `toft runtimes install` command that finishes it.
- [ ] `toft runtimes list` and `toft runtimes show NAME` (with `--json`) show the catalog,
  `runtime.toml` and the installed versions, with packages outside the lock marked "not pinned";
  when storage can't answer, `show` is PARTIAL with the row and storage's error as a warning.
- [ ] A list param takes several values in the CLI (`install default db[oracle] dataset`,
  `--features F --features G`, or one JSON list), and a required param left out is asked for in
  a terminal.
- [ ] Nothing in the module starts a process: with `subprocess.Popen`, `os.system` and
  `os.startfile` made to raise, every change still goes through storage, and `TOFT_HOME` and the
  checkout are unchanged apart from the module's own catalog.
- [ ] The runtimes README and help text describe making runtimes by hand, and the plan's ticket
  status is updated.

## Comments

- 2026-12-18, from ticket 22's review: the worker's `--doctor` cannot answer when a plugin's
  import calls `os._exit`: the process ends before it writes its report. So `runtimes.doctor`
  (through `storage.env_doctor`, ticket 25) treats a doctor whose stdout is not exactly one
  JSON object as a failed doctor, whatever its exit code; the design's `env_doctor` line says
  so. `failed` maps each name to the error's type only (`ModuleNotFoundError: <module>` names
  what to install; `NO_MODULE_SPEC` for a plugin without a spec).
