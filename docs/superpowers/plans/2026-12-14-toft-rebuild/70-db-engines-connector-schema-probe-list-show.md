# 70: db: engines, connector schema, probe, list, show

**What to build:** The owner adds an Oracle, PostgreSQL or SQLite profile to the vault, tests
it, and sees what the database holds: `db.probe` logs in and says what the login may do,
`db.list` lists the objects at the source, and `db.show` gives one object's columns and DDL.
The `toft-db` plugin's light part works in main without any driver; every call that touches a
driver runs as a job in a runtime that installs only that platform's feature, such as
`db[oracle]`.

**Blocked by:** 19 The vault, 21 File sources and targets, 23 Worker cursors, 27 Selection, auto
install, expiry, locks and the runtime executor

**Status:** ready-for-agent

**Design:** "db (`toft-db`)", "The same verbs for every module that connects to something",
"Features", "Layout (the toolkit is the template)", "Vault and connectors (module `vault`,
main)", "Settled when it was built (Task 17a)", "Settled when it was built (Task 17b)"

**Port from:** debox plan Task 25; the old engines, catalog collectors, DDL export and probe
at `git show dc3289409f21:src/debox/modules/database/` (debox has no db plugin at 1291f13).

## Acceptance criteria

- [ ] The `toft-db` plugin has the features `db` (pyarrow), `db[oracle]` (oracledb),
      `db[postgres]` (psycopg) and `db[sqlite]` (none). Its light part imports with only
      `toft` installed, its generated README has a "runs in" column, and it is in the `main`
      extra and `FIRST_PARTY`.
- [ ] `DbConfig(FetchConfig)` and the connector configs `OracleConfig(arraysize=10_000,
      prefetchrows=10_001, fetch_lobs=False, call_timeout_ms=None, number_scale=10)`,
      `PostgresConfig(itersize=10_000, statement_timeout_ms=None, number_scale=10)` and
      `SqliteConfig()` are in `connector_configs`; every field has a default, and the dsn,
      host, service and user go in the profile's settings.
- [ ] `db.connector_schema(platform, values=None)` (main, hidden, S0) gives each field's name,
      type, default and help, and refuses bad values: `toft vault add erp --platform oracle
      --connector arraysize=abc` is `INVALID_CONFIG`, a misspelt field gets its close name, and
      no driver is imported.
- [ ] `db.probe(profile)` (runtime, S0) logs in, runs one trivial call and reports what the
      login may do; it plans the profile's engine feature (`db[oracle]` for an `oracle`
      profile), and `toft vault test NAME` reaches it. A refused login is `LOGIN_FAILED` with a
      hint.
- [ ] `db.list(profile, schema=None, pattern=None)` and `db.show(profile, object)` (runtime,
      S0) return reports, not data: the objects at the source, and one object's columns and
      its DDL as text; `to_arrow()` works on them.
- [ ] Connector values layer class default < the profile's `connector` values < the call's
      (`oracle={...}`, `postgres={...}`), shown by a test per engine.
- [ ] No password, connection string or bound value appears in a report, error, run history
      or log: a test plants a password in a profile and a driver error, and searches every
      output.
- [ ] Offline, a runtime without a platform's packages fails with `PACKAGES_UNAVAILABLE`,
      whose hint names `toft runtimes download db[oracle]`; the README says to download each
      platform's feature before working offline.
- [ ] Unit tests use fake drivers and no network; integration tests against real databases are
      marked `integration` plus `oracle` or `postgres`.
- [ ] Profile names complete and take `@last`, missing params are asked for in a terminal, and
      `--json` prints the result contract.
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 10's review: an SQLite profile's database file is an `OutsidePath`
  param; add the field to `OUTSIDE_FIELDS` in `scripts/architecture.py`, keyed by module, then
  by params class (ticket 10 keyed it by class, so a field of another class is refused), and
  declare what it reaches in its metadata, `field(metadata={"outside": Outside(...)})`
  (`toft.core.scoped_paths.Outside`: a file to read by default; `folder=True` for a folder and
  what is inside it; `write=True` only if the operation writes or removes it). SQLite writes
  its journal beside the file, so a profile that writes declares `Outside(write=True)`; one
  only read is opened read-only.
