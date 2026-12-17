# 03: Contracts and catalogs

**What to build:** The two stable shapes every module builds on. Results and issues are
versioned contracts: a reader ignores fields it does not know and refuses any other schema
version, so stored run history and the console's calls stay readable as toft grows. The catalog
helper gives each record-keeping module its own private SQLite file, migrated in numbered steps
and changed only inside transactions.

**Blocked by:** 02 Errors, params and configs

**Status:** done

**Design:** "`toft.contracts`", "`toft.core`", "`TOFT_HOME`"

**Port from:** debox foundation plan Tasks 4 and 6
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/core/catalog.py` and `src/debox/contracts/` (`result`, `issue`) at 1291f13.

## Acceptance criteria

- [x] The result contract (`ExecutionResult`: schema version, run id, operation, `Status`
      `success`, `partial` or `failed`, report, warnings, errors, metrics and artifacts) and
      `Issue` (code, message, hint, category) round-trip through `to_dict` and `from_dict`;
      `ErrorCategory` is exported with them.
- [x] A reader ignores a field it does not know and refuses another schema version with
      `UNSUPPORTED_SCHEMA_VERSION`, whose hint names the version this toft reads.
- [x] `Catalog(path, migrations)` creates its folder at mode 0700 and its file at 0600 (POSIX),
      and opens with WAL, a busy timeout and foreign keys on.
- [x] Each numbered migration runs inside `BEGIN IMMEDIATE` and is recorded in `PRAGMA
      user_version`; two processes opening a new catalog at once apply each migration exactly
      once.
- [x] A file migrated by a newer toft is refused with `CATALOG_TOO_NEW`; a migration that fails
      rolls back and leaves the file at its earlier version (`CATALOG_MIGRATION_FAILED`); a
      catalog still locked after the busy timeout is `CATALOG_BUSY` and a damaged file
      `CATALOG_CORRUPT`, each with a hint.
- [x] `transaction()` commits all its writes or none (a test raises inside it and finds no
      row); a nested transaction is refused; the `query` and `execute` helpers return typed
      rows.
- [x] The base catalog holds no domain tables; a subclass adds its tables as migrations and
      lives at the tenant's `catalogs/<module>.sqlite`.
- [x] No catalog error quotes a bound value: a test binds a marker secret into a failing
      statement and finds it in no error.
- [x] The core README describes the catalog helper and the contracts' versioning rule; the plan
      marks ticket 03 done.

## Comments

- 2026-12-17, after review: no catalog error quotes SQLite's text any more, since SQLite
  quotes bound values (an FTS5 query, a JSON path, a trigger's `RAISE`): every error is a
  `HandlerError` naming the file and the error's code, with nothing chained, including
  `CATALOG_MIGRATION_FAILED`. Constraint failures are `CATALOG_DUPLICATE` and
  `CATALOG_CONSTRAINT` instead of a raw `sqlite3.IntegrityError`; anything else is
  `CATALOG_STATEMENT_FAILED`. Opening an up-to-date catalog takes no write lock. A file system
  without WAL is `CATALOG_WAL_UNAVAILABLE`. `Catalog(path)` takes its migrations from the
  class's `MIGRATIONS` only, so the third criterion's `Catalog(path, migrations)` is met as
  `Catalog(path)` and the design's line now says so; `execute` is `query`. Contracts:
  `ExecutionResult` gains `classification`; `check_version` became `refuse_other_version`,
  with different hints for an older and a newer version; `field_of` reuses `matches_type`;
  `enum_of` reads a status or category; `tests/unit/contracts/test_schema.py` tests the
  helpers.
