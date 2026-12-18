# 12: Files in scopes

**What to build:** The owner and modules put files into scopes and find them again.
`storage.write_file` writes bytes or moves a staged file into place, lets the caller choose
what happens when the file exists, and refuses data stricter than its scope. `storage.copy_in`
brings a file or folder in from outside toft, copying by default and moving only when asked,
and asks before a large copy in a terminal. Trashed files come back with `restore`, and `gc`
empties the trash.

**Blocked by:** 09 Runs and their logs, 10 Scopes and scoped paths, 11 Temp scopes, the sweep and
Doctor

**Status:** done

**Design:** "`storage.write_file`", "Files from outside toft", "Settled when it was built (Task
22)", "Owner writes, classification and cross-catalog steps", "Operations"

**Port from:** debox plan Tasks 12 and 22; debox `src/debox/storage/` (`handlers`, `copying`,
`reading`, `trash`, `scopes`) and `src/debox/core/` (`sizes`, `classification`) at 1291f13;
`mkdir`, `search`, `restore` and `gc` from debox foundation plan Tasks 9 and 10
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`).

## Acceptance criteria

- [x] `storage.write_file` takes bytes, or `staged`: a file inside one of the session's temp
      scopes, moved into place with `os.replace` (any other path is `NOT_STAGED`). `if_exists`
      is `fail` (`FILE_EXISTS`, naming the file), `overwrite` or `skip`; on Windows and macOS a
      name differing only in case counts as existing. The report has `path`, `scope`,
      `rel_path`, `size`, `sha256` and `action` (`written`, `overwritten`, or `skipped` with
      what is on disk); `--overwrite` points at `--if-exists overwrite`.
- [x] Every name in the path is tested before anything else, dry runs included: a character
      Windows forbids, a backslash, a trailing dot or space, a device name or more than 255
      bytes is `INVALID_NAME` on every platform, with one rule wording in the hint. A path whose
      nearest existing part is a file is `NOT_A_FOLDER`; a path too long is `PATH_TOO_LONG`
      with the long-paths hint, leaving no folder behind. `storage.mkdir` follows the same
      rules.
- [x] `dry_run=True` applies the gate, the level rule, `if_exists` and the source rules and
      writes nothing; `action` is `would_write`, `would_overwrite` or `would_skip`. Run history
      keeps `action` and `dry_run`, so `toft runs list --where dry_run=true` finds dry runs.
- [x] `write_file` and `copy_in` refuse data stricter than the target scope with
      `CLASSIFICATION_BLOCKED` (hint `--allow-classification`); `allow_classification=<level>`
      lets one write through and is recorded in its run; a file copied in from outside is
      rated `internal`.
- [x] `storage.path` resolves for reading in any scope, lakes and module scopes included, and
      `toft storage search` finds files by name or text (files above a size cap skipped),
      showing matched lines with line numbers and never following a link out of a scope.
- [x] `toft storage copy-in SCOPE SOURCE` streams a file or folder in and never makes a link
      (the result is a regular file). A source inside `TOFT_HOME` is refused, and one under
      another tenant's folder is `OTHER_TENANT_PATH`. `if_exists` `overwrite` merges a folder
      (put back as it was if the merge fails) and `skip` keeps existing files, listed in
      `skipped`. Over `StorageConfig.max_copy_bytes` (10 GiB) it is `COPY_TOO_LARGE`, with
      sizes as people read them.
- [x] In a terminal, a copy over `StorageConfig.copy_warn_bytes` (1 GiB) asks
      `Copy 3.4 GiB from SOURCE into SCOPE:PATH? [y/N]` after every other test and before the
      first byte; No is `COPY_NOT_CONFIRMED` (hint `--confirm` or `--dry-run`); `confirm=True`
      skips the question, and off a terminal nobody is asked. `dry_run` asks nothing and
      reports `files`, `bytes`, `size`, `would_prompt` and `mode`. Progress goes to a
      terminal's stderr only, above an eighth of `copy_warn_bytes`, at most once a second.
- [x] `--mode move` takes only an outside source (`MOVE_NEEDS_OUTSIDE_SOURCE`), never moves
      into a temp scope (`MOVE_INTO_TEMP`) or moves a link, a junction or a folder holding one
      (`MOVE_SOURCE_HAS_LINKS`). On one disk it is a rename; across disks it copies, verifies
      the SHA-256, size and change time (`MOVE_VERIFY_FAILED`, `SOURCE_CHANGED`, the original
      untouched), then deletes the original. An original that can't go makes the call PARTIAL
      with `ORIGINAL_KEPT`; a busy file is `RESOURCE_BUSY`, a refused rename
      `MOVE_NOT_PERMITTED`, an unreadable source `SOURCE_NOT_READABLE`.
- [x] `toft storage restore TRASH_ID` puts a trashed scope or file back where it was, refusing
      a place that is taken (`RESTORE_CONFLICT`) or a lake that is gone (`LAKE_NOT_FOUND`); an
      unknown id is `TRASH_NOT_FOUND`. `toft storage gc` empties trash older than
      `StorageConfig.trash_days` (7) or `--older-than`, and `--dry-run` lists what would go
      with sizes.
- [x] `copy_in`'s run history keeps `files`, `bytes`, `classification` and `mode`; no run, log
      or error holds a file's content (a test writes a marker and finds it only in the file).
- [x] The storage README covers writing, copying in, moving, the size prompt, restore and gc
      with commands that run; each operation's help is complete; ticket 12 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 10's review: `storage.trash` reports its `trash_id` but no restore
  command, since `toft storage restore` arrives here. Once restore works, add the command to
  trash's report (`"restore": "toft storage restore <id>"`) and to its README section, with a
  test that runs the printed command.

- 2026-12-17, from ticket 10's review: `copy_in`'s `source` is an `OutsidePath` field. Declare
  what it reaches in its metadata: `Outside(folder=True, write=True)`, since it may be a folder
  and `--mode move` removes it; the handler removes it only when asked to move. Its params
  class must be the one `OUTSIDE_FIELDS` names in `scripts/architecture.py` (`CopyInParams`):
  rename the entry there if the class is named otherwise.

- 2026-12-17, from ticket 24 (runtime and store scopes, PR #24). Runtimes (`runtimes/<name>`)
  and the package store (`runtimes/store`) are sealed scopes: only the runtimes module makes
  or removes them, and only storage's own runtime operations write in them. The refusals are
  in `storage/scopes.py`; see ticket 24's Comments. Criteria for the routes this ticket adds:
  - [x] `write_file` (bytes and staged, its `dry_run` too), `write_files`, `mkdir` and
    `copy_in` (every file of a folder copy) into a runtime or the store are
    `RUNTIME_MANAGED` for every caller, the runtimes module included. Each calls
    `refuse_write(row, who, action)` before anything is written, and writes through
    `scoped(..., writable=True)`.
  - [x] The same operations on scope `runtimes` are `SCOPE_NOT_FOUND`, with the hint that it
    is a plain folder, and never write under `files/runtimes`.
  - [x] Restoring a whole runtime or the store is `SCOPE_OWNED` for every caller but the
    runtimes module (`refuse_whole(row, who, "restore")`). A file or folder restored into
    one is `RUNTIME_MANAGED` for every caller.
  - [x] A restore under a new name runs the placement guard first,
    `refuse_placement(cat, files, name, who, kind=...)`, so a user scope restored into
    `runtimes/...` is `SCOPE_RESERVED`. A runtime or store snapshot also runs
    `refuse_out_of_shape(kind, name)`, and a restore never re-creates a runtime or the
    store for a caller other than the runtimes module.
  - [x] The restore's move out of the trash goes through the seal
    (`folder_to_change(tenant, name, who, "restoring a scope")`), never a bare
    `checked_folder`.

- 2026-12-18, from building this ticket: `write_files` is not built here (ticket 36 adds it);
  it must refuse a runtime or the store as `write_file` does, through
  `writing.refuse_writing` and `scopes.scoped(..., writable=True)`. A `SCOPE:PATH` source is
  recognised before the field is bound (`Outside(scope_paths=True)`, `scope_path` in
  `core.scoped_paths`), so it reads the same from any working folder, inside `TOFT_HOME`
  too; `copy_in` stages in a temp scope of the session (made for storage), so
  `temp/` and `files/` must be on one disk (`MOVE_ACROSS_DEVICES` otherwise).
