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

A converted utility splits what it does from how a person runs it, so a program can import
its script and call it. It defines three things:

- `Config`: a frozen, `kw_only` dataclass of the settings that have no command-line twin,
  each read from `.env` as `<PREFIX>_<FIELD>`. A secret field is marked
  `field(metadata={"secret": True})`.
- `Params`: a frozen, `kw_only` dataclass of what one run is given. A file it reads or writes
  is marked `field(metadata={"file": "input"})`, `"output"` or `"output_dir"`. Other keys say
  how the command line shows it: `positional`, `flags`, `help`, and `env` for an argument
  that falls back to its `.env` key.
- `process(config, params) -> dict`: the work only. It never reads `.env`, parses arguments,
  prints or picks where files go. It returns the findings (the `result` of `--json`), with
  a `warnings` list, and raises `UtilError` or `bad_input(...)`; a failure found after some
  findings passes them as `result=`.

`main` hands the three to `run_standalone`, from the shared block. It builds `Config` from
`.env` and `Params` from the command line (local paths as given), calls `process`, then
prints the report and exits as `run` does. Two optional hooks stay out of `process`:
`prepare(config, params, report)` does what only a person at a terminal needs (an output
beside the input, a passphrase prompt, text piped in), and `render(params, result)` turns the
findings into the lines a person reads. `csvdoctor` is the example:

```python
@dataclass(frozen=True, kw_only=True)
class Config:
    fallback: str = "cp1252"  # CSVDOCTOR_FALLBACK
    show: int = 20  # CSVDOCTOR_SHOW


@dataclass(frozen=True, kw_only=True)
class Params:
    file: Path = field(metadata={"file": "input", "positional": True, "env": True})
    fix: bool = False
    out: Path | None = field(default=None, metadata={"file": "output_dir"})


def process(config: Config, params: Params) -> dict[str, Any]: ...


def main(argv=None, environ=None) -> int:
    return run_standalone(
        Config,
        Params,
        process,
        argv,
        environ,
        description="CSV doctor: ...",
        prepare=prepare,
        render=render,
    )
```

Called from Python, it needs no `.env` and prints nothing:

```python
config, params, process = load_interface(Path("utils/csvdoctor/csvdoctor.py"))
found = process(config(), params(file=Path("in.csv"), fix=True, out=Path(".")))
```

The converted utilities are csvdoctor, filecrypt, fixedwidth, jsonflatten, netpath, pdftools,
regextest, splitfile and xmltable; their READMEs list each field under "Use it from Python".
The rest still use `work(ctx)` (step 3 below) until they are converted.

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
5. **Add a row** to the Utilities table in [`../README.md`](../README.md).
6. **Add notes** to `UTIL_NOTES` in `template/readme_notes.py`, then run
   `uv run python template/gen_readmes.py`.
7. **Write tests** in `<name>/tests/test_<name>.py` with real inputs: call
   `module.main(["--json", ...], environ)` (or `run_util` from `tool_harness.py`) and read the
   JSON. Cover the happy path, each error code, no input, and that no secret is printed.
   A converted utility also calls `process` directly, with no `.env` and nothing printed;
   `load_interface(path)` in `tool_harness.py` gives its `Config`, `Params` and `process`
   without running it. `tests/test_kit_contract.py` checks the contract for every kit
   (for a converted one: frozen `kw_only` `Config` and `Params`, known file markers, and
   `.env` keys that match the fields): among other things, each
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
