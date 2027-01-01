# toolkit/tools: one folder per tool

Each folder here is a **tool**, one of the two kinds of kit: a small script that answers a
single question about one kind of system, such as "can I log in to this server, and what can
my account do?". A tool runs by itself on any machine with `uv`, or with no Python or network
at all when it is bundled as a package. It never imports toft or `toft_kit`.

This page is for people who add or change tools. To *use* a tool, read the `README.md` inside
its folder, or the [toolkit README](../README.md). Utilities live in [`../utils`](../utils/README.md)
and follow the same contract.

## What a kit folder holds

```
mysql/
  .env            settings, with empty values or <placeholders> only
  mysql.py        the script: docstring, the shared block, RULES, check(), main()
  pyproject.toml  dependencies, [tool.uv] package = false, and [tool.kit] metadata
  README.md       generated user guide, with a hand-written notes section
  tests/          the tool's tests (test_mysql.py); never bundled
```

Those names are the whole contract. `kit` refuses a folder with anything else in it
(`unexpected: ...`) or without its `.env` or script (`missing: ...`), and folders that start
with `.` or `_` are skipped. `README.md` is the only optional file, and it ships in the zip
next to the script; so do the data files a kit names in `[tool.kit] data`. `tests/` stays in
the source tree: no zip, package or wheel install ever contains it. A name is used once: a
name in both `tools/` and `utils/` is refused.

| File | Who writes it | Rules |
|---|---|---|
| `.env` | you | Every key uses the tool's prefix (`MYSQL_`), plus `SHOW_INFO` and `SHOW_PERMISSIONS`. A comment above each key says what it is. Values are empty or `<placeholder>`: `kit bundle` refuses anything else, so real credentials never reach Git or a zip. |
| `<tool>.py` | you, except the shared block | The block between `# --- kit common: begin` and `# --- kit common: end ---` is a copy of `toolkit/template/kit_common.py`. Never edit it in place. |
| `pyproject.toml` | you | `requires-python = ">=3.12,<3.13"`. Each dependency has a lower bound and a cap on the next major (`psycopg[binary]>=3.2,<4`). |
| `README.md` | `template/gen_readmes.py`, plus you between the notes markers | Regenerate after any change to `.env`, `RULES`, the docstring or `[tool.kit]`. |

## How a tool behaves

Every tool gets the same command line, output and exit codes from the shared block, so users
learn one tool and know them all.

- Flags: `--info`, `--perms`, `--all`, `--json`, `--env FILE`, `--ask`, `--timeout S`,
  `--deadline S`, `--strict`, `--quiet`, `--self-test`, `--version`.
- Steps run in order: settings, network pre-check (proxy aware, with TLS certificate facts for
  HTTPS), login, one trivial probe, then info and permission probes when asked.
- Exit codes: 0 ok, 1 network or other failure, 2 invalid settings, 3 login or permission,
  4 driver problem, 130 interrupted.
- Every step, item, warning, error message and hint is scrubbed of the passwords and tokens the
  tool read, including ones embedded in URLs and connection strings.
- `--json` prints one object with `schema_version`, `tool`, `build`, `ok`, `exit_code`,
  `steps`, `info`, `permissions`, `warnings`, `error`, `failed_after` and `duration_ms`.

## Adding a tool

1. **Pick the name and prefix.** The folder name is the script name and the `kit bundle`
   name: lower case letters and digits (`hiveserver2`, not `hive-server-2`). Pick one `.env`
   prefix (`HS2_`) that no other kit uses.
2. **Copy the closest tool**, or start from the sample in `toolkit/tests/kit_samples.py`.
   Rename the folder, the script and every key.
3. **Write `pyproject.toml`:**

   ```toml
   [project]
   name = "kit-hiveserver2"
   version = "0.1.0"
   requires-python = ">=3.12,<3.13"
   dependencies = ["impyla>=0.19,<1"]

   [tool.uv]
   package = false

   [tool.kit]
   title = "HiveServer2 connection probe"
   summary = "Log in to HiveServer2, select 1, print databases."
   engine = "hiveserver2"
   script = "hiveserver2.py"
   tags = ["database", "connection", "hive", "hadoop"]
   ```

   Add `glibc = "2.28"` to `[tool.kit]` only if the driver has no manylinux2014 wheel.
