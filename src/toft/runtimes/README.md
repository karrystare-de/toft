# runtimes: where jobs run

A **runtime** is a managed place to run jobs, built from the features and kits picked for
it: `toft` and its plugins, where the `db[oracle]` feature brings oracledb and a kit brings
its own libraries. It holds nothing worth keeping and can be rebuilt at any time. Main stays
light, because drivers live only in runtimes. A runtime is the scope `runtimes/NAME`; the
runtimes beside it install from one package store, `runtimes/store`.

The runtimes module keeps a catalog of the runtimes (`catalogs/runtimes.sqlite`) and makes and
changes them through storage's runtime operations (`storage.env_*`, see the storage README,
"Runtime operations"), as child runs. It never runs uv, starts a process or touches a
runtime's folder itself. Each runtime is also an artifact of type `runtime`, so `@last` and
the shell's completion find it.

Choosing a runtime for a call, building one when a call needs it, and running the call in a
worker come with the runtime executor (ticket 27). Until then you make runtimes by hand:

```sh
uv run toft runtimes plugins                         # the features and kits a runtime can install
uv run toft runtimes create dev --features "db[oracle]" --features dataset --dry-run
uv run toft runtimes create dev --features "db[oracle]" --features dataset
uv run toft runtimes install dev "db[postgres]" --kit fixedwidth --package "requests>=2.31"
uv run toft runtimes install dev --expires-after 30  # it expires 30 days after its last build
uv run toft runtimes install dev --package attrs --dry-run   # what it would add; changes nothing
uv run toft runtimes uninstall dev "db[oracle]" --package requests
uv run toft runtimes reset dev --dry-run             # what a rebuild would delete
uv run toft runtimes reset dev                       # rebuild it from its runtime.toml
uv run toft runtimes download "db[oracle]" --kit fixedwidth   # fill the store before going offline
uv run toft runtimes list                            # status, features, packages, when built
uv run toft runtimes show dev                        # what it holds, installed versions, pins
uv run toft runtimes show @last --json               # the runtime last made or changed
```

Quote a feature with extras (`"db[oracle]"`): zsh reads the brackets as a pattern. A list
param takes several values as words (`install dev "db[oracle]" dataset`), as a repeated flag
(`--features db --features dataset`) or as one JSON list (`'["db[oracle]", "dataset"]'`).
A required param you leave out is asked for in a terminal. Every command takes `--json`, and
Tab completes runtime names, features (`--features`) and kits (`--kit`).

In Python: `s.runtimes.create(name="dev", features=["db[oracle]"])`,
`s.runtimes.install(name="dev", kit=["fixedwidth"])`, `s.runtimes.show(name="@last")`.
A result shows as a table in a notebook and gives `to_arrow()`.

## Operations

| Operation | Tier | What it does |
|---|---|---|
| `plugins [--kind plugin\|kit] [--internal]` | S0 | The plugins (`[tool.toft]`) and kits (`[tool.kit]`) of the checkout main runs from, one row per feature with its one-line help. `--internal` adds the plugins only tests use (`echo`). |
| `create NAME [--features F ...] [--expires-after DAYS] [--dry-run]` | S1 | Make a runtime: the package store if it is missing, the scope `runtimes/NAME`, its catalog row, its artifact, then installs toft and the features. The dry run says what it would install and its expiry. |
| `install NAME [FEATURES...] [--kit K ...] [--package P ...] [--expires-after DAYS] [--dry-run]` | S1 | Add features, kits or plain libraries (`storage.env_add`), or set the expiry (`0`: never). |
| `uninstall NAME [FEATURES...] [--kit K ...] [--package P ...] [--dry-run]` | S1 | Remove them (`storage.env_remove`). Removing the feature `db[oracle]` keeps `db`; removing `db` removes the plugin. |
| `reset NAME [--dry-run]` | S1 | Rebuild the runtime from its `runtime.toml` (`storage.env_reset`): everything else in its folder is deleted and made again, with newer releases of packages that have no exact version. Its expiry starts again. The dry run lists what would be deleted. |
| `download [FEATURES...] [--kit K ...] [--package P ...]` | S1 | Fill the package store ahead of time (`storage.env_download`), e.g. before going offline: the wheels the features, kits and packages need, and toft's own. Makes the store if it is missing. |
| `list` | S0 | Every runtime from the catalog: status, features and packages (lists in `--json` and `to_arrow()`), how and for whom it was made, when built, when it expires, when last used, the last error's code. |
| `show NAME` | S0 | The catalog row, then what storage reads from the runtime: its `runtime.toml`, the installed versions, each package `pinned` or `not pinned` by the workspace lock, and what no longer matches the checkout (`RUNTIME_STALE`). |

