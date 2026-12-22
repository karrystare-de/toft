# 91: Pipeline: XML steps

**What to build:** Two steps for XML held in a text column: `xml_get` takes one value out of
each document, and `xml_explode` turns repeated elements into rows with chosen fields. They run
in Python in record batches, parse with defusedxml so entity tricks are refused, and run in
main, as saved steps and as direct functions.

**Blocked by:** 86 Pipeline: core steps

**Status:** ready-for-agent

**Design:** "Step catalogue", "Execution", "Locality (decided by the owner)", "Direct pipeline
functions"

**Port from:** debox plan Task 48.

## Acceptance criteria

- [ ] `xml_get(column, path, out)` reads an attribute or an element's text into `out`, and
      `xml_explode(column, path, fields={out: relative path})` gives one row per matching
      element; both have exact-output tests.
- [ ] Paths are the XPath subset `/a/b`, `//b`, `@attr` and `text()`; anything else is refused
      with `INVALID_PIPELINE` when the pipeline is saved.
- [ ] Parsing uses defusedxml, imported only when an XML step runs; without it the step fails
      with `DRIVER_MISSING` and a hint.
- [ ] A malformed document gives NULL for its row and a count in the step's findings; a
      billion-laughs document gives a NULL row and a finding, without hanging.
- [ ] The steps read and write in batches of 10,000 rows through a pyarrow dataset scanner and
      a Parquet writer, never a whole table.
- [ ] A pipeline whose XML steps read lakes and write lakes runs in main, with no worker.
- [ ] The plugin's README shows both steps and the path subset, and this ticket's status in
      the plan is updated.

## Comments

- 2026-12-23, from ticket 83's review: the criterion on batches asks for "a pyarrow dataset
  scanner". One reads ahead and holds the rows it has read until its file is closed, so a step
  over wide rows holds them all; ticket 83 measured it. Read the step's file as `dataset.write`
  does (`parquet_rows` in the dataset plugin's `types/delta/tables.py`): a few MiB at a time, each
  let go before the next. What both plugins need of it goes to core.
