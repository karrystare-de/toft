# toft rebuild: tickets (draft for review)

Design: `docs/superpowers/specs/2026-12-13-toft-design.md`. toft starts with no code; these
tickets build all of it, in the phases of the design's "Build order".

- **Slices.** Each ticket is a thin slice through every layer it touches (catalog, handler,
  CLI, console screen, tests, README), small enough for one fresh session.
- **Blocked by** lists the tickets that must land first. A ticket whose blockers are all done
  can start; several can run at once.
- **debox Task N** names the debox plan task whose code and tests the ticket ports, changed
  to toft's names and to this design (see AGENTS.md, "debox is the reference").
- **(owner)** marks a ticket that needs the owner in the loop (mockup review). Every other
  ticket can be done by an agent.
- Each ticket's own file (or issue) adds its acceptance criteria when the breakdown is
  approved.

## Phase 1: foundation

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 01 | Repository skeleton and checks | none | A uv workspace on Python 3.12 with ruff, pytest (xdist, markers, a temporary `TOFT_HOME` per test), CI on Linux and Windows with a plain-git SHA-256 checkout, and `toft --version`. |
| 02 | Errors, params and configs | 01 | `HandlerError` with hints and close-name suggestions, typed keyword-only params (`INVALID_PARAMS`), frozen configs, ids, names, sizes and ages. |
| 03 | The Dispatcher and the handler lifecycle | 02 | Handlers with `on_init`, `on_handle` and `on_shutdown`, safety tiers, `runs_in`, child dispatch and the module registry (`MANAGING`, `MODULES`, `FIRST_PARTY`); the echo test plugin. |
| 04 | Architecture checker, affected tests and plugin READMEs | 03 | The import boundary and driver rule are enforced in CI; `affected_tests.py` picks the tests a change can affect; plugin READMEs are generated and checked. |
| 05 | Contracts and catalogs | 02 | Versioned contracts (unknown fields ignored, other versions refused) and the SQLite catalog helper (private file modes, atomic writes). |
| 06 | Tenants and the personal level | 03, 05 | `toft tenant create/list/show/archive` with name rules; `personal` is reserved, made with the first tenant and never archived; the default tenant ignores personal. |
| 07 | Sessions | 06 | `toft.init()`, `use()`, `current()` and `with toft.init() as s:`; a token per session, recorded by the `sessions` module; the tenant is fixed after the first call (`TENANT_LOCKED`); a tenant reads personal read-only (`PERSONAL_READ_ONLY`), and a personal session reads no tenant. |
| 08 | The CLI and the Python facade | 07 | The `toft` command over the Dispatcher: `--json`, prompts for missing params, shell completion, `@last`; a facade with real signatures, `_repr_html_` and `to_arrow()`. |
| 09 | Runs and their logs | 08 | Every dispatch is a recorded run carrying its session; each run keeps a log (1 MiB, the end kept, pruned after 30 days); `toft runs list/show/log` and `@last-run`. |
| 10 | Scopes and scoped paths | 08 | Scope kinds, create, list, show, move and trash; `ScopedPath` and `OutsidePath`; resolving refuses `..`, a drive or root, a link out and another tenant (`PATH_OUTSIDE_SCOPE`); no scope inside another (`SCOPE_NESTED`); the checker enforces scoped paths. |
| 11 | Files in scopes | 10 | `storage.write_file` from staged files with `if_exists`, reads, `copy_in` (move when asked, the size prompt), restore and `gc` (debox Tasks 12 and 22). |
| 12 | Temp scopes, the sweep and Doctor | 09, 10 | Temp scopes owned by storage, swept when a session opens and closes; `storage.doctor` and `toft doctor` (debox Task 11). |
| 13 | Artifacts | 09, 10 | The artifacts catalog: ids, types, names, `made_in`, stage, unsorted, tags, the full list of link types with `run:` and `personal:` targets, saved views, rename, archive and supersede, and broken links in Doctor. |
| 14 | Artifact search and the graph operation | 13 | Ranked full-text search with snippets and filters; `artifacts.graph` returns a level's nodes and links. |
| 15 | The vault | 10 | A vault per tenant on the keyring: connector configs, profiles and environments, planner answers, export and import, approving secrets (debox Task 17). |
| 16 | Notebooks | 07, 10 | `notebook.start` runs JupyterLab rooted at the notebooks scope with terminals off; `notebook.open` opens the same notebooks in VS Code; Doctor reports drift in main's packages. |
| 17 | Ticket and result contracts | 05 | `Ticket` and `RuntimeResult` (debox Task 3). |
| 18 | The planner | 03, 17 | The `plan()` hook and the planner (debox Task 4). |
| 19 | Grants, stand-ins, effects and the inline executor | 09, 18 | debox Task 5. |
| 20 | Fetch verbs and cursors | 19 | debox Task 6. |
| 21 | File sources and targets | 10, 19 | `FileSource`, `FileTarget`, format options and the planner's file helpers, on scoped paths (debox Task 7). |
| 22 | The worker | 19 | `python -m toft.worker` runs one call over its channel (debox Task 8). |
| 23 | Worker cursors | 20, 22 | debox Task 9. |
| 24 | Runtime and store scopes | 10 | The `runtime`, `store` and `temp` kinds, kept apart from projects; `runtimes/` is a plain folder, not a scope (debox Task 10). |
| 25 | Environment operations | 24 | `env_add`, `env_remove`, `env_sync`, `env_reset`, `env_doctor`, `env_status`, `env_download` and `env_test` (debox Task 13). |
| 26 | The runtimes module | 25 | Catalog, config, plugin catalog and runtimes made by hand (debox Task 14). |
| 27 | Selection, auto install, expiry, locks and the runtime executor | 22, 26 | debox Task 15. |
| 28 | Runtime maintenance, explain and Doctor | 27 | `runtimes doctor NAME`, `reset`, `download`, `remove`, explain and the end-to-end test (debox Task 16). |
| 29 | Session resume and expiry | 07, 12 | `toft.init(token)` and `toft.init("@last")` finish the old session and carry its tenant and runtime choice over; 12-hour idle expiry; Doctor finishes expired sessions. |
| 30 | Jobs outlive their kernel | 27, 29 | A job keeps running when its notebook restarts: its grants (no secrets) are stored, its output goes to its run log, its result lands in its temp space and the resuming session applies its effects once; cleanup spares running jobs; `runs.cancel` stops a job from any session. |
| 31 | Lake tables, read and written in main | 21, 27 | Lake tables whose reads and writes run in main (ADR 0004) and as runtime children inside a job (debox Task 18). |
| 32 | SQL over lake tables | 31 | The statement check runs where the read runs (debox Task 19). |
| 33 | Rules, stats, check and reconcile | 31 | The core DSL and rule engine, `dataset.stats`, `check` and `reconcile` (debox Task 20). |
| 34 | Notes, contracts and the dataset doctor | 33 | debox Task 21. |
| 35 | Reading files into Arrow | 21, 27 | The files plugin's reads (debox Task 23). |
| 36 | Showing, writing and packing files | 35 | `files.show`, `write` (Parquet, CSV, JSON and JSON Lines, XML, Excel), `pack` and `unpack` (debox Task 24). |
| 37 | The connected project template | 10 | A new project of any kind opens in VS Code ready to work: editable install, dev tools, `tests/` wired to pytest, `.vscode` settings, launch, tasks and extensions, notebooks and data folders, agent and project docs; lint, format and tests pass on day one. |
| 38 | `storage.uv` and package operations | 37 | `storage.uv` refuses what could reach outside the project (`UV_COMMAND_REFUSED`); add, remove, upgrade, outdated, sync, lock and the Python pin. |
| 39 | Project lifecycle operations | 15, 38 | Reset, build, status, a free command (S2), open in VS Code, and a debug run VS Code attaches to with the project's approved secrets; Doctor reports missing template parts. |
| 40 | The toolkit project | 01 | `toft-kit`: the template, the shared blocks and their sync, the README generator, the test harness and its CI. |
| 41 | Port the database tools | 40 | debox's database tools (oracle, postgres, mssql, snowflake and the rest), each with its tests. |
| 42 | Port the other tools | 40 | debox's storage, file, transfer, messaging, mail and HTTP tools, each with its tests. |
| 43 | Port the utilities, first half | 40 | The first half of debox's utilities, alphabetically, each with its tests. |
| 44 | Port the utilities, second half | 40 | The second half. |

