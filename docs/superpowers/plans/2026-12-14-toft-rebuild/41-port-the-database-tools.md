# 41: Port the database tools

**What to build:** debox's 26 database tools work in toft's toolkit. Each is a standalone
script the owner runs with `uv run <name>.py`, or as a bundle on another machine, to log in,
run one trivial query and report the account's identity and permissions. Each comes with its
tests, its generated README and, where debox had one, its live run against a throwaway
service. They are ported as they are: the importable interface comes in ticket 77.

**Blocked by:** 40 The toolkit project

**Status:** done

**Design:** "Toolkit and kits", "What stays"

**Port from:** Not marked in the index. debox `toolkit/tools/` at 1291f13: the Databases
table of `toolkit/README.md`, the tools' notes in `toolkit/template/readme_notes.py`, and
their steps in the `sql` and `nosql` parts of `.github/workflows/toolkit-live.yml`.

## Acceptance criteria

- [x] These 26 tools are in `toolkit/tools/`, each with exactly `.env`, `<name>.py`,
  `pyproject.toml`, a generated `README.md` and `tests/`: postgres, mysql, mssql, oracle,
  sqlite, duckdb, db2, snowflake, clickhouse, trino, presto, hana, teradata, redshift,
  databricks, hiveserver2, bigquery, vertica, mongodb, cassandra, elasticsearch, neo4j,
  couchbase, dynamodb, cosmosdb and influxdb.
- [x] Each behaves as in debox: `--info`, `--perms`, `--all`, `--json`, `--env FILE`,
  `--ask`, `--timeout`, `--deadline`, `--strict`, `--quiet`, `--self-test` and `--version`;
  exit codes 0, 1, 2, 3, 4 and 130; a shipped `.env` stops with `PLACEHOLDER_SETTING` (exit
  2); each `RULES` code carries a hint naming the `.env` key to change.
- [x] Each tool's tests pass on Linux and Windows with a fake driver (no network, no
  database): a good login with `--all`, each `RULES` code, missing settings, and no password or
  token in the output, including inside a URL or a connection string. The DB-API tools use the
  harness's shared SQL tests.
- [x] Every `.env` holds only empty values or `<placeholders>`; every dependency has a lower
  bound and a cap on the next major; every `pyproject.toml` has
  `requires-python = ">=3.12,<3.13"`.
- [x] `uv run python template/sync_common.py --check` and `template/gen_readmes.py --check`
  pass, and each README keeps debox's hand-written notes, in toft's names.
- [x] `kit list --tag database` lists all 26. `kit bundle NAME --mode package` builds each for
  `--target linux` and `--target windows`, and in CI each bundle builds its venv with no
  network and stops at the placeholder `.env` with exit 2. `kit bundle oracle --mode package
  --with-client` adds Oracle Instant Client, and any other tool refuses `--with-client`.
- [x] The live run starts the tools debox ran against service containers (postgres, mysql and
  mariadb, mssql, clickhouse, trino, sqlite, duckdb, mongodb, cassandra, elasticsearch, neo4j,
  dynamodb and influxdb): `--all` exits 0, and a wrong password exits 3.
- [x] No `debox` name is left in these folders, and the toolkit README's Databases table
  lists the 26 tools.
- [x] The ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 40: debox's teradata tool depends on `teradatasql>=20.0` with no
  cap, which the kit contract now refuses (every dependency needs a lower bound and a cap on
  its next major). Port it as `teradatasql>=20.0,<21` (or the cap of the version you test).
- 2026-12-17, after review: fixed on the same branch.
  - Secrets: a token in a query string with no scheme (`DUCKDB_PATH=md:shop?motherduck_token=...`)
    and the `+`-decoded form of a URL password (`MONGO_URI=mongodb://u:pa+ss%2Bword@h/`) were
    printed; the shared block (and kit_util) now finds and scrubs both, and every tool's leak
    test tries a form-encoded secret. oracle scrubs `ORACLE_WALLET_PASSWORD`, and `--ask` now
    prompts for `ORACLE_PASSWORD` (or stops with `NO_TERMINAL`) like the other tools.
  - Hints: presto's `AUTH_FAILED` hint named `PRESTO_TOKEN` and `PRESTO_CERT`, which its `.env`
    lacks; the dead jwt and cert branches are gone, and the kit contract refuses a hint naming a
    key with the tool's prefix that `.env` does not have. The network hint is one shared
    `network_hint(...)` (oracle used to paste it six times), mssql's names its keys, and mysql's
    `HOST_NOT_ALLOWED` hint no longer reads as an account named `MYSQL_USER`.
  - Tests and helpers: one `FakeDownloads` fixture in `toolkit/conftest.py`; one error-table
    reader, `toft_kit.errortable`, for the README generator, the contract and the tests; the
    contract names any shared SQL check a DB-API tool's tests leave out.
  - Live runs: `live.sh` waits for a starting service (`LIVE_WAIT=<seconds>`) instead of eight
    pasted loops, the mssql and dynamodb-local images are pinned, and the DuckDB step reads its
    duckdb range from the tool. As in debox, trino and cassandra (no authentication) and sqlite
    and duckdb (local files) have no wrong-password run, and dynamodb-local takes any keys, so
    a missing table (exit 2) stands in for it.
  - Names: the tools are "connection probes" (titles, notes, READMEs) and the live jobs are
    "Toolkit live runs". mysql's `cryptography` is `>=51,<52`, the release `kit bundle` resolves
    for both targets.
