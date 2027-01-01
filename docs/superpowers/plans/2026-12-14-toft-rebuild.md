# toft rebuild: tickets

Design: `docs/superpowers/specs/2026-12-13-toft-design.md`. toft starts with no code; these
tickets build all of it, in the phases of the design's "Build order".

- **Slices.** Each ticket is a thin slice through every layer it touches (catalog, handler,
  CLI, console screen, tests, README), small enough for one fresh session.
- **Blocked by** lists the tickets that must land first. A ticket whose blockers are all done
  can start; several can run at once.
- **debox Task N** names the debox plan task whose code and tests the ticket ports, changed
  to toft's names and to this design (see AGENTS.md, "debox answers how something was meant").
- **(owner)** marks a ticket that needs the owner in the loop (mockup review). Every other
  ticket can be done by an agent.
- Each ticket's file holds its acceptance criteria and its `Status` (see
  `docs/agents/issue-tracker.md`). The breakdown was approved on 2026-12-17.
- **Split on 2026-12-22 (owner):** 72, 78, 85 and 86 were each two pieces of work. They keep
  their numbers for the part other tickets wait for; the rest is 100 to 103, listed after them.
  On 2026-12-23 ticket 51 was split the same way: its screens are 111.
  On 2026-12-25 ticket 58 was split in four: 58 keeps writing, the rest is 137 to 139.

