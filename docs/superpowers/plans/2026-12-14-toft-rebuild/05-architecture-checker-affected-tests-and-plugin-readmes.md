# 05: Architecture checker, affected tests and plugin READMEs

**What to build:** CI fails a pull request that breaks the import boundary, and a developer
runs only the tests a change can affect. The architecture checker reads toft's source and every
plugin's with `ast` and fails on a cross-module import, a driver outside its engine, or a CLI or
facade root reaching into handlers. `affected_tests.py` turns `git diff` into the test folders
to run. Each plugin's README is generated from its `[tool.toft]` table and its operations, and
CI fails when one is out of date.

**Blocked by:** 04 The Dispatcher and the handler lifecycle

**Status:** done

**Design:** "Import boundary", "Tests", "Rules every plugin follows"

**Port from:** debox plan Task 2 and debox foundation plan Task 1
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`scripts/architecture.py`, `scripts/affected_tests.py`, `scripts/gen_plugin_readmes.py` and
`tests/unit/core/test_architecture.py` at 1291f13.

## Acceptance criteria

- [x] `uv run python scripts/architecture.py` exits 0 on the real tree, and a unit test runs
      it; on a tree with violations it exits non-zero and prints one line per violation,
      naming the file and the import.
- [x] A cross-module import fails: in a fixture tree, module `a` importing `toft.b`, or plugin
      `toft_a` importing `toft_b`, gives one violation naming both. Imports of `toft.core.*`,
      `toft.dispatch` and `toft.contracts` pass.
- [x] A driver outside its engine fails: `oracledb`, `psycopg`, `paramiko`, `exchangelib`,
      `keyring`, `deltalake` or `duckdb` imported outside `<module>/types/<engine>/` (a
      plugin's `toft_<name>/types/<engine>/`); `keyring` anywhere but the vault's engine; and
      `deltalake` or `duckdb` outside `dataset` and `pipeline`.
- [x] `toft.cli`, `toft.api`, `toft.session`, `toft.console` and `toft.modules` importing
      anything of a module or plugin but its `cli`, its `facade` or its `MODULE` is a
      violation.
- [x] With an import hook that refuses every driver name, every plugin's `MODULE` under
      `plugins/` imports; a CI job installs main with no plugin extras and runs that test.
- [x] `affected(changed)` selects: a file under a module's source or its unit tests, that
      module's test folder; `plugins/<name>/...`, `plugins/<name>/tests`; a change to
      `core`, `dispatch` or `contracts`, every unit test and every plugin's tests; a change to
      `runtimes` or `storage`, the end-to-end tests too; `pyproject.toml`, `uv.lock` or the
      root `conftest.py`, everything; docs only, nothing. Each rule has a unit test.
- [x] `uv run python scripts/affected_tests.py` diffs against the branch's base,
      includes untracked files, and prints the selection space-separated, or nothing when it is empty.
- [x] `uv run python scripts/gen_plugin_readmes.py` writes each plugin's README above the notes
      markers from `[tool.toft]` (title, summary, tags, features) and its `MODULE`'s
      operations, in a table with the columns operation, runs in, tier and help, and keeps the
      text below the markers. `--check` exits non-zero naming the plugin whose README is out of
      date (a test edits the echo plugin's README).
- [x] CI runs `architecture.py`, `gen_plugin_readmes.py --check` and the no-driver job for
      every pull request.
- [x] `AGENTS.md` and `README.md` show how to run the affected tests and both scripts; the echo
      plugin's README is generated; ticket 05 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, the standards and spec reviews' fixes:
  - The checker misses nothing it was asked to find: main imports no driver but keyring, and
    only in the vault's `types/<engine>/`; `import toft` outside the roots is a violation;
    `importlib.import_module("...")` and `__import__("...")` with a constant name count as
    imports; a plugin laid out another way fails (the checker and `test_light_main.py`)
    instead of being skipped; a module or plugin that uses its context's Dispatcher (but
    `modules()` and `session_id`) or builds a `Dispatcher` bypasses `context.dispatch`
    (ported from debox); `toft.worker` and `toft.testing` are roots, for tickets 22 and 18.
  - One reading of a change, `ci_changes.changed_paths(base, head=None)` with `-z`, for CI
    and `affected_tests.py` (a non-ASCII name counted wrong in CI). Docs only selects nothing;
    a plugin change also selects the tests that import every plugin.
  - Standards: `find_violations` and a `Violation` dataclass (file, line, rule, what, fix);
    a frozen `PluginInfo`; `CORE`, `TOP`, the plugin layout and the drivers each in one
    place (`scripts/architecture.py`); a BOM or bad TOML in a plugin's `pyproject.toml` is
    read or reported with its file and a fix; the light main job reuses the test job's first
    steps through YAML anchors, which CI accepted.
  - The design's "Import boundary" and "Tests" and AGENTS.md name the core packages
    (`core`, `dispatch`, `contracts`), every root and the dispatcher rule.
- Calls: the only `dispatcher` attributes a module may use are `modules()` and `session_id`
  (the design's storage reads `owns_scope` through the first); the core packages and the roots
  may use the Dispatcher. Whether `light main` becomes a required check is the owner's call.
- Not done here: `toolkit/template/changed_items.py` (ticket 41's) still reads `git diff`
  without `-z`, so it quotes a non-ASCII name; it could use the shared reading.
