# 13: Artifacts

**What to build:** Everything the owner names and comes back to gets one identity in the
artifacts catalog: a stable id, a type, a name unique among the active artifacts of its type,
where it was made, tags, a stage and typed links from one fixed list. A module registers and
renames its own artifacts; anyone can tag, describe, link, archive, supersede, stage and sort
them, and save views of them. Storage registers every scope it makes, and `artifacts.doctor`
finds broken links and missing registrations and repairs them.

**Blocked by:** 09 Runs and their logs, 10 Scopes and scoped paths

**Status:** ready-for-agent

**Design:** "Artifacts (module `artifacts`)", "Owner writes, classification and cross-catalog
steps", "Personal, tenant and global", "Doctor"

**Port from:** debox foundation plan Task 13
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/artifacts/` and storage's registration in `src/debox/storage/handlers.py` at
1291f13. `made_in` (debox's `workspace`), stages, `unsorted`, saved views, the full link list
and `personal:` targets are new in toft.

## Acceptance criteria

- [ ] An artifact has an id (a ULID), type, module (its owner), name (unique per type among
      active artifacts), `made_in` (`main` or a project scope's name), description, tags
      (nested ones such as `oracle/performance` allowed), classification, status (`active`,
      `archived` or `superseded`), superseded_by, stage, `unsorted`, created_at and
      updated_at. A link has an id, source, type, target, created_at and `written_by` (`owner`
      or the module that wrote it).
- [ ] `register`, `rename`, `remove` and `set_classification` are refused for any caller but
      the artifact's module (`NOT_OWNER`); registering an active name is `ARTIFACT_EXISTS`;
      `remove` deletes the artifact's outgoing links and leaves its incoming ones broken.
- [ ] `get` takes an id, a unique first part of one, or a type and name
      (`ARTIFACT_ID_AMBIGUOUS`; `ARTIFACT_NOT_FOUND` with close names). `find` (type, part of a
      name or the whole one with `exact`, tags, text, status), `recent`, `related` (both
      directions), `tag`, `untag` and `describe` work.
- [ ] `set_status` archives or supersedes (a supersede cycle is `SUPERSEDES_CYCLE`);
      `set_stage` takes `captured`, `researching`, `designed`, `building`, `validated`,
      `reusable`, `in_use` or `archived` in any order, and `archived` archives the artifact;
      `sort` clears `unsorted`.
- [ ] `link(source, type, target)` takes only `explains`, `supports`, `references`,
      `derived_from`, `produced_by`, `depends_on`, `part_of`, `supersedes`, `related_to`,
      `implements`, `used_by`, `alternative_to`, `solves`, `validates` and `mentions` (another
      type is `INVALID_PARAMS` with the close name). A target is an artifact id,
      `run:<run_id>` or, from a tenant, `personal:<id>`; a link to itself is `SELF_LINK`;
      `unlink` takes a link id (`LINK_NOT_FOUND`).
- [ ] `artifacts.views` saves, lists and deletes views (a name, a filter, columns and a sort)
      and keeps pins and recent artifacts, per level.
- [ ] `storage.create` registers a `scope`, `project` or `lake` artifact, `rename` renames it
      and `trash` archives it. When registering fails, the scope's row and folder are undone;
      when the undo fails too, the run records an `ARTIFACT_MISSING` warning.
- [ ] `artifacts.doctor` lists broken links (`ARTIFACT_LINKS_BROKEN`) and scopes out of step
      with their artifacts (`ARTIFACT_MISSING`, `ARTIFACT_STALE`, `ARTIFACT_INACTIVE`,
      `ARTIFACT_ORPHANED`), each with its fix; `--repair` drops broken links and registers
      what is missing, and is refused in an archived tenant (`TENANT_ARCHIVED`). `toft doctor`
      includes it.
- [ ] `@last` in a field marked `complete` resolves to the last artifact of that type this
      tenant touched, in the CLI and the facade; `personal:<name>` names a personal artifact
      in `find`, `@last` and completion from a tenant session.
- [ ] Every artifacts command takes `--json`; artifact names and types complete in the shell;
      the artifacts README explains types, links, stages and the doctor; ticket
      13 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 08: `@last` is filled through `ModuleSpec.shortcuts`, not in
  `toft.session`. The artifacts module declares
  `ModuleSpec(..., shortcuts={"@last": Shortcut(types, find)})` (`Shortcut` and
  `SHORTCUT_WORDS` are in `toft.dispatch`), `types` being the `complete` types it names;
  `find(dispatch, complete)` returns the name the word stands for, dispatching at the level
  of the call it serves. Registering refuses a word toft lacks (`SHORTCUT_UNKNOWN`) and a
  second module filling one word (`SHORTCUT_EXISTS`). Until it is filled the word is
  `NOT_AVAILABLE`, and Tab offers it only once it is.

- 2026-12-17, from ticket 11: `toft doctor` runs the operation a module names in
  `ModuleSpec(..., doctor="artifacts.doctor")`. Registering refuses a name that is none of
  the module's operations (`DOCTOR_UNKNOWN`) and a doctor `toft doctor` could not run as it
  runs every one: with no params, in main (S0, `runs_in="main"`, neither hidden nor
  child-only, every param with a default; `DOCTOR_INVALID`). So `--repair` is a param with a
  default (`repair: bool = False`, with `dry_run`), and the handler refuses it itself in an
  archived tenant (`tenant_archived`), since S0 lets the doctor run there. Each finding is a
  warning whose hint is its fix; a doctor that fails counts as a finding. The contract is in
  `src/toft/dispatch/README.md`, "A module's doctor".
