# AGENTS.md: rules for AI agents working on toft

This file is the single source of rules for every coding agent (Claude Code, Codex, Cursor,
Copilot and others). `CLAUDE.md` only imports it. Follow it for every change. When a person's
request in the conversation conflicts with it, ask, then do what the person says.

## Read first

- Design: `docs/superpowers/specs/2026-12-13-toft-design.md` says what toft is. What comes on top since January 2027 is in
  `2027-01-01-after-the-rebuild-design.md` and `2027-01-01-sharing-between-computers-design.md` beside it.
- Words: `GLOSSARY.md`. Use its terms and avoid the words each entry lists under _Avoid_.
- Hard-to-reverse choices: `docs/adr/`.
- Plan: `docs/superpowers/plans/2027-01-01-after-the-rebuild.md` (tickets 144 on), each ticket with those that must land
  first. The rebuild's own plan, `2026-12-14-toft-rebuild.md` (01 to 143), is done.
- **debox answers how something was meant; toft's own code and design come first.** toft
  rebuilt debox (https://github.com/karrystare-de/debox) to the new design. Where the design
  keeps a behaviour of debox's that toft lacks, port its code and tests to toft's names and
  shape, and name the debox commit you ported from in your commit message. The design names
  the two commits that matter.
- What toft is, and what is where: `README.md`. Setup, tests and CI: `docs/developing.md`. A
  plugin: `plugins/README.md`. The toolkit: `toolkit/README.md`, `toolkit/tools/README.md`,
  `toolkit/utils/README.md`, `toolkit/template/README.md`.
- Read the code you will touch and its tests before you change it. Copy the closest existing
  example (a handler, an adapter, a tool) instead of inventing a new shape.

## Agent skills

### Issue tracker

Tickets are markdown files in the repository, one per ticket, next to the plan that indexes
them. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`,
`wontfix`), kept in each ticket's `Status` line. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the root. See `docs/agents/domain.md`.

## Architecture rules (never break these)

- **Every call goes through a handler and the Dispatcher** (CLI, console, notebooks, scripts,
  sessions). Only unit tests may drive a handler or internals directly. The one exception is
  the direct pipeline functions, which only shape data the caller already holds (the
  design's goal 24).
- **Handlers have a lifecycle.** Subclass `toft.dispatch.Handler`, give it a stable
  `<module>.<operation>` name, a `params_cls`, a `safety_tier`, a `module` and `runs_in`
  (`"main"` by default; `"runtime"` for anything that touches a driver or a remote system;
  `register` refuses other values with `INVALID_RUNS_IN`). Implement `on_init`, `on_handle`
  and `on_shutdown` (it must tolerate a partial init). Never call the hooks yourself. Raise
  `HandlerError` for expected failures; give it a `hint` that says how to fix it.
- **Params and configs are typed.** Every operation takes keyword-only `Params` (refused with
  `INVALID_PARAMS` on unknown, missing or mistyped keys). Every module and engine has a frozen
  `kw_only` `Config`. There is no settings file.
- **Paths are scoped.** A handler takes and gives `toft.core.scoped_paths.ScopedPath`; only storage
  makes one and resolves it. The one exception is the runtime's side of a temp scope storage
  made for a ticket, scoped in `toft.dispatch.values.ticket_temp` (a runtime has no storage to
  ask), and nowhere else: `scripts/architecture.py` refuses any other `ScopedPath(`. Only the
  operations the design lists take an `OutsidePath`. No scope sits inside another scope.
- **Sessions are explicit.** Work runs in a session (`toft.init()`), which keeps one tenant for
  its life. A tenant reads the personal level read-only; a personal session reads no tenant.
- **Errors are safe to persist.** No credentials, connection strings or bound values in
  results, messages, run history or logs.
- **Contracts are versioned** (`toft.contracts`). Readers ignore unknown fields and reject other
  schema versions; removing or changing a field needs a new schema version.
- **A catalog's migration goes one way.** Never change one that is on `main`: add the next
  version.
- **Git holds fresh source only.** State lives under `TOFT_HOME`
  (`tenants.sqlite`, `tenants/<t>/{catalogs/<module>.sqlite, files/, temp/}`), never in the
  repo. One exception *(owner, 2026-12-22)*: the console's built page, `src/toft/console/web/`,
  so toft runs without Node. CI builds it again and fails when it differs.

## Core packages and modules

- Core packages: `toft.core` (ages, arrow, catalog, checkout, classification, config,
  days, descriptions, diff, dsl, editor, errors, ids, interrupts, jupyter, kept, level_backup,
  level_copy, level_swap, locks, markdown, mentions, names, packages, params, paths, personal,
  private_keys, processes, programs, redact, repeats, rules, scoped_paths, search, shell,
  sizes, sql, sql_text, tenant, terminal, titled, titles, undo_store),
  `toft.dispatch` (Handler, Dispatcher, `ModuleSpec`) and `toft.contracts`. They are the only
  toft code a module or plugin may import. A new module in `toft.core` needs the owner's yes. A
  new function in one that is there does not.
- The repository is a uv workspace (`[tool.uv.workspace] members = ["plugins/*"]`). The
  managing modules (tenants, storage, notebook, runs, artifacts, vault, runtimes, sessions)
  live in `src/toft/`; every other feature is a **plugin**, `plugins/<name>/` (package
  `toft-<name>`, import name `toft_<name>`). Read `plugins/README.md` before you add or change
  one. Plugins that exist only for tests carry `[tool.toft] internal = true`
  (`plugins/echo/`).
- **Main's environment is light.** Base dependencies are `pyarrow` and `tzdata` (Windows
  only). The `main` extra adds what main itself uses (duckdb, keyring, requests, cryptography,
  defusedxml, deltalake and duckdb for dataset (ADR 0004), openpyxl (ADR 0006), the console's
  server) and every first-party plugin (a workspace source, never a base dependency); `notebook` adds
  JupyterLab. Runtimes install `toft` with no extras plus the plugin features a call needs.
  Drivers live in plugin extras, never in main's, except deltalake and duckdb.
- `toft.modules.OWN` names the managing modules and `MANAGING` holds them; the worker loads one
  (`managing(name)`), or a plugin, by name. `MODULES` adds the `MODULE`s of the plugins
  `FIRST_PARTY` names, imported on its first read. A new first-party plugin goes in the `main`
  extra, `[tool.uv.sources]` and `FIRST_PARTY`.
- A module lives in `src/toft/<module>/` and exports `MODULE` (a `ModuleSpec`: name,
  `config_cls`, `handlers`, `owns_scope`, `artifact_types`, `connector_configs`). Engines live
  in `<module>/types/<engine>/`. What the engines of two plugins share lives in
  `toft.dispatch`, since no plugin imports another: the HTTP client is `toft.dispatch.http`. An
  engine that needs no driver (mail's `owa`, httpapi) is a light module beside the handlers.
- The console's server lives in `src/toft/console/`; its front end (Vue 3, TypeScript, Vite)
  lives in `console/`, and its build is committed in `src/toft/console/web/` (never edit it:
  build it). After a merge build the page again, never merge built files. The keys stand in
  `console/src/acts.ts` and in the design's tables. To add a screen, see "Add a screen" in both
  READMEs.
- Create tenants with `toft tenant create NAME`; every other operation runs in a tenant or in
  personal.

## Import boundary (enforced by the architecture checker)

- The core packages are `toft.core`, `toft.dispatch` and `toft.contracts`. A module or plugin
  imports only itself and the core packages (not `import toft`). Another module is reached
  through child dispatch (`context.dispatch`), never by import, and never through the
  Dispatcher itself (`context.dispatcher.dispatch(...)` or a new `Dispatcher`).
- A plugin's package is `plugins/<name>/src/toft_<name>/`. Its light part (everything outside
  `types/`) imports with only `toft` installed (`tests/unit/core/test_light_main.py`, which CI
  runs with no extras installed at all).
- The `toolkit` plugin alone imports one package more: `toft_kit`, the toolkit's own, behind the
  `kit` command, when `show`, `bundle`, `zip`, `zip_sizes`, `verify`, `cache` or `doctor` needs
  it. What its extra for a kit installs, only the kit's own script imports.
- Drivers (`oracledb psycopg paramiko exchangelib keyring deltalake duckdb`) are imported only
  in a plugin's `plugins/<name>/src/toft_<name>/types/<engine>/`, lazily. Main imports no
  driver but `keyring`, only in `src/toft/vault/types/<engine>/`; `deltalake` and `duckdb`
  only in the `dataset` and `pipeline` plugins.
- `toft.core` imports only `toft.core.*`; `toft.dispatch` and `toft.contracts` import only
  the core packages.
- The roots, the `toft` package itself, `toft.cli`, `toft.api`, `toft.session`,
  `toft.capture`, `toft.console`, `toft.modules`, `toft.worker` and `toft.testing`, import only each module's
  `cli` and `facade` submodules and `MODULE` (a plugin's too).
- The checker is `scripts/architecture.py`; run it with `uv run python scripts/architecture.py`.
  It prints each violation with its fix and counts them by rule, and CI runs it on every pull
  request (a change to the toolkit alone skips the main CI's steps). It checks paths too
  (`raw path`, `outside path`); `src/toft/core/README.md`, "What the architecture checker
  finds", says what it can't see, which a review must.

## Quality of life is a requirement

Every operation meets the QoL baseline: errors say how to fix them (`hint`, close-name
suggestions), optional things have defaults, missing params are prompted for in a terminal,
`--json` everywhere, shell completion, `@last` / `@last-run`, notebook niceties
(`_repr_html_`, `to_arrow()`, real signatures), `dry_run=True` for multi-item changes, a
console screen or form where the design gives one, and `toft doctor`. **Reviews flag missing
QoL as a finding.**

## Instant toolkit and utility box

- `toolkit/` is a separate project (`toft-kit`). Tools never import toft or `toft_kit`.
- Each tool is one folder under `toolkit/tools/<name>/` with exactly: `.env`, `<name>.py`,
  `pyproject.toml`, optional generated `README.md`, and its tests in `tests/` (never
  bundled). It runs with `uv run`.
- Utilities live in their own folder, `toolkit/utils/<name>/`, with the same contract and
  `kind = "utility"` in `[tool.kit]`.
- `.env` holds empty values or `<placeholders>` only. Never commit real values.
- The shared block (`template/kit_common.py`, and `kit_util.py` for utilities) is edited in
  the template, then copied with `template/sync_common.py`. Never edit a copy in a script.
- README text above the notes markers is generated by `template/gen_readmes.py`; regenerate
  after changing `.env`, `RULES`, the docstring or `[tool.kit]`.
- toft reaches the toolkit only through the `toolkit.*` handlers and the Dispatcher.

## Coding standards

- Python 3.12 only (`>=3.12,<3.13`). `from __future__ import annotations` at the top.
- `ruff` is the law: line length 100, rules `E F I B UP SIM` and `TID251`. Format with `ruff format`.
- The time is `toft.core.ages.now()`, never `datetime.now()` (`TID251` refuses it): then a test that
  sets the clock (`toft.testing.clock_at`) has set it for all of toft in its process.
- Type every public function. Prefer `dataclass`, `StrEnum`, `Protocol` and `Path` over
  dicts, bare strings and `str` paths.
- Small functions with one job. Name things after what they mean in the domain
  (`GLOSSARY.md`).
- Raise `HandlerError(category, CODE, message)` for expected failures, with a stable
  upper-case code. Do not catch broad `Exception` except at a boundary that reports it.
- Each dependency beyond the base ones is an optional extra, with a lower bound and a cap on
  the next major (`tzdata`, versioned by date, takes a lower bound only). Add it with
  `uv add --optional <extra>`, commit `uv.lock`.
- Code must work on Linux, macOS and Windows: `pathlib`, no shell-only tricks, explicit
  encodings.
- Write atomically: stage, then `os.replace`. Check paths stay inside their scope or home.
- Comments say why, not what. No commented-out code, no `TODO` without a ticket.

## Tests

- Test-driven: write the failing test, watch it fail, write the smallest code that passes,
  refactor, commit.
- Unit tests in `tests/unit/` (mirroring the package), integration tests in
  `tests/integration/` marked `integration` plus the engine marker (`oracle`, `postgres`,
  `sftp`, `ews`). A toolkit tool's or utility's tests live in its own `tests/` folder; the kit's own
  tests and the shared harness live in `toolkit/tests/`. A plugin's tests live in
  `plugins/<name>/tests/`. The console's front end has its own tests in `console/`.
- Unit tests need no network, no database and no driver: inject fake adapters or fake
  drivers. Use `tmp_path`; the root `conftest.py` gives every test a temporary `TOFT_HOME`.
- **A test or a script never touches a person's own things:** `~/.toft`, `~/.toft-backups`, the
  OS keyring, `~/.ssh`, their Git settings, their browser or editor. Give it a `TOFT_HOME` and a
  `TOFT_BACKUP_DIR` of its own, and `toft.testing.MemorySecrets`.
- No test opens a window or a console that a person sees. Start one hidden, minimized or as a
  pseudo console.
- Test behaviour through the Dispatcher when you test an operation end to end; drive a
  handler directly only for lifecycle and edge cases.
- Cover the failure paths: invalid input, refused permission, partial init, and that no
  secret appears in output, errors or stored runs.
- Code that names several kinds has a test for each kind it names, with an odd value in it.
- A bound in seconds goes through `is_done_in` (`tests/unit/conftest.py`): a slow Windows runner
  takes four times as long.
- A bug fix starts with a test that reproduces it.
- Never skip, delete, loosen or `xfail` a test to get green. Fix the cause.
- **What CI runs is not run again locally.** While you work, run the test you are writing and
  the tests of the code you are changing: their file, or the module's or plugin's folder. When a
  step is done, commit, push and go on: CI runs the full suite on Linux and Windows on
  every pull request, except one that changes only the toolkit, and no document but a kit's own,
  which the toolkit's workflow tests. Read its result before the next commit, and fix there what it
  found.
- **After the merge, look at main's run.** macOS runs after each merge to main, and on a pull
  request with the label `macos` (`gh pr edit N --add-label macos`). Give the label to a change of
  what macOS does its own way: processes and signals, paths and file names, locks, the clipboard,
  anything behind `sys.platform`. A failure on main is mended before the same code changes again.
- **What a real database answers, only the workflow `Databases` sees**
  (`.github/workflows/databases.yml`: the db plugin's integration tests on Oracle and PostgreSQL),
  **and what the real uv and the package index do, only the workflow `uv`**
  (`.github/workflows/uv.yml`: `tests/integration`, for projects and runtimes, on Linux; on Windows
  a renamed project and a call in a real runtime). Each runs when what its tests stand on changes,
  and is no required check: read its result before you say that a change of the db plugin, of
  `storage` or of `runtimes` is done.
- **Locally, run what CI can't:** the console in a real browser, your own code broken on purpose
  to see that a test fails, races, large data, times and memory.
- With no pull request yet, `uv run python scripts/affected_tests.py` prints the tests a change
  can affect (see Checks). A change inside one module selects that module's tests; inside a
  plugin, that plugin's tests and the tests that import every plugin; of either, also those that
  read each help and hint; to a core package, every unit test and every plugin's tests; to
  `runtimes` or `storage`, the end-to-end tests too; to `pyproject.toml`, `uv.lock` or the root
  `conftest.py`, everything; to tests only, the tests you changed; to docs only, the tests that
  read them.
- Larger runs go in parallel with pytest-xdist: `-n logical --dist worksteal`. Each test has
  its own `tmp_path` and `TOFT_HOME`, so a test must not rely on another test's files or on a
  fixed port.
- A test that stands still for three minutes is ended (`faulthandler_timeout`): a parallel run says
  "worker crashed while running" with its name, and above that where each thread was. Find what it
  waited for; give waits in tests a limit of their own.
- CI runs the unit tests in parts, each on a runner of its own: thirteen for Windows, ten for macOS,
  seven for Linux. `--part I/N` (the root `conftest.py`) runs only the test files dealt to part I of
  N by their stored times on that system in `tests/durations.json` (a file longer than a part's
  share has its tests dealt one by one), so a test must not rely on another test running in the same
  run. A new test file is dealt by its size until it has a stored time, so don't add one by hand;
  refresh the times when the parts drift apart (`docs/developing.md`, "When the parts get slow").
  To run one part as CI does, see Checks.
- CI runs the console's front end in three parts, and `console/shards.ts` deals the test files to
  them: a new one by its size. A test there that opens every page of the console takes 13 to 40
  seconds, so put a new thing to look for on every page into one that opens them already
  (console/README.md, "The tests in CI").

## Docs

- Every package area and every toolkit folder has a README for the person using it.
- Update the README, the help text and the design or plan in the same PR as the behaviour
  change. When a ticket lands, set its `Status: done` and tick the criteria it met.
- New features beyond the design: a spec in `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md`
  and tickets in the plan before code.
- Plain English, short sentences, concrete examples and commands that really run.
- `tests/unit/test_every_*.py` read every document, help and hint: run them when you change words.

## Workflow

1. **Understand.** Read the ticket, the design and the code. Ask only what the code and docs
   cannot answer.
2. **Brainstorm and design.** For anything beyond the design or a small fix, write the spec
   (intent, goals, non-goals, anti-goals, approaches, design).
3. **Plan.** Break the work into tickets, each with its own tests and commit.
4. **Build test-first**, one ticket at a time.
5. **Verify.** Push, and read CI's result; locally, run what CI can't (see Tests).
   Never claim "done" or "passing" without fresh evidence.
6. **Review and fix loop.** Review your own diff as a stranger would: correctness, the rules
   in this file, secrets, Windows, missing tests, docs. Fix every finding, push, read CI,
   review again. Stop when a full pass finds nothing. For large changes ask a second reviewer.
7. **PR.** Small, focused, one topic. Describe what changed, why, and how it was verified.

## Choosing between approaches (A/B)

- For any non-trivial choice (a new interface, a library, a data format, a layout), sketch at
  least two real options, A and B.
- Compare them on named criteria: fit with these rules, simplicity, safety, testability,
  performance, cost to change later.
- When the answer is unclear, spike both briefly or measure on the same input, and keep the
  numbers.
- Recommend one, record the options and the reason in the spec or PR description, and let the
  person override. Delete the losing spike.

## Anti-patterns (do not do these)

- Calling a handler's internals, an adapter or a core function directly from the CLI, the
  console, a script or a notebook instead of dispatching.
- A handler that imports a driver, or leaks resources when `on_init` or `on_handle` fails.
- A handler that builds an OS path from a param instead of taking a scoped path.
- A service without an interface, or a dependency created inside the class instead of
  injected.
- Secrets in code, `.env`, fixtures, logs, error messages, test output, run history or the
  console.
- Committing state from `TOFT_HOME`, generated outputs (but the console's built page),
  notebooks with outputs, or `dist/`.
- Editing generated text (README above the notes markers, the shared block inside a tool).
- Mocking the thing under test, asserting on log text instead of results, or tests that need
  the network to pass.
- Silent fallbacks and swallowed exceptions; broad `except Exception: pass`.
- Speculative features, options nobody asked for, and drive-by refactors in an unrelated PR.
- Copy-pasting a block that already exists instead of reusing it (except the toolkit's
  deliberately copied shared block).
- Rewriting from scratch what debox already built and the design keeps: port it.
- Removing or redefining a contract field without bumping its schema version.

## Git and pull requests

- The repository uses SHA-256 Git objects. `actions/checkout` cannot fetch it; workflows
  check out with plain git.
- Work on a branch, never on `main`. Commit after each green ticket with a message that says
  what and why.
- Keep PRs small and on one topic. Do not touch files another open PR is changing unless the
  work requires it.
- CI must be green before merge. Never disable a check to get there.

## Definition of done

- Behaviour matches the design; every rule in this file holds.
- New and changed code has tests; CI is green on the last commit.
- Docs, help text, generated READMEs and the ticket's status and criteria are updated.
- The review-and-fix loop found nothing on its last pass.

## Checks

```sh
uv sync --all-packages --extra all                                             # main plus every plugin, no kit's packages
uv run ruff check . && uv run ruff format --check .
uv run python scripts/architecture.py && uv run python scripts/gen_plugin_readmes.py --check
uv run python scripts/gen_kit_extras.py --check                                # each kit's extra, and the index of the kits
sel=$(uv run python scripts/affected_tests.py) && [ -n "$sel" ] && \
  uv run pytest -m "not integration and not e2e" -n logical --dist worksteal $sel  # with no pull request yet
uv run pytest -m "not integration and not e2e" -n logical --dist worksteal     # every unit test
uv run pytest -m "not integration and not e2e" -n logical --dist worksteal --part 2/13  # one CI part
uv run toft --version
gh workflow run databases.yml --ref BRANCH # the db plugin on a real Oracle and PostgreSQL, in CI
gh workflow run uv.yml --ref BRANCH        # projects and runtimes with the real uv and the package index, in CI
uv run pytest -m "integration and uv" tests/integration  # the same here: needs the network
uv run pytest -m e2e                       # end to end, on its own: needs the network once and builds a runtime's venv
# front end changes, from console/ (Node 22.18 or later); commit what the build writes:
npm ci --ignore-scripts
npm run check                              # lint, types and tests
npm run test -- --shard=2/3                # one CI part of the tests
npm run build                              # src/toft/console/web, which CI builds again and compares
# toolkit changes, from toolkit/ (all its tests, or only the kits you changed):
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run python template/sync_common.py --check
uv run python template/gen_readmes.py --check
uv run pytest -m "not integration" -n logical --dist worksteal
uv run pytest -m "not integration" -n logical --dist worksteal tests/test_kit_contract.py tools/<name>/tests
```
