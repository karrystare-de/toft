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

- [ ] `SavedPipelines` finds its artifacts through `NamedArtifacts`, as it registers and renames
      them there since ticket 107, and `toft_pipeline.saved` holds none of the rules above.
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
- Since ticket 107 `SavedPipelines.save` and `rename` go through `NamedArtifacts` (`for_save`,
  `rename`), as the saved queries' do: no artifact is registered or renamed under a plugin's
  catalog's lock, and none is taken back. `describe` is there too, for a save that is given a
  description. What is left is how a pipeline is found, listed and refused, and the numbers.
