# 158: A saved query over lake tables

**What to build:** A query over the lake tables can be kept as any other: with revisions, parameters, tags and presets. It runs by the dataset module, with no
profile.

**Blocked by:** nothing

**Status:** done

**Design:** "A query over lake tables" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [x] `toft query save NAME --engine lakes`, run, diff, revise, rename, trash, and a preset of it: each does what it does for a profile's query.
- [x] Its parameters are bound by DuckDB and never put into the text; `dataset.fetch_*` takes `binds`. A value is in no run, log or error.
- [x] A table that isn't there is told with the closest name, before anything is read.
- [x] Lineage and "who uses this table" know it. A pipeline step can name it.
- [x] Scratch keeps a statement over the lakes as such a query; the Queries page shows "lakes" where a profile stands.
- [x] An older toft's catalog opens, and a query that names a profile is not changed by one byte.
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- 2027-01-02, for ticket 159: what reads the rows of a statement with its `binds` is `_QueryRows` in the dataset plugin's
  `handlers.py`. Its report has the table versions that were read (`versions`, `version_ids`).
- 2027-01-02, for tickets 192 and 171: `query.reads` tells which saved queries read a table. Which notebooks, documents and
  tasks use a query is not told by it. The form **New query** does not offer `lakes` yet: Scratch, the terminal and the form of
  `query.save` do.