4. **Write the script.**
   - Start with the docstring (its paragraphs after the title become the README's "What it
     is"), then `from __future__ import annotations` and the two marker lines.
   - Run `uv run python template/sync_common.py` to fill in the shared block.
   - `RULES` maps driver errors to stable codes: `(regex, CODE, exit, message, hint)`. The
     hint names the `.env` key to change. Put specific patterns before general ones.
   - `check(ctx)` reads settings with `ctx.env` (`integer`, `seconds`, `boolean`, `flag`
     and the other readers in the shared block), adds steps to `ctx.report`, calls
     `check_tcp(...)` before the driver, and registers cleanup on `ctx.stack`.
   - Import the driver inside `check` with `require_driver("module", "<tool>.py")`, never at
     the top, so `--help`, `--version` and the placeholder check work without it. Accept
     `ctx.driver` as an override so tests can pass a fake.
   - Info and permission probes go through `ctx.probe(...)`: a probe the account may not run
     shows "not visible" and does not fail the run (unless `--strict`).
   - Anything that writes (a test file, message or key) is off by default behind a
     `*_WRITE_TEST=1` or `*_SEND_TEST=1` key, and uses `write_then_delete(...)` so a failed
     clean-up is reported.
   - Never send a password over plain text by default: refuse with `PLAIN_PASSWORD` unless
     `*_ALLOW_PLAIN=1`.
   - Errors raised by you use `bad_setting(...)` (exit 2) or `CheckError(code, exit, ...)`.
     Messages never contain passwords, tokens, connection strings or bind values.
5. **Write `.env`** with a comment above every key, empty values or `<placeholders>`. The comment is
   a sentence: `# KEY=value` and `KEY=  # value` are values, and refused.
6. **Add the tool to the Tools table** in [`../README.md`](../README.md). The README generator
   reads its "Probes" and "Also covers" columns.
7. **Generate the README:** `uv run python template/gen_readmes.py`. Then add 3 to 5
   hand-written notes, in `template/readme_notes.py` before the first run or between the
   notes markers in its `README.md` after: the questions people really ask, such as which
   port, which auth mode, or what a cloud variant needs. A README without notes fails the kit
   contract.
8. **Write tests** in `toolkit/tools/<tool>/tests/test_<tool>.py`, with a fake driver built
   on `toolkit/tests/tool_harness.py` (`load_script`, `run_json`, `Recorder`, `FakeCursor`,
   `FakeConnection`, `FakeRequests`, `isolate`) and the helpers in
   `toolkit/tests/tool_checks.py`. A DB-API tool imports the shared checks from
   `toolkit/tests/sql_checks.py` and only defines its `SPEC`. It imports every shared check,
   since pytest runs only the ones a test file imports; the kit contract names any it leaves
   out:

   ```python
   from sql_checks import (  # noqa: F401 (pytest collects the shared checks here)
       test_denied_probe_is_not_visible,
       test_every_rule_code_is_tried,
       test_missing_and_placeholder_settings_exit_2,
       test_missing_driver_exit_4,
       test_ok_with_all_probes,
       test_rules,
       test_secret_in_a_url_or_connection_string_is_scrubbed,
       test_secret_scrubbed_from_driver_errors,
       tool_fixtures,
   )
   from tool_checks import SECRET

   SPEC = {
       "env": {"HS2_HOST": "h", "HS2_USER": "u", "HS2_PASSWORD": SECRET},
       "module": "impala",
       "rules": [("Invalid username or password", "AUTH_FAILED", 3)],
       "probe": ("show grant", "Permission denied"),
   }
   tool, rule = tool_fixtures("hiveserver2", SPEC)
   ```

   Cover a good login with `--all`, each `RULES` code (`test_every_rule_code_is_tried` fails
   on a code no case tries; `tool_checks.untried_codes` does the same for a tool's own rules
   test), missing settings, and that no secret appears in the output, also inside a URL or a
   connection string (`tool_checks.leaky_errors`). Tests run in parallel processes: never
   bind a port, close it and use it later; use `toolkit/tests/ports.py` (`closed_port()`,
   `reported_port()`, `serve_on_unused_port()`) and `toolkit/tests/loopback.py` instead.

## Checking a tool

From `toolkit/`:

```sh
uv run pytest -m "not integration" -n logical --dist worksteal   # all toolkit tests, in parallel
uv run pytest tools/<tool>/tests                    # just yours
uv run pytest tests/test_kit_contract.py            # the contract, for every kit
uv run python template/sync_common.py --check       # shared block up to date
uv run python template/gen_readmes.py --check       # READMEs up to date
uv run ruff check . && uv run ruff format --check .
uv run kit show <tool>                              # metadata, files, .env keys
uv run kit bundle <tool> --mode package --target linux
uv run kit bundle <tool> --mode package --target windows
uv run kit verify dist/<tool>-package-linux.zip     # checksum, placeholders, staleness
```

The kit contract (`tests/kit_contract.py`) checks each kit's metadata, that every dependency
has a floor and a cap, that the script imports only the standard library at its top level and
never toft or `toft_kit`, its shared block, its `.env`, its README, its row in the toolkit
README, that each hint in a tool's `RULES` (or `KNOWN_ERRORS`) names one of its `.env` keys,
that `--help` works with plain Python and the shipped `.env` stops at exit 2, and that no
`uv.lock` is committed (`uv run` in the folder writes one; `toolkit/.gitignore` keeps it out).

Then try the bundle as a user would, in a copy outside the repository:

```sh
unzip dist/<tool>-package-linux.zip -d /tmp/try && cd /tmp/try/<tool>
./run.sh --self-test      # every driver imports, offline
./run.sh                  # exit 2, PLACEHOLDER_SETTING: the .env is still empty
# fill in .env, then
./run.sh --all
```

Never fill in the `.env` under `toolkit/tools/`. `kit bundle` would refuse to build, and the
values could be committed.

## What CI runs

- **Toolkit CI** (`.github/workflows/toolkit.yml`), only when something under `toolkit/`,
  `toolkit-live.yml` or `.github/scripts/ci_changes.py` changes, on Linux and Windows: lint, the shared block and README checks, and the tests of
  the kits the change touches (`template/changed_items.py` picks them), with the kit contract.
  A change to the kit package or the test harness runs everything; a change in `template/`
  runs the kit's own tests. A `uv.lock` change runs the kits whose packages changed (directly
  or through a package they use), and a test helper such as `tests/sql_checks.py` runs the
  kits whose tests import it. Then it builds a package bundle of each changed kit for Linux
  and Windows and runs it with no network: a tool must stop at `PLACEHOLDER_SETTING` (exit 2)
  and pass `--self-test` (exit 0). Each runner builds and runs four kits at a time, and a
  large change is dealt over up to six runners per system (one per 20 kits). The main CI
  (`ci.yml`) skips its steps for a change that touches only the toolkit and its workflows;
  `.github/scripts/ci_changes.py` decides, counting a moved file at both its old and new
  path, and a test keeps that list and the workflows' path filters in step.
