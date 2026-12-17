# 40: The toolkit project

**What to build:** `toolkit/` becomes `toft-kit`, a separate project in the repository that
every kit is built in. It holds the template with the two shared blocks (one for tools, one
for utilities) and the script that copies them into every kit, the README generator, the
shared test harness, the `kit` command that lists, shows, bundles and verifies kits, and its
own CI on Linux and Windows. It ships with no kits yet: tickets 41 to 44 port them.

**Blocked by:** 01 Repository skeleton and checks

**Status:** done

**Design:** "Toolkit and kits", "What stays", "The repository"

**Port from:** Not marked in the index. debox `toolkit/` at 1291f13: `template/`,
`src/debox_kit/`, `tests/` and `pyproject.toml`, with `.github/workflows/toolkit.yml` and
`toolkit-live.yml`. Its behaviour is kept; only the names change.

## Acceptance criteria

- [x] `toolkit/` is its own uv project, `toft-kit` (import name `toft_kit`), on Python 3.12
  only, with its own lock. Nothing in it imports `toft`, and its tests refuse a kit that
  imports `toft` or `toft_kit`.
- [x] The shared blocks (`template/kit_common.py` for tools, `template/kit_util.py` for
  utilities) carry debox's behaviour: settings and `.env` reading, secret scrubbing (URLs and
  connection strings included), the network and TLS pre-check, the report and `--json`
  output, the common flags and the exit codes (tools: 0, 1, 2, 3, 4 and 130; utilities: 0, 1,
  2, 3 and 4). They use the standard library only and work on Linux and Windows, and the kit's
  own tests cover them.
- [x] `uv run python template/sync_common.py` copies each block into every kit between its
  markers; `--check` exits non-zero when a copy differs, so a copy edited in place fails CI.
- [x] `uv run python template/gen_readmes.py` writes each kit's `README.md` from its
  docstring, `.env`, its error table, `[tool.kit]` and the toolkit README's tables, keeping the
  hand-written notes between the notes markers; `--check` exits non-zero when the generated
  part is stale.
- [x] The folder contract holds: a kit folder has exactly `.env`, `<name>.py`,
  `pyproject.toml`, an optional generated `README.md` and `tests/`. Anything else is refused
  (`unexpected: ...`), a name used in both `tools/` and `utils/` is refused, a `.env` holding
  anything but empty values or `<placeholders>` is refused, and `tests/` never ships in a
  bundle or wheel.
- [x] The `kit` command works from the checkout: `kit list` (filtered by tag, engine or kind),
  `kit show NAME [--file F]`, `kit bundle NAME... --mode slim|box|package --target
  linux|windows` (debox's `kit fetch`), `kit verify ZIP` (checksum, placeholders, staleness),
  `kit cache list|clean` and `kit doctor [--offline]`, each with `--json`. Its fixture kits
  live in temporary folders in its tests.
- [x] Bundles pin uv by SHA-256 and test each wheel against its resolved hash. The cache is
  `TOFT_KIT_CACHE`, by default `~/.cache/toft-kit` (`%LOCALAPPDATA%\toft-kit\cache` on
  Windows). A bundle records how it was built (commit, mode, target) and refuses to replace an
  existing zip without `--force`.
- [x] The shared test harness (`tool_harness.py` with `load_script`, `run_json` and the fake
  cursor, connection and requests; the shared SQL tests; the port helpers that never reuse a
  fixed port) is importable from every kit's `tests/`.
- [x] The toolkit's CI runs only when `toolkit/` changes, on Linux and Windows, checking out
  with plain git (SHA-256): lint and format, `sync_common.py --check`, `gen_readmes.py
  --check`, the kit's own tests, and the tests and package bundles of the kits a change
  touches (picked by `template/changed_items.py`). The live run (its own CI file, with the
  helper that runs a kit as a user would) is in place for tickets 41 to 44 to add their kits
  to. The main CI skips toolkit-only changes.
- [x] No `debox` name is left in `toolkit/`.
- [x] `toolkit/README.md`, `toolkit/tools/README.md`, `toolkit/utils/README.md` and
  `toolkit/template/README.md` say how to add, test and ship a kit, with toft's names, and the
  ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, review fixes (standards and spec reviews), on the same branch:
  - CI: `.github/scripts/ci_changes.py` fetches the base for all three workflows and decides
    what is toolkit-only with `git diff --no-renames`, so a file moved into `toolkit/` no
    longer skips the main CI; its tests use real git (a rename, a toolkit-only change, a mixed
    change, a deletion, a base read back on Windows). `toolkit.yml` also runs for
    `toolkit-live.yml` and that script, and a test keeps the main CI's list and both
    workflows' path filters in agreement. Test paths reach pytest through `env`.
    `changed_items.py` lists renames both ways and lost its dead `tests/conftest.py` entry.
  - Code: one `.env` reader (`toft_kit.envfile`) for the contract, `kit bundle`, `kit show`,
    `kit verify` and the README generator; one `Kind` (`toft_kit.kinds`) with its folder and
    block; the contract takes the block markers from `sync_common.py`; scripts, READMEs and a
    bundle's `.sha256` are written atomically (`toft_kit.atomic`); every text read, write and
    text-mode subprocess names its encoding, and `__init__.py` postpones annotations (both
    checked by a test).
  - QoL: every `KitError` has a hint, shown under the error and in `--json`, with close names
    for a misspelt kit, file, mode, target, kind or cache part; `--mode`, `--target` and
    `--what` are argparse choices; `--json` works after the command.
  - Names: `runtimes.py`/`RuntimeProvider` became `downloads.py`/`Downloads`
    (`CachedDownloads`), `Kit.extras` became `Kit.other_files`, the `[tool.kit]` dict is
    `table`, no one-letter `t`, and nothing but an Environment is called an environment.
  - Docs: the root README's Status and CI lines, AGENTS.md's reading list, and the toolkit
    READMEs and generated kit READMEs, which no longer describe the toolkit plugin (ticket 78)
    as built.
  - Deferred, noted in tickets 41 to 44: `certs_helper.py`, `s3_fixtures.py` and
    `live_grpc_server.py`, the `moto` dev dependency, and a cap for teradata's
    `teradatasql>=20.0`.
- 2026-12-17, follow-ups: `COMMAND_FAILED` redacts the user, password and credential query
  parameters of every URL in uv's output (`downloads.redact_urls`) before it reaches the
  error, and the main CI's install step is "Install the locked dependencies", as in
  `toolkit.yml`.
