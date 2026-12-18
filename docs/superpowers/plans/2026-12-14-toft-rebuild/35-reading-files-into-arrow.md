# 35: Reading files into Arrow

**What to build:** The `toft-files` plugin reads files into Arrow with the fetch verbs: CSV,
JSON, JSON Lines and Parquet, plus Excel (feature `files[excel]`) and XML (`files[xml]`), from a
scope, from a pattern of files, or from a path outside toft copied into the call's temp scope
first. Types are worked out from the values so nothing changes on the way in (a leading zero
stays text), and a hostile or broken file is refused with a code that names the file and row,
never a value. `files.fetch_all(..., to="sales.orders")` reads a file straight into a lake
table.

**Blocked by:** 21 File sources and targets, 27 Selection, auto install, expiry, locks and the
runtime executor, 31 Lake tables, read and written in main

**Status:** ready-for-agent

**Design:** "files (`toft-files`)", "Settled when it was built (Task 23a)", "Settled when it
was built (Task 23b)", "Settled in the final review (PR 7a1)", "Reading a file
(`FileSource`)", "Shortcuts: the flows, combined"

**Port from:** debox plan Task 23 (built as 23a and 23b); debox `plugins/files/` (`sources.py`,
`reading.py`, `types/excel/`, `types/xml/`) and its tests (`test_read.py`, `test_csv.py`,
`test_json.py`, `test_pattern.py`, `test_outside.py`, `test_excel.py`, `test_excel_limits.py`,
`test_xml.py`) at 1291f13.

## Acceptance criteria

- [ ] `toft-files` is a first-party plugin (`FIRST_PARTY` holds `dataset` and `files`);
  `FilesConfig` adds `max_unpack_bytes` (10 GiB) and `max_shared_strings_bytes` (512 MiB) to
  `FetchConfig`. openpyxl and defusedxml are imported only in its `types/`, and main imports its
  light part without them.
- [ ] `toft files fetch-all landing 2026/12/orders.csv` reads the file in a runtime; the report
  has `inputs`, `input_count`, `format` and the options that differ from their defaults. A
  missing file is `FILE_NOT_FOUND` with up to three close names and the `toft storage search`
  that lists the folder; a lake's files are `LAKE_FILES_REFUSED`.
- [ ] A pattern (`orders_*.csv`) reads one folder's regular files in name order, leaving out
  dotfiles, `*.part`, folders and links (`LINKS_SKIPPED`); a file with exactly that name wins;
  `add_file_column` records each row's file. Differing columns are `SCHEMA_MISMATCH` naming the
  file, several formats `FORMAT_MIXED`, and a file with no known format `FORMAT_REQUIRED`, which
  the CLI asks for in a terminal.
- [ ] `outside="C:/exports/orders.csv"` is copied into the call's temp scope before the worker
  starts (never on explain or a dry run), rated `internal`, and warns `READ_FROM_OUTSIDE` (hint:
  copy it in once with `toft storage copy-in`). Another tenant's folder is `OTHER_TENANT_PATH`,
  this tenant's scopes `INVALID_PARAMS`, toft's own state `TOFT_STATE_PATH` and a folder
  `OUTSIDE_NOT_A_FILE`.
- [ ] CSV is decoded strictly (`ENCODING_MISMATCH` with the byte's offset and an encoding to
  try), an open quote at the end is `CSV_UNTERMINATED_QUOTE`, and every column is typed from all
  its values: leading zeros stay text, whole numbers are `int64`, decimals `decimal128(38, s)`,
  what no exact type holds stays text with `CSV_KEPT_AS_TEXT`, and day-first dates stay text.
  `types` overrides a column; `CSV_EMPTY`, `CSV_BAD_ROW` and `CSV_CAST_FAILED` name the file,
  column and row; repeated or empty header names are renamed (`COLUMNS_RENAMED`).
- [ ] JSON and JSON Lines: `types` sets single columns (`COLUMN_NOT_FOUND` for an unknown one),
  `"0012"` never becomes 12 (`SCHEMA_DRIFT`), decimals are `decimal128(38, s)`, and
  `JSON_TYPE_WIDENED` and `JSON_KEY_COLLISION` name the column.
- [ ] Excel (`.xlsx`, `.xlsm`) plans `files[excel]`: `sheet` by name or position
  (`SHEET_NOT_FOUND` with close names and the sheets), `range` or `header_row`,
  `FORMULA_NOT_CACHED`, `EXCEL_MERGED_CELLS`, `EXCEL_CELLS_IGNORED`, `SCHEMA_DRIFT`; `.xls` is
  `XLS_NOT_SUPPORTED`. A bomb or an oversized workbook is refused before openpyxl opens it
  (`WORKBOOK_UNSAFE`, `WORKBOOK_TOO_LARGE`, `EXCEL_ROW_TOO_WIDE`), in a fraction of a second.
- [ ] XML plans `files[xml]`: `records` is required (`INVALID_PARAMS` while planning) and is a
  path of element names (`orders/order`, `//order`). Every parse goes through defusedxml
  (`XML_UNSAFE` for entities); `XML_REPEATED_ELEMENT`, `RECORD_PATH_NOT_FOUND` with the close
  path, `XML_TOO_DEEP`, `XML_ENCODING_UNSUPPORTED` and `XML_UNREADABLE` (with line and column)
  come as the design says.
- [ ] A file another program holds open is that reader's `*_UNREADABLE` (RESOURCE, hint to close
  the program, Excel named), another permission error PERMISSION; no message lists a file's
  header names whole or quotes a value.
- [ ] Rows take their scope's level (`storage.path` reports `scope`, `kind`, `scope_level` and
  `level`), and `toft files fetch-all landing orders.csv --to sales.orders` writes the file into
  a lake table through `dataset.write`.
- [ ] The plugin's generated README (with what changed from the old Excel reader) and help text
  describe the readers and their options, and the plan's ticket status is updated.

## Comments

- 2026-12-18, from ticket 21's review (what `toft.dispatch` gives the readers):
  - An `outside` file: plan it with `planner.stage(params.outside)`, and in the job read the
    copy with `files.staged_file(request, params.outside)`, a read-only `ScopedPath` in the
    call's temp scope, found from the call's own params (never a path of the reader's).
    It is staged under `files.staged_name` (`in.csv:hidden` is `in.csv_hidden`), and a file
    changed while it is copied is `SOURCE_CHANGED` while planning.
  - `planner.resolve_source` refuses a hard-linked single file (`HARD_LINKED_FILE`) while
    planning. A pattern's files are only known when the job lists the folder, so each one is
    refused as it is read (`ScopedPath`'s read forms already refuse a hard link): test that a
    pattern's hard-linked file is `HARD_LINKED_FILE`, naming the file.