## Phase 1: foundation

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 01 | [Repository skeleton and checks](2026-12-14-toft-rebuild/01-repository-skeleton-and-checks.md) | none | A uv workspace on Python 3.12 with ruff, pytest (xdist, markers, a temporary `TOFT_HOME` per test), CI on Linux, macOS and Windows with a plain-git SHA-256 checkout, and `toft --version`. |
| 02 | [Errors, params and configs](2026-12-14-toft-rebuild/02-errors-params-and-configs.md) | 01 | `HandlerError` with hints and close-name suggestions, typed keyword-only params (`INVALID_PARAMS`), frozen configs, ids, names, sizes and ages. |
| 03 | [Contracts and catalogs](2026-12-14-toft-rebuild/03-contracts-and-catalogs.md) | 02 | Versioned contracts (unknown fields ignored, other versions refused) and the SQLite catalog helper (private file modes, atomic writes). |
| 04 | [The Dispatcher and the handler lifecycle](2026-12-14-toft-rebuild/04-the-dispatcher-and-the-handler-lifecycle.md) | 02, 03 | Handlers with `on_init`, `on_handle` and `on_shutdown`, safety tiers, `runs_in`, child dispatch and the module registry (`MANAGING`, `MODULES`, `FIRST_PARTY`); the echo test plugin. |
| 05 | [Architecture checker, affected tests and plugin READMEs](2026-12-14-toft-rebuild/05-architecture-checker-affected-tests-and-plugin-readmes.md) | 04 | The import boundary and driver rule are enforced in CI; `affected_tests.py` picks the tests a change can affect; plugin READMEs are generated and checked. |
| 06 | [Tenants and the personal level](2026-12-14-toft-rebuild/06-tenants-and-the-personal-level.md) | 03, 04 | `toft tenant create/list/show/archive` with name rules; `personal` is reserved, made with the first tenant and never archived; the default tenant ignores personal. |
| 07 | [Sessions](2026-12-14-toft-rebuild/07-sessions.md) | 06 | `toft.init()`, `use()`, `current()` and `with toft.init() as s:`; a token per session, recorded by the `sessions` module; the tenant is fixed after the first call (`TENANT_LOCKED`); a tenant reads personal read-only (`PERSONAL_READ_ONLY`), and a personal session reads no tenant. |
| 08 | [The CLI and the Python facade](2026-12-14-toft-rebuild/08-the-cli-and-the-python-facade.md) | 07 | The `toft` command over the Dispatcher: `--json`, prompts for missing params, shell completion, `@last`; a facade with real signatures, `_repr_html_` and `to_arrow()`. |
| 09 | [Runs and their logs](2026-12-14-toft-rebuild/09-runs-and-their-logs.md) | 08 | Every dispatch is a recorded run carrying its session; each run keeps a log (1 MiB, the end kept, pruned after 30 days); `toft runs list/show/log` and `@last-run`. |
| 10 | [Scopes and scoped paths](2026-12-14-toft-rebuild/10-scopes-and-scoped-paths.md) | 08 | Scope kinds, create, list, show, move and trash; `ScopedPath` and `OutsidePath`; resolving refuses `..`, a drive or root, a link out and another tenant (`PATH_OUTSIDE_SCOPE`); no scope inside another (`SCOPE_NESTED`); the checker enforces scoped paths. |
| 11 | [Temp scopes, the sweep and Doctor](2026-12-14-toft-rebuild/11-temp-scopes-the-sweep-and-doctor.md) | 09, 10 | Temp scopes owned by storage, swept when a session opens and closes; `storage.doctor` and `toft doctor` (debox Task 11). |
| 12 | [Files in scopes](2026-12-14-toft-rebuild/12-files-in-scopes.md) | 09, 10, 11 | `storage.write_file` from staged files with `if_exists`, reads, `copy_in` (move when asked, the size prompt), restore and `gc` (debox Tasks 12 and 22). |
| 13 | [Artifacts](2026-12-14-toft-rebuild/13-artifacts.md) | 09, 10 | The artifacts catalog: ids, types, names, `made_in`, stage, unsorted, tags, the full list of link types with `run:` and `personal:` targets, saved views, rename, archive and supersede, and broken links in Doctor. |
| 14 | [Artifact search and the graph operation](2026-12-14-toft-rebuild/14-artifact-search-and-the-graph-operation.md) | 13 | Ranked full-text search with snippets and filters; `artifacts.graph` returns a level's nodes and links. |
| 15 | [Notebooks](2026-12-14-toft-rebuild/15-notebooks.md) | 07, 10 | `notebook.start` runs JupyterLab rooted at the notebooks scope with terminals off; `notebook.open` opens the same notebooks in VS Code; Doctor reports drift in main's packages. |
| 16 | [Ticket and result contracts](2026-12-14-toft-rebuild/16-ticket-and-result-contracts.md) | 03 | `Ticket` and `RuntimeResult` (debox Task 3). |
| 17 | [The planner](2026-12-14-toft-rebuild/17-the-planner.md) | 04, 16 | The `plan()` hook and the planner (debox Task 4). |
| 18 | [Grants, stand-ins, effects and the inline executor](2026-12-14-toft-rebuild/18-grants-stand-ins-effects-and-the-inline-executor.md) | 09, 11, 17 | debox Task 5. |
| 19 | [The vault](2026-12-14-toft-rebuild/19-the-vault.md) | 10, 13, 18 | A vault per tenant on the keyring: connector configs, profiles and environments, planner answers, export and import (debox Task 17). |
| 20 | [Fetch verbs and cursors](2026-12-14-toft-rebuild/20-fetch-verbs-and-cursors.md) | 18 | debox Task 6. |
| 21 | [File sources and targets](2026-12-14-toft-rebuild/21-file-sources-and-targets.md) | 10, 12, 18 | `FileSource`, `FileTarget`, format options and the planner's file helpers, on scoped paths (debox Task 7). |
| 22 | [The worker](2026-12-14-toft-rebuild/22-the-worker.md) | 18 | `python -m toft.worker` runs one call over its channel (debox Task 8). |
| 23 | [Worker cursors](2026-12-14-toft-rebuild/23-worker-cursors.md) | 20, 22 | debox Task 9. |
| 24 | [Runtime and store scopes](2026-12-14-toft-rebuild/24-runtime-and-store-scopes.md) | 10 | The `runtime` and `store` kinds, kept apart from projects; `runtimes/` is a plain folder, not a scope (debox Task 10). |
| 25 | [Environment operations](2026-12-14-toft-rebuild/25-environment-operations.md) | 11, 22, 24 | `env_add`, `env_remove`, `env_sync`, `env_reset`, `env_doctor`, `env_status`, `env_download` and `env_test` (debox Task 13). |
| 26 | [The runtimes module](2026-12-14-toft-rebuild/26-the-runtimes-module.md) | 13, 25 | Catalog, config, plugin catalog and runtimes made by hand (debox Task 14). |
| 27 | [Selection, auto install, expiry, locks and the runtime executor](2026-12-14-toft-rebuild/27-selection-auto-install-expiry-locks-and-the-runtime-executor.md) | 11, 22, 23, 26 | debox Task 15. |
| 28 | [Runtime maintenance, explain and Doctor](2026-12-14-toft-rebuild/28-runtime-maintenance-explain-and-doctor.md) | 27 | `runtimes doctor NAME`, `reset`, `download`, `remove`, explain and the end-to-end test (debox Task 16). |
| 29 | [Session resume and expiry](2026-12-14-toft-rebuild/29-session-resume-and-expiry.md) | 07, 11 | `toft.init(token)` and `toft.init("@last")` finish the old session and carry its tenant and environment over; 12-hour idle expiry; Doctor finishes expired sessions. |
| 30 | [Jobs outlive their kernel](2026-12-14-toft-rebuild/30-jobs-outlive-their-kernel.md) | 27, 29 | A job keeps running when its notebook restarts: its grants (no secrets) are stored, its output goes to its run log, its result lands in its temp space and the resuming session applies its effects once; cleanup spares running jobs; `runs.cancel` stops a job from any session. |
| 31 | [Lake tables, read and written in main](2026-12-14-toft-rebuild/31-lake-tables-read-and-written-in-main.md) | 21, 27 | Lake tables whose reads and writes run in main (ADR 0004) and as runtime children inside a job (debox Task 18). |
| 32 | [SQL over lake tables](2026-12-14-toft-rebuild/32-sql-over-lake-tables.md) | 31 | The statement check runs where the read runs (debox Task 19). |
| 33 | [Rules, stats, check and reconcile](2026-12-14-toft-rebuild/33-rules-stats-check-and-reconcile.md) | 31 | The core DSL and rule engine, `dataset.stats`, `check` and `reconcile` (debox Task 20). |
| 34 | [Notes, contracts and the dataset doctor](2026-12-14-toft-rebuild/34-notes-contracts-and-the-dataset-doctor.md) | 33 | debox Task 21. |
| 35 | [Reading files into Arrow](2026-12-14-toft-rebuild/35-reading-files-into-arrow.md) | 21, 27, 31 | The files plugin's reads (debox Task 23). |
| 36 | [Showing, writing and packing files](2026-12-14-toft-rebuild/36-showing-writing-and-packing-files.md) | 35 | `files.show`, `write` (Parquet, CSV, JSON and JSON Lines, XML, Excel), `pack` and `unpack` (debox Task 24). |
| 37 | [The connected project template](2026-12-14-toft-rebuild/37-the-connected-project-template.md) | 09, 10 | A new project of any kind opens in VS Code ready to work: editable install, dev tools, `tests/` wired to pytest, `.vscode` settings, launch, tasks and extensions, notebooks and data folders, agent and project docs; `storage.run`, lint, format, test and `storage.git`; lint, format and tests pass on day one. |
| 38 | [`storage.uv` and package operations](2026-12-14-toft-rebuild/38-storage-uv-and-package-operations.md) | 37 | `storage.uv` refuses what could reach outside the project (`UV_COMMAND_REFUSED`); add, remove, upgrade, outdated, sync, lock and the Python pin. |
| 39 | [Project lifecycle operations](2026-12-14-toft-rebuild/39-project-lifecycle-operations.md) | 11, 19, 38 | Reset, build, status, `project_update`, approving secrets, a free command (S2), open in VS Code, and a debug run VS Code attaches to with the project's approved secrets; Doctor reports missing template parts. |
| 40 | [The toolkit project](2026-12-14-toft-rebuild/40-the-toolkit-project.md) | 01 | `toft-kit` and its `kit` command: the template, the shared blocks and their sync, the README generator, the test harness and its CI. |
| 41 | [Port the database tools](2026-12-14-toft-rebuild/41-port-the-database-tools.md) | 40 | debox's database tools (oracle, postgres, mssql, snowflake and the rest), each with its tests. |
| 42 | [Port the other tools](2026-12-14-toft-rebuild/42-port-the-other-tools.md) | 40, 41 | debox's storage, file, transfer, messaging, mail, HTTP, cache, coordination, compute, LDAP and gRPC tools, each with its tests. |
| 43 | [Port the utilities, first half](2026-12-14-toft-rebuild/43-port-the-utilities-first-half.md) | 40, 42 | The first half of debox's utilities, alphabetically, each with its tests. |
| 44 | [Port the utilities, second half](2026-12-14-toft-rebuild/44-port-the-utilities-second-half.md) | 40, 43 | The second half. |

