# 01: Repository skeleton and checks

**What to build:** A fresh clone of toft installs with one `uv sync`, lints, runs its tests and
answers `toft --version`. The repository is a uv workspace on Python 3.12 whose base install
stays light, with ruff and pytest set up the way every later ticket uses them, and every test
gets its own temporary `TOFT_HOME`. CI runs the same lint and tests on Linux, macOS and Windows for
every pull request, fetching the SHA-256 repository with plain git.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

**Design:** "How it is built", "The repository", "Constraints", "Tests"

**Port from:** debox plan Task 1 (the uv workspace and main's dependencies) and debox
foundation plan Task 1 (`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`);
debox's root `pyproject.toml`, `conftest.py` and `.github/workflows/ci.yml` at 1291f13.

## Acceptance criteria

- [ ] On a fresh clone, `uv sync --all-packages --all-extras` succeeds and
      `uv run toft --version` prints toft's version and exits 0.
- [ ] `pyproject.toml` requires Python `>=3.12,<3.13`, declares
      `[tool.uv.workspace] members = ["plugins/*"]`, and `uv.lock` is committed.
- [ ] A unit test reads `pyproject.toml` and fails when the base dependencies are anything but
      `pyarrow` and `tzdata` (Windows only), when a dependency has no lower bound or no cap on
      the next major, or when `oracledb`, `psycopg`, `paramiko` or `exchangelib` appears in the
      base dependencies or in main's extras.
- [ ] `uv run ruff check .` and `uv run ruff format --check .` pass, with line length 100 and
      the rules `E F I B UP SIM`, README code blocks included.
- [ ] pytest runs with `--strict-markers` and declares the markers `integration`, `e2e`,
      `oracle`, `postgres` and `sftp`; an unknown marker fails the run.
- [ ] `uv run pytest -m "not integration and not e2e" -n logical --dist worksteal` passes.
- [ ] The root `conftest.py` gives every test its own temporary `TOFT_HOME` and unsets
      `TOFT_TENANT`; a test asserts that `TOFT_HOME` lies under its own `tmp_path` and that two
      tests never share one.
- [ ] After a full test run, `git status` shows no new or changed files: no state is written
      into the repository.
- [ ] CI runs for every pull request on Linux, macOS and Windows: it fetches the SHA-256 repository
      with plain git (never `actions/checkout`), runs `uv sync --locked`, lint and the unit
      tests, and fails the pull request when any step fails.
- [ ] `README.md` says how to set up (`uv sync`), lint and test; the Checks section of
      `AGENTS.md` lists only commands that now run; ticket 01 is `Status: done`, criteria ticked.
