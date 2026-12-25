# 108: The pipeline plugin takes its names from `toft.dispatch.named`

**What to build:** One place says how a plugin finds what it keeps by name: at the tenant's level
and at personal's, refused with the closest name, an archived one with how to bring it back.
`toft.dispatch.named` holds those rules, and saved queries use it; saved pipelines came first and
still hold their own copy (`_called`, `_found`, `_every`, `_inactive`, `_unknown`, `_ranges` and
`_Pipeline` in `saved.py`). A fix to one is then a fix to both. The same goes for how a new
revision gets its number: `PipelineCatalog.last` and `QueryCatalog.next_rev` are one rule, written
twice.

**Blocked by:** 83 Pipeline: the runner

**Status:** done

**Design:** "Pipeline (`toft-pipeline`)", "query (`toft-query`)"

**Port from:** Nothing: a copy that was left while ticket 83 held the plugin's files.

## Acceptance criteria

- [x] `SavedPipelines` finds its artifacts through `NamedArtifacts`, as it registers and renames
      them there since ticket 107, and `toft_pipeline.saved` holds none of the rules above.
- [x] No message, hint or code of a pipeline operation changes, but where the two differ today:
      each such difference is named in this ticket's comments, with the one that was kept and why.
      `plugins/pipeline/tests/` passes as it is otherwise.
- [x] The number a new revision takes (one more than any its rows, its latest or its runs tell of,
      so that a number whose row was lost never comes to mean another text) is written once, for
      both catalogs, and tested once, with each plugin's own tables.
- [x] The design and both plugins' READMEs stay true, and this ticket's status is updated
      (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 72's review: a trial that moved `saved.py` to `NamedArtifacts` took it
  from 636 lines to about 515.
- Since ticket 107 `SavedPipelines.save` and `rename` go through `NamedArtifacts` (`for_save`,
  `rename`), as the saved queries' do: no artifact is registered or renamed under a plugin's
  catalog's lock, and none is taken back. `describe` is there too, for a save that is given a
  description. What is left is how a pipeline is found, listed and refused, and the numbers.
- **What was built.** `SavedPipelines` finds, lists and refuses through `NamedArtifacts`
  (`found`, `every`, `active`, `not_found`), and `saved.py` went from 883 lines to 765. The number
  is `next_rev` in `toft.dispatch.named`: each catalog gives it the columns its numbers stand in
  (`RevNumbers`), and `PipelineCatalog.last` is `next_rev` now, as a query's. No public method of
  `NamedArtifacts` changed; it has one more option, `personal_listing`.
- **Where the two differ.** Both plugins went through the same 24 cases, before and after: 548
  answers, and the 1,757 runs they left in run history. The cases: an unknown name, a close one,
  one that is personal's, archived and superseded (at both levels), trashed, personal's from a
  tenant, an id, `@last`, a trailing dot, a name another type holds, renames, a first save that
  never finished, a save only as a new one, lost and damaged revisions, numbers and records changed
  by hand, and personal's catalogs outdated. After, two things differ from before: the last two
  rows here.

  | Case | A pipeline | A query | Kept, and why |
  |---|---|---|---|
  | The command after "List them:" | `toft artifacts find --type pipeline` | `toft query list` | Each its own (`listing`): no words of a pipeline change |
  | The same, for an unknown `personal:NAME` | `... --name personal:` | `toft query list` | Each its own (`personal_listing`): `artifacts find` lists the call's level alone, `query list` both |
  | A name that breaks the rule (an id does) | `INVALID_NAME` | `BAD_QUERY_NAME` | Each its own: the plugin reads the name before it looks for it |
  | A rename to a name that is taken | `ARTIFACT_EXISTS`, the artifact's own words | `QUERY_EXISTS` | Each its own: a pipeline's tests hold it |
  | A revision there is not | "Its revisions: 1-2." | the same, and "Without one, it is the latest." | Each its own: it is of revisions, not of names |
  | Its latest or every revision lost, or one damaged | `PIPELINE_CORRUPT`, and how to save the document again | `QUERY_CORRUPT`, and how to save the text again; every one lost, asked by number: `QUERY_NOT_FOUND` | Each its own: a document is in the catalog, a text in a file |
  | A first save that never finished, in a list | the line's `problem` | a warning | Each its own, in the same words |
  | The record of the latest lost, the revisions still there | `PIPELINE_CORRUPT`, "the record of its latest revision is lost"; `show`, and any revision by its number, still work | `QUERY_NOT_FOUND`, "its first save has not finished", by a number too | Each its own: a query's engine is in that record, so no revision is read without it |
  | A save only as a new one, of a name that is taken (`if_exists=fail`, `after=0`) | `PIPELINE_EXISTS`: "Pick another name, or rename that one first: ..." | `QUERY_EXISTS`: "Give the new one another name, or save the text as a revision of ..." | Each its own: it is of the save, not of finding a name |
  | A hand wrote the highest number SQLite has as the latest | the next is 9223372036854775808, and a save is `CATALOG_STATEMENT_FAILED` | was 9.223372036854776e+18, and `CATALOG_CONSTRAINT` | The pipeline's, for both: a number of a revision is a whole one |
  | The only revision there is, damaged | was "Or or restore the level" | none | Mended: "Or restore the level" |

  All else is the same but for the noun and the code: the closest name, a name that is personal's,
  what became of an archived, trashed or superseded one, `personal:` before an id, and the warning
  for an outdated catalog.
- **Seen on the way, not changed here.** A pipeline's hint could name `toft pipeline list`, which
  came after it and lists both levels; `personal_listing` can go once it does. A query's hint for its only revision, damaged, ends in
  `toft backup restore name`, in small letters, and one with every revision lost, asked for by
  number, says "Its revisions: ." with none.
