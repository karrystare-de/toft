# 91: Pipeline: XML steps

**What to build:** Two steps for XML held in a text column: `xml_get` takes one value out of
each document, and `xml_explode` turns repeated elements into rows with chosen fields. They run
in Python in record batches, parse with defusedxml so entity tricks are refused, and run in
main, as saved steps and as direct functions.

**Blocked by:** 86 Pipeline: core steps

**Status:** done

**Design:** "Step catalogue", "Execution", "Locality (decided by the owner)", "Direct pipeline
functions"

**Port from:** debox plan Task 48.

## Acceptance criteria

- [x] `xml_get(column, path, out)` reads an attribute or an element's text into `out`, and
      `xml_explode(column, path, fields={out: relative path})` gives one row per matching
      element; both have exact-output tests.
- [x] Paths are the XPath subset `/a/b`, `//b`, `@attr` and `text()`; anything else is refused
      with `INVALID_PIPELINE` when the pipeline is saved.
- [x] Parsing uses defusedxml, imported only when an XML step runs; without it the step fails
      with `DRIVER_MISSING` and a hint.
- [x] A malformed document gives NULL for its row and a count in the step's findings; a
      billion-laughs document gives a NULL row and a finding, without hanging.
- [x] The steps read and write in batches of at most 10,000 rows and some 16 MiB, through a reader of
      the step's Parquet file that `dataset.write` shares, and a Parquet writer, never a whole table.
- [x] A pipeline whose XML steps read lakes and write lakes runs in main, with no worker.
- [x] The plugin's README shows both steps and the path subset, and this ticket's status in
      the plan is updated.

## Comments

- 2026-12-23, from ticket 83's review: the criterion on batches asks for "a pyarrow dataset
  scanner". One reads ahead and holds the rows it has read until its file is closed, so a step
  over wide rows holds them all; ticket 83 measured it. Read the step's file as `dataset.write`
  does (`parquet_rows` in the dataset plugin's `types/delta/tables.py`): a few MiB at a time, each
  let go before the next. What both plugins need of it goes to core.
  - Built as `toft.core.arrow.parquet_reader`, which `parquet_rows` is made of. The criterion named
    the scanner until then.
- 2026-12-25, the coordinator, asked where an XML step runs, as "Execution" said it is an
  operation of its own and the owner's "Where it runs" that it is in main: in the run's own
  process, a batch at a time, with the code of the direct function. "Execution" says so now.
- 2026-12-25: ticket 90's JSON steps and these say what they could not read in one way (`Unread`,
  `TEXT_NOT_READ`, a finding of level `warn`), whichever merges first.