## Phase 2: the daily hub

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 45 | [Mockups: runs, artifacts, storage, projects, runtimes, notebooks](2026-12-14-toft-rebuild/45-mockups-runs-artifacts-storage-projects-runtimes-notebooks.md) **(owner)** | none | Approved clickable mockups for screens 24, 25, 27, 28, 29 and 33. |
| 46 | [The console, with Runs and jobs](2026-12-14-toft-rebuild/46-the-console-with-runs-and-jobs.md) | 30, 45 | `toft console` (and `run.sh` / `run.bat`) opens the console on 127.0.0.1 with a per-start token and Host and Origin validation; one session per level, the level switcher, no recorded page views; screen 28: live and past runs with logs, cancel, and open sessions. |
| 47 | [Search and commands, and the Artifacts screen](2026-12-14-toft-rebuild/47-search-and-commands-and-the-artifacts-screen.md) | 14, 46 | Ctrl+K finds any artifact or operation and runs commands; screen 29 with a generic artifact page. |
| 48 | [Notebooks in the console](2026-12-14-toft-rebuild/48-notebooks-in-the-console.md) | 15, 46 | Screen 25: JupyterLab inside the console with the jobs sidebar. |
| 49 | [The Storage and Doctor screen](2026-12-14-toft-rebuild/49-the-storage-and-doctor-screen.md) | 11, 46 | Screen 33: browse scopes and their files, storage usage and Doctor's findings. |
| 50 | [The Projects and Runtimes screens](2026-12-14-toft-rebuild/50-the-projects-and-runtimes-screens.md) | 28, 39, 46, 47 | Screens 24 and 27: projects with status and their operations, runtimes with doctor and reset. |
| 51 | [Documents](2026-12-14-toft-rebuild/51-documents.md) | 13, 46 | The `docs` plugin: documents of each kind from templates, autosaved drafts, a version on pause or close and named versions, diffs, 30-day trash and archive. |
| 111 | [The Knowledge home and the document page](2026-12-14-toft-rebuild/111-the-knowledge-home-and-the-document-page.md) | 46, 47, 51 | Screens 9 and 10 with a CodeMirror 6 editor. |
| 52 | [Document search and mentions](2026-12-14-toft-rebuild/52-document-search-and-mentions.md) | 47, 51, 111 | Full-text search over document text inside Ctrl+K; `[[ ]]` mentions (with `personal:` names) become `mentions` links, with backlinks. |
| 53 | [Library files](2026-12-14-toft-rebuild/53-library-files.md) | 51 | Files kept in the `library` scope as their own artifacts; screen 12. |
| 54 | [The knowledge graph](2026-12-14-toft-rebuild/54-the-knowledge-graph.md) | 14, 51, 111 | Screen 13: documents as circles and other artifacts as squares, with filters. |
| 55 | [The daily log](2026-12-14-toft-rebuild/55-the-daily-log.md) | 51, 111 | A log per day that offers to carry over open items from the most recent one; screen 11. |
| 56 | [Mockups: tasks, schedule, initiatives, templates, review queue](2026-12-14-toft-rebuild/56-mockups-tasks-schedule-initiatives-templates-review-queue.md) **(owner)** | none | Approved clickable mockups for screens 6, 7, 8, 14 and 15. |
| 57 | [Tasks](2026-12-14-toft-rebuild/57-tasks.md) | 13, 46, 56 | The `work` plugin's tasks (status, due date, links) from the CLI and screen 6: board, list and task page. |
| 58 | [The editor's full QoL](2026-12-14-toft-rebuild/58-the-editors-full-qol.md) | 51, 52, 54, 57, 111, 113, 119 | Live preview and the rest of the design's "The editor". |
| 59 | [Quick capture and the inbox](2026-12-14-toft-rebuild/59-quick-capture-and-the-inbox.md) | 51, 53, 57, 113, 114, 118, 136 | Ctrl+Shift+Space and `toft capture` save a note, idea, link, task or file unsorted (global saves to personal); screen 2 sorts one or many at once, with Undo. |
| 60 | [Today](2026-12-14-toft-rebuild/60-today.md) | 55, 57, 59, 118, 129, 130 | Screen 1: tasks due or carried over, today's daily log, running jobs and recent failures. |
| 61 | [Templates and the Review queue](2026-12-14-toft-rebuild/61-templates-and-the-review-queue.md) | 52, 56, 59, 114 | Screen 14 edits document templates; screen 15 lists unsorted items, documents with open questions and items not looked at for a while. |

## Phase 3: planning

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 62 | [The design space](2026-12-14-toft-rebuild/62-the-design-space.md) | 51, 111 | Designs from templates with their sections, live Mermaid diagrams, a baseline version and a review checklist; screens 16, 17 and 18. |
| 63 | [Stages and starting a project from a design](2026-12-14-toft-rebuild/63-stages-and-starting-a-project-from-a-design.md) | 39, 57, 62 | Stage moves only warn ("Move anyway"); "Start a project" makes a project of the right kind linked by `implements`, moves the design to building, turns open questions into tasks and names the project in kebab case; `storage.context` writes the context package. |
| 64 | [Initiatives](2026-12-14-toft-rebuild/64-initiatives.md) | 57 | Initiatives in `work` grouping tasks, designs and projects; screen 8. |
| 65 | [The schedule](2026-12-14-toft-rebuild/65-the-schedule.md) | 56, 60 | The `schedule` plugin: entries with repeats and `.ics` import; screen 7; Today shows today's schedule. |
| 66 | [The weekly review](2026-12-14-toft-rebuild/66-the-weekly-review.md) | 64, 65, 136 | Screen 5; it can be finished only once every open item is planned or dropped. |

## Phase 4: the remaining plugins

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 67 | [Mockups: lakes, queries, pipelines, tools](2026-12-14-toft-rebuild/67-mockups-lakes-queries-pipelines-tools.md) **(owner)** | none | Approved clickable mockups for screens 19, 21, 22 and 26. |
| 68 | [Re-run and presets](2026-12-14-toft-rebuild/68-re-run-and-presets.md) | 46 | `runs.rerun`, and presets saved from a run's params (`runs.preset_save`, `preset_run`, artifact type `preset`), from the CLI and screen 28. |
| 69 | [The Lakes screen](2026-12-14-toft-rebuild/69-the-lakes-screen.md) | 34, 46, 67 | Screen 19: lakes and the table page (schema, stats, notes, contract, history). |
| 70 | [db: engines, connector schema, probe, list, show](2026-12-14-toft-rebuild/70-db-engines-connector-schema-probe-list-show.md) | 19, 21, 23, 27 | debox plan Task 25. |
| 71 | [db: `fetch_*` and `download`](2026-12-14-toft-rebuild/71-db-fetch-and-download.md) | 31, 70 | debox plan Task 26. |
| 72 | [The query plugin](2026-12-14-toft-rebuild/72-the-query-plugin.md) | 71 | debox plan Task 27. |
| 100 | [The Queries screen](2026-12-14-toft-rebuild/100-the-queries-screen.md) | 46, 67, 72 | Screen 21: library, editor and results grid. |
| 73 | [The lookups plugin](2026-12-14-toft-rebuild/73-the-lookups-plugin.md) | 23, 27 | debox plan Task 28. |
| 74 | [The httpapi plugin](2026-12-14-toft-rebuild/74-the-httpapi-plugin.md) | 19, 21, 23, 27, 31, 35, 73 | debox plan Task 29. |
| 75 | [The transfer plugin](2026-12-14-toft-rebuild/75-the-transfer-plugin.md) | 19, 21, 23, 27, 35 | debox plan Task 30. |
| 76 | [The mail plugin](2026-12-14-toft-rebuild/76-the-mail-plugin.md) | 19, 21, 23, 27, 35 | debox plan Task 31. |
| 77 | [The kit interface in the toolkit](2026-12-14-toft-rebuild/77-the-kit-interface-in-the-toolkit.md) | 40, 44 | debox plan Task 32. |
| 78 | [The toolkit plugin](2026-12-14-toft-rebuild/78-the-toolkit-plugin.md) | 77 | debox plan Task 33. |
| 101 | [The Tools screen](2026-12-14-toft-rebuild/101-the-tools-screen.md) | 46, 67, 68, 78 | Screen 26: every operation and kit with a run form and presets. |
| 79 | [The backup plugin](2026-12-14-toft-rebuild/79-the-backup-plugin.md) | 49 | debox plan Task 35, with backups on screen 33. |
| 80 | [Pipeline: plugin and expression DSL](2026-12-14-toft-rebuild/80-pipeline-plugin-and-expression-dsl.md) | 33 | debox plan Task 36. |
| 81 | [Pipeline: document model and op registry](2026-12-14-toft-rebuild/81-pipeline-document-model-and-op-registry.md) | 80 | debox plan Task 37. |
| 82 | [Pipeline: the catalog](2026-12-14-toft-rebuild/82-pipeline-the-catalog.md) | 13, 81 | debox plan Task 38, with documents and revisions as catalog rows and no folder. |
| 83 | [Pipeline: the runner](2026-12-14-toft-rebuild/83-pipeline-the-runner.md) | 82 | debox plan Task 39: step files in the temp scope, dry run on 1,000 rows, a failed run keeps nothing, and the run stays in main when every step can. |
| 84 | [Pipeline: builder API and direct functions](2026-12-14-toft-rebuild/84-pipeline-builder-api-and-direct-functions.md) | 83 | debox plan Task 40. |
| 85 | [Pipeline: handlers, run plan and CLI](2026-12-14-toft-rebuild/85-pipeline-handlers-run-plan-and-cli.md) | 28, 73, 84 | debox plan Task 41. |
| 102 | [The Pipelines screen](2026-12-14-toft-rebuild/102-the-pipelines-screen.md) | 46, 67, 85 | Screen 22: list, step diagram and runs per step. |
| 86 | [Pipeline: core steps](2026-12-14-toft-rebuild/86-pipeline-core-steps.md) | 84 | debox plan Task 42: the steps that reshape rows. |
| 103 | [Pipeline: sources](2026-12-14-toft-rebuild/103-pipeline-sources.md) | 36, 71, 72, 74, 85 | debox plan Task 42: database, API and file sources, with saved queries pinned. |
| 87 | [Pipeline: `merge` writes](2026-12-14-toft-rebuild/87-pipeline-merge-writes.md) | 83 | debox plan Task 44. |
| 88 | [Pipeline: shape and analytics](2026-12-14-toft-rebuild/88-pipeline-shape-and-analytics.md) | 86 | debox plan Task 45. |
| 89 | [Pipeline: slices and variables](2026-12-14-toft-rebuild/89-pipeline-slices-and-variables.md) | 85, 86, 103 | debox plan Task 46. |
| 90 | [Pipeline: JSON steps](2026-12-14-toft-rebuild/90-pipeline-json-steps.md) | 86 | debox plan Task 47. |
| 91 | [Pipeline: XML steps](2026-12-14-toft-rebuild/91-pipeline-xml-steps.md) | 86 | debox plan Task 48. |
| 92 | [Pipeline: its own runtime, as one job](2026-12-14-toft-rebuild/92-pipeline-its-own-runtime-as-one-job.md) | 28, 30, 85, 103 | debox plan Task 49: a pipeline with a step main can't run goes to its own runtime as one job. |

## Phase 5: safety and global

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 93 | [Mockups: vault, promote, tenants and settings, global](2026-12-14-toft-rebuild/93-mockups-vault-promote-tenants-and-settings-global.md) **(owner)** | none | Approved clickable mockups for screens 30, 31, 32 and 34. |
| 94 | [Tenant settings and the Tenants screen](2026-12-14-toft-rebuild/94-tenant-settings-and-the-tenants-screen.md) | 46, 93 | Tenant settings as catalog records (`toft tenant settings`), the promote word list among them; screen 32. |
| 95 | [Promote](2026-12-14-toft-rebuild/95-promote.md) | 13, 37, 51, 68, 72, 82, 94 | The `tenants` module's gateway; promote scans for the word list, credentials, emails, IPs and hostnames, lists findings in a dry run and copies to personal only with `confirm=True`, leaving no tenant trace; screen 31. |
| 96 | [The global view](2026-12-14-toft-rebuild/96-the-global-view.md) | 65, 95, 134 | Screen 34: each level's facts (created, last active, status, storage, counts) and trends, and the global schedule showing tenants as busy only. |
| 97 | [The vault screen and copy without showing](2026-12-14-toft-rebuild/97-the-vault-screen-and-copy-without-showing.md) | 19, 46, 93 | `vault.copy` copies a secret kept out of clipboard history, cleared after 30 s and logged by name; screen 30 never shows a value. |
| 98 | [Use here: personal items in a tenant](2026-12-14-toft-rebuild/98-use-here-personal-items-in-a-tenant.md) | 51, 68, 72, 78, 85, 100, 101, 102 | A personal query, pipeline, preset, template or kit is copied into the tenant ("Use here"), linked `derived_from` the original; the tenant's runs then use the copy only. |

## Faults found in what is built

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 104 | [A collected job's files reach their scope](2026-12-14-toft-rebuild/104-a-collected-jobs-files-reach-their-scope.md) | 30 | A download whose kernel is killed still lands: the session that finishes the job takes over its temp scope. |
| 105 | [A query download's name and format agree](2026-12-14-toft-rebuild/105-a-query-downloads-name-and-format-agree.md) | 71 | `--to-name orders.csv` never gets a Parquet file: refused, as `files.write` refuses it. |
| 106 | [A new catalog opened by several processes at once](2026-12-14-toft-rebuild/106-a-new-catalog-opened-by-several-at-once.md) | none | Processes that make the same new catalog at once don't wait for each other, however slow the disk is, and a killed one leaves nothing half-made. First saves of a pipeline can still end `CATALOG_BUSY` there: 107. |
| 107 | [No other operation runs under a catalog's lock](2026-12-14-toft-rebuild/107-no-other-operation-runs-under-a-catalogs-lock.md) | 83 | Several first saves of a pipeline or a query at once all succeed on a slow disk: a save registers its artifact before it takes its catalog's lock, and an operation called under one is refused. |
| 108 | [The pipeline plugin takes its names from `toft.dispatch.named`](2026-12-14-toft-rebuild/108-the-pipeline-plugin-takes-its-names-from-dispatch.md) | 83 | How a saved thing is found by its name, at both levels, is written once, for queries and pipelines; so is the number a new revision takes. |
| 109 | [A fetch of a table by name says that its files are gone](2026-12-14-toft-rebuild/109-a-fetch-by-table-name-says-which-file-is-missing.md) | 87 | `dataset.fetch_all` and its two siblings answer `TABLE_UNREADABLE` for a table whose data file was removed, not "a bug in toft". |
| 110 | [A kill while a job starts leaves nothing behind](2026-12-14-toft-rebuild/110-a-kill-while-a-job-starts-leaves-nothing-behind.md) | 104 | No worker stays suspended on the machine, and no temp scope stays taken, when main is killed in the moment it starts one. |
| 143 | [Restore without the passphrase](2026-12-14-toft-rebuild/143-restore-without-the-passphrase.md) | 79 | A lost passphrase costs the logins' passwords and keys, not the way back: `toft backup restore NAME --without-secrets`. |

## From the screen review

The review of 2026-12-25 gave 67 points, and the owner took them all. The decisions are in the design, "One set of keys"
and "What the screen review settled". The other points are criteria of 48, 58 to 61, 63, 65 and 66.

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 112 | [Mockups: what the screen review adds](2026-12-14-toft-rebuild/112-mockups-what-the-screen-review-adds.md) **(owner)** | none | Approved mockups for the Scratch page, the sheet of keys, the narrow menu, the trash, the capture window, New pipeline, Start here and the dark look. |
| 113 | [One set of keys, and F1 shows them](2026-12-14-toft-rebuild/113-one-set-of-keys-and-f1-shows-them.md) | 48, 50, 63, 97, 98, 112 | The design's table of keys on every screen, held by a test; F1 or ? lists the keys of the page. |
| 114 | [Walk every list by keyboard](2026-12-14-toft-rebuild/114-walk-every-list-by-keyboard.md) | 113 | Down from the filter into the rows, arrows, Enter, Ctrl+Enter, Alt+Enter and back to the same row, on every list. |
| 115 | [Go to a screen by keyboard, and open the thing itself](2026-12-14-toft-rebuild/115-go-to-a-screen-by-keyboard-and-open-the-thing-itself.md) | 113 | G and a letter, screens first in Ctrl+K, and queries, presets and scopes opened on their own page. |
| 116 | [Ctrl+K looks into SQL, tasks and columns, and does things](2026-12-14-toft-rebuild/116-ctrl-k-looks-into-sql-tasks-and-columns-and-does-things.md) | 115, 117 | Ctrl+K finds SQL, descriptions and columns, and starts New task, New note and the acts of this page. |
| 117 | [One rule for finding words, with or without marks](2026-12-14-toft-rebuild/117-one-rule-for-finding-words-with-or-without-marks.md) | 63, 98 | Vietnamese typed without marks finds the text with them, in every search and filter; indexes rebuilt once. |
| 118 | [Undo for an hour, and a job that ended says so](2026-12-14-toft-rebuild/118-undo-for-an-hour-and-a-job-that-ended-says-so.md) | none | Undo for the last ten changes within the hour, and notices when a job ended or failed, on any page. |
| 119 | [Nothing typed is lost: tasks, Ctrl+S and the console's address](2026-12-14-toft-rebuild/119-nothing-typed-is-lost-tasks-ctrl-s-and-the-consoles-address.md) | 48 | Drafts for a task's text, Ctrl+S that leaves the cursor, and one address for the console at every start. |
| 120 | [Queries keep what was typed](2026-12-14-toft-rebuild/120-queries-keep-what-was-typed.md) | none | SQL drafts on the server, and the profile and values of a query remembered. |
| 121 | [The SQL box: its keys, and the line that is wrong](2026-12-14-toft-rebuild/121-the-sql-box-its-keys-and-the-line-that-is-wrong.md) | none | Comment, indent, brackets, run the statement at the cursor; errors with line and word, marked in the box. |
| 122 | [Rows: pick, copy, save, find and sort](2026-12-14-toft-rebuild/122-rows-pick-copy-save-find-and-sort.md) | none | Pick and copy cells for Excel, save all rows, find and sort in what came. |
| 123 | [The Scratch page](2026-12-14-toft-rebuild/123-the-scratch-page.md) | 112, 120, 121 | SQL that runs without being saved, one page a level, reading only. |
| 124 | [SQL over lake tables in the console](2026-12-14-toft-rebuild/124-sql-over-lake-tables-in-the-console.md) | 123 | Lake tables as a choice on the Scratch page, Query it on a table, and the rows of an older version. |
| 125 | [Names as you type: SQL words, lake tables, the last columns](2026-12-14-toft-rebuild/125-names-as-you-type-sql-words-lake-tables-the-last-columns.md) | 124 | Ctrl+Space offers SQL words, lake tables, their columns and the last result's. |
| 126 | [Names as you type: the tables and columns of a profile](2026-12-14-toft-rebuild/126-names-as-you-type-the-tables-and-columns-of-a-profile.md) | 125 | Table and column names of a profile, loaded on request, kept in the tenant. |
| 127 | [Runs: change one value, find an error, search a log](2026-12-14-toft-rebuild/127-runs-change-one-value-find-an-error-search-a-log.md) | none | Change and run again, runs found by their error, a find field in logs, and hints that point at the page. |
| 128 | [Dates as words: @today, @yesterday, @month](2026-12-14-toft-rebuild/128-dates-as-words-today-yesterday-month.md) | 88, 108 | Date words in variables, presets and typed dates; a re-run keeps the day it had. |
| 129 | [What reads a table, and which pipelines are behind](2026-12-14-toft-rebuild/129-what-reads-a-table-and-which-pipelines-are-behind.md) | 108 | Pipelines that read a table are named there, and one whose inputs are newer says so. |
| 130 | [Doctor warns of old backups, and the trash can be looked into](2026-12-14-toft-rebuild/130-doctor-warns-of-old-backups-and-the-trash-can-be-looked-into.md) | 112 | Warnings for old backups and for backups on the same disk; the trash as a list with Restore. |
| 131 | [Colours by name, one form for times, dots for runs only](2026-12-14-toft-rebuild/131-colours-by-name-one-form-for-times-dots-for-runs-only.md) | 48, 50, 63, 97, 98 | Named colours held by a test, one form for times, and dots that mean the state of a run. |
| 132 | [The dark look](2026-12-14-toft-rebuild/132-the-dark-look.md) | 112, 131 | A dark look that follows the computer, with a switch, JupyterLab included. |
| 133 | [A narrow window: the menu as a drawer, heads that stay](2026-12-14-toft-rebuild/133-a-narrow-window-the-menu-as-a-drawer-heads-that-stay.md) | 112 | The menu as a drawer under 1,000 px, and table heads and filters that stay in sight. |
| 134 | [Tenants told apart at a glance](2026-12-14-toft-rebuild/134-tenants-told-apart-at-a-glance.md) | none | A colour and a lasting number for each tenant; archived ones under More. |
| 135 | [Screens open as they were left](2026-12-14-toft-rebuild/135-screens-open-as-they-were-left.md) | 114 | Filters, sort and view remembered by screen and level, and Alt+1 to 9 back to the level's last page. |
| 136 | [Tasks: words at a line's end, and many at once](2026-12-14-toft-rebuild/136-tasks-words-at-a-lines-end-and-many-at-once.md) | none | A day, a priority and tags read from a line's end, and one change for many tasks. |
| 137 | [Linking in documents](2026-12-14-toft-rebuild/137-linking-in-documents.md) | 58 | `[[` suggestions, backlinks with their sentence, unlinked mentions, previews, broken links and the local graph. |
| 138 | [Finding in documents and moving around](2026-12-14-toft-rebuild/138-finding-in-documents-and-moving-around.md) | 58, 113, 117 | Hits open at the words, Ctrl+F in the text, pins, saved views, the month of the log, nested tags and bulk acts. |
| 139 | [What a document can do: fill-ins, tasks, a runbook's Run](2026-12-14-toft-rebuild/139-what-a-document-can-do-fill-ins-tasks-a-runbooks-run.md) | 58 | Fill-ins, missing sections, a task from a line, printing, and a preset that runs from a runbook. |
| 140 | [Capture from any program](2026-12-14-toft-rebuild/140-capture-from-any-program.md) | 59, 112 | A small capture window on a key of the owner's choice, without the console. |
| 141 | [New pipeline, from a form to a notebook](2026-12-14-toft-rebuild/141-new-pipeline-from-a-form-to-a-notebook.md) | 48, 88, 112 | A form that writes the notebook of a new pipeline and opens it. |
| 142 | [Start here, on an empty level](2026-12-14-toft-rebuild/142-start-here-on-an-empty-level.md) | 60, 112 | A card on an empty level's Today that leads through profile, lake, personal's things and the first backup. |

## Finish

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 99 | [Docs, measurement, QoL sweep, final review](2026-12-14-toft-rebuild/99-docs-measurement-qol-sweep-final-review.md) | every other ticket | debox plan Task 50, for the whole of toft. |

## Not in this plan

Sources and Dictionaries (screens 20 and 23) are the design's later phase and get their own
plan.
