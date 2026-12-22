# 36: Showing, writing and packing files

**What to build:** In main, the files plugin shows what a file holds
(`toft files show raw 2026/a.csv`: kind, size, level and a 20-row preview), writes an Arrow
table into a scope as Parquet, CSV, JSON, JSON Lines, XML or Excel
(`s.files.write(table, to_scope="work", to_name="orders.parquet")`), packs files and folders
into a zip, and unpacks a zip or a tar. Every write goes through storage from a file staged in
a temp scope, so classification, `if_exists` and dry runs work as for any storage write, and a
hostile archive is refused before anything is written.

**Blocked by:** 35 Reading files into Arrow

**Status:** done

**Design:** "files (`toft-files`)", "Settled when it was built (Task 24a)", "Settled when it
was built (Task 24b)", "`storage.write_files`", "Writing files (`FileTarget`)", "Who does
what"

**Port from:** debox plan Task 24 (built as 24a and 24b) for `show`, the Parquet and CSV writes,
`pack`, `unpack` and `storage.write_files`; debox `plugins/files/` (`showing.py`, `writing.py`,
`packing.py`, `archives.py`, `listing.py`) with `test_show.py`, `test_write.py` and `test_archives.py`, and
`src/debox/storage/handlers.py` (`storage.write_files`) with
`tests/unit/storage/test_write_files.py`, at 1291f13. Writing JSON, JSON Lines, XML and Excel is
new in toft.

## Acceptance criteria

- [x] `toft files show SCOPE DIR/NAME` reports the kind (from the extension, else `text` or
  `binary` from the first 64 KiB), size and level, and previews CSV, JSON, JSON Lines and Parquet
  (columns and 20 rows), text (20 lines) and an archive's members (the first 1,000, with
  `members_total`); xlsx and xml get a `NO_PREVIEW` warning. The CLI prints the preview after
  the report, `--json` adds it as `value`, and a notebook shows both (`_repr_html_`,
  `to_arrow()`).
- [x] `files.write(value, format=..., +FileTarget)` takes a Table, a RecordBatch or an Arrow
  stream, and no value is `VALUE_REQUIRED`. `to_name` is required (a terminal asks for it); a
  name holding a folder is `INVALID_PARAMS`, one `safe_name` would change `INVALID_NAME`, and an
  extension naming another format `INVALID_PARAMS` with the right name.
- [x] Parquet (`compression` among the codecs pyarrow writes, a close name otherwise) and CSV
  (`delimiter`, `header`, the null text, `utf-8` or `utf-8-sig`; `quote`, `skip_rows`, `types`
  and a delimiter that would break the file refused with a hint) are written. A column the
  format can't hold is `TYPE_NOT_WRITABLE`, bytes in a CSV too, before any
  row is read.
- [x] JSON, JSON Lines and XML are written from record batches with the standard library, and
  Excel with openpyxl, all in main; each has its own option block and refuses another format's.
  Excel's times are cut to the millisecond it keeps (`EXCEL_TIMES_CUT`).
- [x] A write first asks `storage.write_file(dry_run=True)`, so a refused or skipped write reads
  no row; otherwise it stages the file in a temp scope, moves it into place with `staged=`, and
  discards the temp scope on every path (`TEMP_NOT_REMOVED` warning when storage can't). Rows
  stricter than the scope are `CLASSIFICATION_BLOCKED` unless `allow_classification`; a full disk
  is `DISK_FULL`, a failing stream `VALUE_STREAM_FAILED` naming its type only.
- [x] `toft files pack raw in a.csv 2026 --to-scope work` zips files, folders and patterns
  (`to_name` must end in `.zip`, else `ARCHIVE_FORMAT_UNSUPPORTED`; the default comes from the
  folder). Links and junctions are never followed (`LINK_SKIPPED`), a file that changes while it
  is packed is `FILE_CHANGED`, a lake is `LAKE_FILES_REFUSED`, and whatever pack writes, unpack
  accepts. Tab completes the folder, then the names in it.
- [x] `toft files unpack SCOPE DIR/NAME --to-scope S [--to-dir D]` refuses, before the first
  write, a path out of its folder, a link or device, a bomb (`ARCHIVE_BOMB`), a lying header
  (`ARCHIVE_SIZE_MISMATCH`), a name Windows refuses, two names for one file where case does not
  matter, more than 10,000 members and more than `max_unpack_bytes`; a lake target is
  `LAKE_FILES_REFUSED`, and an archive with no file warns `ARCHIVE_EMPTY`.
- [x] Unpack writes every member through one hidden `storage.write_files` call that tests every
  target before the first write (`FILE_EXISTS` with unpack's own hint, `NOT_A_FOLDER`,
  `LAKE_READ_ONLY`, `CLASSIFICATION_BLOCKED`) and records `names` as a count. A failure once a
  file is written is `PARTIAL`: nothing is deleted, and the hint says how to trash what was
  written or run again, with `--if-exists overwrite` after an `overwrite` and `skip` after the
  others. A file that appears while the members are moved is never replaced, but by
  `overwrite`. 2,000 members make two storage child runs, not 4,002.
- [x] `dry_run=True` on write, pack and unpack refuses what the real call would and writes
  nothing, making no temp scope; `storage.write_parquet` answers "storage.write_parquet moved:
  use files.write" in the Dispatcher, the CLI and the facade.
- [x] Reports and run history keep the design's keys (`scope`, `path`, `format`, `rows`,
  `bytes`, `sha256`, `action`, `classification`; `member_count` rather than a list of members).
- [x] The plugin's generated README and help text describe show, write, pack and unpack, and
  the plan's ticket status is updated.
