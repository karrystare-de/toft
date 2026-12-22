# 82: Pipeline: the catalog

**What to build:** Saved pipelines live in `PipelineCatalog` as immutable revisions: saving
validates the document and keeps it once, by the sha256 of its canonical JSON, and a new
pipeline becomes a `pipeline` artifact. A pipeline has a catalog entry and no folder. Loading
re-hashes the stored document, so a changed row is caught before anything runs.

**Blocked by:** 13 Artifacts, 81 Pipeline: document model and op registry

**Status:** done

**Design:** "The pipeline document", "Config, operations and artifacts", "Artifacts (module
`artifacts`)", "Personal, tenant and global"

**Port from:** debox plan Task 38, changed by the design: documents and revisions are catalog
rows, not files in a `pipeline` scope. Names follow the old query name rule
(`git show dc3289409f21:src/debox/queries/handlers.py`).

## Acceptance criteria

- [x] `PipelineCatalog` (the level's `pipeline` catalog) holds the pipelines, their revisions
      (each the canonical JSON and its sha256, written once and never changed) and the run
      index. The plugin owns no scope, and saving writes no file under the level's `files/`.
- [x] Saving a document validates it and stores a new revision; saving identical content
      returns the existing revision.
- [x] The first save of a name registers a `pipeline` artifact, as its owner. Names follow the
      query name rule (1–100 characters of a–z, 0–9, `_`, `.` or `-`), and a bad one is
      refused with that rule in the hint.
- [x] Loading a name (its latest revision, or `rev=`) re-hashes the stored JSON: a mismatch is
      `PIPELINE_CORRUPT`, and a stored document that no longer validates (a cycle) is
      `INVALID_PIPELINE`; neither runs.
- [x] An unknown name is `PIPELINE_NOT_FOUND` with close names, and an unknown revision lists
      the revisions there are.
- [x] Listing shows each pipeline with its latest revision and description; showing one lists
      its revisions with step summaries (op and inputs); a diff of two revisions lists what
      changed, step by step.
- [x] A saved `source` step keeps only the profile's name and its SQL text, whose sha256
      `show` computes: the stored document has no keys beyond the document's own, and no
      credential.
- [x] Renaming, archiving and superseding a pipeline go through the artifacts catalog, and
      loading by the new name finds the same revisions.
- [x] From a tenant session, personal's pipelines can be listed and loaded with the
      `personal:` prefix, and saving one is `PERSONAL_READ_ONLY`.
- [x] The plugin's README and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, from ticket 81's review:
  - **Hash the stored text,** never the document read back from it. Reading drops a field it
    does not know, which a newer toft may have added, so the hash of what was read could
    differ from the revision's with nothing corrupt.
  - **`pipeline.save` refuses an unknown field,** in the document and in each step, naming
    the close one. `PipelineDocument.from_dict` ignores them, as every contract does, so
    `{"op": "union", "inputs": ["s1"], "arg": {...}}` validates today and would be written
    back with empty `args`.
