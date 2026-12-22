# 108: The pipeline plugin takes its names from `toft.dispatch.named`

**What to build:** One place says how a plugin finds what it keeps by name: at the tenant's level
and at personal's, refused with the closest name, an archived one with how to bring it back.
`toft.dispatch.named` holds those rules, and saved queries use it; saved pipelines came first and
still hold their own copy (`_called`, `_found`, `_every`, `_inactive`, `_unknown`, `_ranges` and
`_Pipeline` in `saved.py`). A fix to one is then a fix to both. The same goes for how a new
revision gets its number: `PipelineCatalog.last` and `QueryCatalog.next_rev` are one rule, written
twice.

**Blocked by:** 83 Pipeline: the runner

**Status:** ready-for-agent

**Design:** "Pipeline (`toft-pipeline`)", "query (`toft-query`)"

**Port from:** Nothing: a copy that was left while ticket 83 held the plugin's files.

## Acceptance criteria

- [ ] `SavedPipelines` finds, registers, describes and takes back its artifacts through
      `NamedArtifacts`, and `toft_pipeline.saved` holds none of the rules above.
- [ ] No message, hint or code of a pipeline operation changes, but where the two differ today:
      each such difference is named in this ticket's comments, with the one that was kept and why.
      `plugins/pipeline/tests/` passes as it is otherwise.
- [ ] The number a new revision takes (one more than any its rows, its latest or its runs tell of,
      so that a number whose row was lost never comes to mean another text) is written once, for
      both catalogs, and tested once, with each plugin's own tables.
- [ ] The design and both plugins' READMEs stay true, and this ticket's status is updated
      (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 72's review: a trial that moved `saved.py` to `NamedArtifacts` took it
  from 636 lines to about 515.
- Ticket 107 changes `SavedPipelines.save` and `_unregister` in the same file: do one after the
  other. `query.save` (`plugins/query/src/toft_query/saving.py`) registers its artifact under its
  catalog's lock too, as `pipeline.save` does, and `query.rename` renames it there, so 107
  changes them all, and what they then share may belong beside `NamedArtifacts`.
