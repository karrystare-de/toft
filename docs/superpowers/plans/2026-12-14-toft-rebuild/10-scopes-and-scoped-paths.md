# 10: Scopes and scoped paths

**What to build:** The owner creates and manages scopes, the managed folders where everything
toft holds lives, and every path toft works with becomes a scoped path that can never point
outside its scope. Storage alone turns a name into a path, and resolving one refuses `..`, a
drive or a root, a link that leads out and another tenant's folder; no scope ever sits inside
another. Modules get scopes of their own on first use and are the only ones that may change
what is inside them, and the architecture checker fails a handler that builds a path any other
way.

**Blocked by:** 08 The CLI and the Python facade

**Status:** done

**Design:** "Storage", "Scopes and the storage catalog", "Operations", "Module scopes",
"Lakes", "`toft.core`", "Import boundary"

**Port from:** debox foundation plan Tasks 8, 9 and 10
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/storage/` (`scopes`, `catalog`, `configs`, `trash`, `handlers`) and
`src/debox/core/paths.py` at 1291f13. `ScopedPath`, `OutsidePath` and `SCOPE_NESTED` for every
kind are new in toft.

## Acceptance criteria

- [x] `toft storage create NAME` makes a `folder` scope (the default; `--kind project`, and
      `--kind lake` with an alias, classification and purpose) under the tenant's `files/`,
      with a row in the storage catalog (kind, status `open`, classification, purpose, owner,
      created_at, updated_at), and reports its scoped path. A top-level create of `runtime`,
      `store` or `temp` is `KIND_RESERVED` (for `runtime` the hint is
      `toft runtimes create NAME`); a name in use is `SCOPE_EXISTS`.
- [x] A scope name is `/`-separated segments matching `^[a-z0-9][a-z0-9_.-]{0,99}$`, at most 8
      deep; a Windows reserved name or a segment ending in a dot is `INVALID_NAME`. A create,
      rename or move that would put one scope inside another, below it or above it, is
      `SCOPE_NESTED`.
- [x] `show` (`--size` adds the scope's bytes), `list` (by kind, status or `--under`, showing
      kind, status, classification and the last change), `mark` (`open`, `done`, `archived`),
      `rename` (offering free names on `SCOPE_EXISTS`) and `move` work; a scope's kind never
      changes (`KIND_FIXED`).
- [x] A lake is a scope of kind `lake` owned by `dataset`, with a unique, valid alias
      (`ALIAS_TAKEN`, `INVALID_ALIAS`); storage writes `lake.toml` (alias, classification,
      purpose) atomically and rewrites it when they change; any storage write inside a lake is
      `LAKE_READ_ONLY`.
- [x] A module's scope is made on its first use with `owner=<module>`. A write into it from any
      caller but its owner is `SCOPE_OWNED`, with a hint naming the owning module's operation;
      the user cannot rename, trash or re-kind a module scope; reads are open to all.
- [x] `storage.path(scope, relative)` returns a `ScopedPath`, and `write=True` only to the
      scope's owner. Resolving refuses `..`, a drive, an absolute path or a root, a link or
      junction that leads out, and another tenant's folder, each with `PATH_OUTSIDE_SCOPE`; a
      test covers each case for every path param, on Windows too.
- [x] `OutsidePath` is a separate type taken only by the operations on the checker's list
      (`storage.copy_in`'s source, `files.fetch_*(outside=)`, `vault.export`, `vault.import`
      and backup's `dir`); an outside path under another tenant's folder is
      `OTHER_TENANT_PATH`.
- [x] The architecture checker fails on a fixture handler outside storage that opens, lists,
      creates or removes a file or folder from a value it did not get as a `ScopedPath`, and
      passes on the real tree.
- [x] `toft storage trash SCOPE [PATH]` moves a scope, or a path in it, to the trash (a row with
      id, scope, path, kind and deleted_at) and reports its `trash_id` (the restore command
      comes with `toft storage restore` in ticket 12, noted there); `--dry-run` lists
      what would go and moves nothing; a whole module scope is refused (`SCOPE_OWNED`); a file
      another program holds open on Windows is `RESOURCE_BUSY` with a hint, and nothing is
      half-moved.
- [x] Every storage command takes `--json` and completes scope names; the storage README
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

- 2026-12-17, done after review. Two reviews (standards and spec) of the first build left 17
  items; each fix went in test-first, one pushed commit at a time, with ticket 09 merged in
  between (eb16d5a: both modules in `MANAGING`, ticket 09's walker and scrubber kept).

  - Read form and write form (1a): `os_path` is gone. `os_path_to_read()` gives a
    `ReadOnlyPath`; `os_path_to_write()` is refused (`PATH_READ_ONLY`, or
    `PERSONAL_READ_ONLY` in personal) unless the path may be written, and refuses a
    hard-linked file. The personal probe is in `tests/unit/storage/test_personal.py`.
    0a2a88e.
  - `OutsidePath` reaches exactly what was given (2): a field declares
    `Outside(folder=, write=)`; `parent` never climbs above it, a link out of it is
    `PATH_OUTSIDE_GIVEN`, and it writes only with `write=True`
    (`tests/unit/dispatch/test_outside_paths.py`). `HARD_LINKED_FILE` on an outside file
    only on TOFT_HOME's volume (11). 0a2a88e.
  - The Windows race (5): each use holds the folder it acts in (a handle with no delete
    share on Windows, an `O_NOFOLLOW` walk by `dir_fd` on POSIX), checks a staged file's
    final path by its handle and drops it by that path, and checks a file opened to read
    the same way. The review's race.py, run here before the fix: 218 swaps, 10 staged files
    outside the scope, 34 orphaned inside, 0 outside reads (the review's run: 434 swaps,
    20, 124 and 1). After: 73 swaps, 0, 0 and 0 (its swapper stalls on a half-made
    junction, so a sturdier one ran 15 s too: before, 2,877 swaps, 153 outside, 772
    orphaned, 3 outside reads; after, 3,672 swaps and none). The 4 s test
    `tests/unit/core/test_scoped_path_race.py` was red before (50 to 86 staged files
    outside a run). The core README, Paths, gives those numbers and what is left.
    ef44276.
  - The checker (1b, 3, 4): only the write form is clean where a call may write (8cbcd6e);
    `OUTSIDE_FIELDS` keyed by owner, then params class (adae5a0); keyword arguments and
    open file handles (b08bb7b); `builtins.open`, `io.FileIO`, `os.utime`,
    `sqlite3.connect`, shutil's archives and process calls (de3da3a); `Path as P`,
    `import pathlib as pl`, structural annotations, a tenant bound to a name (44c6b30);
    `partial(open, ...)`, `map(os.remove, ...)`, `getattr`, `exec`/`eval`, a library given
    a text path, `Catalog(path)` (d6c676f); an unannotated helper taken from its callers,
    or a finding that says to annotate it, and findings counted under their own rule
    (e2f1a9c). Each case is a test in `tests/unit/core/test_architecture.py`. What it
    can't see (an annotation that lies, a `str` param handed to a library, an attribute
    named like a path field, a method of an object a library made) is in the core README,
    "What the architecture checker finds", each pinned by a test that passes unseen
    (06ddfac).
  - NFC only, no look-alike rule (6): 5fa0e48; the review's 37 spellings are tests:
    1012d95. `mark` on a module's scope (7), a module's scope made on its first write
    (8), `SCOPE_OWNED` naming the owner (9): 258f635. Renames and splits (12, 13, 16):
    9968c96. UTF-8 text mode (14), atomic `origin.json` (15): 382bb91. `Classification` a
    `StrEnum`, which params take as choices (17): 7b9cfb7.
  - Design lines and notes (10, 11): d3b7345, in the design's "Module scopes" and
    "`toft.core.scoped_paths.ScopedPath`", with notes in tickets 12, 18, 51, 53, 59, 65
    and 70.

  Calls made: trash reports its `trash_id` but prints no restore command until `toft
  storage restore` exists (ticket 12 adds it, noted there); a module's scope is made on its
  first write rather than its first use, so a read makes nothing; the inline executor
  (ticket 18) is where an outside path is carried as given and bound again; the building
  tickets correct `OUTSIDE_FIELDS`' class names (`FileSource`, `ExportParams`,
  `ImportParams`, `BackupConfig`) if theirs differ.