### Features, kits and packages

- A **feature** is a plugin with its extras: `db`, `db[oracle]`, `dataset`. It marks the
  plugin's operations as runnable in the runtime. Names are normalized (`DB[Oracle]` is
  `db[oracle]`); the `run` extra is always installed, so `db[run]` is `db`.
- A **kit** is a toolkit tool or utility: `--kit fixedwidth` is the feature
  `toolkit[fixedwidth]`, which only works once the toolkit plugin is in the checkout. Before
  that it is `KIT_NOT_READY`; run the kit on its own meanwhile:
  `uv run --project toolkit kit show fixedwidth`.
- A **package** is a plain library from the index (`--package "requests>=2.31"`). It marks
  nothing as runnable, and the workspace lock does not pin it unless the spec gives one
  exact version: `show` marks it `not pinned`. A URL, a path, an option or a part of toft is
  refused (`INVALID_PARAMS`, by position: `--package #2`), and never written anywhere.

An unknown feature or kit is `FEATURE_UNKNOWN` with the closest names. A plugin or kit whose
`pyproject.toml` can't be used is left out of the catalog with a `BAD_PROCESSOR` warning that
names the file and how to restore it.

- A **kit** that is broken, or a plugin whose `pyproject.toml` uv can still read (it lacks
  only `[tool.toft]`), blocks only itself: every other feature still installs.
- A **plugin** folder whose `pyproject.toml` uv can't read (missing, not TOML, or no
  `[project]` with a name and a version) stops every change to every runtime until it is
  fixed or the folder is gone. A runtime installs toft from the checkout, which is a uv
  workspace with every plugin as a member, and uv reads every member's `pyproject.toml`
  whatever it installs. So `create`, `install`, `uninstall`, `reset` and `download` refuse
  with `BAD_PROCESSOR` before anything changes, and a ready runtime stays ready. `plugins`,
  `list` and `show` still work. main's own `uv sync` and `uv run` fail the same way.

### A runtime's status

| Status | Meaning |
|---|---|
| `building` | A change is under way. |
| `ready` | The last change worked. |
| `broken` | The last change failed part way, or was stopped (Ctrl-C): `last_error_code` says why. Run the install again to finish it, or rebuild it: `toft runtimes reset NAME`. |
| `expired` | Past its expiry (set by the maintenance operations, ticket 28). |

A change first marks the runtime `building`, runs storage's operation, then reads the runtime
back (`storage.env_status`) into the catalog. When storage refuses before changing anything
(`ENV_CONFLICT`, `PACKAGES_UNAVAILABLE`, `INVALID_PARAMS`, `FEATURE_UNKNOWN`,
`NOT_IN_RUNTIME`, `BAD_PROCESSOR`), the runtime keeps its status; any other failure marks it
`broken`. The code goes into `last_error_code` either way. A create that fails keeps the
runtime, broken, and its hint is the `toft runtimes install` command that finishes it. When
storage refused that create, the runtime's folder holds no `runtime.toml` yet: `reset` then
builds it with toft alone, ready to install into.

