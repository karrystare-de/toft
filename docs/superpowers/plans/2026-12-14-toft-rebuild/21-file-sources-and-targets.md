# 21: File sources and targets

**What to build:** Every module that reads or writes a file names it the same way: a scope, a
folder inside it and a file name (`FileSource`), or a target scope, folder and name with an
`if_exists` rule (`FileTarget`), with one frozen option block per format. The planner gains the
helpers that turn them into grants: a folder grant for a download's writes, a staged copy of an
outside file, and a `dataset.write` child for `fetch_all(to=)`. Storage resolves every file to a
scoped path, so no handler builds an OS path from a param.

**Blocked by:** 10 Scopes and scoped paths, 12 Files in scopes, 18 Grants, stand-ins, effects and
the inline executor

**Status:** done

**Design:** "Files: scope, folder and name", "Reading a file (`FileSource`)", "Writing files
(`FileTarget`)", "Format options", "The download verb", "Shared params and planning (no
copies)", "`toft.core`" (`toft.core.paths.ScopedPath`)

**Port from:** debox plan Task 7, with the plan-time fix carried in Task 8; debox
`src/debox/dispatch/files.py`, `src/debox/dispatch/planner.py` (`stage`, `fetch_targets`,
`download_targets`) and the CLI's `DIR/NAME` split, with `tests/unit/dispatch/test_files.py`, at
1291f13.

## Acceptance criteria

- [x] `FileSource` takes `scope`, `dir=""`, `name` (a file or a pattern), `outside`, `format`,
  `columns`, the `csv`, `excel`, `json` and `xml` blocks and `add_file_column`. It needs `scope`
  and `name`, or `outside`, else `INVALID_PARAMS`; the format comes from `format` or the
  extension, and an option block for another format is `INVALID_PARAMS`.
- [x] `FileTarget` takes `to_scope`, `to_dir=""`, `to_name`, `if_exists` (`fail`, `overwrite`,
  `skip`) and `dry_run`. The option classes have the design's defaults (`XmlOptions.records`
  required, `ParquetOptions(compression="zstd")`), and a list given for a tuple field comes back
  as the same tuple from the CLI and across a ticket.
- [x] `to_dir` fills `{date}`, `{time}` and `{run_id}` from the plan, and `to_name` also fills
  `{name}`, `{stem}` and `{ext}` at run time; an unknown placeholder is `INVALID_PARAMS` listing
  the valid ones. A `{date}` folder planned just before midnight is the one written after it, and
  filling a name outside a planned call is `NOT_PLANNED`.
- [x] A name from outside keeps its last segment and has the characters Windows forbids
  replaced (`../../etc/passwd` gives `passwd`, `a:b.csv` gives `a_b.csv`); an empty, reserved
  (`CON.txt`) or too long name is `INVALID_NAME`.
- [x] `planner.download_targets` asks `storage.show` for `to_scope` (`SCOPE_NOT_FOUND`, hint
  `toft storage create`) and defers one `storage.write_file` folder grant under the filled
  `to_dir`, with the source's classification so storage's own gate rules on it in main. A
  `to_dir` no grant can match is `INVALID_PARAMS` (`..`, a drive, a leading `/`, read as storage
  reads a path in a scope, where `\` separates names too), one with a name Windows would refuse
  or change `INVALID_NAME`; a dry run defers nothing. (Corrected in review: see Comments.)
- [x] `planner.stage(path)` copies an outside file into the call's temp scope through
  `storage.copy_in` before the call runs, and never in a dry run or explain; with no temp scope
  it is `STAGE_WITHOUT_TEMP`, with no executor `NO_EXECUTOR`.
- [x] `planner.fetch_targets` turns `to=` into a planned `dataset.write` child carrying `mode`,
  `keys`, `allow_classification` and the rows' level; with no `dataset.write` registered it is
  `NEEDS_DATASET`.
- [x] Every call whose effects wrote files through storage gets `files` in its report, one row
  per file: `source`, `to_scope`, `to_dir`, `to_name`, `size`, `sha256` and `action`.
- [x] Planning resolves each file through storage as a scoped path, so a path that leaves its
  scope (`PATH_OUTSIDE_SCOPE`, a scope folder linked into another tenant included) and the
  scope's own rules are refused while planning, before any runtime starts. (Corrected in
  review: see Comments.)
- [x] The CLI takes a file as one `dir/name` argument split at the last `/`
  (`toft files fetch-all landing 2026/12/orders.csv`); the `json` block is `--json-opts`, and
  registering any other param named like a global flag is `PARAM_NAME_RESERVED`.
- [x] The README and help text describe the file params, the name templates and the option
  blocks, and the plan's ticket status is updated.

## Comments

- 2026-12-18, from ticket 20's review (the fetch verbs, `toft.dispatch.fetch`):
  - `NEEDS_DATASET` is a placeholder: `FetchAll.plan` raises it for any `to=` until this
    ticket's `planner.fetch_targets` plans the `dataset.write` child. Replace the raise with
    that call; it is then `NEEDS_DATASET` only when no `dataset.write` is registered.
  - `fetch_all`'s `TRUNCATED` hint names `fetch_many` and a larger `max_rows` only, since
    `to=` always fails today. Add `to=` to that hint here, once it writes.
  - The level gate on `to=` is this ticket's: `allow_classification` is refused without
    `to=` (`INVALID_PARAMS`, on all three verbs), and nothing checks a level yet. Pass it on
    to the `dataset.write` child, whose write gate rules on it.
- 2026-12-18, from ticket 21's review (corrections to two criteria above):
  - `to_dir` and a folder grant's `path_under` follow one rule, storage's (`check_folder`, by
    `relative_parts`), as the design's "Planner errors" says. The criterion listed a backslash
    as `INVALID_PARAMS`, which `path_under` (ticket 17) never refused, so the two disagreed on
    `a\b` and on a long decomposed name; under the one rule `\` separates names and each name
    counts composed.
  - A scope folder linked into another tenant is storage's own `PATH_OUTSIDE_SCOPE` (ticket
    12's code, kept): storage refuses any path inside a scope whose real place leaves the
    scope, whoever owns that place. `OTHER_TENANT_PATH` is the code of a path given outside
    toft (`OutsidePath`), so the criterion named the wrong code.
