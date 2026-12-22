# toolkit/utils: one folder per utility

A **utility** is the other kind of kit: a one-script quick fix that is not a connection probe,
such as a port listener, a file peek, a JWT decoder or a certificate generator. It ships
exactly like a tool in [`../tools`](../tools/README.md) (`kit bundle <name>`, slim, box or
package mode) and follows the same folder contract: `.env`, `<name>.py`, `pyproject.toml`, a
generated `README.md` and its `tests/`, and nothing else. To *use* a utility, read the
`README.md` inside its folder.

## How a utility differs from a tool

| | Tool (`tools/`) | Utility (`utils/`) |
|---|---|---|
| Shared block | `template/kit_common.py`: settings, network pre-check, login, probe, info, permissions | `template/kit_util.py`: settings, flags, report, scrubbing, atomic writes, `serve()` |
| `[tool.kit]` | no `kind` | `kind = "utility"` and `shape = "check" \| "oneshot" \| "server"` |
| Shipped `.env` | placeholders; a run stops with `PLACEHOLDER_SETTING` | empty values; defaults live in the script, so it runs as shipped |
| URL settings | as the driver reads them | a user or password in a URL is percent-encoded (`@` is `%40`, `/` is `%2F`); typed raw, the run stops with `BAD_SETTING` before anything connects |
| Targets shown | — | a target shown whole (netpath, proxycheck) shows its login, its fragment and each path segment that looks like a credential (a token known by its shape, or 16 or more letters and digits, mixed) as `***`: the host port block's `shown_target`; `/health` stays |
| Flags | `--info --perms --all --ask --timeout --deadline --strict ...` | `--json --quiet --env --self-test --version`, plus `--duration` for servers and the utility's own arguments |
| `--json` | tool report, `schema_version` 1 | `schema: "kit-utility-report"`, `schema_version` 1, `result` holds the findings |
| Exit codes | 0 ok, 1 failure, 2 settings, 3 login, 4 driver, 130 interrupted | 0 ok, 1 failure, 2 settings or input, 3 refused, 4 dependency, 130 interrupted |

Names are unique across `tools/` and `utils/`: `kit` refuses a name used in both.

## Config, Params and process

A kit splits what it does from how a person runs it, so a program can import its script and
call it. It defines three things:

- `Config`: a frozen, `kw_only` dataclass of the settings that have no command-line twin,
  each read from `.env` as `<PREFIX>_<FIELD>`.
- `Params`: a frozen, `kw_only` dataclass of what one run is given. A field marked `env` is
  an argument that falls back to its `.env` key when the command line leaves it out. Given,
  even as `0`, empty or false, the argument wins.
- `process(config, params) -> dict`: the work only. It never reads `os.environ` or `.env`,
  parses arguments, prints or prompts. It returns the findings (the `result` of `--json`),
  with a `warnings` list, and raises `UtilError` or `bad_input(...)`. A kit that shows lines
  as it works takes `process(config, params, progress=None)`: it calls `progress(line)` for
  each one, and `run_standalone` passes a function that prints it. Called from Python,
  `progress` is left out (nothing is shown) or is the caller's own.

Each field says the rest in its `metadata`:

| Key | On | Means |
|---|---|---|
| `file` | Params | `"input"`, a file it reads; `"output"`, a file it writes; `"output_dir"`, a folder it writes into |
| `positional`, `flags`, `help` | Params | how the command line shows it; the help of an `env` field names its key |
| `env` | Params | falls back to `<PREFIX>_<FIELD>` in `.env` |
| `choices` | Params | `False`: a `Literal` field takes any text on the command line, and `process` says what it takes |
| `command_line` | Params | `False`: no argument of its own; `prepare` or a program fills it in |
| `by_hand` | Params | a function of the given values that fills the field in when it is not given; its docstring says how, for the README |
| `unrecorded` | Params | it holds data, not what to do with it: toft's run history keeps how many it was given, never the values |
| `range` | both | `(low, high)`: a `.env` value outside it is `BAD_SETTING`, naming the key and the range |
| `seconds` | both | a `.env` value is a number of seconds above 0 |
| `secret` | Config | never shown: scrubbed from every message |
| `placeholder_ok` | Config | a value left as its `<placeholder>` counts as empty |

A field marked `by_hand` has no default, so `process` always gets a real value: called from
Python, the caller gives it. A setting that cannot be read is reported after a missing input
and after an input file that does not exist, as the kits always did, with the hint
"Fix <KEY> in .env, or leave it empty for the default.". A hint written in `process` names
the field and its flag with `given_as(Params, "force")` ("`force` (--force)"), and a failure
raised with no hint takes its code's hint from `ERRORS`, however `process` is called.

