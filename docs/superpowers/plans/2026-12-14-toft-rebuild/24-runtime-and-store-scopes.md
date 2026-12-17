# 24: Runtime and store scopes

**What to build:** Storage gains the sealed scope kinds runtimes need: `runtime`, one per
runtime at `runtimes/<name>`, and `store`, the tenant's package store at `runtimes/store`, with
`temp` among the kinds only toft makes. Only the `runtimes` module creates the first two, only
storage's own runtime operations write in them, and the owner can list and show them but never
write in, trash or restore them. `runtimes/` only groups them: it is a plain folder, not a
scope, so no scope sits inside another. The refusals that keep runtimes and projects apart
(`NOT_A_RUNTIME`, `NOT_A_PROJECT`) come with the operations that make them.

**Blocked by:** 10 Scopes and scoped paths

**Status:** done

**Design:** "Runtime scopes and the package store", "Scopes and the storage catalog", "Module
scopes", "Where work runs"

**Port from:** debox plan Task 10; debox `src/debox/storage/{scopes,catalog,handlers}.py` and
`tests/unit/storage/test_env_kinds.py` at 1291f13, changed so `runtimes/` is no scope of its
own.

## Acceptance criteria

- [x] A call from the `runtimes` module (a stand-in module in tests) creates `runtimes/<name>`
  of kind `runtime` and `runtimes/store` of kind `store`. The same create from any other module
  is `KIND_RESERVED` with the hint `toft runtimes create NAME`, as the top-level create is
  (ticket 10).
- [x] A runtime named `runtimes/store`, a store under any other name, or a runtime at any other
  depth is `INVALID_NAME`, with the right shape in the hint.
- [x] `runtimes/` is not a scope: `toft storage show runtimes` is `SCOPE_NOT_FOUND`, runtimes
  and the store sit side by side under it, and creating a scope inside a runtime or the store
  is `SCOPE_RESERVED`, as any other scope at `runtimes` or in it is (that rule runs before
  `SCOPE_NESTED`). No module registers with its own scope there (`MODULE_SCOPE_RESERVED`).
- [x] `storage.path(write=True)` into a runtime or the store is `RUNTIME_MANAGED` for every
  caller, the runtimes module included, and a path given to read can't be made one to write
  (`PATH_FIXED`). `write_file`, `write_files`, `mkdir`, `copy_in` and `restore` come with
  ticket 12, whose Comments carry their criteria.
- [x] Trashing a runtime or the store, or a path inside one, is refused for every caller but
  the `runtimes` module (`SCOPE_OWNED`), its dry run too. The owner cannot rename, move, mark
  or re-kind one.
- [x] `toft storage list --kind runtime|store|temp` and `toft storage show NAME` work on them,
  with `--json`.
- [x] The storage README and help text describe the new kinds and who makes them, and the
  plan's ticket status is updated.

## Comments

- 2026-12-17, from the build (PR #24). The refusals are in `storage/scopes.py`, for the
  routes ticket 12 adds as well:
  - `refuse_write(row, who, action)` runs before any write inside a scope. It is
    `RUNTIME_MANAGED` in a runtime or the store, whoever asks; elsewhere only the owner may
    write.
  - `refuse_whole(row, who, action)` covers a whole scope trashed or restored:
    `SCOPE_OWNED` for anyone but the runtimes module.
  - `refuse_placement(cat, files, name, who, kind=..., moving=...)` is the one guard every
    route that places a scope runs first: create, relocate, a module's own scope, and a
    restore under a new name.
  - `scoped(..., writable=True)` makes a path to write in `runtimes/` only when given
    `runtime_writer`, a `Requester` that is the runtimes module, which only storage's
    runtime operations (ticket 25) pass.
  - `folder_to_change(tenant, name, who, action)` seals the routes that make, move or remove
    a folder the same way.

  Calls made:
  - `mark` of a runtime or the store is `RUNTIME_MANAGED` for every caller, the runtimes
    module included: what its row says is the runtimes catalog's.
  - The runtimes module may trash a path inside a runtime, as debox let it.
  - Runtime and store scopes are no artifact of storage's (ticket 13's `ARTIFACT_TYPES` gives
    them none). The runtimes module registers the `runtime` artifact (ticket 26), and the
    store is none.
  - The kind list is a `CHECK` in the catalog's first migration, which already names
    `runtime` and `store`, so no migration was needed.
- 2026-12-17, from the review (PR #24).
  - A ScopedPath's access is now fixed. A module could set `path.writable = True` on a path
    given to read (ticket 10); now that is `PATH_FIXED`, and the architecture checker's
    `path access` rule refuses the attempt.
  - `ENV_MANAGED` is now `RUNTIME_MANAGED`.
  - Criteria 3–5 were reworded to the routes that exist today.