A create stopped before its catalog row was written leaves `runtimes/NAME` behind: creating
that name again takes it over (`RUNTIME_ADOPTED`). A runtime artifact left by a runtime whose
row is gone is archived and replaced (`ARTIFACT_REPLACED`). Both are warnings; nothing is
lost.

### The catalog

`catalogs/runtimes.sqlite` holds one row per runtime: `name`, `scope`, `status`, `made_by`
(`manual`: by hand; `auto` and `pipeline` come with the executor and pipelines) with
`made_for` (the pipeline's name), `features`, `packages`, `toft_version` (main's, when it last
changed the runtime), `built_at`, `expires_at`, `created_at`, `last_used_at` and
`last_error_code`. Storage's `runtime.toml` in the runtime's folder is the definition; the
row is what the module knows of it.

## Config

`RuntimesConfig` holds what every module's config holds, and:

| Field | Default | What it is |
|---|---|---|
| `default` | `"default"` | The runtime a call uses when it names none (ticket 27). |
| `auto_install` | `True` | A call may install the features it needs into `default` (ticket 27). |
| `auto_create` | `True` | A call may make `default` or an `auto-*` runtime (ticket 27). |
| `busy_wait_s` | 60 | How long a call waits for a runtime another change holds (ticket 27). |
| `cursor_idle_s` | 600 | How long a worker keeps an idle cursor open (ticket 27). |
| `keep_unused_days` | 30 | `gc` removes an `auto-*` runtime unused this long (ticket 28). |
| `expire_after_days` | `None` | A new runtime's expiry in days, when `create` gives none (`None` or `0`: never). |

`busy_wait_s` and `cursor_idle_s` must be above 0 and at most `threading.TIMEOUT_MAX`; the
days must be 0 or more; `default` must be a runtime name. Anything else is `INVALID_CONFIG`,
with the range in the hint.

## Errors

| Code | When |
|---|---|
| `INVALID_NAME` | A runtime's name breaks storage's segment rule (up to 100 of `a-z 0-9 _ . -`, starting with a letter or digit, not ending in a dot, no Windows reserved name), or is `store`. The hint offers a free name to try. |
| `RUNTIME_EXISTS` | `create` of a name in use. |
| `RUNTIME_NOT_FOUND` | No runtime has the name; the hint has the closest one. |
| `FEATURE_UNKNOWN` | No plugin or kit in the checkout gives the feature. |
| `KIT_NOT_READY` | A kit, while the checkout has no toolkit plugin. |
| `BAD_PROCESSOR` | A plugin's or kit's `pyproject.toml` is missing, can't be read, or lacks `[project]` or its `[tool.toft]` / `[tool.kit]` table. A warning in `plugins`; an error when you install it, and for every change while uv can't read a plugin's (see "Features, kits and packages"). |
| `NOT_A_CHECKOUT` | main does not run from a source checkout, which runtimes install from. |
| `NOT_IN_RUNTIME` | `uninstall` (or its dry run) of something the runtime does not hold. |
| `INVALID_PARAMS` | Nothing to uninstall, a package spec that is no plain requirement, a negative expiry. |
| `RUNTIME_UNREAD` | (warning) The change worked, but reading the runtime back failed: its build time and expiry are not up to date. |
| `RUNTIME_STALE` | (warning, `show`) The runtime no longer matches the checkout. |

Storage's own codes (`ENV_CONFLICT`, `PACKAGES_UNAVAILABLE`, `UV_FAILED`, ...) pass through
with storage's hint; see the storage README.

## Where things are

| File | What it does |
|---|---|
| `handlers.py` | The operations above, and `RuntimeChanges`: the one place a runtime is made and changed. |
| `processors.py` | The processor catalog: the plugins and kits a runtime can install, and checking the features a person names. |
| `catalog.py` | `catalogs/runtimes.sqlite`: one row per runtime. |
| `names.py` | A runtime's name rule and its scope. |
| `configs.py`, `common.py` | The module's config and what its operations share. |
