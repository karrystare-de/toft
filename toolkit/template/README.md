# toolkit/template: shared code, generators and CI helpers for the kits

For whoever builds kits; to use a kit you need none of this.

Nothing here ships on its own. These files keep the kits under `../tools/` and `../utils/`
consistent, and tell CI what a change touches.

| File | What it is | Run it |
|---|---|---|
| `kit_common.py` | The shared block every tool script carries between `# --- kit common: begin` and `# --- kit common: end ---`: settings reader, `.env` loader, secret scrubbing (`clip` scrubs, then cuts), the header parser (`header_pairs`), network and TLS pre-check, `tls_context`, the HTTP session (`http_session`, `kerberos_auth`), write tests and clean-up (`write_then_delete`, `clean_up`), report, JSON output, flags and exit codes. | not directly |
| `kit_util.py` | The shared block every utility script carries between `# --- kit util: begin` and `# --- kit util: end ---`: settings, common flags, report (a failure with no hint takes its code's hint from `ERRORS`), scrubbing (`clip` scrubs, then cuts; `failure_reason`), `network_hint`, `tls_context`, `url_login`, `open_url` and `read_url`, `read_utf8`, `write_atomic`, `parse_duration`, `short_duration`, `human_size`, `serve()`, and `run_standalone`, which runs a kit's `process` with `Config` from `.env` and `Params` from the command line, printing its `progress` lines as they come. | not directly |
| `blocks/` | Named blocks: helpers only some utilities need (`database.py`, `excel.py`, `s3.py`, `schema_registry.py`, ...). A utility carries one between `# --- <name> block: begin (from template/blocks/<stem>.py; do not edit) ---` and `# --- <name> block: end ---`, where the name is the file's stem with `_` as a space. A block holds no imports: the utility imports what it uses. A block that can stop a run lists its codes in one `<NAME>_ERRORS` table (`DB_ERRORS`, `READER_ERRORS`, ...), which the utility's `ERRORS` takes whole (`*DB_ERRORS`). | not directly |
| `sync_common.py` | Copies `kit_common.py` into every tool script, `kit_util.py` into every utility script, and each named block into the utilities that carry its markers. | `uv run python template/sync_common.py` (`--check` only reports, and exits 1 when a copy differs) |
| `gen_readmes.py` | Writes each kit's `README.md` from its docstring, `.env`, error table (`RULES`, or `ERRORS` and `EXAMPLES` for a utility), the `Config` and `Params` fields of a kit with `process`, `[tool.kit]` and the tables in `../README.md`. Keeps the hand-written notes between the notes markers. | `uv run python template/gen_readmes.py` (`--check` only reports, and exits 1 when a README is stale) |
| `readme_notes.py` | The first notes for each kit, used only when a README has no notes section yet. | not directly |
| `changed_items.py` | Which kits a change touches, so CI tests and bundles only those, and how CI shares them out: the bundle runners' kits (`bundle_parts`) and the Windows test runners' test paths (`test_parts`); with `--live-workflow`, which live jobs to run. | by CI: `python3 toolkit/template/changed_items.py --base <sha> --head HEAD` |
| `live.sh` | Runs a fresh copy of a kit as a user would (`uv run <kit>.py`) and checks its exit code, for the live jobs. | by CI: `bash toolkit/template/live.sh <kit> <exit> [args...]` |
| `with_deps.py` | Runs a command with a kit's own dependencies (one `--with` each), so a live job's demo file, bucket or test server uses the releases the kit asks for. | by CI: `python3 toolkit/template/with_deps.py <kit> <command> [args...]` |

## Changing a shared block

1. Edit `kit_common.py`, `kit_util.py` or the file in `blocks/`, never the copy inside a script.
   A check fails when a copy differs.
2. Run `sync_common.py`, then the toolkit tests (`uv run pytest -m "not integration"`).
   `tests/test_kit_common.py` and `tests/test_kit_util.py` test the blocks themselves; each
   kit's tests cover its copy.
3. If you changed a flag, exit code or common error, run `gen_readmes.py` too: every README
   lists them.
4. Keep it standard library only, Python 3.12, and working on Linux and Windows: it runs on
   machines with nothing but the bundle. A test fails when a block imports anything else.
5. A named block's file starts with the imports it needs to lint on its own (the standard
   library and `kit_util` names); everything between its markers is copied, imports never.
   A setting it reads is named from the utility (`f"{SCRIPT_NAME.upper()}_URL"`) or from a
   `prefix` argument, so each utility keeps its own `.env` keys.

## Changing a README

- Text above the notes markers is generated: change `gen_readmes.py` (or the kit's `.env`,
  error table, docstring or `[tool.kit]`) and regenerate.
- Text between the markers is yours: edit it in the README directly. CI runs
  `gen_readmes.py --check`, which fails when the generated part is stale.