## Phase 2: the daily hub

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 45 | Mockups: runs, artifacts, storage, projects, runtimes, notebooks **(owner)** | none | Approved clickable mockups for screens 24, 25, 27, 28, 29 and 33. |
| 46 | The console, with Runs and jobs | 30, 45 | `toft console` (and `run.sh` / `run.bat`) opens the console on 127.0.0.1 with a per-start token and Host and Origin validation; one session per level, the level switcher, no recorded page views; screen 28: live and past runs with logs, cancel, and open sessions. |
| 47 | Search and commands, and the Artifacts screen | 14, 46 | Ctrl+K finds any artifact or operation and runs commands; screen 29 with a generic artifact page. |
| 48 | Notebooks in the console | 16, 46 | Screen 25: JupyterLab inside the console with the jobs sidebar. |
| 49 | The Storage and Doctor screen | 12, 46 | Screen 33: browse scopes and their files, storage usage and Doctor's findings. |
| 50 | The Projects and Runtimes screens | 28, 39, 46 | Screens 24 and 27: projects with status and their operations, runtimes with doctor and reset. |
| 51 | Documents | 13, 46 | The `docs` plugin: documents of each kind from templates, autosaved drafts, a version on pause or close and named versions, diffs, 30-day trash and archive; screens 9 and 10 with a CodeMirror 6 editor. |
| 52 | Document search and mentions | 47, 51 | Full-text search over document text inside Ctrl+K; `[[ ]]` mentions (with `personal:` names) become `mentions` links, with backlinks. |
| 53 | The editor's full QoL | 51 | Live preview and the rest of the design's "The editor". |
| 54 | Library files | 51 | Files kept in the `library` scope as their own artifacts; screen 12. |
| 55 | The knowledge graph | 14, 51 | Screen 13: documents as circles and other artifacts as squares, with filters. |
| 56 | The daily log | 51 | A log per day that offers to carry over open items from the most recent one; screen 11. |
| 57 | Mockups: tasks, schedule, initiatives, templates, review queue **(owner)** | none | Approved clickable mockups for screens 6, 7, 8, 14 and 15. |
| 58 | Tasks | 13, 46, 57 | The `work` plugin's tasks (status, due date, links) from the CLI and screen 6: board, list and task page. |
| 59 | Quick capture and the inbox | 51, 54, 58 | Ctrl+Shift+Space and `toft capture` save a note, idea, link, task or file unsorted (global saves to personal); screen 2 sorts one or many at once, with Undo. |
| 60 | Today | 56, 58, 59 | Screen 1: tasks due or carried over, today's daily log, running jobs and recent failures. |
| 61 | Templates and the Review queue | 52, 57, 59 | Screen 14 edits document templates; screen 15 lists unsorted items, documents with open questions and items not looked at for a while. |

