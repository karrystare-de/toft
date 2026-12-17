# 10: Scopes and scoped paths

**What to build:** The owner creates and manages scopes, the managed folders where everything
toft holds lives, and every path toft works with becomes a scoped path that can never point
outside its scope. Storage alone turns a name into a path, and resolving one refuses `..`, a
drive or a root, a link that leads out and another tenant's folder; no scope ever sits inside
another. Modules get scopes of their own on first use and are the only ones that may change
what is inside them, and the architecture checker fails a handler that builds a path any other
way.

**Blocked by:** 08 The CLI and the Python facade

**Status:** in-progress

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
      id, scope, path, kind and deleted_at) and prints the restore command; `--dry-run` lists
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

- 2026-12-17, paused mid-review. Two reviews (standards and spec) of the first build left 17
  items; the owner paused all work with these done and these left. Each fix is test-first,
  one pushed commit at a time; set Status back to done, criteria ticked, when the last lands.

  Done:
  - Read form and write form (review item 1a): `os_path` is gone. `os_path_to_read()` gives
    a `ReadOnlyPath`; `os_path_to_write()` is refused (`PATH_READ_ONLY`, or
    `PERSONAL_READ_ONLY` in personal) unless the path may be written, and refuses a
    hard-linked file. The personal probe (an S0 handler on `s.personal` writing with
    `open(path, "w")`, `os.remove`, `os.mkdir`, `shutil.rmtree` on the OS path) is in
    `tests/unit/storage/test_personal.py`. Commit 0a2a88e.
  - `OutsidePath` reaches exactly what was given (2): a field declares
    `Outside(folder=, write=)` in its metadata; `parent` never climbs above the given path,
    a link out of it is `PATH_OUTSIDE_GIVEN`, and it writes only with `write=True`. The
    repro (`source.parent.parent / "unrelated/victim.txt"` wrote, `source.unlink()`
    deleted) is `tests/unit/dispatch/test_outside_paths.py`. 0a2a88e.
  - `HARD_LINKED_FILE` on an outside file only on TOFT_HOME's volume (11, the code):
    `hard_link_refused`. 0a2a88e.
  - No NFKC look-alike rule, NFC only, and a listing shows a name it can't serve with a
    `note` (6): 5fa0e48. The review's 37 spellings of a relative path are tests: 1012d95.
  - `mark` works on a module's scope (7); an S0 `storage.path` read makes nothing, and a
    module's scope is made on its first write (8); `SCOPE_OWNED` names the owning module
    and its operations, and trash prints no restore hint, with a note in ticket 12 (9):
    258f635.
  - Renames (12), `refuse_other_tenant` in `core/paths.py` and `PERSONAL` from
    `core/personal.py` (13), `core/scoped_paths.py` split out of `paths.py` (16), smells
    (17, but see Left): 9968c96. UTF-8 text mode (14) and an atomic `origin.json` (15):
    382bb91.

  Left:
  - The checker (1b, 3 and 4), `scripts/architecture.py`. The review fed it short handler
    files; each of these passed unseen and must be a violation:
    - in a call that may write, anything but the write form: `open(p.os_path_to_read(),
      "w")`, `os.remove`, `shutil.rmtree` and `os.makedirs` given the read form or a path
      derived from either form (`form / "x"`, `form.parent`); writes are `open` in a write
      mode (positional or `mode=`; a mode that isn't a constant counts as a write),
      `builtins.open`, `io.FileIO`, `os.open`, `os.remove`/`unlink`/`rename`/`replace`/
      `mkdir`/`rmdir`/`utime`/`chmod`/`chown`/`link`/`symlink`, `shutil.*` (copy's source
      is a read), `make_archive`, `unpack_archive`, `sqlite3.connect`, and `subprocess`,
      `os.system` and the like, whose every non-constant argument must be a write form;
    - `from pathlib import Path as P` (strip `pathlib.` in `_Paths.dotted`) and
      `import pathlib as pl`;
    - a tenant bound to a name, `t = self.context.tenant; t.files_root / "x"`: flag
      reading a tenant's `root`, `files_root`, `temp`, `folders` or `catalog_path` at all
      outside storage and tenants, and what iterating such a folder yields;
    - `p: str | ScopedPath` counted as scoped: parse annotations (`|`, `Optional`, `Union`,
      `Annotated`, containers, string annotations), not substrings;
    - `functools.partial(open, ...)`, `map(os.remove, ...)`, `getattr(os, "remove")`,
      `exec`/`eval`;
    - a library call given a path as text: `pq.read_table("/etc/x")`,
      `pq.write_table(t, f"{root}/x")`, `root + "/x"`, `C:/...`; skip `https://`;
    - `Catalog(raw_path)` or `XCatalog(path=...)`: only `XCatalog.for_tenant(tenant)`.

    False positives to fix: keyword arguments (`open(file=p.os_path_to_read())`,
    `tarfile.open(name=...)`); a file handle from `with p.open("rb") as fh` given to
    `gzip.open`, `zipfile.ZipFile` or `tarfile.open(fileobj=)` (track `with ... as`);
    an unannotated helper parameter (`def tidy(target): target.unlink()`). The call made:
    count the parameter scoped when every call site in the file passes a scoped value;
    with none, keep the finding and say "annotate `target` as a ScopedPath if it is one".
    A ScopedPath itself given to a call is a finding ("not one of its OS forms").
    `main()` prints counts by rule ("1 violation: 1 raw path; the rules:
    src/toft/core/README.md, Paths"), never "import-boundary" for a path finding.
    `OUTSIDE_FIELDS` is keyed by owner, then params class: storage `CopyInParams.source`,
    files `FileSource.outside`, vault `ExportParams.path` and `ImportParams.path`, backup
    `BackupConfig.dir`; the building ticket corrects a class name. Limits to write in the
    core and plugins READMEs, each pinned by a test that passes unseen: an annotation that
    lies (`x: ScopedPath = root + "/x"`), a `str` param handed to a library, an attribute
    named like a path field of another class.
  - The Windows race (5). The review's race.py ran 15 s: one process swapped a folder in a
    scope for a junction to a folder outside (434 swaps) while another wrote and read
    through ScopedPaths (1,641 writes). 20 staged `.tmp` files landed outside the scope,
    124 staged files were orphaned inside it, and 1 read returned the outside file. Fix:
    after making the staged file, check its real path by handle (`msvcrt.get_osfhandle` +
    `GetFinalPathNameByHandleW`; `fstat` on POSIX) and drop it by that same path or handle;
    after opening to read, check the final path the same way. Make it a test of about 3 s
    with a swapper subprocess (a junction on Windows, a symlink on POSIX), red first.
    Then replace "microseconds" in `_Guarded`'s docstring (now gone) and the core README's
    "Shortcut" paragraph with the numbers measured, and say what is left (metadata calls go
    by path; a form handed to a library is resolved again by the library).
  - Design lines (10, 11) in the design's "Module scopes" and "toft.core" parts: `write=True`
    only for the owner, and the user owns scopes no module owns; a module's scope is kind
    `folder` with an `owner`; personal given as an `OutsidePath` is `INSIDE_TOFT_HOME`;
    `SCOPE_RESERVED` goes under "Module scopes"; `OUTSIDE_FIELDS` is keyed by params class,
    with the docs, schedule and db fields added by their tickets; `HARD_LINKED_FILE` on an
    outside file only on TOFT_HOME's volume. Ticket notes: tickets 51, 53, 59, 65 and 70
    add their field to `OUTSIDE_FIELDS`; ticket 18 (the inline executor builds the
    ticket's paths) carries an `OutsidePath` as given and binds it again in the worker;
    ticket 12's `copy_in` source with `mode=move` needs `Outside(write=True)`.
  - Smells (17): `Classification` is still a `Literal`; a `StrEnum` needs params support
    for StrEnum first. Either build that or record the call here.
  - Then the full checks, and Status back to done.
