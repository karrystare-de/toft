# 10: Scopes and scoped paths

**What to build:** The owner creates and manages scopes, the managed folders where everything
toft holds lives, and every path toft works with becomes a scoped path that can never point
outside its scope. Storage alone turns a name into a path, and resolving one refuses `..`, a
drive or a root, a link that leads out and another tenant's folder; no scope ever sits inside
another. Modules get scopes of their own on first use and are the only ones that may change
what is inside them, and the architecture checker fails a handler that builds a path any other
way.

**Blocked by:** 08 The CLI and the Python facade

**Status:** ready-for-agent

**Design:** "Storage", "Scopes and the storage catalog", "Operations", "Module scopes",
"Lakes", "`toft.core`", "Import boundary"

**Port from:** debox foundation plan Tasks 8, 9 and 10
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/storage/` (`scopes`, `catalog`, `configs`, `trash`, `handlers`) and
`src/debox/core/paths.py` at 1291f13. `ScopedPath`, `OutsidePath` and `SCOPE_NESTED` for every
kind are new in toft.

## Acceptance criteria

- [ ] `toft storage create NAME` makes a `folder` scope (the default; `--kind project`, and
      `--kind lake` with an alias, classification and purpose) under the tenant's `files/`,
      with a row in the storage catalog (kind, status `open`, classification, purpose, owner,
      created_at, updated_at), and reports its scoped path. A top-level create of `runtime`,
      `store` or `temp` is `KIND_RESERVED` (for `runtime` the hint is
      `toft runtimes create NAME`); a name in use is `SCOPE_EXISTS`.
- [ ] A scope name is `/`-separated segments matching `^[a-z0-9][a-z0-9_.-]{0,99}$`, at most 8
      deep; a Windows reserved name or a segment ending in a dot is `INVALID_NAME`. A create,
      rename or move that would put one scope inside another, below it or above it, is
      `SCOPE_NESTED`.
- [ ] `show` (`--size` adds the scope's bytes), `list` (by kind, status or `--under`, showing
      kind, status, classification and the last change), `mark` (`open`, `done`, `archived`),
      `rename` (offering free names on `SCOPE_EXISTS`) and `move` work; a scope's kind never
      changes (`KIND_FIXED`).
- [ ] A lake is a scope of kind `lake` owned by `dataset`, with a unique, valid alias
      (`ALIAS_TAKEN`, `INVALID_ALIAS`); storage writes `lake.toml` (alias, classification,
      purpose) atomically and rewrites it when they change; any storage write inside a lake is
      `LAKE_READ_ONLY`.
- [ ] A module's scope is made on its first use with `owner=<module>`. A write into it from any
      caller but its owner is `SCOPE_OWNED`, with a hint naming the owning module's operation;
      the user cannot rename, trash or re-kind a module scope; reads are open to all.
- [ ] `storage.path(scope, relative)` returns a `ScopedPath`, and `write=True` only to the
      scope's owner. Resolving refuses `..`, a drive, an absolute path or a root, a link or
      junction that leads out, and another tenant's folder, each with `PATH_OUTSIDE_SCOPE`; a
      test covers each case for every path param, on Windows too.
- [ ] `OutsidePath` is a separate type taken only by the operations on the checker's list
      (`storage.copy_in`'s source, `files.fetch_*(outside=)`, `vault.export`, `vault.import`
      and backup's `dir`); an outside path under another tenant's folder is
      `OTHER_TENANT_PATH`.
- [ ] The architecture checker fails on a fixture handler outside storage that opens, lists,
      creates or removes a file or folder from a value it did not get as a `ScopedPath`, and
      passes on the real tree.
- [ ] `toft storage trash SCOPE [PATH]` moves a scope, or a path in it, to the trash (a row with
      id, scope, path, kind and deleted_at) and prints the restore command; `--dry-run` lists
      what would go and moves nothing; a whole module scope is refused (`SCOPE_OWNED`); a file
      another program holds open on Windows is `RESOURCE_BUSY` with a hint, and nothing is
      half-moved.
- [ ] Every storage command takes `--json` and completes scope names; the storage README
      explains scopes, kinds, scoped paths and module scopes, and `StorageConfig`'s fields have
      help; ticket 10 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 07's review: a tenant session reads personal through a Dispatcher
  on a read-only context of it (`TenantContext.read_only`). That Dispatcher refuses S1 and
  S2 operations (`PERSONAL_READ_ONLY`), and a catalog at any of its paths opens read-only:
  every path of a read-only context is a `toft.core.paths.ReadOnlyPath`. Files are not
  covered yet: the review's probe ran an S0 handler on `s.personal` that wrote
  `tenants/personal/sneaked.txt`, and it succeeded. Tiers cannot promise read-only files;
  storage must. Refuse every write into personal's folder from a read-only Dispatcher:
  a scoped path made from a `ReadOnlyPath` refuses to write, move or delete. Take that probe
  as the test: an S0 handler on `s.personal` writing through storage is refused, and
  personal's folder is unchanged.