## Phase 3: planning

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 62 | The design space | 51 | Designs from templates with their sections, live Mermaid diagrams, a baseline version and a review checklist; screens 16, 17 and 18. |
| 63 | Stages and starting a project from a design | 39, 58, 62 | Stage moves only warn ("Move anyway"); "Start a project" makes a project of the right kind linked by `implements`, moves the design to building, turns open questions into tasks and names the project in kebab case; `storage.context` writes the context package. |
| 64 | Initiatives | 58 | Initiatives in `work` grouping tasks, designs and projects; screen 8. |
| 65 | The schedule | 57, 60 | The `schedule` plugin: entries with repeats and `.ics` import; screen 7; Today shows today's schedule. |
| 66 | The weekly review | 64, 65 | Screen 5; it can be finished only once every open item is planned or dropped. |

## Phase 4: the remaining plugins

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 67 | Mockups: lakes, queries, pipelines, tools **(owner)** | none | Approved clickable mockups for screens 19, 21, 22 and 26. |
| 68 | Re-run and presets | 46 | `runs.rerun`, and presets saved from a run's params (`runs.preset_save`, `preset_run`, artifact type `preset`), from the CLI and screen 28. |
| 69 | The Lakes screen | 34, 46, 67 | Screen 19: lakes and the table page (schema, stats, notes, contract, history). |
| 70 | db: engines, connector schema, probe, list, show | 15, 27 | debox plan Task 25. |
| 71 | db: `fetch_*` and `download` | 70 | debox plan Task 26. |
| 72 | The query plugin and the Queries screen | 67, 71 | debox plan Task 27, plus screen 21: library, editor and results grid. |
| 73 | The lookups plugin | 27 | debox plan Task 28. |
| 74 | The httpapi plugin | 15, 27 | debox plan Task 29. |
| 75 | The transfer plugin | 15, 27 | debox plan Task 30. |
| 76 | The mail plugin | 15, 27 | debox plan Task 31. |
| 77 | The kit interface in the toolkit | 40 | debox plan Task 32. |
| 78 | The toolkit plugin and the Tools screen | 67, 68, 77 | debox plan Task 33, plus screen 26: every operation and kit with a run form and presets. |
| 79 | The backup plugin | 49 | debox plan Task 35, with backups on screen 33. |
| 80 | Pipeline: plugin and expression DSL | 33 | debox plan Task 36. |
| 81 | Pipeline: document model and op registry | 80 | debox plan Task 37. |
| 82 | Pipeline: the catalog | 81 | debox plan Task 38, with documents and revisions as catalog rows and no folder. |
| 83 | Pipeline: the runner | 82 | debox plan Task 39: step files in the temp scope, dry run on 1,000 rows, a failed run keeps nothing, and the run stays in main when every step can. |
| 84 | Pipeline: builder API and direct functions | 83 | debox plan Task 40. |
| 85 | Pipeline: handlers, run plan, CLI and the Pipelines screen | 67, 84 | debox plan Task 41, plus screen 22: list, step diagram and runs per step. |
| 86 | Pipeline: core steps and sources | 36, 71, 85 | debox plan Task 42. |
| 87 | Pipeline: `merge` writes | 86 | debox plan Task 44. |
| 88 | Pipeline: shape and analytics | 86 | debox plan Task 45. |
| 89 | Pipeline: slices and variables | 86 | debox plan Task 46. |
| 90 | Pipeline: JSON steps | 86 | debox plan Task 47. |
| 91 | Pipeline: XML steps | 86 | debox plan Task 48. |
| 92 | Pipeline: its own runtime, as one job | 30, 86 | debox plan Task 49: a pipeline with a step main can't run goes to its own runtime as one job. |

## Phase 5: safety and global

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 93 | Mockups: vault, promote, tenants and settings, global **(owner)** | none | Approved clickable mockups for screens 30, 31, 32 and 34. |
| 94 | Tenant settings and the Tenants screen | 46, 93 | Tenant settings as catalog records (`toft tenant settings`), the promote word list among them; screen 32. |
| 95 | Promote | 13, 94 | The `tenants` module's gateway; promote scans for the word list, credentials, emails, IPs and hostnames, lists findings in a dry run and copies to personal only with `confirm=True`, leaving no tenant trace; screen 31. |
| 96 | The global view | 65, 95 | Screen 34: each level's facts (created, last active, status, storage, counts) and trends, and the global schedule showing tenants as busy only. |
| 97 | The vault screen and copy without showing | 15, 46, 93 | `vault.copy` copies a secret kept out of clipboard history, cleared after 30 s and logged by name; screen 30 never shows a value. |

## Finish

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 98 | Docs, measurement, QoL sweep, final review | every other ticket | debox plan Task 50, for the whole of toft. |

## Not in this plan

Sources and Dictionaries (screens 20 and 23) are the design's later phase and get their own
plan.
