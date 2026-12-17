# 25: Environment operations

**What to build:** Storage gets the hidden operations that build, inspect and start a runtime
(`env_*`), callable only by the `runtimes` module and each recorded in run history. They install
from the tenant's package store with uv, offline, at exactly the versions in the repository's
lock, and `env_download` is the one operation that fetches packages. `env_spawn` starts a
runtime's Python with a clean set of variables for the worker. uv reads no user config file, and
proxy and index values never reach a report, an error or run history.

**Blocked by:** 11 Temp scopes, the sweep and Doctor, 22 The worker, 24 Runtime and store scopes

**Status:** ready-for-agent

**Design:** "Environment operations", "Runtime scopes and the package store", "Stale
runtimes", "The store's users", "uv reads no config file", "Where toft comes from", "Pins",
"Network settings"

**Port from:** debox plan Task 13 (its `env_fetch` is `env_download`, its `env_check` is
`env_doctor`); debox `src/debox/storage/{envs,envdef,uv,wheels}.py` and
`tests/unit/storage/test_envs.py` (a fake uv that records arguments) at 1291f13. The wheel fetch
ports debox's `toolkit/src/debox_kit/runtimes.py` without importing the toolkit.

## Acceptance criteria

- [ ] `env_download`, `env_add`, `env_remove`, `env_sync`, `env_reset`, `env_doctor`,
  `env_status`, `env_test` and `env_spawn` are hidden from the CLI and refused with `SCOPE_OWNED`
  for any caller but `runtimes` (storage's own child `env_download` excepted). Each refuses a
  `project` or `folder` scope with `NOT_A_RUNTIME`, and each is recorded in run history.
- [ ] `runtime.toml` (`features`, `packages`, `expires_after_days`, `built_at`,
  `python = "3.12"`, `source`, `plugin_hashes`) round-trips. The generated `pyproject.toml`
  installs `toft`, without main's extras, and the plugins from the checkout as editable path
  installs, locked for this system only.
- [ ] `env_add` runs `uv add` with `--offline --no-index --find-links <store>/wheels` after
  fetching what is missing through a child `env_download`; every uv run sets `UV_NO_CONFIG=1`
  and uses the store's own uv cache. `expires_after_days` sets (1 or more), clears (`0`) or keeps
  (`None`) the expiry; a negative one, or a package that is a path, a URL or an option, is
  `INVALID_PARAMS`.
- [ ] `env_download` resolves the features against the lock's pins with hashes, from the store
  first (`refresh=True` asks the index first), downloads only missing wheels, each tested
  against its hash and the build backend's included, and records the runtime as a user in
  `store.toml` with `fetched_at`. A store another process holds after an install is a
  `STORE_USERS_STALE` warning, not a failure.
- [ ] A resolution conflict is `ENV_CONFLICT` naming the features; no network or a missing wheel
  is `PACKAGES_UNAVAILABLE`, its hint naming `toft runtimes download` and the proxy and index
  variables uv reads; a path too long is `PATH_TOO_LONG` with the long-paths hint.
- [ ] `env_reset` validates `runtime.toml` and fetches first, then deletes everything but
  `runtime.toml` and rebuilds; a failed fetch deletes nothing. A busy file is `RESOURCE_BUSY`
  (hint: close the session using the runtime, then reset it again), anything else
  `RESET_FAILED`.
- [ ] A runtime built from another checkout, or whose plugins' `pyproject.toml` hash changed, is
  stale: `env_doctor` reports it with a `RUNTIME_STALE` warning, `env_remove` rebuilds it rather
  than change it in place, and `env_test` refuses it with `RUNTIME_STALE` (hint
  `toft runtimes reset NAME`).
- [ ] `env_doctor` runs the worker's `--doctor` in the runtime and reports each feature's
  imports and versions. `env_test` runs a plugin's tests from the checkout with pytest as an
  overlay, never installed in the runtime; a failure is `TESTS_FAILED` saying where pytest's
  output is.
- [ ] `env_status` reads only the runtime's files, starting no process: its definition, whether
  its `.venv` is built, what makes it stale, the installed versions, `not_pinned` and
  `pin_now`. An unreadable lock warns `LOCK_UNREADABLE` (hint `toft runtimes reset NAME`).
- [ ] `env_spawn` starts the runtime's Python isolated (`-I`) with only the `ENV_ALLOW`
  variables, `TEMP`, `TMP` and `TMPDIR` set to the call's temp scope, and no `TOFT_*`. A temp
  scope that is gone is `TEMP_SCOPE_GONE`, a Python that can't start `SPAWN_FAILED`.
- [ ] uv's output is redacted before it reaches a report, an error or run history: no proxy or
  index value appears, including the URL of a `name=URL` index; one hermetic test runs the real
  uv offline.
- [ ] The storage README describes the runtime operations, and the plan's ticket status is
  updated (they are hidden, so there is no new help text).