`main` hands the three to `run_standalone`, from the shared block. It builds `Config` from
`.env` and `Params` from the command line (local paths as given), calls `process`, then
prints the report and exits as `run` does. `missing=(message, hint)` is what a run that
lacks a required input is told. Two optional hooks stay out of `process`:
`prepare(config, params, report)` does what only a person at a terminal needs (a passphrase
prompt, text piped in), and `render(params, result)` turns the findings into the lines a
person reads, for a kit that shows them at the end. Findings that must survive a failure
or Ctrl-C go in `with carrying(found):`, so the report still shows them (and `--json`'s
`result` keeps them). `csvdoctor` is the example:

```python
@dataclass(frozen=True, kw_only=True)
class Config:
    fallback: str = "cp1252"  # CSVDOCTOR_FALLBACK
    show: int = field(default=20, metadata={"range": (0, 100_000)})  # CSVDOCTOR_SHOW


def beside_file(given: Mapping[str, Any]) -> Path:
    """the folder the CSV file is in"""
    return given["file"].parent


@dataclass(frozen=True, kw_only=True)
class Params:
    file: Path = field(metadata={"file": "input", "positional": True, "env": True})
    fix: bool = False
    out: Path = field(metadata={"file": "output_dir", "by_hand": beside_file})


def process(config: Config, params: Params) -> dict[str, Any]: ...


def main(argv=None, environ=None) -> int:
    return run_standalone(
        Config,
        Params,
        process,
        argv,
        environ,
        description="CSV doctor: ...",
        missing=("Name a CSV file.", "uv run csvdoctor.py <file>"),
        render=render,
    )
```

Called from Python, it needs only the kit's script: no `.env`, and nothing is printed.

```python
import importlib.util
import sys
from pathlib import Path

# Load the script as a module: main() does not run.
spec = importlib.util.spec_from_file_location("csvdoctor", "csvdoctor.py")
csvdoctor = sys.modules["csvdoctor"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(csvdoctor)

params = csvdoctor.Params(file=Path("in.csv"), out=Path("."))
found = csvdoctor.process(csvdoctor.Config(), params)
print(f"{found['rows']} rows, {found['broken_total']} broken")
```

### `[tool.kit.interface]`: what toft reads without the script

toft lists every kit as an operation (`toft toolkit csvdoctor`), and imports a kit's script
only when that kit is described or run. So a kit with `process` says in its `pyproject.toml`
what the list needs, and a kit without it has no such table:

```toml
[tool.kit.interface]
writes = "fix"
platform = "csvdoctor"
settings = { fallback = "codec" }
```

| Key | Means |
|---|---|
| `writes` | `true`: a run writes files (an `output` or `output_dir` field). The name of a yes/no field (`"fix"`): it writes only with that field, which toft sets when it is told where the files go. Left out: it writes none |
| `platform` | the platform of the vault profiles that fill `Config` (`toft vault add NAME --platform csvdoctor`): the kit's own name, or another's when its profiles serve this kit too. Left out only when `Config` has no fields |
| `settings` | `Config` field = the profile's setting, for each whose names differ |

The kit contract holds the table to the script.

The kits with this interface are csvdoctor, filecrypt, fixedwidth, jsonflatten, netpath,
pdftools, regextest, splitfile and xmltable; their READMEs list each field under "Use it
from Python". The rest still use `work(ctx)` (step 3 below) until they gain it.

## Adding a utility

1. **Name it** like a tool: lower case letters and digits. Pick one `.env` prefix.
2. **Write `pyproject.toml`** with `kind = "utility"`, a `shape`, `title`, `summary`, `engine`
   (the group: `network`, `data`, `database`, `security`, `system`, `dev`...) and `tags`.
   Every dependency has a floor and a cap on the next major. Add the same dependencies to the
   `utils` group in `toolkit/pyproject.toml` (`uv add --group utils <package>` from
   `toolkit/`), so the utility's tests run against the real libraries.
