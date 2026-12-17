# 24: Runtime and store scopes

**What to build:** Storage gains the sealed scope kinds runtimes need: `runtime`, one per
runtime at `runtimes/<name>`, and `store`, the tenant's package store at `runtimes/store`, with
`temp` among the kinds only toft makes. Only the `runtimes` module creates the first two, only
storage's own runtime operations write in them, and the owner can list and show them but never
write in, trash or restore them. `runtimes/` only groups them: it is a plain folder, not a
scope, so no scope sits inside another. The refusals that keep runtimes and projects apart
(`NOT_A_RUNTIME`, `NOT_A_PROJECT`) come with the operations that make them.

**Blocked by:** 10 Scopes and scoped paths

**Status:** ready-for-agent

**Design:** "Runtime scopes and the package store", "Scopes and the storage catalog", "Module
scopes", "Where work runs"

**Port from:** debox plan Task 10; debox `src/debox/storage/{scopes,catalog,handlers}.py` and
`tests/unit/storage/test_env_kinds.py` at 1291f13, changed so `runtimes/` is no scope of its
own.

## Acceptance criteria

- [ ] A call from the `runtimes` module (a stand-in module in tests) creates `runtimes/<name>`
  of kind `runtime` and `runtimes/store` of kind `store`. The same create from any other module
  is `KIND_RESERVED` with the hint `toft runtimes create NAME`, as the top-level create is
  (ticket 10).
- [ ] A runtime named `runtimes/store`, a store under any other name, or a runtime at any other
  depth is `INVALID_NAME`, with the right shape in the hint.
- [ ] `runtimes/` is not a scope: `toft storage show runtimes` is `SCOPE_NOT_FOUND`, runtimes
  and the store sit side by side under it, and creating a scope inside a runtime or the store
  is `SCOPE_NESTED`.
- [ ] `storage.path(write=True)`, `write_file` (its dry run too), `mkdir` and `copy_in` into a
  runtime or the store are `ENV_MANAGED` for every caller but storage's own runtime operations.
- [ ] Trashing a runtime or the store, or a path inside one, is refused for every caller but the
  `runtimes` module (`SCOPE_OWNED`), and so is `toft storage restore` of a runtime's scope;
  restoring a file into a runtime is `ENV_MANAGED`. The owner cannot rename or move one.
- [ ] `toft storage list --kind runtime|store|temp` and `toft storage show NAME` work on them,
  with `--json`.
- [ ] The storage README and help text describe the new kinds and who makes them, and the
  plan's ticket status is updated.