- **Live runs** (`.github/workflows/toolkit-live.yml`): real servers in containers. Only the
  jobs that run a changed kit, or whose own steps changed, start. Add a job (or a step in the
  job for its family) if your tool's server runs in a container: one good run with `--all`,
  one wrong password (exit 3), and one bad setting (exit 2). Run the tool with
  `bash toolkit/template/live.sh <tool> <exit> [args...]`, which runs a fresh copy of it with
  the step's `env` settings; the picker finds the kits a job runs by that call. Put
  `LIVE_WAIT=<seconds>` before it for a service that is still starting: the run is retried
  until it exits as expected or the time is up.

## How tools reach users

- **`kit`** (`toolkit/src/toft_kit/`): `kit list`, `show`, `bundle`, `verify`, `cache` and
  `doctor`. It finds kits here when run inside a checkout, or in the copy installed with it.
- **toft**: the toolkit plugin ([`plugins/toolkit`](../../plugins/toolkit/README.md)) has the same
  commands, and an operation for each kit. It reads this folder, so a new tool needs no code
  there: only its extra and its line in `toolkit/kits.json`, the index toft starts from, which a
  script writes. After you add a kit or change its `pyproject.toml`, run this from the
  repository's root and commit what it changed (`uv lock` only when the kit's packages did):

  ```sh
  uv run --no-project python scripts/gen_kit_extras.py && uv lock
  ```

  Until you do, calling the kit in toft is `KIT_INDEX_STALE` when its packages or its interface
  changed. The rest of toft, and the kit on its own, work.