3. **Write the script.** Docstring first (its paragraphs after the title become the README's
   "What it is"), then `from __future__ import annotations` and the two lines
   `# --- kit util: begin` / `# --- kit util: end ---`. Run
   `uv run python template/sync_common.py` to fill the block. After it:
   - standard library imports with `# noqa: E402`; third-party modules only through
     `need("module")` inside functions, so `--help` works with plain Python;
   - `EXAMPLES = ((command, what it does), ...)` and
     `ERRORS = ((code, exit, meaning, what to do), ...)` for the README;
   - `work(ctx)` reads settings with `ctx.env`, arguments with `ctx.args`, prints with
     `ctx.report.say(...)`, puts findings in `ctx.report.result`, and raises `UtilError` or
     `bad_input(...)`. Secrets go through `ctx.env.secret(...)` or `report.add_secret(...)`.
     A login or token in a setting's URL or in a URL argument is a secret already (its user
     info runs to the last `@` a host follows; `url_login(url)` splits it off). A utility
     whose job is to print what it is given (encode, curlconvert) passes
     `argument_secrets=False` to `run`;
   - a file the utility writes goes through `with write_atomic(path) as staging:`, so a
     reader never sees half of it; `parse_duration`, `short_duration` and `human_size` read
     and print durations and sizes the same way everywhere; `open_url` and `read_url` are the
     only way to the network over HTTP, so a test can stand in for it (pass `handlers` for
     one proxy or no redirects, `context` for TLS settings);
   - read a text file with `read_utf8(path)`: a file in another encoding stops with
     `NOT_UTF8` (list it in `ERRORS`) instead of a `UnicodeDecodeError`; read CSV with the
     `csv` module only after `wide_csv_fields()` (the csv fields block), or a field over
     128 KiB fails the file. The kit contract checks both;
   - servers call `serve(report, ctx.args.duration)` and log with `report.event(...)`;
   - `check_offline(report)` for `--self-test`: prove the dependencies work, no network;
   - a helper another utility already has lives in `template/kit_util.py` (every utility) or
     in a named block in `template/blocks/` (some utilities): add its markers,
     `# --- <name> block: begin (from template/blocks/<stem>.py; do not edit) ---` and
     `# --- <name> block: end ---`, and `sync_common.py` fills it. Never copy it by hand;
   - `main(argv=None, environ=None)` calls `run(...)` with the shape. A new utility defines
     `Config`, `Params` and `process` instead of `work(ctx)`, and `main` calls
     `run_standalone(...)` (see "Config, Params and process" above).

   The sample utility in `toolkit/tests/kit_samples.py` shows all of these.
4. **Write `.env`** with a comment above each key and empty values.
5. **Add a row** to the Utilities table in [`../README.md`](../README.md), and give toft what it
   reads: `[tool.kit.interface]` (above) in the kit's `pyproject.toml`, and its extra of the
   toolkit plugin and its line in `toolkit/kits.json`, with
   `uv run --no-project python scripts/gen_kit_extras.py && uv lock` from the repository's root.
6. **Add notes** to `UTIL_NOTES` in `template/readme_notes.py`, then run
   `uv run python template/gen_readmes.py`.
7. **Write tests** in `<name>/tests/test_<name>.py` with real inputs: call
   `module.main(["--json", ...], environ)` (or `run_util` from `tool_harness.py`) and read the
   JSON. Cover the happy path, each error code, no input, and that no secret is printed.
   A kit with `process` also has a test that calls it directly, with no `.env` and nothing
   printed; in the tests, `load_interface(path)` in `tool_harness.py` gives its `Config`,
   `Params` and `process` without running it. `tests/test_kit_contract.py` checks the
   contract for every kit (for one with `process`: frozen `kw_only` `Config` and `Params`,
   known file markers, `.env` keys that match the fields, and a `process` that never prints,
   prompts, reads `os.environ` or the command line, or exits): among other things, each
   `ERRORS` code must be named in the tests and have a hint, and a hint may name only keys
   in `.env`. A failure raised with no hint takes the first hint `ERRORS` gives its code
   (`table_hint`), so give one at the raise site only when it knows the cause better. The
   utilities with a database block share their refusal cases in `tests/db_checks.py`. The tests run in parallel
   processes, so never bind a port, read it and close it to use later: another test can take
   it meanwhile. Use `toolkit/tests/ports.py` instead: `closed_port()` for a port that must
   refuse connections, `--port 0` and `reported_port()` for a server that prints the port it
   took, and `serve_on_unused_port()` for a server that cannot take port 0.

## What CI runs

`toolkit.yml` runs when something under `toolkit/` changes: lint, the block and README
checks, the kit contract and the tests of the utilities the change touches, then a package
bundle of each of them for Linux and Windows, run with no network: `--help` and `--self-test`
must pass. A utility that talks to a service can have a live run in `toolkit-live.yml`, run
through `bash toolkit/template/live.sh <name> <exit> [args...]`.
