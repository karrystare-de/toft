# 40: The toolkit project

**What to build:** `toolkit/` becomes `toft-kit`, a separate project in the repository that
every kit is built in. It holds the template with the two shared blocks (one for tools, one
for utilities) and the script that copies them into every kit, the README generator, the
shared test harness, the `kit` command that lists, shows, bundles and verifies kits, and its
own CI on Linux and Windows. It ships with no kits yet: tickets 41 to 44 port them.

**Blocked by:** 01 Repository skeleton and checks

**Status:** ready-for-agent

**Design:** "Toolkit and kits", "What stays", "The repository"

**Port from:** Not marked in the index. debox `toolkit/` at 1291f13: `template/`,
`src/debox_kit/`, `tests/` and `pyproject.toml`, with `.github/workflows/toolkit.yml` and
`toolkit-live.yml`. Its behaviour is kept; only the names change.

## Acceptance criteria

- [ ] `toolkit/` is its own uv project, `toft-kit` (import name `toft_kit`), on Python 3.12
  only, with its own lock. Nothing in it imports `toft`, and its tests refuse a kit that
  imports `toft` or `toft_kit`.
- [ ] The shared blocks (`template/kit_common.py` for tools, `template/kit_util.py` for
  utilities) carry debox's behaviour: settings and `.env` reading, secret scrubbing (URLs and
  connection strings included), the network and TLS pre-check, the report and `--json`
  output, the common flags and the exit codes (tools: 0, 1, 2, 3, 4 and 130; utilities: 0, 1,
  2, 3 and 4). They use the standard library only and work on Linux and Windows, and the kit's
  own tests cover them.
- [ ] `uv run python template/sync_common.py` copies each block into every kit between its
  markers; `--check` exits non-zero when a copy differs, so a copy edited in place fails CI.
- [ ] `uv run python template/gen_readmes.py` writes each kit's `README.md` from its
  docstring, `.env`, its error table, `[tool.kit]` and the toolkit README's tables, keeping the
  hand-written notes between the notes markers; `--check` exits non-zero when the generated
  part is stale.
- [ ] The folder contract holds: a kit folder has exactly `.env`, `<name>.py`,
  `pyproject.toml`, an optional generated `README.md` and `tests/`. Anything else is refused
  (`unexpected: ...`), a name used in both `tools/` and `utils/` is refused, a `.env` holding
  anything but empty values or `<placeholders>` is refused, and `tests/` never ships in a
  bundle or wheel.
- [ ] The `kit` command works from the checkout: `kit list` (filtered by tag, engine or kind),
  `kit show NAME [--file F]`, `kit bundle NAME... --mode slim|box|package --target
  linux|windows` (debox's `kit fetch`), `kit verify ZIP` (checksum, placeholders, staleness),
  `kit cache list|clean` and `kit doctor [--offline]`, each with `--json`. Its fixture kits
  live in temporary folders in its tests.
- [ ] Bundles pin uv by SHA-256 and test each wheel against its resolved hash. The cache is
  `TOFT_KIT_CACHE`, by default `~/.cache/toft-kit` (`%LOCALAPPDATA%\toft-kit\cache` on
  Windows). A bundle records how it was built (commit, mode, target) and refuses to replace an
  existing zip without `--force`.
- [ ] The shared test harness (`tool_harness.py` with `load_script`, `run_json` and the fake
  cursor, connection and requests; the shared SQL tests; the port helpers that never reuse a
  fixed port) is importable from every kit's `tests/`.
- [ ] The toolkit's CI runs only when `toolkit/` changes, on Linux and Windows, checking out
  with plain git (SHA-256): lint and format, `sync_common.py --check`, `gen_readmes.py
  --check`, the kit's own tests, and the tests and package bundles of the kits a change
  touches (picked by `template/changed_items.py`). The live run (its own CI file, with the
  helper that runs a kit as a user would) is in place for tickets 41 to 44 to add their kits
  to. The main CI skips toolkit-only changes.
- [ ] No `debox` name is left in `toolkit/`.
- [ ] `toolkit/README.md`, `toolkit/tools/README.md`, `toolkit/utils/README.md` and
  `toolkit/template/README.md` say how to add, test and ship a kit, with toft's names, and the
  ticket's status is updated (`Status: done`, criteria ticked).
