# 158: A saved query over lake tables

**What to build:** A query over the lake tables can be kept as any other: with revisions, parameters, tags and presets. It runs by the dataset module, with no
profile.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "A query over lake tables" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `toft query save NAME --engine lakes`, run, diff, revise, rename, trash, and a preset of it: each does what it does for a profile's query.
- [ ] Its parameters are bound by DuckDB and never put into the text; `dataset.fetch_*` takes `binds`. A value is in no run, log or error.
- [ ] A table that isn't there is told with the closest name, before anything is read.
- [ ] Lineage and "who uses this table" know it. A pipeline step can name it.
- [ ] Scratch keeps a statement over the lakes as such a query; the Queries page shows "lakes" where a profile stands.
- [ ] An older toft's catalog opens, and a query that names a profile is not changed by one byte.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
