# toft design

Status: approved by the owner on 2026-12-14. It was written from the design interview of
2026-12-13 and 2026-12-14, held on debox (https://github.com/karrystare-de/debox), the
earlier implementation of the same goal. toft rebuilds it under a new name, in a new
repository, from this design.

**Built (2026-12-29).** All of it is built but two things: the later phase, which is the Sources
catalog and Dictionaries, and the interface of 174 of the 183 kits. The final review (ticket 99) goes
on. "Left to the builder" says how each open point was settled, and "Later" has everything that is
not built, in one list.

- **Words.** `GLOSSARY.md` defines the domain language (artifact, level, session, stage, ...).
  "Words used here" adds the technical words this design uses.
- **Hard-to-reverse choices** are recorded in `docs/adr/`: 0001 local runtimes before Docker,
  0002 the owner's work stays local, 0003 documents in a central store, 0004 dataset runs in
  main too, 0005 projects are worked on in VS Code, 0006 files writes Excel in main.
- **Build.** The plan in `docs/superpowers/plans/` builds everything, in the phases of "Build
  order".
- **debox is the reference.** "What was built", "changes what was built", "Settled when it was
  built (Task N)" and "Task N" refer to debox and its plan, and `git show <commit>:<path>`
  runs in a clone of the debox repository. debox's `main` at
  `1291f13b7c0487ae4b24597092f3f1d70eb72aadd3431fd684f797945cc33ffc`
  holds everything debox built.

This design says what to build and AGENTS.md says how to work. Where they disagree, ask the
owner and fix the one that is wrong.

Decisions marked *(owner)* were made by the owner, and those marked *(call)* were made without
them. A "Settled when it was built (Task N)" section records what was decided while debox
built that task. It is binding, and it wins over the text it settles, except where this design
changes the behaviour on purpose; each such change says so.

## Contents

<!-- contents: begin (TOFT_WRITE_CONTENTS=1 uv run pytest tests/unit/test_design.py writes it) -->
- [Intent](#intent)
- [Words used here](#words-used-here)
- [Goals](#goals)
- [Non-goals](#non-goals)
- [Anti-goals](#anti-goals)
- [Constraints](#constraints)
- [How it is built](#how-it-is-built)
- [Layout](#layout)
  - [`TOFT_HOME`](#toft_home)
  - [The repository](#the-repository-call)
- [Core packages and contracts](#core-packages-and-contracts)
  - [`toft.core`](#toftcore)
  - [`toft.contracts`](#toftcontracts)
- [Handlers and the Dispatcher](#handlers-and-the-dispatcher)
  - [Handlers](#handlers)
  - [Modules: `ModuleSpec`](#modules-modulespec)
  - [The Dispatcher](#the-dispatcher)
  - [What runs where](#what-runs-where)
- [Import boundary](#import-boundary)
- [Levels](#levels-owner)
  - [Personal, tenant and global](#personal-tenant-and-global)
  - [Promote](#promote)
  - [The global view](#the-global-view)
- [Sessions, tenants and the CLI](#sessions-tenants-and-the-cli)
  - [Sessions](#sessions-owner)
  - [Tenants](#tenants)
  - [The CLI](#the-cli)
- [Storage](#storage)
  - [Scopes and the storage catalog](#scopes-and-the-storage-catalog)
  - [Operations](#operations)
  - [Module scopes](#module-scopes)
  - [Lakes](#lakes)
  - [Owner writes, classification and cross-catalog steps](#owner-writes-classification-and-cross-catalog-steps-calls-from-the-builder-check)
  - [`storage.write_file`](#storagewrite_file)
  - [`storage.write_files`](#storagewrite_files)
  - [`storage.write_staged`](#storagewrite_staged)
  - [Temp scopes](#temp-scopes-owner)
- [Where work runs](#where-work-runs)
  - [Project boundary strength](#project-boundary-strength-owner-personal-use-hygiene-level)
- [Artifacts (module `artifacts`)](#artifacts-module-artifacts)
- [Runs (module `runs`)](#runs-module-runs)
  - [Cleaning up run history](#cleaning-up-run-history-ticket-99)
- [Runtimes](#runtimes)
  - [Approaches considered (how a runtime gets what it needs)](#approaches-considered-how-a-runtime-gets-what-it-needs)
  - [Planning a call: features and the ticket](#planning-a-call-features-and-the-ticket)
  - [Choosing a runtime](#choosing-a-runtime)
  - [Runtime scopes and the package store](#runtime-scopes-and-the-package-store)
  - [Environment operations](#environment-operations)
  - [The worker: running one ticket](#the-worker-running-one-ticket)
  - [Child calls inside a runtime](#child-calls-inside-a-runtime)
  - [Results, effects and run history](#results-effects-and-run-history)
  - [Cursors (`fetch_many`)](#cursors-fetch_many)
  - [Single use, spelled out](#single-use-spelled-out)
  - [The `runtimes` module (main)](#the-runtimes-module-main)
- [Plugins and processors](#plugins-and-processors)
  - [Who does what](#who-does-what-owner)
  - [Rules every plugin follows](#rules-every-plugin-follows)
  - [The plugin catalog](#the-plugin-catalog)
  - [The plugins at a glance](#the-plugins-at-a-glance)
- [How data moves](#how-data-moves-owner)
  - [The flows](#the-flows)
  - [The fetch verbs work like a DB-API cursor](#the-fetch-verbs-work-like-a-db-api-cursor-owner)
  - [Files: scope, folder and name](#files-scope-folder-and-name)
  - [The download verb](#the-download-verb)
  - [Files from outside toft](#files-from-outside-toft-owner)
  - [Shortcuts: the flows, combined](#shortcuts-the-flows-combined-owner)
  - [Shared params and planning (no copies)](#shared-params-and-planning-no-copies-call)
- [Vault and connectors (module `vault`, main)](#vault-and-connectors-module-vault-main)
  - [Copy without showing](#copy-without-showing-owner)
- [Dataset (`toft-dataset`)](#dataset-toft-dataset)
  - [Config, catalog and lakes](#config-catalog-and-lakes)
  - [In main](#in-main)
  - [In a runtime](#in-a-runtime)
  - [Stats, check and reconcile](#stats-check-and-reconcile)
  - [Quality rules](#quality-rules)
  - [Contracts](#contracts)
  - [SQL](#sql)
  - [Settled when it was built (Task 18a)](#settled-when-it-was-built-task-18a)
  - [Settled when it was built (Task 18b)](#settled-when-it-was-built-task-18b)
  - [Settled when it was built (Task 19)](#settled-when-it-was-built-task-19)
  - [Settled when it was built (Task 20a)](#settled-when-it-was-built-task-20a)
  - [Settled when it was built (Task 20b)](#settled-when-it-was-built-task-20b)
  - [Settled when it was built (Task 20c)](#settled-when-it-was-built-task-20c)
  - [Settled when it was built (Task 21a)](#settled-when-it-was-built-task-21a)
  - [Settled when it was built (Task 21b)](#settled-when-it-was-built-task-21b)
- [Files and fetchers](#files-and-fetchers)
  - [files (`toft-files`)](#files-toft-files)
  - [db (`toft-db`)](#db-toft-db)
  - [query (`toft-query`)](#query-toft-query)
  - [lookups (`toft-lookups`)](#lookups-toft-lookups)
  - [httpapi (`toft-httpapi`)](#httpapi-toft-httpapi)
  - [transfer (`toft-transfer`)](#transfer-toft-transfer)
  - [mail (`toft-mail`)](#mail-toft-mail)
- [Toolkit and kits](#toolkit-and-kits-owner)
  - [What stays](#what-stays)
  - [What each kit adds: an importable interface, like a module](#what-each-kit-adds-an-importable-interface-like-a-module-owner)
  - [How toft runs a kit](#how-toft-runs-a-kit-call-on-the-details)
  - [The main notebook's kits](#the-main-notebooks-kits-owner)
  - [Special file handling is a kit](#special-file-handling-is-a-kit-owner)
  - [The toolkit plugin (`toft-toolkit`)](#the-toolkit-plugin-toft-toolkit)
- [Projects](#projects)
  - [The project template](#the-project-template-owner)
  - [Running project tasks](#running-project-tasks)
  - [Storage as the Makefile](#storage-as-the-makefile-owner)
  - [Secrets, debugging and VS Code](#secrets-debugging-and-vs-code-owner)
  - [Project QoL](#project-qol)
- [Pipeline (`toft-pipeline`)](#pipeline-toft-pipeline)
  - [What a pipeline is](#what-a-pipeline-is)
  - [Locality (decided by the owner)](#locality-decided-by-the-owner)
  - [Approaches considered (what a saved pipeline is)](#approaches-considered-what-a-saved-pipeline-is)
  - [The pipeline document](#the-pipeline-document)
  - [Expressions](#expressions)
  - [Step catalogue](#step-catalogue)
  - [Execution](#execution)
  - [Classification, sources and limits](#classification-sources-and-limits-calls-from-the-builder-check)
  - [Running a pipeline: `pipeline.run`](#running-a-pipeline-pipelinerun)
  - [Each pipeline's own runtime](#each-pipelines-own-runtime-owner)
  - [Direct pipeline functions](#direct-pipeline-functions-owner)
  - [Config, operations and artifacts](#config-operations-and-artifacts)
  - [Which pipelines are behind](#which-pipelines-are-behind-ticket-129)
- [Backup (`toft-backup`)](#backup-toft-backup)
  - [Settled when it was built (ticket 79): what a backup is](#settled-when-it-was-built-ticket-79-what-a-backup-is)
  - [Settled when it was built (ticket 79): the restore](#settled-when-it-was-built-ticket-79-the-restore)
  - [Settled when it was built (ticket 79): where the code is](#settled-when-it-was-built-ticket-79-where-the-code-is)
  - [Settled when it was built (ticket 79): the console's Backups](#settled-when-it-was-built-ticket-79-the-consoles-backups)
- [Notebooks](#notebooks-owner)
- [The console](#the-console-owner)
  - [What it is](#what-it-is)
  - [Security](#security)
  - [The console's address](#the-consoles-address-ticket-119)
  - [A change whose answer is lost](#a-change-whose-answer-is-lost-mend-of-2026-12-27)
  - [Screens](#screens)
  - [Console QoL](#console-qol)
  - [One set of keys](#one-set-of-keys-owner-2026-12-25-ticket-113)
  - [What the screen review settled](#what-the-screen-review-settled-owner-2026-12-25)
  - [SQL that is being typed](#sql-that-is-being-typed-ticket-120)
  - [What is typed for a task or an initiative](#what-is-typed-for-a-task-or-an-initiative-calls-ticket-119)
  - [The Queries screen's cursor](#the-queries-screens-cursor-ticket-100)
  - [Names as you type](#names-as-you-type-ticket-125)
  - [The names of a profile's tables](#the-names-of-a-profiles-tables-ticket-126)
  - [The Scratch page](#the-scratch-page-ticket-123)
  - [The Lakes screen](#the-lakes-screen-ticket-69)
  - [The Pipelines screen](#the-pipelines-screen-ticket-102)
  - [A new pipeline, from a form to a notebook](#a-new-pipeline-from-a-form-to-a-notebook-owner-ticket-141)
  - [The Projects and Runtimes screens](#the-projects-and-runtimes-screens-ticket-50)
- [Knowledge base](#knowledge-base-owner)
  - [Documents](#documents)
  - [Library files](#library-files)
  - [The editor](#the-editor)
  - [Daily log](#daily-log)
  - [The graph](#the-graph)
  - [Review queue](#review-queue)
- [Design space](#design-space-owner)
- [Work: tasks, initiatives, the schedule and the day](#work-tasks-initiatives-the-schedule-and-the-day-owner)
  - [Tasks and initiatives (`work` plugin)](#tasks-and-initiatives-work-plugin)
  - [The schedule (`schedule` plugin)](#the-schedule-schedule-plugin)
  - [Capture, the inbox and the day](#capture-the-inbox-and-the-day)
- [Catalogs](#catalogs-owner)
- [Quality of life](#quality-of-life)
- [Doctor](#doctor)
- [Tests](#tests)
- [Settled while writing the tickets](#settled-while-writing-the-tickets-owner-2026-12-17)
- [Build order](#build-order-owner)
- [Decided by the owner](#decided-by-the-owner)
- [How long a start takes](#how-long-a-start-takes-measured-in-ticket-99)
- [How long many small files take](#how-long-many-small-files-take-measured-in-ticket-99)
- [Left to the builder](#left-to-the-builder)
- [Later](#later)
<!-- contents: end -->

## Intent

toft is a personal, local-first data-engineering workbench: the one place where the owner
develops, runs and keeps track of their daily work, under managed control, instead of in
scattered folders, Python installs, `.env` files and notes *(owner)*. It grows with the owner
as they gather work experience: what they write, build and learn stays, linked to the work it
is about, and can be found again.

**It does the scaffolding and the bookkeeping *(owner)*.** A new project comes laid out and
connected, with best-practice tooling ready on day one. Every action passes one gate and is
recorded. Credentials come from the vault. Documents, designs and tasks link to the tables,
pipelines, projects and runs they are about.

**Levels *(owner)*.** Each employer is a sealed **tenant**. Above them sits the owner's
**personal** level, which every tenant can read and which keeps what the owner carries from
job to job. A read-only **global** view looks across all of them and shows metadata only.
Owner-written work moves from a tenant to personal only by **promote**, after a scan.

**Two foundations, one gate *(owner)*.** Everything is built on storage and catalogs, with one
owner per kind of thing and one gate per action, the Dispatcher. That is how every domain,
data tools and daily work alike, is built the same way, and how the console sits on stable
typed contracts.

**Managing is split from executing *(owner)*.** toft has many expansion points: database
engines, the lake, APIs, SFTP, mail, the pipeline, the toolkit. Each needs its own drivers.
With one environment, every driver would have to be installed in it: big installs, version
clashes, and a broken driver breaking everything. So:
- **Main** stays light. It runs the CLI, the console, the main notebook, the catalogs and the
  managing modules. Its only drivers are DuckDB and deltalake, and only dataset imports
  deltalake (ADR 0004).
- **Runtimes** are separate, managed places that run jobs. A **runtime manager** picks or builds
  the right runtime for each call, and gives it exactly what that call needs, once.

It works like a homemade Docker *(owner)*: a runtime is throwaway, built from a
definition, and it can be reset (deleted and rebuilt) at any time (ADR 0001).

**Each part has one job, and data moves one way *(owner)*.**
- Modules and kits process. Pipeline helps with data. Storage only manages files, folders and
  the commands run in them.
- Every module uses the same flows and the same verbs. There is no `db.extract`, `api.get` or
  `file.fetch`: someone who knows one module knows them all. Quick shortcuts exist, but each is
  built from the proper flows, and those flows stay exposed.
- There are exactly two ways to add a processor: a toft module (a plugin), or a toolkit kit. A
  kit gets an importable interface with a config, like a module.

**Notebook work becomes repeatable jobs.** The owner works in notebooks and wants to clean,
reshape and check data, then land it in a lake. Some of that is a one-off on a table in hand.
The rest becomes a pipeline that reruns the same way later, from any notebook, without the
original notebook's state. So the pipeline is two faces of one library: **direct functions**
that take an Arrow table and return one (`pipeline.trim(table)`), and **saved pipelines** of
the same steps, which can be dry-run while drafting and rerun from a catalog. Lake tables also
get the management features the owner uses (stats, check, reconcile, annotate) and a quality
contract that guards every write.

**Projects are the owner's own space.** A project is a storage scope of kind `project`, with
full permission inside it and no toft access. It comes laid out and connected (lint, format,
test, debug, notebooks and git ready on day one), and the owner works on it in VS Code
(ADR 0005). Storage acts like a Makefile for it *(owner)*: it runs the project's own tools
inside the project's folder, so the project itself never needs to run a command through toft.

**Knowledge stays and connects *(owner)*.** Documents, designs, decisions, tasks and the files
the owner collects live in central catalogs, not in project folders (ADR 0003), linked to each
other and to the work. The console shows them as pages, lists and a graph, and a project's
coding agents get a read-only copy of what is linked to it.

**The console is where daily work happens *(owner)*.** A local web app over the same
Dispatcher: Today, the inbox, tasks, the schedule, the knowledge base, the design space, the
data catalogs, notebooks, runs and the vault. The CLI stays for small lookups, record changes
and triggers.

## Words used here

`GLOSSARY.md` defines the domain words. These are the technical ones.

- **Tenant:** one employer's sealed level. A folder of its own under `TOFT_HOME/tenants/`,
  with its own catalogs, vault and files. Every operation except the tenant commands runs in a
  tenant. Personal is kept the same way, under the reserved name `personal` (see "Levels").
- **Main:** the toft install the owner runs: the CLI, the console's server and the main
  notebook's kernel. It is not a runtime.
- **Module:** one area of toft with its own `ModuleSpec`, operations, and usually a catalog and
  a scope. The **managing modules** (tenants, storage, notebook, runs, artifacts, vault,
  runtimes, sessions) live in `src/toft/`; every other module is a plugin.
- **Plugin:** a package that adds one module (db, dataset, docs, work, pipeline, ...). Its light
  part is importable in main; its drivers come as extras that only runtimes install
  (deltalake and duckdb, which main installs for dataset, and openpyxl, for files, are the
  exceptions: ADR 0004, ADR 0006).
- **Kit:** a toolkit item (a tool or a utility) with an importable interface. Plugins and kits
  are the only two kinds of **processor** *(owner)*.
- **Feature:** what a runtime installs: a plugin plus extras (`db[oracle]`, `dataset`,
  `transfer[sftp]`), or a kit (`toolkit[fixedwidth]`).
- **Operation and handler:** an operation is named `<module>.<operation>` (`storage.create`). A
  handler implements it, with typed `Params`, a safety tier and where it runs (`runs_in`).
- **Safety tier:** `S0`, `S1` or `S2`, declared by every handler. S0 is for reads (and the
  steps a read needs, such as its temp scope), which still run on an archived tenant; S1 and
  S2 change things and are refused there (`TENANT_ARCHIVED`).
- **Dispatcher:** the one gate every call goes through. A **child operation** is one a handler
  dispatches from inside its own call (`context.dispatch`); its **caller** is the calling
  handler's module.
- **Catalog:** a SQLite file of records, one per record-keeping module.
- **Scope:** a storage folder with a record in storage's catalog. Kinds: `folder`, `project`,
  `lake`, `runtime`, `store` and `temp`. A **module scope** is one a module owns.
- **Scoped path:** a path inside one scope, made and resolved only by storage (see "Scoped
  paths").
- **Lake:** a scope of kind `lake`, owned by `dataset`, holding Delta **lake tables**
  (`alias.table`, for example `sales.orders`).
- **Project:** a scope of kind `project`: the owner's own code and venv, worked on in
  VS Code, with no toft access.
- **Project task:** a command under `[tool.toft.tasks]` in a project's `pyproject.toml`, run
  by `storage.run`. (A **task** on its own is a piece of work in the `work` module.)
- **Runtime:** a managed place to run jobs. It is a storage scope of kind `runtime`, owned by the
  `runtimes` module, defined by its `runtime.toml`.
- **Package store:** a storage scope of kind `store` that holds the wheels runtimes install
  from.
- **Temp scope:** a storage scope of kind `temp` that holds one call's scratch files: its
  output values, the files a `download` stages, a shortcut's buffer and a pipeline run's step
  files. Storage creates it and discards it.
- **Job:** a runtime call: one ticket, run by a worker in a runtime.
- **Session:** one notebook's, script's or CLI command's time with toft (see "Sessions").
  Notebook sessions have a token and can be resumed.
- **Environment:** a name such as `dev` or `prod`. It affects execution only: which vault
  profiles resolve. (A runtime's Python environment is its venv, not an environment.)
- **Profile:** a vault entry for one connection: platform, settings, secret references,
  connector config values, environment and classification.
- **Classification:** `public`, `internal`, `confidential` or `restricted`, on scopes, profiles
  and the data that comes from them. In code it is `toft.core.classification.Classification`,
  a `StrEnum` in that order; a params field of that type takes the member or its text.
- **Artifact:** a named thing in the artifacts catalog, with a stable id, a type, common metadata and
  typed links. A **run** is one recorded call; runs are link targets, not artifacts.
- **Plan and planner:** before a runtime operation runs, main plans it: the features it needs,
  the answers it may read, the children it may run and the writes it may ask for.
- **Ticket:** what main hands a runtime for one call: the call, and everything it is allowed to
  see, resolved in advance. Used once.
- **Grant:** one thing a ticket allows: a child operation, an answered read, or a deferred
  write.
- **Effects:** writes a runtime asks main to make for it after the call (register an
  artifact, move a downloaded file into a user folder).
- **Executor:** what runs a runtime operation for the Dispatcher: the runtimes module's
  `RuntimeExecutor` (a worker process in a runtime), or the inline executor in tests.
- **Cursor:** what `fetch_many` opens. It returns the next batch of rows each time it is
  called, as a DB-API cursor does.
- **Flow:** one of the fixed ways data moves (external → Arrow, external → file, ...). The
  **fetch verbs** are `fetch_one`, `fetch_many` and `fetch_all`; **`download`** brings files
  in. A **shortcut** does several flows in one call.
- **Pipeline:** a saved graph of steps, kept in a catalog and run by hand. A **dry run** runs it
  on a sample and writes nothing.
- **Contract:** quality rules stored with a lake table and checked on every write to it.
- **Console:** the local web app (see "The console").

## Goals

**Foundations and gates**
1. **Two foundations *(owner)*.**
   - **Storage** manages scopes, which are plain folders, and the commands run in them.
   - **Catalog** is an abstract SQLite-backed base class. Every module that keeps records
     extends it with **its own database file**.
2. **One owner per kind of thing, one gate per action, no bypass *(owner)*.**
   - A module's catalog and its scope are changed only by that module's operations.
   - Others go through its operations via the Dispatcher, including as a **child operation**
     from inside a handler. The console and notebooks are callers like the CLI.
   - **Only the dataset module writes lake (Delta) tables.**
   - **Processors that bring data in only fetch or download:** the fetch verbs return Arrow,
     and their `to=` option child-dispatches the dataset write *(owner, as convenience)*;
     `download` brings files in through storage. See "How data moves".
   - Writing an Arrow table into a file is `files.write`, because storage only manages files
     and folders.
3. **Typed configuration everywhere *(owner)*.**
   - Every module and every connector engine has a frozen config dataclass, for example
     `OracleConfig(arraysize, prefetchrows, ...)` and `QueriesConfig(max_text_bytes)`.
   - Every operation takes **keyword-only typed params** declared as a `Params` dataclass.
   - Layering is class defaults < values saved on a vault profile (connector configs) < per
     call. Module configs can be passed when a session opens.
   - **No settings file** *(owner)*.
4. **The single-gate rule is enforced by CI:** an import-boundary test fails the build when a
   module imports another module, and when a path is used that is not a scoped path (see
   "Import boundary").
5. **Tests are laid out per module and per plugin**, so a change runs only the tests it can
   affect *(owner)*. The full suite runs in CI.

**Levels, tenants and environments**

6. **Tenants, physically separate *(owner)*.** Each tenant, and personal, has its own folder
   with its own catalogs, vault and files. A small global catalog lists the tenants.
7. **Three levels *(owner)*:** personal, tenant and global, with promote as the one way from a
   tenant to personal (see "Levels").
8. **Environments *(owner)*** (`dev`, `prod`, ...) affect **execution only**: which vault
   profiles resolve. Every other catalog is the same in every environment.
9. **One artifacts catalog *(owner)*.**
   - Every named thing is an artifact, with a stable id, type, common metadata and typed links.
   - **Runs are link targets, not artifacts.**
   - The artifacts catalog is the single gate for identity, common metadata and links. Modules keep
     their domain data.

**Where work runs**

10. **Main is light *(owner)*.** Main installs the core packages, the managing modules,
    DuckDB, pyarrow *(call: main must receive Arrow tables)*, `requests` and `cryptography`
    (so the main notebook can use the kits that need nothing else), defusedxml (for the
    direct pipeline functions), keyring, deltalake (for dataset only, ADR 0004), openpyxl (for
    `files.write` to Excel, ADR 0006), the console's server, and the `notebook` extra. It never installs
    or imports a database, transfer or mail driver. toft fixes what main has installed, and
    Doctor reports when main's packages differ from that. (How that is packaged: "The
    repository".)
11. **A runtime manager runs every driver-bound call in a runtime *(owner)*.**
    - It works out what the call needs (features, profiles, paths, child operations).
    - It uses a runtime that already has those features.
    - If there is none, it installs them into the default runtime.
    - If that install fails, it creates a new runtime and installs them there.
12. **One runtime exists by default *(owner)*:** `default`, the executor that grows as calls
    need features. Main is not a runtime, and no notebook runs in a runtime: runtimes only run
    jobs.
13. **Storage is the only gate for runtimes and their packages *(owner)*.** The runtime manager
    never creates a folder, runs `uv`, downloads a package or starts a process itself. It
    dispatches storage operations: create, download packages, `uv add`, `uv sync`, reset, run
    the doctor or tests, start the worker, and create or discard a call's temp scope.
    Storage manages files and folders and each folder kind's interface; it never processes
    data *(owner)*.
14. **One-way, single-use tickets *(owner: approach B)*.** A job starts only from toft. A
    runtime never opens a catalog or the keyring. Main resolves everything the call may use
    before it starts, passes it down once, and the runtime cannot ask for more. A cursor
    stays one connection.
15. **Runtimes and projects stay strictly apart *(owner)*.** A runtime is a managed place to run
    jobs that the owner never edits. A project is the owner's own space, with full
    permission inside it and no toft access. Neither can be used as the other.
16. **Pipelines run through the same flow *(owner)*.** A pipeline whose every step can run in
    main runs in main. Otherwise the whole pipeline is one job in **the pipeline's own
    runtime**, which no other call uses. Either way it is one dispatch.
17. **A runtime can be reset at any time *(owner)*.** Nothing worth keeping lives in it: data
    is in storage and the catalogs, and its definition is its `runtime.toml`.
18. **Runtimes can also be made by hand *(owner)*.** The owner can create one and add a plugin,
    a kit or a plain library to it. Adding a plugin or a kit installs its requirements and
    marks the runtime as able to run it.
19. **A runtime can expire *(owner)*,** so toft stops using one with stale libraries instead of
    running them. The default is no expiry.

**Processors and how data moves**

20. **Every module beyond the managing ones is a plugin *(owner)*,** shaped like a toolkit item
    (the toolkit is the template). Main imports each plugin's light part: its `MODULE`,
    `Params`, `Config` classes and catalog operations. The CLI, the console, completion,
    prompts, facades and the vault's connector-config validation keeps working without any driver
    installed.
21. **Kits are the only other kind of processor *(owner)*:** toolkit items with an importable
    interface and a config, like a module (see "Toolkit and kits"). toft runs only the kits
    that fit a flow: a file in and a file out, or a check that returns a report.
22. **Each part has one job, and data moves one way everywhere *(owner)*:** see "Who does
    what" and "How data moves".

**Lake tables and the pipeline**

23. **Lake tables can be managed:** summarised (`dataset.stats`), checked against quality
    rules, reconciled and annotated, and guarded by a **quality contract** checked on every
    write. "Check" means quality rules everywhere; the lake-health test is `dataset.doctor`.
    See "Dataset".
24. **Direct pipeline functions.** Each takes an Arrow table, or several for `join`/`union`, and
    returns an Arrow table. Check functions return findings instead. They skip the Dispatcher
    *(owner)*: they only shape data the caller already holds.
25. **Three ways to build one pipeline** (a list, a chain, handles), all saving the same
    document; **a dry run** of every step that writes nothing; **saved, immutable revisions**
    that run by hand. See "Pipeline".
26. **A saved pipeline is self-contained.** It reruns from any notebook or the CLI with only
    toft, the lakes it names, the vault profiles it names and the saved queries it names (at
    the revisions it pinned when it was saved).

**Projects**

27. A new project is laid out and connected: the package installed in its own venv, tests,
    lint, format, debugging, notebooks, VS Code settings and git ready with no setup.
28. Main runs everything a project needs through storage (project tasks, lint, format, test,
    git, uv and packages), so code in the project never needs to reach toft.
29. An existing project can get the same setup without losing anything it already has.

**Daily work *(owner)***

30. **One console** for daily work, over the same Dispatcher, with a tenant switcher.
31. **A knowledge base** of documents with kinds and templates, library files, typed links, a
    graph and full-text search, with the editing comforts of a modern notes app.
32. **A design space** to create, keep, review and version designs, and to start projects
    from them.
33. **Work tracking:** tasks, initiatives, the schedule, quick capture with an inbox, a Today
    screen and a weekly review.
34. **Catalogs that answer the owner's questions:** what can I run (tools), what data do I hold
    (lakes), what do my sources contain (sources, later), what does this value mean
    (dictionaries, later), and what actually happened (runs).
35. **Notebook sessions survive a kernel restart:** they can be resumed, and they finish what
    they left behind.

## Non-goals

- **A VS Code extension, and a code editor in the console.** Screens are the web console;
  project code is edited in VS Code (ADR 0005).
- **Scheduling *(owner)*.** A pipeline is a graph of steps, kept in a catalog and run by hand
  (`toft pipeline run NAME`, or `p.run()` in a notebook). toft has no scheduler, and nothing
  is designed around one. The schedule never runs anything.
- **Multi-user RBAC, billing and organisations.** toft is single-user and local-first.
- **Third-party plugins.** The plugin contract is open, but only toft's own plugins, in this
  repository, are supported now. Discovering outside packages (entry points) comes later.
- **Installing toft from a wheel or index.** toft runs from a checkout, as `run.sh` does, and
  runtimes install toft and its plugins from that checkout.
- **Remote or containerised runtimes.** Runtimes are local folders with uv environments; Docker
  may come later (ADR 0001).
- **Mixing projects into runtimes.** Projects keep their behaviour (`storage.run`, approved
  secrets, the Makefile-like interface of "Projects"). They never install from the package
  store.
- **A warm worker pool.** Each call starts a fresh worker process. It was measured, and is not worth
  what it costs (see "How long a start takes").
- **toft access from a project.** A project can't dispatch toft operations, reach a catalog
  or the keyring, or receive a secret except through a run toft starts.
- **A plugin or kit inside a project.** Processors run in main or in runtimes only.
- **Mapping's review workflow:** revisions with submit, approve and reject, the spreadsheet
  round trip, and suggestions. The owner doesn't need it, and toft has no `mapping` module.
- **Arbitrary Python inside saved pipelines** (pickles, lambdas). The escape hatch is the `sql`
  step.
- **Distributed execution.** A pipeline runs in one process, as every toft call does.

**Not in v1 *(owner, 2026-12-14)*.** Each may come later; none is designed yet.
- An automation scheduler, and reminders or desktop notifications (Today shows what is due).
- Calendar sync with Outlook or Google: schedule entries are added by hand or imported from an
  `.ics` file.
- Interactive simulators, a freehand drawing board (diagrams are Mermaid text), and saving or
  restoring sets of open tabs.
- Semantic search (search is full text) and code-server.
- Milestones, timelines and risk registers on initiatives.
- Sub-workspaces inside a tenant.
- A mapping editor, and lineage beyond the links toft writes itself.

**In v1, in a later phase *(owner)*:** the **Sources** catalog and **Dictionaries** (see
"Catalogs").

## Anti-goals

- **A second route to anything:** a module writing another module's catalog or folder,
  importing another module's code, or a processor writing a lake except through
  `dataset.write`; the runtime manager touching folders, running `uv` or downloading by itself;
  a runtime writing a catalog; a console action that skips the Dispatcher.
- **A path that is not a scoped path,** or one that escapes its scope (`..`, a link, a drive,
  another tenant's folder).
- **A tenant leak:** any path, connection, credential or row of tenant A reachable from a
  session of tenant B; tenant work reaching personal except by promote; tenant data reaching
  personal at all; a kernel switching tenant after it has read data; the global view showing
  a name or any content of a tenant.
- **A project that is handed toft, `TOFT_*` variables, a session token, or any
  secret outside a run toft started.**
- **A runtime that can reach a catalog, the keyring or another tenant** through toft, or that
  receives `TOFT_HOME` or `TOFT_TENANT`.
- **A ticket that is written to disk,** logged, stored in run history, or usable twice.
- **A runtime changed other than through `runtimes` commands** (editing its files, running `uv`
  in it), or a runtime being used as a project (or the reverse).
- **Main growing a driver** "just for one operation". deltalake is the one exception, and only
  dataset imports it (ADR 0004).
- **A plugin that behaves differently in a runtime than in its unit tests,** because it reached
  around the Dispatcher.
- **Untyped params, or configuration read from ad-hoc places.**
- **Credentials, connection strings or bound values in results, messages, run history, logs,
  saved pipelines, presets, run reports or the console.** This is a standing rule. The console
  never shows a secret, and a secret copied from the vault never lands in clipboard history.
- **Documents kept as the source of truth in project folders** (ADR 0003).
- **A saved pipeline that silently depends on the notebook that made it:** its variables,
  imports or working directory.
- **A write that skips the table's contract** because it came by a different route.
- **A dry run that writes anything**, including run history entries that look like real runs.

## Constraints

- Every rule in `AGENTS.md` holds: every call goes through a handler and the Dispatcher, params
  and configs are typed, errors are safe to persist, and contracts are versioned.
- Handlers never import drivers. Large values move as Arrow: in process inside main or inside
  one runtime, and as Arrow IPC files in a temp scope between them.
- Lakes change only through `dataset`, so a pipeline write is a `dataset.write`.
- The protection level matches projects: it **prevents mistakes, not hostile code**. Runtimes
  and projects run as the same OS user with a clean environment, not in a sandbox.
- Linux, macOS and Windows; Python 3.12 everywhere, so runtimes use main's interpreter
  *(call)* and never download Python. (Projects pick their own Python through uv.)
- On Windows toft keeps Python's `platform` from asking WMI *(call)*. In 3.12 its question can
  end with a thread that closes a handle which is not its own (mended for 3.13 and later alone,
  gh-134313): once that was the one Windows loads DLLs by, and every later import of a compiled
  module failed. A backup, a runtime's definition and `keyring` ask it. `import toft` gives
  `platform` a function that never answers (`toft/__init__.py`), so it says the same by its
  older ways. Rejected: hiding `_wmi`, which does nothing once `platform` is imported, as it is
  in a notebook's kernel; and asking otherwise in toft's own code, which leaves `keyring`.
- DuckDB runs with the old `lake.sql` sandbox: external access off, allowed directories only,
  no extension autoload. JSON, ICU and Parquet are built in; XML is not.
- The console listens on `127.0.0.1` only.
- The QoL baseline applies to every new operation and every console screen (see "Quality of
  life").
- Test-driven development. CI must be green before a merge.

## How it is built

**A rebuild in a new repository *(owner, 2026-12-14)*.** toft starts from this design, its
glossary and its ADRs, with no code, and builds every part ticket by ticket. Considered and
not chosen: carrying debox's code and history into the new repository, or its code without
its history.

**debox is the reference *(call)*.** Where this design keeps a behaviour debox built, the
ticket ports debox's code and tests to the new names and shape instead of writing them again;
where this design changes it, the ticket builds the new behaviour. Two debox commits matter:
- `main` at `1291f13b7c0487ae4b24597092f3f1d70eb72aadd3431fd684f797945cc33ffc`:
  everything debox built, through PR 7a of files and fetchers;
- `dc3289409f21`: the last commit before debox's own rewrite. It is the reference for
  behaviours this design names but doesn't restate:
  - quality rule semantics and the `[[rules]]` TOML format (`src/debox/datasets/quality.py`);
  - the DuckDB sandbox and statement checks (`src/debox/lake/`);
  - the expression DSL (`src/debox/mapping/dsl.py`);
  - the extract, transfer, mail, files, toolkit and backup operations (each plugin's section
    names its source).

Builders port them to the new shape; they don't reinvent them.

## Layout

### `TOFT_HOME`

```
TOFT_HOME/
  console.json                 # the console's port, and the key it proves itself with to an open page
  worked.json                  # the levels that were worked in, the last one first (ticket 140)
  capture-window.*             # the one capture window that is open: its lock, its process, a wake
  tenants.sqlite               # TenantCatalog: name, display_name, number, colour, status
                               #   (active|archived), created_at, archived_at, settings (promote
                               #   word list)
  tenants/personal/            # the personal level, kept like a tenant (see "Levels")
  tenants/<tenant>/
    catalogs/<module>.sqlite   # one per record-keeping module: storage, artifacts, runs, vault,
                               #   runtimes, sessions, dataset, query, pipeline, lookups,
                               #   docs, work, schedule, ...
    files/                     # storage root: user scopes and module scopes
                               #   (runtimes/<name> and runtimes/store live here)
    temp/                      # the tenant's scratch; TEMP/TMP/TMPDIR point here for its sessions
      scopes/<id>/             # temp scopes
      sessions/<id>.lock       # each open session's lock
      runtimes/<name>/         # each runtime's lock folder
      envs/                    # uv's temp folder (TEMP) for every runtime's uv run, and
                               #   env_test's logs; toft doctor names a link there
```
- Tenant names match `^[a-z0-9][a-z0-9_-]{0,99}$`.
- Catalog files are created at mode 0600 in folders at mode 0700.
- A keyring entry is service `toft/<tenant>`, user the profile's id (see "Settled when it
  was built (Task 17a)").
- Git holds fresh source only. State lives under `TOFT_HOME`, never in the repository.
- **A level whose folder is gone is missing, never empty.** The tenant list has it, and its folder was
  moved, or is on a disk that is not there. Every call in it is `LEVEL_MISSING`, with where the folder
  goes, in a terminal, a script, a notebook and the console; nothing makes the folder anew but
  `tenant.create` and a restore. So no list says 0 for work that lies elsewhere, and no new folder is in
  the way of the one that is put back.
  - *(call)* **A `catalogs/` folder that is gone alone is `LEVEL_MISSING` too.** `tenant.create` makes it
    with the tenant, so a level without one has lost it, and all that it knows. The other way was to take
    it for a level that has no catalog yet: a silent 0 again. A new tenant has the folder, and nothing in
    it. One catalog file that is gone alone still counts as never made: nothing says whether it was
    there. `files/` that is gone is told by its scopes (`SCOPE_FOLDER_MISSING`), and `temp/` is made again.
  - *(call)* It is refused twice. The Dispatcher asks before each call, children and planned ones too
    (`Tenant.refuse_missing`), so also one that opens no catalog is refused. `TenantContext.catalog_path`
    asks for what goes past it: run history, and personal read from a tenant.
  - Still allowed are `backup.list`, `backup.restore` and the two operations the restore asks
    (`Handler.level_may_be_gone`), and the tenant commands, which run in no level. `tenant.list` and
    `tenant.show` warn of a level that is missing, and leave no run there. `toft doctor` runs its doctors,
    and says it once.
  - From a tenant, a missing personal is left out of a list with that warning, as an outdated one is. A
    call that names one of personal's things is refused.

### The repository *(call)*

```
src/toft/              main package `toft`: core, dispatch, contracts, cli, api, session,
                        console (the console's server), the worker, and the managing
                        modules
plugins/<name>/         one folder per plugin, package `toft-<name>`, import name
                        `toft_<name>` (see "Rules every plugin follows")
toolkit/                the instant toolkit, a separate project (`toft-kit`)
console/                the console's front end (Vue 3, TypeScript, Vite), built to static
                        files that `src/toft/console/` serves
```
- **Packaging.** The root `pyproject.toml` makes the repository a uv workspace
  (`[tool.uv.workspace] members = ["plugins/*"]`). Main's `main` extra holds every first-party
  plugin, without its extras, from the workspace (`[tool.uv.sources] toft-<name> = {
  workspace = true }`), never the base dependencies: their light parts are importable in main,
  and a runtime gets a plugin only through a call's features. `toft/modules.py` keeps the
  managing modules in `MANAGING`, of which a worker imports those its ticket names, and `MODULES`
  adds the first-party plugins' `MODULE`s, imported when main first reads it (see "Settled when it was built (Task
  18a)"); `FIRST_PARTY` names those plugins (`dataset`, `files`).
- **Main's dependencies.** The base dependencies are `pyarrow` and `tzdata` (Windows only).
  The `main` extra adds what main itself uses (duckdb, keyring, requests, cryptography,
  defusedxml, deltalake and duckdb for dataset (ADR 0004), openpyxl for `files.write` (ADR
  0006), the console's server, the first-party plugins), and `notebook` adds JupyterLab. Runtimes install
  `toft` with no extras, plus the features a call needs. Drivers live in plugin extras, never
  in main's, except deltalake and duckdb (ADR 0004) and openpyxl (ADR 0006).
- **The managing modules stay in `src/toft/`:** tenants, storage, notebook, runs, artifacts,
  vault, runtimes and sessions.
- **These are plugins:** db (with the oracle, postgres and sqlite engines), dataset, query,
  httpapi, transfer, mail, files, toolkit, backup, lookups, pipeline, docs, work and
  schedule. Each is built as a
  plugin from the start. A plugin that exists only for tests carries `[tool.toft] internal =
  true` (`plugins/echo/`).

## Core packages and contracts

The core packages are `toft.core`, `toft.dispatch` and `toft.contracts`. They are the only
toft code a module or plugin may import.

### `toft.core`

- **`toft.core.catalog`:** `Catalog(path)`; a subclass sets `NAME` and `MIGRATIONS`.
  - **Opening:** numbered migrations recorded in `PRAGMA user_version`, each applied inside
    `BEGIN IMMEDIATE`. A file migrated by a newer toft is refused. WAL mode, `busy_timeout`,
    foreign keys on. A process that finds the file behind while another one migrates it waits
    up to a minute for it, longer than for any write (`MIGRATE_WAIT_S`, *ticket 64*): a run
    whose history can't be opened would have no record.
  - **A new catalog *(ticket 106)*** is made and migrated in a file beside its place, flushed
    once and moved in, never over one that is there. Processes that open it at once don't
    wait for each other, and one killed on the way leaves no half-made file. It is made in
    place, under SQLite's lock, only on a volume without hard links, where an old catalog's
    `-wal` or `-journal` file still stands, and where its name is a link that leads nowhere
    yet.
  - **Methods:** `transaction()` (a context manager) and `query`/`execute` helpers returning
    typed rows.
  - **No operation inside a transaction** *(ticket 107)*. A child call made while its thread
    holds a catalog's lock is `DISPATCH_IN_TRANSACTION`: it writes to catalogs of its own, and
    each write is flushed to disk while other processes wait for the lock.
  - Subclasses add their tables as migrations. The base has no domain tables.
- **`toft.core.config`:**
  - `Config` is a frozen `kw_only` dataclass base, validated in `__post_init__`; field types
    are checked against their annotations. A bad value is `INVALID_CONFIG` when the config is
    made. A list is taken for a tuple field (`CsvOptions(null_values=["", "NA"])`, or JSON
    through `from_dict`) and stored as the tuple, so the config stays hashable.
  - `ModuleConfig(Config)` adds `scope: str | None` and `catalog: str | None`.
  - `ConnectorConfig(Config)` is the base for engine configs.
- **`toft.core.params`:**
  - `Params` is a frozen `kw_only` dataclass base.
  - Allowed field types are `str`, `int`, `float`, `bool`, `None`, `Literal`, nested
    `Config`, and `Sequence`/`list`/`tuple`/`Mapping`/`dict` of those, alone or in a union
    (`CsvOptions | dict[str, Any]`). Containers may hold containers, a container's items may
    be `Any`, and a bare `tuple` or `Mapping` takes any items. Any other type is
    `PARAMS_TYPE_UNSUPPORTED` (`INTERNAL`).
  - Field help lives in `field(metadata={"help": ...})`. Other metadata keys used here:
    `secret` (never recorded), `unrecorded` (run history keeps how many items, as
    `"<2 not recorded>"`, never the items: `storage.write_files`' `names`; None stays
    None), `day_words` (its date words are kept though its values are not; it names the param that
    is the call's day), `complete` (`"profile"`, `"scope"`, `"operation"`: what the shell completes, and
    `"profile"` is also planned automatically), `params_of` (a dict of another operation's
    params) and, in kits, `file`.
  - `parse(cls, raw: Mapping) -> Params` refuses unknown, missing and wrongly typed keys with
    `INVALID_PARAMS`. It coerces only CLI strings for `int`/`float`/`bool`
    (`parse(..., from_cli=True)`). From any caller, a list is taken for a tuple field
    (`columns=["id"]` for `tuple[str, ...]`) and made the tuple. A refusal names the field's
    whole type and what was given, with its items' types (`expected tuple[int, ...], got list
    of str`); the hint says what holds the values and what each one is, with an example
    (`Set ids to a list or tuple of int, e.g. ids=[1]`). Values are never echoed.
  - A value nests at most `MAX_NESTING` (100) lists, tuples, sets, mappings or configs; a
    deeper one (or one that holds itself) is `INVALID_PARAMS`, found level by level before
    anything walks the value (its secrets, run history, a ticket's JSON all recurse, and
    Python stops at about 1000 frames). One CLI JSON value too deep for Python to read is
    refused the same way. *(Added by a bug fix: a value 5000 deep raised RecursionError out
    of the Dispatcher.)*
  - `sanitize` drops secret fields and every bind value before a run is stored, and keeps an
    `unrecorded` field as its count.
- **`toft.core.tenant`:**
  - `TenantContext(name, root, environment, archived)`, frozen, with `catalog_path(module)`,
    `files_root`, `temp`.
  - `TenantCatalog` holds the global list.
- **`toft.core.ids`:** `new_id() -> str`, a 26-character time-ordered ULID from `os.urandom`
  and the clock; `made_at(id)` reads that time back.
- **Shared by docs, work and the schedule** *(ticket 57)*:
  - **`toft.core.titles`:** the rule for what the owner calls a document or a task
    (`checked_title`), and the title that may be meant (`closest`).
  - **`toft.core.days`:** a day as a person types it (`parse_day`: `24 Dec`, `fri`, `tomorrow`,
    `next week`, `2026-12-24`), the same in the CLI and the console. A weekday beside a date must
    be that date's. Its caller says which day today is: the computer's own.
  - **`toft.core.repeats`:** a repeat rule (`parse_repeat`, `Repeat`; see "Repeat rules"), with its
    dates of a span (`between`) and its last one (`last`) *(ticket 65)*.
  - **`toft.core.titled`:** which one a call names, by its id or its title in any case, at its own
    level or personal's, and what it is told when there is none, in each kind's own words *(after
    ticket 65)*. Also what becomes of a change that is written in two catalogs and stops in between,
    the same for work and the schedule *(2026-12-27)*.
  - **`toft.core.undo_store`:** a catalog that keeps what its last changes replaced, for an undo, and
    which of them a kill stopped halfway. Work and the schedule are on it; docs has a store of its own
    and takes its `CHANGED_SINCE` *(after ticket 65)*.
- **Shared by dataset and pipeline** *(owner)*, built in Phase 6 and ported from the old code.
  They are pure Python and import no driver. Both plugins import them from core, which the
  import boundary allows; neither imports the other.
  - **`toft.core.sql`** (Task 19, built for `dataset.fetch_*(sql=...)`), from the old
    `src/debox/lake/` statement check, `_sql_error` and sandbox:
    - `single_select(con, sql, *, code="READ_ONLY_SQL", instead="")`: anything but exactly one
      `SELECT` is refused with `code` (the `sql` rule passes `INVALID_RULES`); `instead` ends the
      hint, with what changes the caller's data; blank SQL before it is
      parsed. `con` is the caller's DuckDB connection, typed by the `Statements` protocol
      (`extract_statements`, each statement's `.type.name`).
    - `sql_error(exc, sql, bound=())`: the DuckDB error of `sql`, run with the values `bound`,
      as a `HandlerError`, judged by its class name.
      `ParserException`, `BinderException` and `CatalogException` keep DuckDB's words
      (`SQL_ERROR`), with `...` for what they repeat of the query's texts, its numbers of four
      digits or more and its bound values, in some twenty ways *(ticket 83's review)*: a
      struct's key, a pattern, a table named in a text. A name the query writes as a name
      stays;
      `PermissionException` is `SQL_SANDBOX_REFUSED`; any other names its type
      only (`SQL_ERROR`), because DuckDB puts row values in its other messages. A plain
      `OSError` (Arrow's, for a failure while a result streams) names DuckDB's kind from the
      start of its text instead, when the kind is on `STREAM_ERROR_KINDS` (Conversion,
      Invalid Input, Out of Range, Out of Memory, IO); nothing after the kind is kept.
    - `sandboxed(connect, temp, allowed=(), files=())`: a new connection from the driver's
      `connect`, locked in by `sandbox_statements`' `SET`s before anything else runs on it (see
      "SQL"). It opens files in the folders `allowed`, and the files `files` themselves. The
      connection comes as a `Stoppable`, and is opened and locked in on that one's thread
      *(ticket 87's review)*: nothing of DuckDB's runs on the main thread. DuckDB looks for
      Python modules at its first statement and drops what is raised there, so a Ctrl-C in a
      call's first third of a second was lost, and the query ran on.
    - `Stoppable(con)` *(ticket 83's review)*: a connection whose queries stop within a second
      of Ctrl-C. DuckDB's client looks for it only between two of its tasks, which for a
      long sort is minutes. Once `close()` returns, its thread has ended too.

    `dataset.fetch_*(sql=...)`, the `sql` rule and the pipeline's `sql` step use all of them.
  - **`toft.core.dsl`** (plan Task 20): the expression language, from the old
    `src/debox/mapping/dsl.py` (see "Expressions"): `parse(expr)` (syntax only),
    `to_sql(expr, columns, *, variables={}) -> Compiled(sql, scalars, lists)`, `VariableKind`,
    `FUNCTIONS` and `ExpressionError`. `ast` in, DuckDB SQL text out.
  - **`toft.core.rules`** (plan Task 20): the rule engine, from the old
    `src/debox/lake/rules.py`. It holds the rule definitions, their validation and their
    compilation to SQL text over a named view (see "Quality rules"); `expect` compiles with
    `toft.core.dsl`. It imports no driver: it runs the compiled SQL on a connection its
    caller opens (`evaluate`). Dataset and the pipeline's `check` step each open their own
    sandboxed DuckDB under `types/duckdb/` and pass it in.
- **`toft.core.classification`** (Task 18a): `LEVELS`, `strictest(*levels)` and
  `check_classification(value, target, allow, scope=)`, which refuses data stricter than its
  target with `CLASSIFICATION_BLOCKED` (hint: `--allow-classification`) or returns the
  override `allow` granted. Storage, the vault and dataset use them.
- **Shared helpers** (built in Phase 4, used by storage and runtimes alike): `toft.core.names`
  (the scope segment rule, `SEGMENT`, `is_reserved`), `toft.core.locks` (`try_lock`,
  `wait_for`, `LockFolder`, `remove`), `toft.core.paths.path_too_long` and
  `toft.core.shell.quoted`. Their rules are in "Settled when it was built (Task 14)", "(Task
  15a)" and "(Task 16b)". `toft.core.sizes` (Task 22): `human_size` and `Progress`, a long
  copy's throttled progress lines on a terminal's stderr (see "Settled when it was built (Task
  22)").
- **`toft.core.scoped_paths.ScopedPath` *(owner)*:** a scope and a relative path inside it, which
  can never point outside it. Only storage makes one from a name and resolves it to a real
  path (`storage.path` returns one); a handler never builds an OS path from a param. Every
  path a handler takes or gives is one, and the architecture checker enforces it (see
  "Import boundary"). Resolving refuses `..`, a drive or root, a link or junction that
  leads out, and another tenant's folder (`PATH_OUTSIDE_SCOPE`). *(call:)*
  - **A file that changes as toft looks is gone, not outside** *(2026-12-25)*: Windows opens
    what is at a path and only then says where it is, so a file that another program moves or
    deletes in between is said to be where it went, or in another spelling. Every place that
    compares real paths takes them from `toft.core.paths.real_path`: one spelling, and an
    answer elsewhere is believed only when a link, a short name or a drive on the way leads
    there; else toft looks again. What is refused stays refused: a path is allowed only by
    where a look found it, never because a look failed.
  - **Two OS forms for a library** *(settled in ticket 10's review)*: a library that opens a
    path itself gets `os_path_to_read()`, a `ReadOnlyPath`, or `os_path_to_write()`, which
    is refused unless the path may be written (`PATH_READ_ONLY`, `PERSONAL_READ_ONLY`) and
    refuses a hard-linked file. In a call that may write, the checker counts only the write
    form as clean. Each use holds the folder it acts in, so a link swapped in meanwhile
    redirects nothing (see the core README, Paths).
  - **Outside paths** are a second type, `OutsidePath`, taken only by the operations that
    bring files in or send them out: `storage.copy_in`'s source, `files.fetch_*(outside=)`,
    `vault.export` / `vault.import`, backup's `dir`, a file added to the knowledge base or
    captured (`docs`), `.ics` import (`schedule`) and an SQLite profile's database file
    (`db`) *(owner)*, and the file a query's SQL is in (`query.save`'s `file`, from ticket
    72's review). The checker holds that list, `OUTSIDE_FIELDS`, keyed by module, then
    by params class (one module's other classes can't take one); the docs, schedule and db
    fields are added by the tickets that build them (51, 53, 59, 65, 70).
  - **An outside path reaches exactly what was given** *(settled in ticket 10's review)*.
    Its field declares `Outside(folder=, write=, scope_paths=)` in its metadata: a file to
    read by default; a folder and what is inside it with `folder=True`; written (or removed)
    only with `write=True`; with `scope_paths=True` it takes `SCOPE:PATH` too, which the
    Dispatcher leaves unbound, whatever the working folder, for storage to read in the
    scope (`storage.copy_in`'s source). `parent` never climbs above what was given, and a
    link that leads out of it is `PATH_OUTSIDE_GIVEN`. One in another tenant's folder is `OTHER_TENANT_PATH`;
    one anywhere else in `TOFT_HOME`, personal's folder included (a session reads personal
    as `s.personal`), is `INSIDE_TOFT_HOME`. A hard-linked outside file is
    `HARD_LINKED_FILE` only on `TOFT_HOME`'s volume: a hard link can't cross volumes, and
    files uv installs or `git clone --local` makes elsewhere have several names.
  - **A ticket carries an outside path as it was given** *(settled in ticket 10's review)*:
    the ticket that runs planned calls on a ticket (18, and the worker, 22) sends
    `OutsidePath.given` and binds it again on the runtime side, against the same tenant,
    with the field's `Outside`.
  - **Run history and messages never hold the user's name** *(ticket 35's review)*. A path
    under the home folder (`C:\Users\ann\Downloads\a.csv`) holds it, so what is kept or
    shown writes the home folder as `~`, by the rule errors already use (`shown_home`, and
    `home_hidden` for text): run history keeps an `OutsidePath` as it was given with the home
    folder hidden (`sanitize`), and `storage.copy_in` names its source that way in every
    message (`RESOURCE_BUSY`, `FILE_NOT_FOUND`, the size question). Only the ticket, which a
    runtime binds again, carries the path whole.
  - **`ScopedPath` stays in main.** It is not a contract type: a ticket still carries the real
    paths storage resolved, as today, so no contract changes. `FileSource` and `FileTarget`
    keep their `scope`, `dir` and `name` params; what changes is that storage returns a
    `ScopedPath` and handlers stop building paths from answers. The one exception *(settled
    in ticket 22's review)*: the runtime's side of the temp scope storage made for a ticket is
    scoped in `toft.dispatch.values.temp_scope`, since a runtime has no storage to ask, and
    nowhere else; `scripts/architecture.py` refuses any other `ScopedPath(` outside storage.
    It serves `values.ticket_temp` and, read-only, `files.staged_file(request, outside)`, the
    copy `planner.stage` made of an outside file, found from the call's own params (its
    folder comes in `Request.planned.temp`) *(ticket 21's review)*.
  - **A job's `storage.path` answer carries its path as data** *(ticket 31's review)*: an
    `Answer` whose read gave a `ScopedPath` (`planner.path`, `planner.ask` of `storage.path`)
    carries it as an `AnsweredPath` (scope, folder, the folder's real path when storage placed
    it, relative, access), a field readers that do not know it ignore. The job's same
    `storage.path` call gets, as its value, the path `values.answered_path` makes from it
    through `values.temp_scope`, still the one maker; the runtime machinery never builds it
    from the report, whose `path` is for people. Every use compares the folder's real path to
    the one storage found while planning, so a link that replaced the folder since the plan is
    `PATH_OUTSIDE_SCOPE` at the use it would redirect, in a runtime as in main.

### `toft.contracts`

- **Result contracts:** `ExecutionResult`, `Issue`, `Status`, `ErrorCategory`.
- **Runtime contracts:** `Ticket` and `RuntimeResult`, schema version 1 (see "Planning a call"
  and "Results, effects and run history"); the effect record (`module`, `operation`, `params`,
  `value_file`, `grant`); the cursor's messages: the next-batch request (`size`, or `close`) and the
  batch message (`rows`, `value_file`, `done`).
- **Versioning.** Every contract has a schema version, except a cursor's two messages: they
  pass only between main and the worker that already read the ticket, after its version
  matched. Readers ignore unknown fields and reject other schema versions. Removing or
  changing a field needs a new schema version.

## Handlers and the Dispatcher

### Handlers

- **Every call goes through a handler and the Dispatcher** (CLI, notebooks, scripts,
  sessions). Only unit tests may drive a handler or internals directly.
- **Lifecycle.** `Handler` (in `toft.dispatch`) keeps the lifecycle `on_init` / `on_handle` /
  `on_shutdown` and the tracked state machine. `on_shutdown` must tolerate a partial init.
  Nobody calls the hooks but the Dispatcher.
- **What a handler declares:** a stable `<module>.<operation>` name, `params_cls`,
  `safety_tier`, `module`, and `runs_in: Literal["main", "runtime"]`, default `"main"`
  *(call)*. `Dispatcher.register` refuses any other `runs_in` with `INVALID_RUNS_IN`. One that
  changes nothing, whatever its params, may set `reads_only` (S0 in main only) *(ticket 46)*.
- **A runtime handler may implement `plan(params, planner)`** (see "Planning a call").
- **An operation that needs its value** (dataset.write's rows) sets `value_required` to a
  hint that says how to give one: main refuses a top-level call with none, `VALUE_REQUIRED`,
  before any planning and with no run, and the CLI, which never has a value, refuses it
  before it prompts *(ticket 31, call; see the dataset section)*.
- **Expected failures** raise `HandlerError(category, CODE, message)` with a stable upper-case
  code and a `hint` that says how to fix it. It lives in `toft.core.errors` (core raises it
  too) and is re-exported from `toft.dispatch`.
- **Hidden, child-only operations** (internal steps such as `vault.secret` or
  `storage.temp_create`) are not in the CLI. A top-level call gets `CHILD_ONLY`.

### Modules: `ModuleSpec`

Every module and plugin exports `MODULE = ModuleSpec(...)`, with:
- `name`, `config_cls` and `handlers`;
- `owns_scope` and `scope` (its scope's top-level name, by default its name; `notebooks` for
  `notebook`). A scope at or under `runtimes` is refused (`MODULE_SCOPE_RESERVED`): that
  folder only groups the runtimes and the store;
- `artifact_types`: the artifact types it registers, and `shared_names`: those of them whose
  active artifacts may share a name *(ticket 57)*;
- `stages`: those of them whose artifacts have a stage, each with the kinds that do and the hidden
  read that says what is still open of one *(call, ticket 63)*;
- `connector_configs`: platform → `ConnectorConfig` class. The plugin whose `connector_configs`
  contains a platform owns that platform's feature;
- `run_store`: set by the module that keeps run history (`runs`); the session injects it;
- `tally`: the operation that tells the global view how much the module keeps in a level, and which
  numbers it tells (see "The global view") *(call, ticket 96)*;
- `catalog`: the class of the module's catalog, when it keeps one: a restore migrates and
  settles the backup's copy with it (see "Backup") *(ticket 79)*;
- `executor`: set by the one module that runs runtime operations (`runtimes`). A second module
  that sets it is refused with `EXECUTOR_EXISTS`;
- `facade`: optional, a class the session wraps the module's generic group facade in, once
  (`s.<group>` and `toft.<group>` are then that wrapper). dataset's `DatasetFacade` keeps
  every operation and adds `s.dataset["alias.table"]` *(ticket 31, call)*.

A module's doctor is its operation named `<module>.doctor`; no field names it (see
"Doctor"). No module may be named `session`, nor like a command of toft's own beside the
command groups, `completion` or `doctor` (`MODULE_NAME_RESERVED`).

### The Dispatcher

- It builds `params_cls` from the request before `on_handle`.
- It refuses S1+ operations when the tenant is archived (`TENANT_ARCHIVED`); the planner
  refuses an S1+ child or deferred write the same way (see "Tiers" under the fetchers).
- It records runs through the injected `RunStore`.
- **Child dispatch:** `context.dispatch(op, value=None, **params) -> ExecutionResult` runs on the same
  Dispatcher and tenant, records `parent_run_id`, and sets `request.caller` to the calling
  handler's `module`. A top-level call has `caller=None`.
- **Routing.** For a `runtime` operation, it parses the params, runs the preflight checks and
  records the run as for any call. Then it hands the request to the injected `Executor`
  instead of calling `on_handle`. The `runtimes` module provides the executor through its
  `ModuleSpec`, the same way `runs` provides the `RunStore`. The core packages never import a
  module. A runtime operation dispatched with no executor fails with `NO_EXECUTOR`.
- **Session calls.** `Dispatcher.session_call` dispatches for the session itself (caller
  `session`), and `Dispatcher.session_id` names the session (see "Temp scopes").
- **Cursors.** `Dispatcher.next_batch`, `close_cursor` and `release_cursor` (see "Cursors").
- **Reserved names.** `Dispatcher.register` refuses a param named like a global CLI flag
  (`PARAM_NAME_RESERVED`; see "Reading a file (`FileSource`)").
- **Registered modules.** `dispatcher.modules()` returns the registered specs, which is how
  storage reads `owns_scope` and vault finds `connector_configs`.

### What runs where

- **Every handler declares `runs_in`.**
  - An operation runs in main only if it needs nothing beyond main's own dependencies.
    Examples: catalog operations like `query.save`, `dataset.annotate` and
    `dataset.contract`, and everything in `docs`, `work` and `schedule`.
  - **Lake reads and writes run in main too *(owner, ADR 0004)*.** `dataset.fetch_*` and
    `dataset.write` read lake tables into Arrow, query them with one SELECT and write Arrow
    back, in main, where a write also checks its table's contract with DuckDB *(ticket 34,
    2026-12-22: a contract is checked wherever the write runs)*. Dataset opens no table
    for anything else there but `show`, `history` and `download`, whose rows go to a file
    *(ticket 122)*. The same operations also run inside a runtime as a job's
    step (an Oracle read whose rows a dataset write puts into a lake): linking a source to
    a lake always needs a runtime. *(Call on how: the handlers are `runs_in="main"`, and a
    runtime with the `dataset` feature runs them as planned children.)* This changes what
    was built: dataset's handlers ran only in a runtime. *(Settled in ticket 21: the handler
    sets `child_in_runtime = True`. `planner.child` plans such a main operation like a
    runtime one, and a runtime registers the real handler, never a stand-in, and runs it only
    as a granted child: an answer or a deferred grant is no grant to run it. Every other main
    operation is refused by `child` as before.)*
  - **`files.write`** runs in main for Parquet, CSV, JSON, XML and Excel (see "files").
  - **A pipeline** runs in main when every step can, otherwise as one job (see
    "Pipeline").
  - Everything that touches another driver or a remote system runs in a runtime.
    Examples: `db.fetch_*`, `dataset.stats`/`check`/`reconcile`, `httpapi.fetch_*`,
    `files.fetch_*` and every `download`. "The plugins at a glance" lists them all.
- **The main notebook** runs in main. `s.db.fetch_all(...)` in a notebook takes the same route
  as the CLI, and the table comes back to the notebook as Arrow; a runtime call starts a
  job.
- **The console** runs in main and dispatches like the CLI.

## Import boundary

`tests/unit/core/test_architecture.py` runs the checker, `scripts/architecture.py` (run it with
`uv run python scripts/architecture.py`; CI runs it on every pull request). It parses every
file under `src/toft/` and `plugins/<name>/src/toft_<name>/` with `ast` (imports inside
functions, and `importlib.import_module("...")` or `__import__("...")` with a constant name,
included), and fails the build in these cases:
- **A cross-module import:** a module or plugin imports toft code other than itself,
  `toft.core.*`, `toft.dispatch` or `toft.contracts`, the **core packages**. Another module is
  reached through child dispatch (`context.dispatch`), never by import. `import toft` counts
  as reaching a root.
- **A core package reaching out:** `toft.core` imports only `toft.core.*`; `toft.dispatch`
  and `toft.contracts` import only the core packages.
- **A driver outside its engine:** a driver package (`oracledb`, `psycopg`, `paramiko`,
  `exchangelib`, `keyring`, `deltalake`, `duckdb`) imported outside
  `plugins/<name>/src/toft_<name>/types/<engine>/`. The main package imports no driver except
  keyring, and only in `src/toft/vault/types/<engine>/`; no plugin imports keyring.
  `deltalake` and `duckdb` are allowed only in the `dataset` and `pipeline` plugins. Drivers
  are imported lazily.
- **A root reaching into handlers:** the roots (the `toft` package's own `__init__` and
  `__main__`, `toft.cli`, `toft.api`, `toft.session`, `toft.capture`, `toft.console`,
  `toft.modules`, `toft.worker` and `toft.testing`) may import only each module's and plugin's `cli` and `facade` submodules and
  `MODULE`, and the core packages and each other.
- **A call around the Dispatcher:** a module or plugin that calls its context's Dispatcher
  (`self.context.dispatcher.dispatch(...)`, anything but `modules()` and `session_id`; the
  runtimes module's `executor.py` also `release_cursor`, its idle watch's way to main's
  release queue, and no other file or plugin *(ticket 27 review)*) or builds a `Dispatcher`. A call made that way has no caller, so it would run as a top-level
  call; run another operation with `context.dispatch(...)`. The same goes for running a
  ticket itself (`TicketRun`, `InlineExecutor`), which would run runtime handlers with
  nothing recorded: they live in `toft.dispatch`'s private parts, for the worker and
  `toft.testing`, and no module or plugin reaches a core package's `_name` parts *(ticket 18
  review)*.
- **A plugin laid out another way:** a plugin whose package is not
  `plugins/<name>/src/toft_<name>/`, or Python outside it and its `tests/`.
- **A path that is not a scoped path *(owner)*:** outside storage, a handler that opens,
  lists, creates or removes a file or folder from a value it did not get as a
  `ScopedPath` resolved by storage (see `toft.core.scoped_paths`).

A plugin's light part (everything outside `types/`) imports with only `toft` installed (see
"Rules every plugin follows").

## Levels *(owner)*

### Personal, tenant and global

- **Tenant:** one employer's sealed level: its work, data, credentials, documents and tasks.
  Nothing of one tenant reaches another tenant.
- **Personal:** the owner's own level, above every tenant: what they keep from job to job.
  - **Kept like a tenant *(owner)*:** `tenants/personal/`, with its own catalogs, vault and
    files. `personal` is a reserved tenant name (`TENANT_NAME_RESERVED` for
    `toft tenant create personal`); it is created with the first tenant and can't be archived.
  - **Every tenant can read it *(owner)*.** From a tenant session the owner can view, search
    and mention personal's documents, designs, library files, queries, saved pipelines and
    presets, and fetch a personal lake table into main (a notebook, say). Writes to personal
    from a tenant session are refused (`PERSONAL_READ_ONLY`, hint: open a personal session,
    or promote). A read there that runs in a runtime (an S0 runtime call through
    `s.personal`) runs, as a job of the session's tenant, in one of the tenant's own runtimes,
    made for it when the tenant has none that fits. Its temp scope, its job record and its run
    are the tenant's too: what toft itself needs for a call is no write to personal. What it
    plans to write is still refused *(ticket 18 review)*. So is what it would take of
    personal's into the job, a path or a profile (`PERSONAL_NOT_COPIED`, see "Copy to use")
    *(2026-12-24)*. Personal's own runtime, opened to read, was the other way, and it does not
    hold: a runtime in use is locked and marked in its level's folder, a tenant could neither
    make it nor install into it, and the tenant's job would depend on it. The console shows
    personal items read-only inside a tenant, and a tenant's graph includes them.
  - **Copy to use *(owner)*.** To run or change a personal item in a tenant (a query, a
    pipeline, a preset, a template, a kit, a lookup *(owner, 2026-12-22)*), the tenant first
    takes a copy ("Use here"), linked `derived_from` the original. A tenant's runs and jobs then
    depend only on its own items, so editing personal never changes a tenant's results, and no
    ticket carries personal's paths. How, settled in ticket 98:
    - **`tenant.use_here`**, typed `toft use personal:NAME`, is promote the other way: the tenants
      module reads the thing and calls the operation that makes one of its type in the tenant
      (`query.save`, `pipeline.save`, `runs.preset_save`, `docs.new`), and then links it. One table
      of types (`Kind`) serves both, and a type that promote takes gets Use here by a line there.
      There is no scan: personal holds nothing that a tenant may not see.
    - **The newest saved revision** is copied, with its description and tags, and the link keeps
      which one it was. The copy's page says when the original has a newer one, and shows the
      difference; nothing keeps the two in step.
    - **What the copy names is the tenant's.** `personal:` goes from the names in a pipeline or a
      preset, and what the tenant doesn't have of them is told by the dry run and by the call,
      never copied along. A table that a pipeline writes and never reads is not among it, as the
      first run makes it: its lake is, when there is none *(call, 2026-12-25)*. Nobody keeps a list
      of where a name may stand: a param's field says what it names (`complete`, `revision_of`,
      `lookups`), an op's args the same way, and the pipeline plugin says it of a whole document,
      its expressions included, by the hidden read `pipeline.named`. Tests go over every op and
      every operation, so a new one says it too. A document's `[[links]]` stay links to personal's.
    - **A revision is a number of its level** *(call, 2026-12-25)*. One of personal's means another
      text in the tenant, so a copy has none: not a preset's `rev`, not `raw.orders@2`, not the
      revision a pipeline's step had. Where the original kept to one that is not personal's newest,
      the dry run, the call and the box name it, say that the copy runs the tenant's newest, and how
      to keep to one of the tenant's own; not when the tenant's thing was copied from that very
      revision (the link has it). A version of a lake table is always named, as no tenant can ask
      which is personal's newest.
    - **A name that is taken** is refused with a free one, and a terminal asks. No option replaces
      what is there: an update of a copy is another copy, or the owner's own edit.
    - **A lake table's rows** are copied in a notebook, by the tenant's own `dataset.write` of what
      `s.personal.dataset.fetch_all` gives, as they are data, and nothing the owner wrote.
    - **Of these types,** a lookup has its own copy (`lookups.copy`), a toolkit's kit is the same in
      every tenant, so what is copied is a preset of it. A template is copied as text and fields, while the
      tenant has none of its own of that name (ticket 61). A project is not copied down.
  - **Names *(owner)*.** A plain name always means the tenant's own item; a personal one
    takes the `personal:` prefix (`[[personal:orders]]`, and the same in completion, `@last`
    and `artifacts.find`). How a session reaches personal is left to the builder (a
    read-only personal session beside the tenant's, say).
  - **A personal session reads no tenant.**
- **Global:** the view across personal and every tenant, for what is useful to see together.
  It is read-only and shows metadata only: each tenant appears by its own name, but never the name or content of anything inside it
  *(owner)*. Global has
  no knowledge base and no graph, only counts per level.

### Promote

Promote copies something the owner wrote from a tenant to personal.
- **What qualifies:** owner-written items only: documents (designs included), saved queries,
  saved pipelines, presets, and a project's tracked source files. Data never qualifies: lake
  tables, files in scopes, a project's `inputs/` and `outputs/`, run history.
- **The scan.** Before anything is copied, promote scans the text of every item for:
  - the tenant's word list (set per tenant in "Tenants and settings": company names, system
    names, hosts, codes) and the tenant's own name, in any case and inside longer words
    *(owner, ticket 93)*;
  - credentials (key and token shapes, `password=` and connection strings), email addresses,
    IP addresses and hostnames.

  Each finding names the item, the line and what matched; a credential finding names only
  its kind (a key, a token, a password), never the text *(owner)*. The owner edits the copy or drops
  the item; nothing is copied while a finding is open.
- **What is scanned is what is copied** *(call, ticket 95)*. The copy is made of the text that the
  same call scanned: the last saved version of each thing, with the owner's changes, which come with
  the call and are kept nowhere. The scan reads every text that goes along (a project's files and
  their names, the description, the tags, the copy's name), however a word is written there: in
  another case or with other accents, apart by a space, a dash or nothing, or as a URL, HTML or a
  string in code has it. The original is scanned with it, so a credential known there is found in the
  copy too, and is covered in both before anything is told.
- **One rule for a password** *(call, ticket 95)*: a word for one, then its value, whatever stands
  between them (`**Password:** x`, a table's cell, `cfg["password"] = "x"`), and `user:x@host`. The
  scan leans to finding: a false finding costs a click, a miss a password. A type, a placeholder, a
  variable and an empty value are none.
- **One set of shapes** *(call)*. A token, a private key, a connection string, the password that SQL
  sets and an address's code are known by the patterns of `toft.core.redact` alone, for the scan as
  for what hides secrets in a log. A new shape is one line there. The scan adds what leans to finding,
  and a key in PuTTY's own format, which a log is not looked through for: it can be longer than one
  pattern may take there.
- **What it can't know** *(call, ticket 95)*: a person's name, a figure, a rule only that employer
  has. The README says so, and to read each copy once. What it can't read (a picture, a long text in
  base64, a letter that only looks like a Latin one) is a note on the thing that holds it.
- **The owner confirms.** `tenant.promote(items)` is a dry run by default, in a terminal and in
  the console: it lists what would be copied and every finding. The copy needs
  `confirm=True`. Only the owner's own call promotes: no job, module or plugin does.
- **Personal is asked first** *(call, ticket 95)*. Whether personal takes a copy, its name and its
  text, is for the operation that makes it to say: `docs.new`, `query.save`, `pipeline.save`,
  `runs.preset_save` and `storage.create` each have a `dry_run` that refuses what the call refuses
  and keeps nothing. Promote asks them, in its dry run and again before it makes the first copy, so
  what personal refuses is told with the findings; no rule of theirs is written again in promote.
  Neither history has the asking.
- **A pipeline goes after the queries it runs** *(call, ticket 95)*. A save pins a saved query at the
  revision it is at, so the copy leaves out the tenant's `rev` and `sha256`, and personal writes its
  own. A query that comes along is copied first. Personal doesn't have it yet when it is asked, so it
  is asked about a query of no consequence in that step; a query that stays is refused by personal,
  unless it has one of that name.
- **One by one** *(call, ticket 95)*. Every copy is looked at before the first is made; then each
  is made by itself, as no transaction spans the modules, all in one session of personal's. The
  first that fails stops the rest, and the call says which were made. As a name that personal has is
  refused, the same call again never makes a second copy.
- **Links in a text** *(call, ticket 95)*. A `[[name]]` of the tenant's becomes plain text (its
  `|words` when it has some), and `[[personal:name]]` becomes `[[name]]`. A link in a copy is
  personal's to read, so the dry run says which of them will name nothing there.
- **What stays behind** *(owner, ticket 93)*. What a query or pipeline names (a profile, a table,
  another saved thing), and the profiles a project's `[tool.toft.secrets]` names, are not copied
  with it: the dry run warns of each. No link is copied either,
  and a task never goes, by itself or with the document it is linked with: the dry run says how many
  things of each type one is linked with *(call, ticket 95)*. A name that personal has already is
  refused until the copy is given another. An archived tenant can still be promoted from: promote
  changes personal and nothing in the tenant, so it is not `TENANT_ARCHIVED`
  (`changes_tenant = False`), and only its run is recorded there *(call, ticket 95)*.
- **No trace of the tenant.** The copy is made through personal's own operations, with new
  ids, no links to tenant artifacts, and no tenant name in it. A project's files are copied
  without its git history (a fresh repository with one commit). The tenant's run history
  records the promote; personal's records only that the items were created. The tenant's run has a
  child for each copy, which names its id in personal; personal's run has no parent, and nothing that
  says where it came from. No run keeps what matched *(call, ticket 95)*.
- **Who owns it *(owner)*:** the `tenants` module, the one module that works across tenants. It
  gets a `TenantGateway` from the session *(owner)*, as `runs` gets the run store and
  `runtimes` gives the executor: a narrow way to dispatch operations in a session of
  another tenant's, recorded in both, or only to ask them (`dry_run`), recorded in neither. Only `tenants` may use it (`GATEWAY_OWNED` for any
  other module). It reads no catalog directly. From a tenant it reaches personal alone
  (`LEVEL_OUT_OF_REACH`), and nothing while `TOFT_TENANT` holds the process to its tenant
  (`TENANT_LOCKED`). While it is open, for a dry run too, the other level counts as in use, so it
  is not restored meanwhile, and it does not open while that level is being restored *(call, ticket
  95)*.

### The global view

For each tenant and for personal, side by side *(owner)*:
- **Facts:** when it was created, when it was last active, its status (active or archived),
  storage used, and how many documents, tasks, projects, lake tables and runtimes it holds.
- **Trends**, by day or week: runs, failed runs and job time; tasks done, open and late;
  documents created and changed; lake size and its growth; hours in meetings and in time
  blocks.
- **The global schedule:** personal's entries in full and each tenant's entries as busy-only
  blocks, with no title or detail.
- **Only counts, dates and durations** leave a tenant. Each module that keeps records answers
  with a hidden S0 operation that returns counts *(call)*; the `tenants` module asks each
  tenant in turn and keeps no copy of the answers.

How it is built *(call, ticket 96)*:
- **`tenant.overview [NAME] [--by week|day|month] [--sizes]`** tells `levels` (the facts), `trends` (a
  line a week, a day or a month) and `unread`. Screen 34 shows its answer, and screen 32 shows two
  columns of it. **`tenant.week [DAY]`** tells when the owner is busy in a week. Both are S0, leave no
  run anywhere, and nothing of them is kept.
- **A module tells by its `tally`** (`ModuleSpec.tally`, the operation `<module>.tally`), of a base
  that is made for this alone. Which numbers there are stands in one list in `toft.dispatch.tally`,
  and each has one module that tells it. The gateway has a way of its own for it that names no
  operation (`TenantGateway.tally`), so nothing else can be asked across levels, and only by the
  commands that run with no tenant: a tenant's session reaches no other level this way.
- **One gate** (`toft.tenants.gate`) lets an answer out: the numbers and moments it knows, by their
  type and within what a level may come to, and nothing else. A module whose answer has more in it has
  given none. Of a failure only a code goes on, of a short list; its message and its hint, which name
  files and scopes, stay. What a module prints or logs is not held back, so none does while it counts.
- **A tenant's entry is a time and a length.** The schedule tells its meetings and time blocks in moments,
  to the minute, and its whole days in days; not which of the two an entry is, nor that two are of one
  series. What takes no time is not in it, nor in the hours of the trends: a deadline, and an entry that
  is said to take none (`free`), as a birthday. An archived tenant has no week. A series counts on each
  day that it falls on, and as one of the entries that a level holds.
  `tenant.week` tells personal's in the same way: in full they come from personal's own schedule, which
  the console asks beside it and shows in the same grid.
- **A look changes nothing.** The level's catalogs are opened to be read alone, so none is made or
  brought up to date. A level that is being restored is said to be at once, and never settled.
- **A level that can't be read costs its own numbers alone**, and a module its own: they are not known
  (null, `–`), never 0, and the reason stands beside them. So is what a lake holds whose folder is gone,
  or that can't be looked into whole. The numbers of a catalog that an older toft wrote are not known
  until that level is opened once. What another program has locked is waited for half a second a level
  and not known then; the page asks for it again soon.
- **What helps goes by the reason.** For a level that isn't there it names no command of that level, as
  each is refused (`LEVEL_MISSING`).
- **Screen 34 draws them**: the sizes, the lakes' growth and the hours of a month, a table with a column
  for each level, the week, and bars of the last nine weeks or fifteen days, one scale for all levels,
  with their numbers under them. A part that is on its way, or can't be read, says so in its own place,
  and what is picked is in the address.
- **The week** names what overlaps, of whichever levels, and a day of it is a list: with what each entry
  overlaps, and which half hours personal's working hours have left once the tenants took theirs. When
  not every entry could be read it says so, and says no hour to be free.
- **Quick and slow apart.** What the files take and how the lakes grew takes longer the more there is,
  so it is told only when it is asked for (`--sizes`).
- **Days** are this computer's, from midnight to midnight, and a week begins on Monday, as the
  schedule's does. A run counts on the day it began; a job's time on the days it worked; the hours of
  meetings and time blocks on theirs, up to now, two at once both with their own. A job that was killed,
  or still runs, has no time that is known: it is counted beside the time of the others.
- **A document that was changed** is one of each day, of each week and of each month that it was changed in,
  however often it was saved: so weeks are not added up.
- **A level is told from** the day it was made on, or from the first thing in it: one that was restored on
  another computer keeps its weeks.
- **Late** is what `work` says is late, as everywhere (see "Late and to chase"). **Failed** is another
  number than Today's: every run that failed in that week, also one that ran well later. The page says so.
- **What is worked out:** toft keeps no history of the tasks, so what was open and late on a day gone
  by comes from when each was made and closed, and the day it is due now. A lake's size comes from its
  tables' own versions: a dropped table is in none of the days, and a day before the oldest version
  kept is not known.
- **Last active** is the end of the last run in the level, but for a tenant command: to show, archive or
  colour a tenant is no work in it. Of a run that was killed only its beginning is known.
- **Held to a tenant** (`TOFT_TENANT`), the console is told so: it asks for none of personal's entries and
  says that they are not there.
- **What a list doesn't show isn't counted**: the trash, what is archived, and a subtask by itself.

## Sessions, tenants and the CLI

### Sessions *(owner)*

A session is one notebook's, script's or CLI command's time with toft: one Dispatcher bound
to one tenant, an environment, and the jobs it started.

- **Opening one.** `toft.init(token=None, *, tenant=None, environment=None,
  **module_configs) -> Session` opens a session (or resumes the one `token` names, below),
  makes it the process's current session and returns it. Tenant and environment are
  keywords: `toft.init("acme")` is refused (`NOT_A_TOKEN`, hint `toft.init(tenant="acme")`).
  After that, calls need no `with` block and no object:
  ```python
  import toft
  toft.init()                       # the tenant comes from the notebook's folder
  toft.use(environment="prod")
  orders = toft.dataset["sales.orders"]
  toft.current()                    # tenant, environment, token, expiry, running jobs
  ```
  `toft.<group>` reaches the current session's facades; the returned `Session` works the
  same way (`s.dataset[...]`). Calling `toft.<group>` before `toft.init()` fails with
  `NO_SESSION` and the hint `toft.init()`.
- **Scripts** use the same call as a context manager, `with toft.init() as s:`, which closes
  the session at the end of the block. `toft.session()` is removed: there is one way in.
- **The CLI** opens one short session per command. It has no token and is never resumed.
- **Which tenant.**
  - A notebook kept in a tenant's notebook folder belongs to that tenant, and `init` takes it
    from there. Asking for another tenant is refused (`TENANT_MISMATCH`), and so is resuming
    another tenant's token there (its hint: a fresh session, or that tenant's folder).
  - Otherwise: the argument, then `TOFT_TENANT`, then the single employer tenant if exactly
    one exists (personal isn't counted). Otherwise `TENANT_REQUIRED`. An unknown tenant gives `TENANT_NOT_FOUND`.
  - **A session never changes tenant.** `toft.use(tenant=...)` works only before the
    session's first call; after it, a switch is refused with `TENANT_LOCKED` and the hint to
    restart the kernel. Data already read sits in the kernel's memory and must not reach
    another tenant.
  - When `TOFT_TENANT` is set (by a launcher, or by `notebook.start` for JupyterLab's
    kernels), any other tenant is refused
    (`TENANT_LOCKED`).
  - Every path argument (`storage.copy_in` sources, `outside=` files) is refused if it
    resolves under `TOFT_HOME/tenants/` outside the session's own tenant
    (`OTHER_TENANT_PATH`), personal's read-only paths excepted.
- **The environment** can change at any time with `toft.use(environment=...)`. A session with
  no environment resolves only untagged profiles (see "Vault and connectors").
- **The token.** Every notebook and script session gets a token, its id (a ULID), recorded by
  the `sessions` module with the tenant, environment, the notebook that opened it (when the
  kernel can tell: JupyterLab's and VS Code's own variables name the file), the process id,
  when it opened, its last call and when it expires. The token is not a password: any code on
  main's Python can open a session anyway, so it may appear in output.
- **Resuming after a kernel restart.** `toft.init()` in a notebook looks for that notebook's
  open session. When there is one, it **finishes** it:
  - closes its cursors and connections, because the kernel that held them is gone;
  - hands its running jobs to the new session, so their results still arrive and their
    effects are applied;
  - carries over its tenant and environment (an environment named in `toft.init()` wins over
    the one carried; `TOFT_ENVIRONMENT` does not);
  - clears its temp scopes once its jobs end, then closes it.

  `toft.init(token)` finishes any open session the same way (one opened from another
  notebook, say), and `toft.init("@last")` takes the tenant's most recent one. A plain
  `toft.init()` with nothing to resume opens a fresh session.
- **Expiry.** A session expires after 12 hours without a call *(owner)*; a running job keeps
  it alive. An expired session can't be resumed (`SESSION_EXPIRED` *(owner)*, hint: `toft.init()`
  opens a fresh one). The next `toft.init()`, the console or
  Doctor finishes it the same way.
- **Jobs outlive the kernel that started them *(owner)*.** A worker writes its result
  envelope into the job's temp scope as well as to its channel, and runs apart from the
  kernel's process group. The session that finishes the old one takes over the job's temp scope,
  with the files it staged (see "Temp scopes"), reads that envelope (by ticket id) and applies
  its effects, each once, through the normal gates. A
  cursor is not a job: it closes with its kernel. How *(call)*:
  - **The grant record.** When a job starts, main writes the ticket's grants without a
    secret (ticket id, the effects it may have, its deferred writes and allocated ids) to the
    `sessions` catalog. The ticket itself still never touches disk. A resuming session
    checks the orphan's envelope against that record, exactly as main checks a live one.
  - **The worker's identity** (pid and start time, and on Windows its job object's name) is
    in the same record, so any session or the console can cancel the job.
  - **Output.** A job's stdout and stderr go to its run log, not to pipes, so they survive
    the kernel; a live call shows them by following the log.
  - **The sweep** skips the temp scopes of every job the `sessions` catalog lists as running.
  - **Its files *(ticket 104, call)*.** The session takes the temp scope over first and the
    job's end last: until then the job counts as running, so every sweep keeps its scope.
    While another open session has the scope, this one leaves the job to it. The deferred
    writes are judged as a live job's: against the grant record, `if_exists` and the scope's
    classification, at that moment.
  - **A session that dies as it finishes a job *(ticket 104's review, call)*,** or is stopped
    with Ctrl-C, leaves it to the next one, or to its own next call. It says that it began
    (`tries`; from then on the job can't be cancelled) and keeps what each effect gave, so
    none is applied again. The one effect that was being applied is: storage keeps each move
    out of a taken-over scope on the scope's row just before it makes it, so a file that was
    moved counts as written. Any other deferred operation must stand being run twice for the
    same call. When 5 sessions in a row end on one effect, the run ends with
    `EFFECTS_GIVEN_UP`, which names the files not written.
  - **A part of its files *(ticket 99, call)*.** Main writes a job's files in parts, and so does the
    first session that finishes a job of which nothing was told yet. If that one dies as well, the
    next ones write file by file, so that what is told, and in the end given up, is a single file.
  - **The owner is told *(ticket 104's review)*.** A session says on stderr which jobs it
    finished, how they ended and where their files are, and what it is doing when one takes
    more than 1.5 s. A job that has to wait is a note of `sessions doctor`
    (`JOB_NOT_FINISHED`), and a lock file no session can use a finding of `storage doctor`.
  - **Killed as it starts *(ticket 110)*.** A main that dies between its worker's creation and
    the ticket leaves nothing: the worker ends (see "When main dies as it starts a worker"),
    the run is `interrupted` and the next sweep takes its temp scope. Where the grant record
    was written already, the session that finishes the job tells it from a lost one *(call)*:
    main leaves an empty file, `unsent`, in the temp scope before it writes the record, and the
    worker deletes it once it has its whole ticket, before it loads or runs anything. Still
    there, nothing of the job ran: the run ends `interrupted`, never `JOB_LOST`.
  - **A run's process is told by its start too *(ticket 110's review)*.** A run that never got
    an end shows `running` while its process does, `interrupted` once that is gone. A call from
    the CLI has no session to end its run later, so the process is all there is to tell it by;
    and Windows gives a pid out again within seconds, so by the pid alone a dead run showed as
    `running` again, for good. Run history keeps when the process started beside its pid (a
    job's: its worker's), as the grant record does. A run kept before that, or whose process's
    start couldn't be read, is told by its pid alone, as before.
  - **The notebook's next session holds them *(ticket 110)*.** The session that resumes takes
    the old one's running jobs as it records itself (`sessions.open` names the session it
    carries on from), so `current()` and `sessions list` show them as its own and it doesn't
    expire while they run. Not as it finishes the old one: it isn't recorded yet then, and a
    job held by a session no record names would be shown nowhere.
  - **The trade-off.** A crash of main no longer kills its workers: a job runs until it ends
    or is cancelled. This reverses the earlier rule that nothing outlives the job object's
    handle (see "The worker's process"). How cancel reaches an orphan on Windows is left to
    the builder, with a test that kills main mid-job.
  - **A job whose deferred write holds a secret closes with its kernel *(owner, 2026-12-21)*.**
    A secret is never kept for a later session, so such a job (a deferred write whose params
    hold a secret field, or a value the call met as one, in the name of a file it writes too)
    runs as a cursor's worker does: on
    Windows in a job object only main holds, on POSIX ending itself once stdin hangs up
    (`--ends-with-main`). Its grant record keeps none of its deferred writes and its worker
    keeps no result file. If main dies, a later session records the run failed,
    `JOB_ENDED_WITH_MAIN`, whose hint says to look at the run before it is called again, as a
    lake table the job had written itself keeps those rows. Every other job still outlives its
    kernel.
  - **A job's end is taken, then told *(call, ticket 103)*.** Between the two its effects are
    applied and four things are written: run history, the operation that keeps how its runs end
    (a pipeline's index), new tables' artifacts and links. A main killed there left a run
    `interrupted` with every table written, and its hint said to run it again. So the job's record
    has `told`: until all of it was told, its temp scope with the worker's answer stays, what each
    effect gave is kept, and the next session goes on. Each can be told twice with one outcome: the
    first end a run gets stays, and a cancel stands over it. A main that lives and could not tell
    all of it (a locked catalog) lets go of the job, and its next call tells the rest. After 5
    tries it is let be. *Rejected:* one transaction for all of it, as these are catalogs of
    different modules; and ending the job only once all is told, as then a cancel could still win
    while its effects are applied.
  - **What is told of a worker *(call, ticket 30)*:** running, gone, or unknown (its start
    time can't be read: the system refuses). Unknown is never gone: such a job is
    reported, never collected or ended. A job's worker that main's Windows job object keeps
    from breaking away (a launcher's) ends with main too: its run warns `JOB_ENDS_WITH_MAIN`
    as it starts.
  - **Its log is scrubbed in the worker *(call, ticket 30)*.** After a restart main can't know
    the call's secrets, so the worker pipes its descriptors 1 and 2 through a thread that
    scrubs what comes across writes before the log file: nothing unscrubbed is written to
    disk. A session that finishes the job reads the whole log, redacts it, then cuts it.
  - **Who finishes a job *(call, ticket 30)*.** Only a session of the job's own tenant and
    environment, so its writes are recorded as its own. A session finished by a CLI command,
    whose session is not recorded, keeps its running jobs: `sessions list` still shows it
    with them, and `sessions doctor` notes each (`JOB_UNHELD`) until a session finishes it.
  - **`current()` records no run *(call, ticket 30)*.** It reads the session's running jobs
    with a hidden step of the session's own (`sessions.held_jobs`), so `@last-run` stays on
    the user's call.
- **Temp scopes.** Every session sweeps its temp scopes when it opens and when it closes (see
  "Temp scopes"). A finishing session's temp scopes stay while its jobs run.
- **Module configs travel in the ticket** (see "Planning a call"). Configs are typed and never
  hold secrets.
- **Seeing sessions.** `sessions.list` (and the console's Runs and jobs screen) shows each open
  session: its notebook, tenant, environment, jobs and expiry, with `sessions.finish TOKEN`
  ("finish now").

### Tenants

- `toft tenant create|list|show|archive|unarchive|set-colour|settings|set-promote-words|undo-settings`.
  These are the only operations without a tenant context, and they own `TenantCatalog`. The last
  three also run in a session of the tenant they name, which reaches no other tenant's settings.
- **A number and a colour *(owner, ticket 112)*.** A tenant gets both as it is made, and an archived one
  keeps them. The number is for good and is its key in the console: personal is 1, Global 0, and a new
  tenant takes the lowest free one. The colour is one of eight, the first that no other tenant has;
  after eight tenants, the one that the fewest active ones have. `set-colour` gives a tenant another,
  and swaps when a tenant has it, in one transaction. Personal's colour is its own. *(call, ticket 134)*
  The tenant's run says which colour it got and had, and never which tenant it swapped with, as no
  tenant's history names another. A list from before got its numbers by name, personal first, which is
  how the keys went until then. That goes one way and toft makes no copy, so the tenants README says
  what to copy before it. A backup has both in its manifest, and none of it among the settings: a toft
  from before there were any would take them for two settings, and its undo would put back one of those.
  A restore takes neither from another tenant, and says what it changes. A colour that a toft doesn't
  know, as a later one gave it, shuts nobody out: the tenant has it by name, and grey in the console.
  `tenant promote` runs in a session of the tenant it copies from.
- **Tenant settings** hold the promote word list. They are records in `TenantCatalog`, set
  through operations, never a settings file. The words show in that tenant alone, where a change
  also names those it took away, as promote looks for them no more; every other answer, error and
  run has how many there are. What a change replaced stays in the record for
  Undo, for an hour: then no answer has it, and the next change of the tenant list erases it from
  the disk. A read erases nothing.
- **In run history** *(call, ticket 94)* a tenant command stands with the tenant it names, reads
  too: `create` is its first run. `tenant list`, a refused `create`, a tenant that is not there and,
  while `TOFT_TENANT` is set, any other tenant leave none, as they belong to no history it may write.
- **Archiving** *(call, ticket 94)* stops what comes after it. An open session goes on as it began;
  the console opens its own again. What still runs goes to its end. A job that has ended with its
  session gone **waits**: its run and its temp scope stay as they are, and the first session after
  the tenant is brought back finishes it, so an archive never loses what a job made. Archiving says
  how many runs go on and how many jobs wait. A document's text that was typed and not saved yet
  waits too: on its page, or in the console when the page was closed, for as long as that runs. The
  tenant's secrets stay in the OS keyring.
- `promote` and the global view's operations belong to `tenants` (see "Levels").

### The CLI

- `toft [--tenant T] [--environment E] <module> <operation> [--field value ...]`. Arguments are
  generated from `params_cls`. `--json` prints the result contract. An operation's dashed name
  works as well as its own (`fetch-many`, `fetch_many`).
- **Several values.** Any tuple or list param takes several values (see "Settled when it was
  built (Task 14)"). A mapping param with text keys takes a repeated `--settings KEY=VALUE`
  (each VALUE read as JSON when it is JSON and reads back the same, else as text) or one JSON
  object (see "Settled when it was built (Task 17a)").
- **Asked for in a terminal.** A required param left out is asked for; so is an optional one
  whose field is marked `ask` (Enter leaves it out; a secret one is typed hidden).
- **Files** can be given as one `dir/name` argument (see "Files: scope, folder and name").
- **Shortcuts for daily work:** `toft capture "text"` (to the current level's inbox),
  `toft log "text"` (a line in today's daily log), `toft console` (starts the console and opens
  it in the browser), `toft today`.
- **The capture window** *(calls, ticket 140)* is `toft capture --window`, and its key `toft capture
  --shortcut [KEY|remove]`, with `--dry-run`. They stand beside the operation that `toft capture` is, and
  are none themselves: a window is no run, and what it captures is one. `toft` starts at `toft.__main__`,
  which shows the window before the CLI is read; that alone takes longer than the window may.
- **Run scripts.** `run.sh [TENANT]` / `run.bat [TENANT]` set `TOFT_HOME` to the current
  folder, then start the console *(owner)* with TENANT selected when given. They set no
  `TOFT_TENANT`, so the console's tenant switcher keeps working. They keep using
  main's environment (the checkout's `.venv` from `uv sync`); runtimes never use it.
  `run.sh -- COMMAND` runs any other toft command with that home, so the first tenant of a new
  folder can be made in it; the console's first-run hints name it *(ticket 46)*.

## Storage

Storage manages files and folders only, and each folder kind's interface (a project's tasks, a
runtime's environment). It never reads, converts or reshapes data *(owner)*.

- **The one way commands run in a scope *(owner)*.** Each kind of scope brings the commands
  it needs most, ready to use: a project's tasks, lint, test, git and uv (see "Projects"),
  a runtime's environment operations (see "Environment operations"). Nothing else starts
  a process in a scope, except the `notebook` module, which starts JupyterLab (or opens VS
  Code) on its own `notebooks` scope.
- **Scoped paths *(owner)*.** Storage alone turns a name into a path and checks it stays
  inside its scope (see `toft.core.scoped_paths`). A scope belongs to one module, the only one
  that may change what is inside it. Storage never makes a scope's folder again once it was
  deleted or moved by hand: a write is refused with `SCOPE_FOLDER_MISSING` *(ticket 104's
  review)*.

### Scopes and the storage catalog

- **`StorageCatalog` tables:**
  - `scopes`: name, kind (`folder|project|lake|runtime|store|temp`, fixed at creation), status
    (`open|done|archived`), alias (lakes), classification
    (`public|internal|confidential|restricted`), purpose, owner (module name or NULL),
    created_at and updated_at. A temp scope's row also names the module it was made for and the
    session that made it;
  - `trash`: id, scope, relative path, kind, lake_table, deleted_at;
  - `project_state`: scope, scaffold commit, approved secrets (name → vault profile), last
    snapshot.
- **Scope names** are `/`-separated segments matching `^[a-z0-9][a-z0-9_.-]{0,99}$`, at most 8
  deep. Windows reserved names are refused (`core.names.WINDOWS_RESERVED`, the one list
  `dispatch.files.safe_name` uses too: `con`, `prn`, `aux`, `nul`, `com0`-`com9`,
  `com¹`-`com³`, `lpt0`-`lpt9`, `lpt¹`-`lpt³`, `conin$`, `conout$` and `clock$`, in any case
  and with any extension), and so is a new name (create, rename, move, restore as) with a
  segment ending in a dot, which Windows drops (fix round 3). The one list covers every
  name toft makes a folder or a file of: scope, tenant, dataset table
  (`toft_dataset.refs`), runtime (`runtimes.common.check_name`, a runtime's lock folder
  included) and environment names (`core.names.validate_tenant_name`), each refused as
  `INVALID_NAME`. A name made before the list grew (`com0`) is refused as well, never let
  through (final fix round). **No scope sits inside
  another scope *(owner)*:** a name whose parent path is a scope is refused
  (`SCOPE_NESTED`), so `/` in a name only groups scopes. (This changes what was built,
  where only projects, lakes, runtimes and stores were sealed.)
- **Who creates each kind.** The owner creates `folder`, `project` and `lake` scopes. Only the
  `runtimes` module creates `runtime` and `store` scopes, and only storage creates `temp`
  scopes; a top-level `storage.create` of either is refused with `KIND_RESERVED` (see
  "Runtime scopes and the package store" and "Temp scopes").

### Operations

- `create` (with `LakeConfig` / `ProjectConfig` for those kinds), `show` (`--size` reports the
  scope's bytes), `list`, `mark`, `rename`, `move`, `trash`, `restore`, `gc` (empties the
  trash);
- `mkdir`;
- **One name rule for every write** (fix rounds 2 and 3): `write_file`, `write_files`,
  `mkdir` and `copy_in` run each name of the target path through `scopes.check_names`
  (`safe_name`) before anything else, dry runs included: `INVALID_NAME`. `copy_in` checks
  every file and folder name a copied folder holds too, from the folder's own listing
  (Windows can't open `b.csv ` by its plain path, so the copy's walk would leave it out),
  and names it by its path under the target. A copy into a temp scope (`planner.stage`)
  keeps an outside file's own name: nothing is written into a scope from there.
- `write_file` (bytes, or a staged file; see "`storage.write_file`"; `dry_run=True` checks
  the target and writes nothing). An Arrow table is written by `files.write`; debox's
  `storage.write_parquet` answers that it moved there;
- `write_files` (hidden, for modules: many staged files in one call; see
  "`storage.write_files`");
- `write_staged` (hidden, for main: a part of the files a job staged; see
  "`storage.write_staged`");
- `path` (resolve for reading; `write=True` only for the owner: a module for its own scope,
  the user for every scope no module owns), `search`;
- `copy_in` (from another scope or an outside path into a scope; see "Files from outside
  toft");
- `approve_secrets`, `run`, `uv` and the Makefile operations (see "Projects");
- the environment operations (see "Environment operations");
- the temp scope operations (see "Temp scopes");
- `doctor` (see "Doctor").

### Module scopes

- Created by storage on a module's first write (`storage.path(..., write=True)` by its
  owner), as a scope of kind `folder` with `owner=<module>`. A read before that makes
  nothing: an S0 `storage.path` never writes, and the scope is `SCOPE_NOT_FOUND` with a
  hint that the module makes it on its first write *(settled in ticket 10's review)*.
- A module's scope name is its alone: the user can't make a scope by that top-level name
  (`SCOPE_RESERVED`, with free names to pick instead).
- Writes into an owned scope are refused unless `request.caller == owner` (`SCOPE_OWNED`,
  whose hint names the owning module and its operations). Reads are open to everyone.
- From a tenant, a module reads its own scope of personal's as `personal:<scope>`, for what it
  shows the tenant of personal's (a saved query's SQL) *(ticket 72)*. Any other scope of
  personal's, any other caller and any write are refused, so a param that names a scope never
  takes personal's files into a tenant's job.
- Users cannot rename, trash or re-kind module scopes; they can `mark` one (alias,
  classification, purpose).
- The vault owns no scope.

### Lakes

- A lake is a scope of kind `lake` with `owner="dataset"`.
- Every storage write inside it is refused (`LAKE_READ_ONLY`), except trashing or renaming the
  whole lake, which only the user does.
- The dataset module writes inside the lake itself, after `storage.path` resolves the folder for
  it as owner.
- Storage writes `lake.toml` (alias, classification, purpose) into the lake folder, so the
  folder makes sense without toft. `storage.doctor` finds one that is missing or out of step
  with the scope (`LAKE_TOML_DRIFT`, Task 21b).

### Owner writes, classification and cross-catalog steps *(calls, from the builder check)*

- **Owners write inside their own scope directly.**
  - **Resolving the path:** storage stays the single gate for creating, locating, moving and
    trashing scopes. A module gets a writable folder with `storage.path(scope, relative,
    write=True)`, which storage grants only when `request.caller == owner`. The module then
    writes its own files there: Delta for `dataset`, SQL files for `query`, library files
    for `docs`.
  - **Everyone else**, users included, writes only through `storage.write_file` (which
    `files.write` and every `download` use), and it refuses owned scopes and lakes.
  - **Removing a table:** `dataset.drop` child-dispatches `storage.trash(lake_table=True)`,
    which storage allows for the lake's owner; `dataset.restore` child-dispatches
    `storage.restore`, which refuses anyone else's restore of a lake table.
    `storage.trash_list` (S0) lists every trash item, oldest first, as `gc` lists one, with
    `lake_table` true for a table trashed from a lake, which only dataset restores
    *(ticket 31, call)*, `lake`, that lake's alias, and `scope_id`, the id of the scope it is or
    came from: a name can be used again, so `dataset.doctor` tells a lake in the trash by its id
    *(ticket 34)*.
- **Looking into the trash** *(ticket 130)*. `toft storage trash` with nothing after it is `trash_list`,
  with `--json` too; it keeps no run, as `runs.list` keeps none.
  - `days_left` counts to the day that a plain `gc` would take the entry, by `gc`'s own rule, a day that
    has begun among them; 0 is one it would take now. Nothing empties the trash by itself, so such an
    entry stays until somebody does. `restored_by` names the module whose `restore` brings it back:
    `storage`, `dataset` for a lake's table, or nothing for a module's own (a runtime).
  - `gc(only=[…])` takes only the entries with these ids, and of them only those that are old enough. So
    a page empties what its question named: what went to the trash while the question stood there stays,
    and one that was restored meanwhile is skipped and counted (`skipped`).
  - An entry leaves the trash under the lock of storage's catalog, restored or emptied, its files moved
    before the lock is given back. So one entry is never both, and of two restores to one place the
    second finds it taken. A restore moves with `create_from`, which never replaces what another program
    put there. Two emptyings at once share the work: each says what it deleted itself (`emptied`), and an
    entry that can't be taken is a warning, after which it goes on.
  - A name that was taken meanwhile is `RESTORE_CONFLICT`, which says what is there now, a free name in
    its hint. An entry whose scope is in the trash too gets the command that restores the scope first; one
    whose scope is there under another name is told that name, and no other scope of the old one.
- **Classification is enforced, not just stored.**
  - **Carrying it:** `Outcome.classification` carries the strictest level of the data a call
    returns: the profile's level for a fetch from a source (part of the `vault.resolve`
    answer), the scope's or the lake's for internal reads, and `internal` for a file copied in
    from outside (as `copy_in` rates it).
  - **Checking it:** `dataset.write`, `files.write`, `storage.write_file`,
    `storage.copy_in` and `storage.restore` refuse data stricter than the target scope
    (`CLASSIFICATION_BLOCKED`). A restored path's level is its scope's when it was trashed
    (the trash row keeps the scope's row), checked against the scope as it is now.
  - **Override:** a per-call `allow_classification=<level>` overrides one write. It is
    recorded in the run and never stored in a saved document.
- **Steps that touch several catalogs** (for example creating a scope and then registering its
  artifact):
  - the owning record is written first and the artifact registered second;
  - if the second step fails, the handler undoes the first when that is a single local undo
    (delete the new row and folder);
  - otherwise the run records the gap as a warning `ARTIFACT_MISSING`, and `artifacts.doctor`
    re-registers it. A module's own scope is made by the first call that writes there, which asks
    `storage.path` for a folder and no more: the warning is that call's too, without its handler
    handing it on (`Handler.warns_caller`);
  - what is kept under its artifact's id (a saved query, a pipeline) registers the artifact
    first, and never takes it back: another save may have just found it *(ticket 107)*. A failed
    first save leaves it with no revision, and the next save of the name completes it.

### `storage.write_file`

- It takes bytes, or `staged`: a file inside a temp scope, moved into place in one rename
  (`NOT_STAGED` for any other path). Large files are never held in memory.
- `if_exists` is `fail` (`FILE_EXISTS`, listing the files), `overwrite` or `skip`. A link that
  leads nowhere is in the way whatever it says, as a folder is (`FILE_EXISTS`).
- **A file that came since the test is never replaced under `fail` or `skip`** *(ticket 36)*:
  it stays, and the write is `FILE_EXISTS`. The move itself refuses it
  (`ScopedPath.create_from`, or `open("xb")` for bytes), so no gap is left: Windows' rename
  never replaces, and elsewhere the file gets its new name as a hard link, which never
  replaces, and then loses the staged one. On a volume without hard links (exFAT) it is
  looked for once more, right before the rename. `overwrite` replaces it.
- A path whose nearest existing part is a file (`a.txt/b.txt`) is `NOT_A_FOLDER` (CONFLICT),
  in the write, its dry run (`write_action` decides both) and `storage.mkdir`.
- Every name in the path goes through `safe_name` first (`scopes.check_names`, fix round 2):
  one it changes or refuses is `INVALID_NAME`, on every platform. That is a character
  Windows forbids (`b.csv:stream` writes a stream, `b?.csv`, a NUL), a backslash, a trailing
  dot or space (Windows drops it), a device name (`nul`, `com0.txt`; the one list in
  `core/names.py`) or more than 255 bytes. Before, `nul` and a NUL character failed in the
  file system as `UNEXPECTED_ERROR`. `..`, a drive and an absolute path stay the gate's
  (`PATH_OUTSIDE_SCOPE`). The hint says the rule in the one wording
  (`dispatch.files.WINDOWS_NAME_RULE`, final fix round) that `check_folder`'s hint, a file
  `to_name`'s (`files.write`, `files.pack`) and `ARCHIVE_UNSAFE_NAME`'s hint give too.
- A path longer than the system allows (`core.paths.path_too_long`: winerror 206, or 3, or a
  plain `ENOENT` of `open`, for a path of 260 characters or more while Windows' long paths are
  off; `ENAMETOOLONG`) is
  `PATH_TOO_LONG` (RESOURCE) with `LONG_PATHS_HINT`, whether making a folder, writing the
  file or moving a staged one in fails (`write_atomic`, final fix round; before, it was
  `UNEXPECTED_ERROR`). So is one that a call meets anywhere else: the Dispatcher says it of an
  error that no handler expected. No folder made for it stays: `_mkdirs` undoes what it made when one
  fails. Core can't tell whether long paths are on, so a dry run says `would_write`.
- Its report has `path`, `scope`, `rel_path`, `size`, `sha256` and `action` (`written`,
  `overwritten` or `skipped`). A skipped file reports what is on disk.
- `dry_run=True` (Task 24a) runs the gate, the level check and `if_exists`, and the source
  given (a missing `from_file`, text for bytes, a `staged` path outside a temp scope), then
  writes nothing: `action` is `would_write`, `would_overwrite` or `would_skip` (with the
  `size` and `sha256` of what is there), or it fails as the write would. With no source it
  checks the target alone, which is how `files.write` asks before it reads a row.
- Run history keeps `action` and `dry_run` (fix round 1), so a dry run's child run reads
  apart from the write in `toft runs show` and `runs list --where dry_run=true`.

### `storage.write_files`

Many staged files in one call: a `write_file` child per member would make `files.unpack` two
runs per member, 4,002 for 2,000 members. Hidden: modules call it, the CLI and the facades
leave it out.
- Params: `scope`, `names` (each file's path under `dir`), `dir=""`, `staged` (internal: a
  folder in the caller's temp scope holding each file at its name, needed unless
  `dry_run`), `if_exists`, `allow_classification`, `classification` (internal) and
  `dry_run`.
- **Every target is tested before the first write**, with `write_file`'s own code and in its
  order, each step for every file before the next *(ticket 36)*: the names (`INVALID_NAME`,
  naming the file by its place among the names), the gate (`SCOPE_OWNED`, `LAKE_READ_ONLY`,
  `RUNTIME_MANAGED`, `TEMP_MANAGED`; a name or a link that leaves the folder
  `PATH_OUTSIDE_SCOPE`), the level (`CLASSIFICATION_BLOCKED`) and `write_action`
  (`FILE_EXISTS`, `NOT_A_FOLDER`, a skip). No scope lies inside another, so the scope's gate
  and level are asked once. Each file keeps its own path, so `FILE_EXISTS` offers no free
  names: its hint names `if_exists` and writing into an empty folder, or, for a folder or a
  link that leads nowhere in a file's place (which no `if_exists` passes), moving it. Two names for one file (in
  another case where case does not matter, an accent written two ways, or through a link that
  stays in the scope) and a name that is a file and a folder of another are `INVALID_PARAMS`.
  Then each staged file to write must be a regular file inside `staged` (`NOT_STAGED`;
  `staged` itself a folder in a temp scope of the session) and exist (`FILE_NOT_FOUND`). A
  refusal names the file's path in the scope; nothing is written.
- A folder's real place is found once for all its files: finding it is what takes the time on
  Windows. Testing 10,000 targets takes 1.2 s there and moving them a minute; asked for each
  file on its own, the test of files that are there took 41 s.
- **Then each file is moved into place**, its folder held from one file to the next
  (`HeldFolders`), without a hash: the report has none. Moving thousands takes seconds, so
  under `fail` and `skip` a file that came since the test is never replaced, as
  `write_file`'s: it stays, and the call stops at it with `FILE_EXISTS`. A failure once a file
  is written is `PARTIAL`: the error keeps its code and category (a full disk `DISK_FULL`,
  another `OSError` `WRITE_FAILED`, naming its type only), its message adds "N files before it
  were written", and its hint starts "Trash them with toft storage trash SCOPE PATH (each path
  in `written`), or keep them and run the call again with --if-exists RULE". The rule is the
  call's own: `overwrite` after `overwrite` (`skip` would keep the old files and say
  success), `skip` after `fail` or `skip`. Nothing is deleted (A8). A failure before any
  write is the error as it is.
- `dry_run=True` runs every test (and the staged files', when `staged` is given) and writes
  nothing; `actions` maps each path to `would_write`, `would_overwrite` or `would_skip`.
- Report: `scope`, `written` and `skipped` (paths in the scope; a dry run's would-be),
  `written_count`, `skipped_count`, `bytes` (written; none in a dry run),
  `classification_override`, `dry_run`. Run history keeps the counts, `bytes` and `dry_run`;
  the params row keeps `names` as `"<N not recorded>"` (the `unrecorded` metadata), never the
  names.

### `storage.write_staged`

*(ticket 99)* The files a job staged, up to 100 of them in one call, each written as `write_file`
writes one. Main calls it as it applies the effects of a job; it is hidden, and only a child call.
- Params: `scope`, `paths` (where each goes), `staged` (internal: each file, in a temp scope of the
  session), `source_names` (internal, for run history), `if_exists`, `allow_classification` and
  `classification` (internal).
- **In order, each with `write_file`'s own code and words.** The first that can't be written ends the
  call: `PARTIAL` once one before it is there. That is the difference to `write_files`, which tests
  every target first: here each file has a grant of its own, and what a call says of its files must not
  depend on how they were cut into parts.
- **Each place is looked at again right before its file is moved**, as another program may have made or
  deleted a file there since the part began: `skip` then skips it and goes on, and `overwrite` says
  `overwritten`.
- **What makes it faster:** the scope, its gate and its level, the catalog and the folders are looked for
  once, and there is one run in history for the part.
- **Killed in the middle of a part.** Before the first file is moved, the moves of all of them are noted
  on the temp scope's row, with what the report says of each: one write to the catalog for the part. The
  session that finishes the job tells by it which files were moved, whether it writes a part or a file
  alone, and carries the notes on until the part is told. The notes of the part before stay beside them:
  what became of it may not be kept yet, as another program held the `sessions` catalog. It is then kept
  with the next part.
- Report: `files` (what `write_file` reports, for each), `written_count`, `skipped_count`, `bytes`. Run
  history keeps the three numbers, and in the params where each file went and where it came from: the
  download's own run keeps no row for each file.

### Temp scopes *(owner)*

A temp scope is a storage scope of kind `temp` that holds one call's buffers and is thrown away
after it.
- **What uses one.** Every runtime call gets one, and an open cursor keeps it. The worker
  writes the call's output values there as Arrow IPC files. A `download` stages its files
  there before storage moves them into place. A shortcut (`transfer.fetch_all` on a remote
  CSV) buffers the whole download there, then reads it with `files.fetch_*`.
- **Where.** `tenants/<t>/temp/scopes/<id>/` (0700), on the same disk as `files/` (the trash
  already needs that), so storage moves a staged file into a user scope with `os.replace`. It
  is a row in `scopes` with kind `temp`, the module it was made for, and the session that made
  it *(call)*. `temp/scopes/` itself is made as a session takes its lock, with
  `temp/sessions/` (never through a link), so a call's scratch made and discarded later
  leaves the tenant's folder as it was *(ticket 31's review: removing it with the last scope
  out raced another session's create)*.
- **Who.** Only storage creates or deletes one, through hidden, child-only operations (a
  top-level call gets `CHILD_ONLY`). They are S0 (a fetch still runs on an archived tenant) and
  not recorded in run history (they are part of the call that needs them):
  - `storage.temp_create(purpose, session)`: dispatched by the executor (as `runtimes`) for
    each ticket, with its Dispatcher's `session_id`. The scope is named by its id. A module
    that needs scratch space in main, with no executor in the call, dispatches it as itself:
    files' download, and `dataset.write`'s dry run, which tries an append's columns on an
    empty copy of the table there *(ticket 31, call)*;
  - `storage.temp_discard(scope)`: only by the module it was made for (`SCOPE_OWNED`
    otherwise), in the session it belongs to; a scope that is gone already is no error;
  - `storage.temp_take_over(scope)` *(ticket 104, call)*: only by the runtimes module
    (`NOT_FOR_CALLER` otherwise), as a session finishes a job whose kernel is gone. The
    scope's row then names this session. Refused for a scope made for another module
    (`SCOPE_OWNED`), for one of no job that ended and waits to be finished in this tenant and
    environment (`JOB_NOT_ENDED`), and while the session it belongs to is open
    (`SESSION_LIVE`): storage holds that session's lock as the row changes hands, so of two
    sessions at once one has it. A scope that is gone already is no error;
  - `storage.temp_sweep(session, closing=False)`: dispatched by the session for itself
    (`Dispatcher.session_call`, caller `session`); a module gets `SESSION_ONLY`, and no
    module may be named `session` (`MODULE_NAME_RESERVED`).

  A session uses, discards and sweeps its own temp scopes only: a `session` that is not the
  Dispatcher's `session_id`, or another session's scope, is refused with `SESSION_MISMATCH`.
  The one scope that changes its session is that of a job it finishes for a session that is
  gone, which it takes over first. So no session holds another one's lock, uses its scopes or
  removes them while it is open.

  A top-level `storage.create --kind temp` is refused with `KIND_RESERVED`. The worker writes
  inside its own temp scope only; in main, `storage.copy_in` into it is allowed for the module
  it was made for (`planner.stage`). The owner can `list` and `show` temp scopes, to look while
  a call runs, and nothing more (`TEMP_MANAGED`).
- **When it goes *(owner)*.**
  - Storage discards it when the fetch is done: the value is released, the cursor is closed,
    or the call failed.
  - **No exceptions *(owner)*.** Nothing keeps a temp scope once its job is over. The only
    folder that stays is one the OS refuses to delete (a file still open on Windows), and
    the next sweep removes it.
  - Every toft session (a notebook, a script, a CLI command) sweeps when it opens and when it
    closes. It discards its own leftovers, and those of sessions that are gone. A session
    closed while a call of its own still runs (on another thread) sweeps once that call has
    ended: the call keeps its temp scope and the session's lock until then *(call)*. The
    sweep when a session opens stops after about a second, between two deletions, so a big
    temp scope never holds up a session's start (sweeping 10,000 files took 11.5 s); the
    rest waits for the next sweep, and `storage.doctor` reports the backlog
    (`TEMP_BACKLOG`) until a sweep finishes. The sweep when a session closes has no limit
    *(call)*.
  - A session counts as gone when it no longer holds its lock file
    (`temp/sessions/<id>.lock`). So a second notebook that is still open keeps its temp scopes
    *(call)*. The first temp operation of a session takes its lock, and storage holds it until
    it shuts down with the session; the OS drops it when the process dies.
  - A released value's scope is discarded at main's next safe point: the start or the end
    of any top-level call (`Executor.drain`), never in the middle of one, since the GC can
    free a value anywhere. So `del` and the next call of any kind give it back, and a value
    dropped while a call runs goes when that call ends *(ticket 27 review)*. A session
    dropped without `close()` leaves its temp scopes to the next session's sweep.
  - The sweep also removes what no row owns: anything in `temp/scopes/` without a row,
    whatever its name (a row is written before its folder and deleted after it, and toft
    puts nothing else there), and anything in `temp/projects/` that names no project (a
    project's runs keep their temporary files in `temp/projects/<scope id>/`; one a trash
    could not remove, or a crash left, goes here). A project's folder is made before its
    row is committed (its first commit runs in `storage.create`), so the sweep reads the
    projects under the catalog's write lock, waiting for a project being made *(call)*. A
    link there is removed as a link, never followed. What it can't remove, `storage.doctor`
    lists (`TEMP_LEFTOVER`). One sweep at a time removes what no row owns, holding
    `temp/leftovers.lock`; another at the same moment leaves it to that one, as two that
    empty one folder each fail on what the other holds *(ticket 104, call)*.
  - The executor asks storage for a call's temp scope, as it asks storage for everything else.
    A crashed session's leftovers go at the next session's sweep.
- **Windows.** A value file that is still memory-mapped can't be deleted. A failed discard
  keeps the folder and the row (marked `discard_failed`, with the problem) for the next
  sweep. `temp_discard` then warns `TEMP_NOT_REMOVED`, with storage's fix as its hint, and
  its report says the problem (`report["problem"]`): `TEMP_BUSY` (a file in it is open),
  `TEMP_ACCESS_DENIED` (toft may not delete a file in it), `PATH_OUTSIDE_SCOPE` (a link on
  its way leads elsewhere: nothing is deleted through it), `TEMP_BAD_NAME` (a row named the
  way toft never names one: nothing is deleted for it), `TEMP_READ_ONLY_LINK` (a read-only
  hard link that Windows before 10 1809 can't delete as it is; toft never clears the mark,
  which the file's other names share) or `TEMP_DISCARD_FAILED` (anything else). A read-only
  file is deleted as it is, on Windows through `FileDispositionInfoEx` *(call)*. A fix never says to delete a folder that leads elsewhere through a link: it names
  the link to remove, inside `TOFT_HOME`. A session's own sweeps say nothing about what
  stays (a debug log on `toft.session` has it, and a sweep that fails leaves the session
  working): `toft doctor` (`storage.doctor`, which exits 5 when it finds anything) lists each
  one with the fix for its problem (for a busy file: close the session that holds it; the
  next toft command sweeps it).
- **What it is not.** Never an artifact, never backed up, never a project. Its contents take
  the classification of the call that made it, so a shortcut's `files.fetch_*` keeps the
  source's classification.

## Where work runs

- **Main:** the CLI, the console and the main notebook. It is not a runtime. Its notebooks run
  in JupyterLab or VS Code on main's Python (see "Notebooks"), and `toft` is importable there.
- **Project:** the owner's own code and venv, worked on in VS Code (ADR 0005). Its
  environment holds no `TOFT_*`, no token and no toft on the path. Main reaches a project
  only through storage, never the reverse (see "Projects").
- **Runtime:** a managed place to run jobs only, changed only through `runtimes` commands
  (see "Runtimes"). No notebook runs in one.
- **Data flow:** data goes into a project through `storage.copy_in` or `files.write` (which
  replaced `storage.write_parquet`), into its `inputs/`. Main reads a project's results from
  its `outputs/` through `storage.path` and `storage.list`, or `files.fetch_*` of a file. A
  project has no route back.
- **Strict separation *(owner)*.** Environment operations refuse a `project` (`NOT_A_RUNTIME`),
  and `storage.run`, `storage.approve_secrets`, `storage.uv` and the Makefile operations refuse
  a `runtime` (`NOT_A_PROJECT`).

### Project boundary strength *(owner: personal use, hygiene level)*

- **The boundary prevents mistakes, not hostile code.** Project code runs as the same OS user,
  with a clean environment: no `TOFT_*`, toft not on its path, and only its approved secrets
  in a run toft started. It is not sandboxed.
- **A run's temp folder lies under `TOFT_HOME`** (`temp/projects/<scope id>`, its `TEMP`), so
  a task can find toft's catalogs from it: kept, as the boundary stops mistakes, not a search
  *(ticket 39 review)*.
- **The project is given no pointer to toft.** No file git keeps names a path of the
  machine: VS Code's buttons call `toft` by name from the owner's own PATH, and name the
  tenant or `TOFT_HOME` only when toft would not take them by default, in a git-ignored
  `.vscode/tasks.json`. That stops a mistake, not a search: a process running as the owner
  could still find toft on disk (its default home is `~/.toft`). Real isolation is the
  runtimes' job *(call, ticket 37 review)*.
- **VS Code's terminal is the owner's own tool.** It can run anything in the project, and
  toft does not try to stop it (ADR 0005). Only runs toft starts are recorded, and only they
  get secrets.
- **Secrets the project asks for** must be approved before a run (`SECRET_NOT_APPROVED`), and
  approval is the owner's act. They reach the project as environment variables of a run toft
  starts (a project task, a test, or a debug run), and nothing else from toft does.
- **Approving secrets asks for confirmation** when run from an interactive terminal
  (`approve_secrets` prompts with the profile names). Non-interactive callers must pass
  `confirm=True`. The README states that anything able to run toft in main can approve. A caller
  that showed the owner the table first gives what it showed (`seen`), and nothing is approved when
  the file asks for something else by then (`SECRETS_CHANGED`) *(call, ticket 50)*.
- **Upgrade path:** an OS sandbox or a separate user per project, if toft ever leaves personal
  use.

## Artifacts (module `artifacts`)

- **`ArtifactCatalog`:**
  - **`artifacts`:** id (ULID), type, module (owner), name (unique per type among active
    artifacts, below), made_in (`main` or the id of the project scope it was made in, shown
    by the project's name now, so a rename never leaves it stale; renamed `made_in` *(call)*,
    since nothing is migrated), description, tags (JSON array; a tag may be nested,
    `oracle/performance`), classification, status (`active|archived|superseded`),
    superseded_by, archived_because (`chosen`, or `gone` when its module's thing went: doctor
    makes only those active again), stage (below; empty for types without one), unsorted (set
    while the item waits in the inbox), created_at, updated_at;
  - **Names** are kept in NFC, as scope names are, and are unique per type among active
    artifacts by their `casefold()`: `Report` and `report` are one name, and so are NFC and
    NFD `café` *(call)*. A module can let the artifacts of a type share names
    (`ModuleSpec.shared_names`) *(call, ticket 57)*: a task that repeats has one title each
    week, and two tasks may each have a subtask "Test it". Such an artifact is named by its id;
    its name does where one active artifact has it, and is `ARTIFACT_ID_AMBIGUOUS` with a list
    of them where several do. Numbering the names apart was refused: the owner would read
    "Test it (7)";
  - **`links`:** id, source_id, type, target, created_at, written_by (`owner` or the module
    that wrote it);
  - **`former_names`:** what an artifact was called before *(ticket 52)*. A `[[former name]]` in a
    text names it until another artifact has that name; no other lookup reads them. For a name that is
    one artifact's alone, also while it is put away (`instead_of` of `artifacts.register` and
    `artifacts.rename`: the library's files), a row whose artifact has that very name says that
    another took it *(ticket 53)*;
  - **`views`:** saved views (a name, a filter, columns and a sort), pins and recent items,
    per level *(call)*;
  - **`screens`:** what each screen of the console was left with in the level: names and values, never a
    word that was typed *(ticket 135)*. `artifacts.screen` and `artifacts.keep_screen` (both hidden) read
    and merge it, and neither is a run.
- **Search.** An FTS5 index over names, descriptions and tags. `artifacts.search` returns
  ranked matches with highlighted snippets and filters (type, kind, tag, level, stage, date), by
  the one rule for finding words (see "What the screen review settled").
  Document text has its own index in `docs` (see "Knowledge base"); the console merges both.
  - **What is in the trash is restored by its module, and by nothing else** *(call, 2026-12-26)*.
    The artifact of a scope, a lake table, a document or a library file stays while its thing is in
    the trash, archived. Making it active there gave an artifact of nothing: its page said "active",
    the scope's page `SCOPE_NOT_FOUND`. So `set_status`, `set_stage`, a `supersedes` link and its
    end, and `undo` are `ARTIFACT_TRASHED` for it, with the module's own command as the hint
    (`toft storage restore ID`), and `ARTIFACT_GONE` once the trash was emptied, or for a profile that was
    archived in the vault, which has no way back; only the module, which brings the thing back too,
    makes it active. The page of the artifact says that it is in the trash and until when, and leads
    to Restore. A module says where a thing is by a hidden read (`ModuleSpec.whereabouts`, by type),
    and artifacts asks it before the catalog is locked. Three ways were looked at. To go by
    `archived_because = gone` alone needs no read, but misses each one that was archived by hand or
    superseded before it went to the trash, and a dropped table, and has no date and no command. To
    let Unarchive restore it would make one key do two things, and a restore may have to ask (a
    taken name, a scope that is in the trash too). The read costs one call for each page. A runtime
    needs none: its artifact goes with it. One of personal's, seen from a tenant, goes by its own
    row, as a tenant reads no trash of personal's.
  - **"Nothing found" is true** *(call, 2026-12-26)*, in the search of artifacts, documents,
    queries and lookups. FTS5 takes many a page that was overwritten for one without the word. So a
    search that found nothing reads the pages its words are looked up in, and is
    `SEARCH_INDEX_STALE` when they are not as FTS5 writes them. Options: A, FTS5's own check, which
    reads the whole index and every row (2 s for 100,000 artifacts); B, a look at the head of every
    page (0.1 s, and a page that is wrong further on passes); C, this (about 25 ms, only when
    nothing was found). **C.** What a search leaves out of its hits is the doctor's to find.
- **Link types *(owner)*, one fixed list:** `explains`, `supports`, `references`,
  `derived_from`, `produced_by`, `depends_on`, `part_of`, `supersedes`, `related_to`,
  `implements`, `used_by`, `alternative_to`, `solves`, `validates` and `mentions`. A new type
  needs a change to this design, so the graph's filters stay meaningful.
  - A target is an artifact id, `run:<run_id>`, or, from a tenant, `personal:<id>` for a
    personal artifact.
  - A link may keep the `revision` of its target that it means *(ticket 98)*: the module that made
    a copy says which one it copied. The owner's own link has none.
  - **`mentions`** is written by `docs` from the `[[name]]` links in a document's text, and
    kept in step with it on every save, of each version and not of a draft *(ticket 52)*. A save
    adds what the text names and drops only what `docs` wrote; the owner's own link to the same
    artifact counts as there. The artifacts module says what a name names (`artifacts.mentioned`)
    and changes the links (`artifacts.mention`), both hidden and for the module that keeps a
    text. The owner can give any link a type.
  - **toft writes the links it knows:** a pipeline run's tables get `produced_by`; a project
    started from a design `implements` it; an idea turned into a design is `derived_from`
    it.
  - Removing an artifact deletes its outgoing links. Incoming links become broken, and
    `artifacts.doctor` lists them; the console's broken-link list suggests fixes, in the page of the
    text that has them ("Links as you write").
- **Stage *(owner)*.** Ideas, designs and projects share one set of stages: `captured`,
  `researching`, `designed`, `building`, `validated`, `reusable`, `in_use` and `archived`.
  Any stage can be skipped or revisited, and a move never blocks: moving a design ahead with
  open questions or an unfinished checklist only warns, with a "Move anyway" button
  *(owner)*. Stage and status move together, so they never disagree: moving to `archived`
  archives the artifact, archiving it moves its stage to `archived`, and leaving `archived`
  returns the stage it had *(call)*. There are no separate maturity scores in v1.
- **The inbox.** A captured item is created as what it is, with `unsorted` set: a note or
  an idea is a document of that kind, a link is a document of kind reference holding the
  URL, a task is a task, and a file is a library file.
  Sorting it (giving it a kind, links or an initiative) clears the flag; deleting it trashes
  it. Sorting files the item at once, with Undo, and asks nothing *(owner)*. The Inbox screen
  is the current level's unsorted artifacts; `unsorted` is a filter of `find` and `search`. How
  it is built stands under "Capture, the inbox and the day" *(ticket 59)*.
- **Operations:**
  - **owner-only** (`request.caller` must equal the artifact's module): `register`, `rename`
    (with `expected`, only when it still has that name: `ARTIFACT_RENAMED`), `remove`,
    `set_classification`;
  - **open:** `get`, `find` (type, part of a name or with `exact` the whole name, tags,
    text; search's filters, both levels and sorted *(ticket 47)*), `counts` (how many each
    filter of `find` would leave *(ticket 47)*), `search`, `recent`, `related` (both
    directions), `graph` (nodes and links for a
    filter, or an artifact's neighbours to a depth; several kinds and types of link at once, only
    what is linked, and how many each of its filters would leave *(ticket 54)*), `tag`, `untag`, `describe`, `set_status`
    (archive, supersede), `set_stage`, `sort` (clears `unsorted`), `link`, `unlink`, `undo`,
    `tag_many`, `untag_many` and `archive_many` (up to 200 in one change *(ticket 138)*),
    `views` and `doctor`; and for modules, hidden, `linked` (the links of up to a whole list of
    artifacts and runs) and `relink` (links made and dropped, and artifacts sorted, in one change)
    *(ticket 64)*.
  - **Many at once *(ticket 138)*.** One call, one transaction, one run and one undo for up to 200
    artifacts of any type, each with `dry_run`. Two rules, as for tasks: those named by hand change all or
    none; those picked from a list come with how they were seen (`seen`, each id with its `updated_at`),
    and one that changed since is left and told while the rest goes through. The undo is all or
    nothing: one that a later change went over refuses it, and is named. One that was removed for good
    since is passed over and counted (`gone`), as nothing can bring that one back. A document's kind is
    its module's (`docs.set_kind_many`, which writes the kinds through the hidden `artifacts.set_kinds`);
    a design, a daily log and a review keep theirs and are told, also when they were named by hand, and
    many don't become a design at once *(call: each starts a review checklist of its own, so one by one)*.
    The texts that are still a template are made anew before the kinds are set, so a call that was
    ended halfway is finished by the same call; the undo gives back the text that each had, from its
    version, whatever the template says by then.
  - **Undo *(call, ticket 47)*.** Each of those changes keeps what it replaced, in the catalog
    and under its run's id, the last 100 of a level and for an hour: what was replaced may be
    a secret typed by mistake, so the catalog overwrites what it drops. The first change to the
    level's artifacts after the hour drops it, never a read, as a read writes nothing *(call,
    2026-12-25)*. `artifacts.undo` puts it back in one transaction, and is `CHANGED_SINCE` once
    a later change set the same thing: it takes back one change, never two. Tasks, initiatives and
    entries keep theirs in their module's catalog by the same rules, with one class of the core
    (`toft.core.undo_store`), as each is written in two catalogs *(2026-12-27)*.
- **Types registered by modules:**
  - `scope`, `project`, `lake` (storage);
  - `lake_table` (dataset);
  - `query` (query);
  - `pipeline` (pipeline);
  - `profile` (vault);
  - `notebook` (notebook);
  - `runtime` (runtimes);
  - `document` and `library_file` (docs);
  - `task` and `initiative` (work);
  - `schedule_entry` (schedule);
  - `preset` (runs).
- A runtime may register an artifact only as a deferred write. `register` takes an `id` from
  storage alone (`NOT_OWNER`), so the write is deferred without `allocate` and artifacts gives
  it its id when main applies it.

## Runs (module `runs`)

- **`RunCatalog`** holds, for each run: id, operation, module, tenant, environment,
  parent_run_id, caller, session token, what opened that session (a notebook and its name, a
  script, the CLI, the console), the runtime it ran in, status, started_at, finished_at,
  sanitized params, the result contract, and `artifacts` (the ids the operation touched).
- The Dispatcher writes through the `RunStore` protocol that `runs` implements, injected when
  the session is built.
- **A run's start is written by itself, and its history is opened once** *(call)*. The start can't
  wait for the end: a killed call must be seen as left behind, and a restore and an archive read
  the `running` rows of other processes. No lock may be held while the work runs. But to open and
  close the catalog for each of the two took half of a short call. Options, with the time of a
  short call and of one that makes ten (on a Linux runner; before: 4.2 and 35 ms):
  - A: the call's thread keeps the connection open from its start to its end, for the calls it makes
    there too, with no transaction between two writes. 3.1 and 12 ms.
  - B: the session keeps one. It saves the last opening too (1.3 ms), but an idle notebook then has
    the file open for days, and so has each thread of the console: SQLite's connections belong to
    their threads, so a restore could not close those before it moves the folder.
  - C: a read is written at its end only. No quicker than A, and a read that is killed, or runs for
    an hour, is seen by nobody, a restore included.
  - D: the start's connection closes without folding SQLite's own log into the file. About half of
    what A saves on one call, and each call it makes still opens the file twice.

  **A.** A restore closes what its thread keeps open before it renames the folders
  (`toft.core.catalog.close_kept`), so its own run ends in the history it put there.
- **Params are sanitized** before storing: secret fields and every bind value are dropped,
  and an `unrecorded` field (a batch's names) is kept as how many it holds. A bind that is a
  constant of a saved document is no secret: a handler says so (`mark_open`), and only the
  param itself stays dropped *(call, ticket 103 review)*. A date word (`@yesterday`) in a pipeline's
  `vars` is no secret either: history keeps the word as it was typed, and in `today` the day it counts
  from. A call has one time, and that day is put in before the first event, so a run that is refused for
  its values has it too *(call, ticket 128)*. A value a call gives only to a child it
  plans is a secret of the call as well, in main, in a job's record and in the runtime.
- **History keys.** A handler names report keys that run history keeps (`history_keys`). A
  runtime call also keeps `runtime`, `installed` and `ticket_id`, never the ticket.
- **A log per run *(owner)*.** What a call writes to stderr (progress, warnings, a worker's
  output) is kept with its run, redacted the way errors are, and capped at
  `RunsConfig.max_log_bytes` (1 MiB *(owner)*; the end is kept, and the log says what was cut).
  Logs older than `RunsConfig.keep_log_days` (30 *(owner)*) are pruned; the run record stays.
  A running job's log is read as it is written. `runs.log` gives a log whole or a part at a
  time, so a long one is followed and read back quickly *(ticket 46)*. A part is scrubbed with
  8 KB on both sides, so that one that ends inside a secret shows no half of it *(ticket 127)*.
  - **Finding in a log *(ticket 127, call)*.** `runs.log_find` gives the next line that has each
    word, by the one rule for finding words, or the one before. It looks through
    the whole log, by bytes, and finds what a reader is shown: a line has the words only when it
    has them once it is scrubbed, with 8 KB before and after it, so that a secret is not found by
    its letters nor by a piece of it. The bytes are looked through before that, as scrubbing them
    all takes some twenty times as long; so an answer takes some milliseconds longer where a word
    stands in a secret that the first scrub missed, for the text round it. That is what is left:
    what is found and how far an answer got tell nothing, as an answer ends after 8 MB and not
    after a time. It takes some 20 ms, up to a second where many lines must be scrubbed, and says
    how far it got, so that who asks can stop; 200 MB take about a second when a word is rare. A
    line longer than 32 KB is looked through in stretches, so that a hit in a line of 10 MB is
    shown where it is. A last line that is still being written is looked through once it is whole.
    The words are in no address, no run, no error and no answer. On a page the find bar is the one
    that rows have; it goes round the ends and says so, pauses a log that is followed, and has
    Ctrl+F only while the log has the focus.
  - **The piece of a secret *(call)*** that a text shows beside its `...` is hidden too. pytest
    shortens a failure's line to the terminal's width, and showed up to 42 of a secret's 43
    characters. Hiding them costs a look at each `...`, only in a call that was given a secret. At
    most 3 characters stay beside a `...`. A piece between two of them is looked for among 512
    values at most, and what is known only by its shape is not known by a piece.
  - **A cell beside a secret's name *(call)*** is hidden only when it looks made up: a table of
    params, of tokens or of tests that passed has words there, and a log full of `<redacted>` tells
    nothing. Promote's scan takes any cell there that may be one.
  - **A call makes its scrubber once *(call)***, for its own run, those of its children, their
    warnings and the log, and again only when a new secret is marked. Made for each text, it took
    20 seconds in a call given 100,000 ids.
- **Cancel *(owner)*.** `runs.cancel(run_id)` stops a running job (its worker is told to stop,
  then ended, and gone when the cancel is done) and records it as `cancelled`, as Ctrl-C does. What its worker wrote is kept as
  its log, though its kernel is gone. The console's Runs and jobs screen has the button.
  A call that runs in main and waits for a program, a project's tests say, can be cancelled too, from
  another session of its own process, as the console's are: the program ends, with what it started,
  and the call fails with `CALL_CANCELLED` *(call, ticket 50)*. A cancel holds for the whole call, so
  one that comes between two of its programs lets no second one start. It is main's own process that
  runs such a call, so no other process can stop it: there `runs.cancel` says where it can be stopped.
  As the console stops, it ends the programs its pages still wait for, as nobody would follow them and
  they hold a project's secrets.
- **What Cancel ends leaves a project as it was, or there is no Cancel** *(call, ticket 50)*. A call
  that uv was changing a project's files for puts `pyproject.toml`, `uv.lock` and `.python-version`
  back, but for what the owner changed meanwhile, and a git that was ended leaves no lock of its own.
  Where that can't be held, `runs.cancel` answers `NOT_CANCELLABLE` with the reason: a change of a
  runtime, `uv version`, a build, a format, and a git command that changes files or history (a
  checkout, a commit, a merge). What a project's own task wrote stays: toft can't know it. Rejected:
  a copy of the project's whole folder before each call, which takes minutes for a large one.
- **The log of a call in main** is read as it is written too, by the sessions of its own process
  *(call, ticket 50)*: scrubbed as the kept one is, and in whole lines, so a page of the console
  follows a project's tests.
- **Re-run *(owner)*.** `runs.rerun(run_id)` dispatches the same operation with the saved
  params, as a new run of that operation: `runs.rerun` leaves none itself, and the new run's
  `rerun_of` names the first. The new call is that of whoever asked for it, so the owner's is
  the owner's own and a module's stays that module's: the Dispatcher takes the caller from the
  call in progress, for the runs module alone (`RUNS_MODULE_ONLY`). Anything the record dropped or changed (secret fields, bind
  values, unrecorded items, a text a secret was taken out of, a relative path) is asked for
  again: prompted in a terminal, a form in the console, `MISSING_PARAMS` with the names
  elsewhere. What would not be the same call is refused with what to do instead: a child run, a
  cursor, a run of another level or environment, a param the operation lost. A call that
  deletes, stops or replaces something asks first (`asks_first`), whoever makes it again, and a
  yes is for one call *(ticket 68)*. A command typed for the first time asks in a terminal only when it deletes
  for good ("Quality of life"). It has the day of the run it repeats, for each date word; a
  record with a word and no day asks for the day, as today's would be a guess *(ticket 128)*.
  The console's **Change and run again** *(ticket 127)* always opens that form, filled in, and starts
  nothing by itself *(call)*: it stands beside Re-run and at each of an operation's last runs, with no
  key of its own. It can't be pressed where Re-run can't.
  A run that opened a cursor has no such form *(call)*, as no form shows its rows: its page names the
  one that does, which is the Scratch page for a text with no name. Production is asked about there.
- **Presets *(owner)*.** `runs.preset_save(name, operation, params)` keeps a named set of
  params for any operation, sanitized the same way (a preset never holds a secret or a bound
  value; it keeps a date word as the word, with `today` as `@today`, so an older toft refuses it). `runs.preset_run(name, **overrides)` runs it; the console's form runs it only as it showed it
  (`saved_at`), not one that was saved again meanwhile. A preset keeps no level and no
  environment, so a run made in another one is not saved from its page. Presets are artifacts
  (`preset`). A run keeps which preset made it, so the list has when each last ran at the level and
  how that went, and the params each asks for *(call, ticket 101)*.
  Personal's are listed in a tenant and run there only as the tenant's own copy (see "Personal,
  tenant and global") *(ticket 68)*.
- **Copy as command.** The console gives a run's call as a `toft` command that bash and
  PowerShell read alike, with a placeholder for what the record dropped. A value some shell
  would change is written with escapes, behind `toft --escaped` *(ticket 68)*. It gives the call a
  form holds in the same way, before anything ran *(ticket 101)*.
- **Operations:** `runs.list`, `runs.counts` (how many runs each filter of the list would
  leave), `runs.show`, `runs.recent`, `runs.log`, `runs.cancel`, `runs.rerun`,
  `runs.preset_save`, `runs.preset_run`, `runs.presets` and `runs.preset_show`; and for modules,
  hidden, `runs.touching` (the last runs that changed one of each group of artifacts) and
  `runs.named` (what some runs were) *(ticket 64)*, and `runs.ended` (those that ended well since a
  moment, for what an undo would go back past) *(ticket 118)*, `runs.failures` (those that need a
  look since a moment, for Today) *(ticket 60)* and `runs.log_find` (the next line of a log that
  has some words) *(ticket 127)*. `runs.show` says of a run that goes on how long it
  usually takes: the middle of the last ten of its operation about the same thing, from the third on,
  and nothing when more than a third of them took under half or over twice that *(call, ticket 118)*.
  `runs.list --where KEY=VALUE` filters on a key run history keeps, compared as text; `true` or
  `false` (any case) match a yes/no value, which SQLite would otherwise read as 1 or 0.
- A call stopped with Ctrl-C is recorded as `cancelled`, however often it is pressed. Ctrl-C
  stops a handler's work at once and waits for the run's record: its start, its end, and what
  the Dispatcher does between the two (`toft.core.interrupts`: `finishes`, `interruptible`). So
  no run that started is left `running` by it. The record waits for a locked history for a
  bounded time, so Ctrl-C does too. A call whose work was done when it was pressed is recorded
  as it ended, and KeyboardInterrupt is raised then. More presses wait while the work that was
  stopped cleans up (closes its connections, removes its files); one that comes 10 s after the
  first (`CLEAN_UP_S`) stops the clean-up too, so that none that hangs holds the caller.
- Ctrl-C waits for two kinds of code that can't bear one *(found in ticket 92's review)*. One is
  Python's own `threading`: a Ctrl-C raised in an `Event` can leave its lock taken, and then the
  main thread and the one it waits for hang for good. So main waits with an `UnbrokenEvent`, in
  short steps, and starts a thread with `start_thread`. The other is what SQLite calls back (the
  artifacts catalog's functions, db's authorizer): SQLite drops what is raised there and says
  only that the statement failed, so Ctrl-C is answered once SQLite is done.
- Python drops a Ctrl-C itself, with an `Exception ignored in` on the screen, when it comes in
  code that Python runs of its own accord: a `__del__`, a weakref's callback, one of the garbage
  collector's *(found after ticket 53: a source of a billion rows was read on, and a CI job
  hung)*. While a call runs, `sys.unraisablehook` is therefore toft's. It prints nothing for such
  a press, and has it raised again once the code that Python broke into goes on. Before that,
  Python may run more of its own in the same step, such as the `__del__` of all that a list held:
  it would drop the press again, and each of them would lose its clean-up. But that step may hang,
  or never end. So after 0.1 s (`STEP_S`) the press is raised in it all the same; in code that
  dropped it before it waits twice as long each time, up to 1 s. To ask at each step of Python's
  whether that code goes on takes longer than a small `__del__` does, so toft asks for 10 ms at a
  time. A thread ends the rest after that: it sends the signal, never after the call. So a press
  may come some tens of ms late. What the press raised first is what is raised again, so a handler
  of the person's own is not asked twice; and a press that the work caught is not raised again
  when an error from its clean-up is dropped later. The hook that was there (pytest's, a
  notebook's) is told of all else, and is put back as the call ends. So it is in a kernel, in the
  CLI and in a worker that is told to stop; the console runs its calls in threads, which no signal
  reaches. SIGTERM is treated the same. Accepted gaps: Python drops a press as ever outside any
  call of toft's; in the few places in C that tell nobody (the `close()` that Python calls for a
  file object nobody holds any more); and, once the work has put a hook of its own in place of
  toft's, while that hook runs, or when it does not tell the one it found. The next press is then
  the one that is answered. On Windows a `time.sleep` that comes right after such a press ends
  first: two real signals at the same moment end the process there, so the thread uses Python's
  `interrupt_main`.
- A pipeline's write that was committed as Ctrl-C came is the run's all the same: dataset says on
  the exception which version it made (`say_committed`), and the run keeps it in its index and
  links the table to itself before it ends, which Ctrl-C waits for (`unbroken`) *(ticket 85)*.
- A pipeline's dry run is labelled `dry_run` and never counted as a real run (see "Execution").

### Cleaning up run history *(ticket 99)*

`toft runs gc` deletes old runs for good. Nothing deletes one by itself: only their logs go after
`keep_log_days`, as before. It takes the runs of its own level that ended longer ago than
`--older-than` (90 days unless said otherwise). `--dry-run` says what would go, or plainly that nothing
would, and what stays and why. The console asks before it deletes, and so does a terminal ("A command
that deletes for good asks first"). Nobody is asked when only old logs would go, as those go by
themselves too.

**Who keeps the id of a run, and what each needs of it.** `tests/unit/test_runs_kept.py` holds this
list against the columns of every catalog, by their names, and against a level that has something of
everything, by the ids that lie in it, inside a JSON too. So a new column of toft's own fails there until
somebody says what it needs of the run, but for one: a column whose name does not say that it is a run
(`made_by`), and that this level has nothing in. Whoever adds such a column fills it there. And a plugin
that is not toft's own is seen by no test: gc asks its `needs_runs`, and when it has none, nobody says
that its runs go. `plugins/README.md` tells its author.

| who keeps it | what for | what it needs of the run |
|---|---|---|
| run history: `parent_run_id`, `handed_by` | the tree of a call, and a cursor that a query handed over | a tree goes whole or stays whole |
| run history: a `MODULE.undo`'s `run_id` | "last moved" leaves out what was undone | the two go or stay together |
| run history: `preset` | when a preset ran last | the preset's last run |
| run history: `rerun_of` | "again" on a run's page | nothing: who follows it reads `RUN_NOT_FOUND`, and why |
| run history: `touched` | what changed an artifact last, a promote's copies, how far an initiative moved | of each operation the last run that changed the artifact, but for one that was undone. A run stands for the ones before it that are alike in all that `runs.touching` tells runs apart by: whether another run made it, what its report says was none, so or not so (`changed: 0`), and its `mode`. So an append of no rows does not stand for the write before it. A test goes over every rule of the work plugin (`UPKEEP`, `ASKED_FOR`): a new one that gc can't tell fails there |
| run history: a run's operation | `backup.doctor` (was this level ever backed up) | the last run of each operation, and the last that ended well |
| `artifacts`: a link to `run:ID` that a person made, or a module for them | an initiative's runs, a captured thought's | the run, as long as the link is there |
| `artifacts`: toft's own `produced_by` link, from a lake table to each pipeline run that wrote it (`links.written_by` says who made one) | the table's links | nothing: it goes with the run, right before it (`artifacts.forget_runs`). A kill in between leaves a run without its link, which the next gc takes. One that the owner makes too is the owner's from then on, and holds the run |
| `artifacts`: a draft's `run_id` | whether the save of what was typed went well | the run, as long as the draft is there |
| `pipeline`: its index of runs | each pipeline's runs, with their steps and writes | each pipeline's last run, and one whose end the index was not told; of the others the index says enough by itself |
| `query`: none, it asks `runs.latest` | when each query ran last, and how | each query's last run |
| `vault`: none, it asks `runs.latest` | how each profile's last test went | that test |
| `db`, `dataset`: none, Scratch asks `runs.latest` | the last six texts that ran, which nothing else keeps | the newest run of each of the last six on a profile, and of the last six over the lakes |
| `dataset`: the commits in a table's own log | which run wrote each version | each table's last write, and its last check by its contract; an older version keeps its time and operation |
| `day`: none, it asks `runs.failures` | Today's failures, after a time away as far back as that | those that the owner has not seen, and the run that went well since |
| `storage`: `project_results`, `project_outdated` | a project's last results | those runs |
| `sessions`: `jobs` | a job that nobody was told the end of | nothing more: its run has no end yet, so it stays |
| `day`: `seen` | the failures that need not show again | nothing: one that is gone does not |
| `schedule`: an entry's `edit` | whether another change came between | nothing: it is only compared |
| `docs`: `starts`, `carried`, `question_ticks`; `schedule`, `work`: `begun` | what a kill left half done, and which lines came from where | nothing: the id is only a key there |
| `artifacts`, `day`, `docs`, `inbox`, `schedule`, `work`, a tenant's settings, the console's memory: what a change replaced | undo | nothing: an undo ends after an hour, and gc takes no run of the last one |

**No level keeps the id of another one's run**, so gc asks its own level alone. A tenant changes nothing
of personal's, so none of personal's catalogs can name a run of the tenant's. What the tenant reads of
personal's is a run in its own history. A link to a run is looked up in the level's own history, and
`personal:run:ID` is refused. A promote makes its copy through personal's own operations, whose run is in
personal's history and has no parent. A tenant's initiative that holds one of personal's things asks
personal's history what moved it last, and that run stays, as the last that changed the thing. Global
keeps nothing.

**The approaches.**
- A: gc has the whole list and looks into each module's catalog. It would import them, which no module
  may do.
- B: each module that needs runs says which, in a hidden `<module>.needs_runs`, found by its name as
  a doctor is; run history knows only its own reasons. *(call)* **Chosen.** A plugin of the future says
  it in a few lines (`toft.dispatch.needed_runs.NeedsRuns`).
- C: gc keeps every row and empties its params and result. It loses as much, as nobody can tell any more
  what a run did, and saves only half of the room.

**What always stays.** A tree of runs goes only when all of it ended before the moment that is asked
for, and when none of these holds for any run in it:
- it has no end yet. It may go on, or its process was killed: `runs.doctor` tells the two apart;
- it is one of the last runs that the table names, or a module needs it.

**When it can't be known, nothing goes.** A module that can't say what it needs (its catalog is damaged,
or a newer toft wrote it) ends gc with its error. So does a catalog in the level whose module is not here
(`RUNS_NEEDED_UNKNOWN`): a plugin that was taken out can't be asked, and needs its runs when it comes
back. *(call)* The other way was to keep every run of that plugin's own operations and go on. But a plugin
that is not toft's own may need another module's runs, and nobody could say so. Who is done with a plugin
moves its catalog away, which the hint says.

**Between the question and the delete.** A page looks for the last run of each of its things among the
newest 3,000 runs of an operation. gc looks at every run when it chooses, so a query that ran once,
before 3,000 runs of others, keeps that run. The modules are asked again right before each part is
deleted, quickly, and what they add to their first answer stays too: a run that was linked while gc
works. What is left are the few hundredths of a second from a module's answer to the end of that part.
Who links an old run just then finds it `missing` on the initiative's page, and `RUN_NOT_FOUND` under
the link, with the word that gc deleted it.

`--older-than` takes no less than an hour, as an undo still uses the runs of the last one.

**How it deletes.** In parts of 500 runs, each a transaction of its own with whole trees, their logs and
their rows in `touched`. So a killed gc leaves whole trees, and the next one goes on. Then it empties
SQLite's write-ahead log, which held what was deleted. No catalog version is needed for any of it.

**How the file gets smaller.** SQLite uses the room of deleted rows again, but does not give it back.
For 100,000 made-up runs of a year (112 MB), all but the last 90 days deleted, on the owner's computer:

| | takes | another program's write waits at most |
|---|---|---|
| delete in one transaction | 1.6 s | 1,380 ms |
| delete in parts of 500 | 2.6 s | 460 ms |
| then `VACUUM`: 112 MB become 30 MB | 0.5 s | 410 ms |
| then incremental, 500 pages at a time | 0.1 s | 50 ms |

The incremental way needs a `VACUUM` once for every catalog that is there already, and keeps a list of
all pages from then on. *(call)* So gc runs a `VACUUM`, only when a fifth of the file or more is free and
at least 1 MB, and only when 128 MB or less stay: a write waits 5 s for a lock, and history of 1 GB
would hold it longer. It is done in memory, so that no copy of the history lies in the computer's temp
folder. When something else writes to the catalog or reads it, or more stays, the file keeps its size,
and the warning `HISTORY_KEEPS_SIZE` says so.
Run history is the one catalog that may be vacuumed: nothing refers to its rows by their number, as the
search indexes of `artifacts` and `docs` do.

**What is said of a time whose runs were deleted.** After a clean-up, "none" may mean "none left". So
who reads the runs of a time that lies before what went says that they were deleted, and when, and never
"nothing" or 0. The moment is read from the clean-ups in the history itself (`toft.runs.gone`): the last
one that deleted a run always stays, and one that was stopped counts too, as a part of its runs may be
gone. Every reader of run history is one of these:

| who reads | after a clean-up |
|---|---|
| `runs.list`, `runs.counts`, `runs.failures`; Runs and jobs, and an artifact's "Runs that touched it" | `deleted` says so, when the list ends and its time begins before what went |
| `day.week`, its page, the review's document | the same in place of "Nothing failed"; the number of failures is "not all known", and in Global's list of weeks "not known" |
| `runs.tally`: the runs, failures and job time of each day in Global | such a day is `?` |
| `runs.show`, `runs.log`, a link to a run | `RUN_NOT_FOUND`, and why |
| `runs.makers`: who wrote a version of a table | an older version shows its run's id alone |
| the pipeline's page | all its real runs, from its own index; of the dry ones, those that are left |
| `runs.latest`, `runs.presets`, `runs.touching`, `runs.recent`, `backup.doctor`, a level's last run: "never ran", "never tested", "not moved yet", `@last-run` | true as before, as the last run of each stays |
| Today's failures, a project's last results | true as before: `day.needs_runs` and `storage.needs_runs` keep them |
| what still runs, what ended in the last hour, undo | true as before: gc takes none of them |

`toft runs gc` itself, over 100,000 runs of a year in a level that has nothing else: the middle of three,
with the worst in brackets. What takes longer is to find the last runs that changed each artifact.

| half of the runs changed | one of 500 artifacts | three of 3,000 artifacts |
|---|---|---|
| `--dry-run` | 1.8 s (2.0) | 2.8 s (3.0) |
| the clean-up | 11.6 s (13.5) for 75,396 runs | 16.1 s (17.1) for 55,779 runs |
| another program's write waits at most | 390 ms | 780 ms |
| `runs.doctor` | 0.3 s (0.3) | 0.6 s (0.6) |

When every run changed three, `--dry-run` takes 5 s and `runs.doctor` 1 s. Some 10 s of the clean-up go
into asking the modules again before each part. A made-up year of one person's work (28,300 runs) took
1.0 s for `--dry-run`, and 5.4 s for the 13,851 runs that went.

## Runtimes

A runtime-bound call goes: main plans it, storage gives it a temp scope, the runtimes module
picks or builds a runtime, storage starts a worker there, main sends one ticket, the worker
runs the call and sends one result, and main applies the result's effects through the normal
gates.

### Approaches considered (how a runtime gets what it needs)

- **A. The runtime calls back to main** for each secret, path or registration, and main checks
  each request. Flexible, but it needs a two-way channel, and main must keep serving while the
  runtime works.
- **B. A one-way ticket.** Main's runtime manager resolves everything through the normal gates
  before the call, and passes it down once over the worker's stdin. The runtime returns a
  result and a list of effects, which main applies through the normal gates. *Chosen by the
  owner.* Cost: everything must be known before the run. Anything else fails with
  `NOT_GRANTED`.
- **C. The runtime opens the catalogs itself,** limited by a permission list. The simplest to
  build, but the limits are enforced only by the runtime's own code, and the catalogs get
  written from many processes.

### Planning a call: features and the ticket

Before a runtime operation runs, main **plans** it. Planning runs in main, uses only the
plugin's light part, and goes through the normal gates.

- **The `plan(params, planner)` hook.** Each runtime handler may implement it *(call)*. The
  planner offers:
  - `planner.feature("db[oracle]")`: a feature the call needs;
  - `planner.profile(name)`: runs `vault.resolve` and `vault.secret` now, adds the profile's
    engine feature (from the plugin's `connector_configs`), and keeps both answers;
  - `planner.ask(operation, **params)`: runs a main-side read now, as the plugin's module (so
    owner checks still apply), and keeps the answer. Examples: `storage.path(lake, table,
    write=True)` as dataset, or `dataset.contract_rules(...)`. It runs the operation while
    planning, in a dry run and explain too, so it takes read-only (S0) operations only; a
    write is planned with `defer`. The answer is a JSON value: it crosses to the runtime as
    JSON;
  - `planner.path(scope, relative="", write=False)`: `planner.ask` of `storage.path`, which
    returns the `ScopedPath` storage gave, for a plan that must look inside a scope now
    (dataset: whether a table's Delta log is there). The job gets the same path, carried as
    data in its answer (`Answer.path`) *(ticket 31, call)*;
  - `planner.child(operation, **params)`: the call may run this runtime operation inside the
    runtime. It plans that operation too, recursively. Example: `db.fetch_all(to=...)` plans
    `dataset.write`;
  - `planner.defer(operation, allocate=(), path_under=None, known_files=(), **params)`: the call
    may ask main to run this main-side write after it finishes. `allocate` names params of the deferred
    operation that main fills now, each with a new id, for ids the runtime needs back. An
    artifact id is not one: only storage gives one (see "Artifacts"), so
    `artifacts.register` is deferred without `allocate`, and the id artifacts gave comes back
    in the call's `effects`. `defer` returns them, in a dry run too (where nothing is
    recorded). The runtime leaves those params out: its stand-in answers with main's ids, and
    main applies the write with them, replacing any value the runtime passed. Each `defer`
    grants one write (see "Child calls inside a runtime");
  - `planner.stage(path)`, `planner.fetch_targets(params)` and
    `planner.download_targets(params, classification=...)`: see "Shared params and planning";
  - `planner.use_runtime(name, *, made_for=None, takes_over=None, exact=False)`: names the
    runtime the call must run in (a pipeline's own, or one its document names; see "Each
    pipeline's own runtime"). `made_for` says whose own one it is, and finds it whatever it is
    called; when there is none yet, the one of `takes_over` (its draft's) becomes it; `exact`:
    what the call does not need goes from it, when no other call uses it;
  - `planner.features_only`: the plan is made to know what the call's runtime needs, and the call
    does not follow (`pipeline.prepare`, `pipeline.save`). A hook that would refuse the call for
    what only a run gives it (the value of a variable) goes on without that, and past the refusal
    of one of its parts, which it tells (`planner.goes_on(refusal)`): a warning of `prepare`.
- **Defaults without a hook.** A field whose metadata has `complete="profile"` is planned with
  `planner.profile` automatically, and the plugin's base `run` feature is always added. A
  `dry_run=True` call is planned with no write answers and no deferred writes, so it cannot
  write by construction.
- **An asked plugin is a feature.** The worker loads every module the ticket names (its
  operation, children, answers and deferred writes), so each plugin an answer or a deferred
  grant names joins the plan's features as its base feature: `ask lookups.get(name)` alone
  adds `lookups`. A module with no `toft-<name>` distribution (a managing one) comes with
  toft and adds none, the rule the ticket's `plugin_versions` uses. Explain names them as the
  call would; a dry run, which defers nothing, adds none for its writes *(ticket 73)*.
- **Explain mode.** `Planner.for_explain` plans like a dry run: a write ask is refused, no
  grant is deferred, and no secret is fetched. `profile` still resolves the profile.
- **A call in main can be planned too *(ticket 85)*.** An operation whose params say which calls
  it makes (a pipeline's run) sets `planned_in_main`. Main plans it with the same hook, and its
  handler may then make the calls the plan named and no other (`NOT_GRANTED`): a child runs, in
  main or in a runtime, a read that was asked gives the answer the plan heard, and a deferred
  write runs at once, once. An in-process value is refused (`VALUE_NOT_PLANNED`), as a plan names
  params alone. So is a call from a thread that nothing tells the call of, while the module has
  another in progress (`THREAD_HAS_NO_CALL`). Explain lists them. No secret is fetched for it:
  each child is planned again as it runs. `planner.at_end(**params)` has the operation it
  `ends_with` run at once, to write that the call began, and once as the call ends, whatever
  ended it; one whose process was killed is told of when its session is finished, or as its job
  is.
- **Such a call may turn out to be a job *(ticket 103)*.** An operation that says `may_be_job`
  asks `planner.as_job()` in its plan hook, as soon as its params (or what they name) say that a
  call of it needs a runtime. True means: say no more, and return. Main then hands the call to the
  executor as it hands any runtime call, and the hook runs once more as a job's: with what the
  first plan heard, so a document saved in between is not read; with the secrets and the staged
  files a job gets; and with `child` for what a runtime runs, and no more. It is the same dispatch
  and the same run. False means: go on, as a job's plan already, or as the plan of a call that
  runs in main. A call that asks for no job costs what it did. In the runtime the ticket's own
  call may then be such an operation, and nothing else that runs in main may.
  - **What it did so far is kept as it goes.** A job of an operation that `ends_with` another
    writes its progress into its temp scope (`toft.dispatch.progress.write_progress`), and any session
    reads it while the job runs, as `runs.log` reads its log: `runs.show` has it as `progress`.
    It holds names, counts and codes, never a value or an error's message. As the call ends,
    the operation it ends with gets the call's result. Where there is none to tell (its worker
    crashed, it was cancelled, or a Ctrl-C came while main gave the job's temp scope back) it gets
    the last progress in the result's `report`, so what was done is known however the job ended.
  - **Its end is told once, by whoever ends it:** main, when it lives; the session that finishes
    the job when main is gone (`Dispatcher.finish_job`; the grant record keeps what `at_end` said,
    or nothing of it when it holds a secret, and a dry run is told of nowhere); and `runs.cancel`.
    Ctrl-C waits until it is told, and for the calls that makes. A job that was cancelled is told of
    as `cancelled`, whoever is first. The second to tell adds only the progress, when the first had
    none (a main that lives removes the job's folder once it has read it).
  - **Ctrl-C asks such a job to stop** before it ends the worker, as `runs cancel` does (5 s at
    most, and a second press ends it at once), so a write committed as the stop came is in its
    progress.
  - **`planner.reading()`** gives the planner for a child that a dry run runs all the same: one
    that only reads. Its profile is planned as a real call's is, with its secret and its driver; a
    dry run that reads nothing still asks for neither.
- **Planner errors.** Each one has a hint that says how to fix it:
  - `NOT_EXECUTOR`: a module other than the executor's called `dispatch_for`;
  - `EXECUTOR_EXISTS`: a second module tried to provide the executor;
  - `NOT_A_RUNTIME_OPERATION`: `child` was given an operation that runs only in main.
    Dataset's lake reads and writes run in main and are also marked runnable as a job's
    planned children (ADR 0004: `child_in_runtime = True` on the handler), so `child`
    accepts them *(owner)*;
  - `PLAN_WRITE_IN_DRY_RUN`: `ask` was given `write=True` in a dry run or explain;
  - `ASK_NOT_READ_ONLY`: `ask` was given an operation whose safety tier is not S0. The hint
    says to plan it with `defer`. (`profile` fetches `vault.secret` itself, whatever its
    tier.);
  - `NOT_JSON`: an `ask` answer holds a value JSON cannot carry. The message names its type,
    never the value;
  - `PROFILE_PLATFORM_UNOWNED`: the profile's platform is not in any plugin's
    `connector_configs` (`PLATFORM_REMOVED` for the old `local`). It is raised before the
    secret is fetched;
  - `PLAN_CYCLE`: `child` calls loop back to an operation already being planned;
  - `NOT_A_MAIN_OPERATION`: `ask` or `defer` was given an operation that runs in a runtime
    (a runtime could never be granted it: use `child`);
  - `PATH_UNDER_NOT_SUPPORTED`: `defer` was given `path_under=` for an operation other than
    `storage.write_file`, the only one a folder grant can match;
  - `INVALID_ALLOCATE`: `defer(allocate=...)` named a param the deferred operation does not
    have (the hint suggests a close name and lists its params), or one the call also gives;
  - `STAGE_WITHOUT_TEMP`: `planner.stage` was called on a call that has no temp scope;
  - `NO_EXECUTOR`: `planner.stage` was called and no module provides an executor, so there is
    no temp scope to stage into. A runtime operation dispatched with no executor fails with
    it too;
  - `NEEDS_DATASET`: `planner.fetch_targets` was given `to=` and no installed plugin
    provides `dataset.write`. The hint says so, and to call `fetch_all` without `to` to get
    the rows back;
  - `INVALID_PARAMS`: `defer` was given a `path_under`, or `planner.download_targets` a
    `to_dir`, that no folder grant can match (`..`, a drive or a leading `/`, read as storage
    reads a path in a scope: `relative_parts`, where `\` separates names too), or
    `download_targets` an unknown `{placeholder}` or a `to_name` holding a folder
    (`sub/a.csv`: the hint says to put it in `to_dir`). `path_under` and `to_dir` follow
    this one rule (`files.check_folder`) *(ticket 21's review)*;
  - `INVALID_NAME`: a folder name in `path_under` or `to_dir`, or the caller's `to_name`,
    that Windows would refuse or change (characters it forbids, a reserved name like `CON`,
    a dot or a space at the end, an empty name). The caller's names are never rewritten
    silently: `safe_name` applies only to a name that comes from a source;
  - `SCOPE_NOT_FOUND`: `planner.download_targets` was given a `to_scope` that does not exist
    (the hint adds `toft storage create`);
  - `PATH_OUTSIDE_SCOPE`: storage's own, for a `FileSource` file or a `to_dir` whose real
    place leaves its scope, a folder already linked into another tenant's included: both
    are resolved through `storage.path` while planning *(ticket 21's review)*;
  - `HARD_LINKED_FILE`: `planner.resolve_source` found the source file hard-linked (it may
    have another name in another tenant's folder). A pattern's files are refused one by
    one as the job reads them *(ticket 21's review)*.

  The same child planned twice by siblings is fine. A profile planned twice is fetched once.
- **The ticket** (`toft.contracts.Ticket`, schema version 1) holds:
  - `ticket_id` (a ULID);
  - the toft version and the plugin versions main runs: each `toft-<name>` distribution the
    ticket's calls name (the modules the worker loads), so `RUNTIME_STALE` covers plugins;
  - the tenant name and environment (no paths to the tenant's catalogs);
  - the runtime the call runs in (`Ticket.runtime`), so the worker's hints name it;
  - the run id, the operation and its full params, binds included (the ticket is never
    stored). A top-level call's internal fields are left out: only a calling module can set
    them;
  - `caller`: the module that called the operation in main, or none for a top-level call.
    The runtime parses the params with it, as main did, and the handler sees it as
    `request.caller`;
  - `features`;
  - the session's configs for the plugin modules its operations use;
  - `answers`: (module, operation, params) → the report main got, with secrets included,
    and whether the report is a secret (`secret`: a profile's, from `vault.secret`). The
    runtime marks each text of a secret answer when the job reads it, so the child runs, the
    errors, the warnings and the outcome are scrubbed before the envelope is built: no part of
    the envelope holds it, and main scrubs again *(ticket 18 review)*. The names a run goes by
    are never scrubbed, whatever letters they hold: a result's own fields, what an operation
    says are names in its result (`result_names`), and the names of an operation's own params. Nor
    are an issue's own fields, and the line with which its message begins (see "A refused statement
    says the line and the word") *(call, the mend `servers`)*.
    What stands in an effect's params is scrubbed, and main takes those it planned from its own
    ticket, by the grant the effect names *(call, ticket 103 review)*. Main's own words in a
    file's `path` and `staged` stay too (see "Child calls inside a runtime");
  - `children`: the runtime operations allowed, with their params;
  - `deferred`: the main-side writes allowed, with their params, their allocated ids and, for a
    folder, the files in it that the plan named;
  - `temp`: the path of the call's temp scope, which storage created for this ticket;
  - `value_in`: the path of an input value file, if the call has a value. It must name a
    file inside `temp` (`VALUE_NOT_IN_TEMP`);
  - `planned_at`: when main planned the call, ISO 8601 with main's own UTC offset (never
    converted to UTC). Every request in the runtime carries it with the plan's run id
    (`request.planned`), so the runtime fills `{run_id}`, `{date}` and `{time}` with main's
    values (`planned_dir`, `planned_name`), even after midnight or in another time zone.

### Choosing a runtime

`runtimes.select(features)` is internal, part of the executor *(owner's order; call on the
details)*. A pipeline run skips it and uses its pipeline's own runtime (see "Each pipeline's own
runtime"). For every other call:
1. **Use a runtime that has every feature already.** It must be ready, not expired, and match
   main's toft version. Runtimes made by hand count like any other *(call)*; pipeline
   runtimes never do. Prefer `default`, then the one with the fewest extra features, then the
   most recently used.
2. **Otherwise, add the missing features to `default`** (`storage.env_add`).
3. **If uv cannot resolve them together** (`ENV_CONFLICT`), create a runtime named
   `auto-<8 hex of the sorted features>` with exactly these features, and use it.
4. **If the packages cannot be found** (offline, missing from the store), fail with
   `PACKAGES_UNAVAILABLE`. A new runtime would not help. The hint names `toft runtimes download`
   and the proxy and index variables uv reads.

More rules:
- **`default` is created on the first runtime call,** with nothing but toft *(call)*.
- **A runtime is never changed while a call runs in it.** A change waits for running calls to
  end, then fails with `RUNTIME_BUSY` after `RuntimesConfig.busy_wait_s`. On Windows, a
  driver library in use cannot be replaced.
- **A version mismatch means a rebuild.** A runtime whose toft or plugin versions differ from
  main's is synced before use (`RUNTIME_STALE` is handled, not shown, unless the sync fails).
- **First installs say what they do.** Progress goes to stderr, for example
  `runtime default: installing db[oracle] (first use)`. The result reports `runtime` and
  `installed`.

How this is built (locks, `ensure_runtime`, rebuilds, the auto flags, progress lines) is in
"Settled when it was built (Task 15a)".

### Runtime scopes and the package store

Storage has two sealed scope kinds, **`runtime`** and **`store`**, owned by `runtimes` *(call on
the names)*.
- **Layout.** Runtimes are `runtimes/<name>`, and the tenant's one store is
  `runtimes/store`. `runtimes/` only groups them: it is a folder, not a scope, and the
  `runtimes` module keeps no module scope *(owner; changes what was built, where
  `runtimes/` was the module's scope, because no scope may sit inside another)*.
- **Who creates them.** Only the `runtimes` module, through `storage.create`. A top-level
  `storage.create --kind runtime` is refused with `KIND_RESERVED` and the hint
  `toft runtimes create NAME`.
- **Who writes in them.** Only storage's runtime operations, never the owner through
  `storage.path(write=True)` (`RUNTIME_MANAGED`), and never the owner directly. Users can `show`
  and `list` them. Only `runtimes.remove` (through `storage.trash` as owner) deletes one.
- **Strict separation from projects *(owner)*.** Environment operations refuse a `project`
  (`NOT_A_RUNTIME`), and the project operations refuse a `runtime` (`NOT_A_PROJECT`).

A runtime scope holds:
- `runtime.toml`, its definition:
  - `features`: the plugins and kits it can run (`db[oracle]`, `toolkit[fixedwidth]`);
  - `packages`: plain libraries added by hand (`requests`). They mark nothing as runnable;
  - `expires_after_days` (none by default) and when it was last built;
  - Python `3.12`, and the toft source it was built from (the checkout), and each plugin's
    `pyproject.toml` hash (`plugin_hashes`);
- a generated `pyproject.toml` (`package = false`) and `uv.lock`. It locks for this system
  only (`[tool.uv] environments`: every variable a package's marker may ask, as main's Python
  answers it), because the store holds only this system's wheels: a package only another
  system or Python needs (`ptyprocess ; os_name != 'nt'` on Windows) is never fetched, and uv
  would look for it wherever a variable is left open. When Python or the system is updated,
  the next change to the runtime writes the project and its lock again;
- `.venv/`.

`runtime.toml` is the whole definition: reset deletes everything else and rebuilds from it.

The store holds:
- a flat `wheels/` folder, with each wheel checked against its hash. The wheels keep their own
  file names;
- `index.html`, the page uv reads as `--find-links`: a link to each wheel `store.toml` records,
  with its hash. Right before every install every recorded wheel's bytes are checked against
  `store.toml` again (one that changed is `HASH_MISMATCH`, and nothing is installed), then the
  page is written from them; uv puts each hash in the runtime's `uv.lock` and checks it as it
  installs. A wheel file `store.toml` does not record is never on the page;
- `store.toml`, listing which runtime uses which wheel (for gc). It records each wheel's
  SHA-256, size, whether it belongs to the build backend, its users and when it was last
  fetched (`fetched_at`). A runtime uses the wheels its `uv.lock` installs plus the build
  backend's wheels its own fetch needed. Each successful `env_add`, `env_remove`, `env_sync` and
  `env_reset` sets them from the lock and that fetch (`env_remove` without one keeps the build
  wheels the runtime had); `env_download(runtime=...)` adds the runtime to what it fetched for it.
  A recorded wheel is used only while its recorded hash is one the requirement allows;
  otherwise it is fetched again;
- `.uv-cache/`, the uv cache, so no tenant installs from another tenant's cache.

### Environment operations

Storage operations for runtimes. All are hidden, all are callable only with
`caller == "runtimes"` (`SCOPE_OWNED` otherwise), and all are recorded in run history. One
exception: storage itself may call `env_download`, as the child run its own `env_add`,
`env_remove`, `env_sync`, `env_reset` and `env_test` make to fetch what they need.

| Operation | What it does |
|---|---|
| `storage.env_download(store, features, packages=(), runtime=None, refresh=False)` | **The only operation that downloads packages for runtimes.** It resolves the features against the pins (see "Pins") with `uv pip compile --generate-hashes`, and downloads the wheels into the store. It resolves from the store first, so a store that holds everything needs no network; `refresh=True` asks the index first, for newer releases of packages without an exact `==` version (`env_reset` sets it, and so does `env_add` when it adds such a package). That includes the build backend's wheels (hatchling, and `editables`, which hatchling's editable builds ask for), which offline editable installs need. It ports `toft_kit/runtimes.py`'s wheel fetch. It does not import the toolkit. With `runtime`, `store.toml` lists that runtime as a user of what it fetched. Operations still reach their own external systems (a database, an API, an SFTP server) from a runtime: that is what they are for. |
| `storage.env_add(scope, features=(), packages=(), expires_after_days=None)` / `env_remove(scope, features=(), packages=())` | `uv add` / `uv remove` offline (`--no-index --find-links <store>/index.html`). It fetches what's missing first through `env_download`, as a child call. A plugin is one requirement with all its extras, as uv merges them; removing some of its extras rewrites the project and syncs, and so does removing anything from a stale runtime (see "Stale runtimes"), since `uv remove` would keep the old checkout's project. `env_add` with nothing new builds a runtime whose venv is gone (a reset that failed mid-sync). `expires_after_days` sets the expiry (1 or more days), `0` clears it and `None` (the default) keeps it; a negative one is `INVALID_PARAMS`. A package is a plain requirement: a path, a URL or an option (a token starting with `-`) is `INVALID_PARAMS`. |
| `storage.env_sync(scope)` | `uv sync` offline from the store. |
| `storage.env_reset(scope, dry_run=False)` | Checks `runtime.toml` and fetches what it needs first, then deletes `.venv`, `pyproject.toml` and `uv.lock` and rebuilds from `runtime.toml`. A failed check or fetch deletes nothing. A file it can't delete leaves the runtime half-deleted until a reset succeeds: a busy one (`RESOURCE_BUSY`) says to close the session using the runtime, then reset it again; anything else is `RESET_FAILED`. |
| `storage.env_doctor(scope)` | The worker's own doctor run in that runtime. Every installed feature's drivers import, and the versions match main. A doctor whose stdout is not exactly one JSON object (an import called `os._exit`) has failed, whatever its exit code. It reports what is stale (see "Stale runtimes") with a `RUNTIME_STALE` warning. A Python whose path is too long to start is `PATH_TOO_LONG`. |
| `storage.env_status(scope)` | What `runtimes show` reads, from the runtime's files alone (no process starts): `runtime.toml`'s definition, whether the venv is built, what makes it stale (`envdef.drift`), the versions its `uv.lock` installs (without the runtime's own project), `not_pinned`: the packages added by hand that the generated project's `constraint-dependencies` (the workspace lock's pins) don't name and that name no one exact version (`requests==2.32.3` is pinned), and `pin_now`: each of those as the exact spec of the version installed now, extras and marker kept (`envdef.pin_at`), which `runtimes doctor` offers as its fix. A lock it can't read warns `LOCK_UNREADABLE` (the hint names `toft runtimes reset NAME`). |
| `storage.env_test(scope, plugin)` | Runs that plugin's tests from the checkout inside the runtime (`pytest -m "not integration"`), with the lock's pytest in a `uv run --with` overlay, so pytest is never installed in the runtime. A stale runtime is refused (`RUNTIME_STALE`, the hint names `toft runtimes reset NAME`). When the store lacks pytest and it can't be fetched, the hint says to run the tests once while online, which fetches it. On a failure, `TESTS_FAILED` says where pytest's output is: above, in a terminal; otherwise (a notebook) its redacted end is kept in the tenant's `temp/envs/` and named in the hint. |
| `storage.env_gc_store(dry_run=False, gone=(), keep_days=30)` | Deletes the store's wheels that no runtime that exists uses (`store.toml`'s users are read against the runtime scopes there are), and wheel files `store.toml` does not record (a fetch that died), once they were fetched `keep_days` or more days ago (`runtimes gc` passes `keep_unused_days`). The age counts from `store.toml`'s `fetched_at`, the last fetch that needed the wheel; a file it does not record counts from the file's time; a record with no time (written before it was kept) counts as fetched now, and a real run records now for it. The report lists what goes (`wheels`: size, `age_days`, reason) and what stays (`kept`, with why); `gone`, for a dry run only, counts runtime scopes as removed already (what `runtimes gc --dry-run` would remove first). A wheel that can't be deleted keeps its record (`WHEEL_NOT_REMOVED`). `runtimes gc` calls it. |
| `storage.env_spawn(scope, argv, temp)` | Starts the runtime's Python, isolated (`-I`: nothing in the temp folder shadows the venv's modules), with a clean environment, and returns its handle as the in-process value. `temp` is the call's temp scope, made for the runtimes module in this session; if its folder is gone the call fails with `TEMP_SCOPE_GONE` (run it again), not as a broken runtime. |

`storage.trash` of a runtime scope also drops the runtime from `store.toml`'s users and deletes
its `env_test` logs (see "Settled when it was built (Task 16a)").

#### Stale runtimes

A runtime is stale when it was built from another checkout (`source` in `runtime.toml`) or
when one of its plugins' `pyproject.toml` has another SHA-256 than `plugin_hashes` records (its
dependencies may have changed). `envdef.drift` is the one check: `env_doctor` reports it (with
the toft and plugin versions the doctor run finds), `env_remove` rebuilds a stale runtime
instead of changing it in place, and `env_test` refuses one. A stale runtime is rebuilt or
synced before its next use.

#### The store's users

After an install, storage records the wheels the runtime's lock installs as used by it, under
the store's lock. When another process holds the store, the install still succeeds with a
`STORE_USERS_STALE` warning: the fetch already listed the runtime as a user of what it needed,
and the next env operation on it records the rest. `storage.trash` of a runtime (its owner's
`runtimes remove`) drops it from every wheel's users and deletes its `env_test` logs.

#### uv reads no config file

Every uv run storage makes sets `UV_NO_CONFIG=1`: a user's `uv.toml` (prereleases,
`resolution = "lowest"`, `exclude-newer`, an index) would move a runtime away from the lock. A
project's own `[tool.uv]` still applies (checked with uv 0.13: `package = false`,
`environments`, constraints and sources in the runtime's project, the workspace's sources and
conflicts in `uv export --frozen`).

#### Where toft comes from

Runtimes install `toft` and its plugins from the checkout main runs from, as editable path
installs *(call)*. Code changes reach runtimes without a rebuild. A change to a plugin's
dependencies (its `pyproject.toml` hash) triggers a sync. A runtime installs `toft` without
main's own extras. A kit's script is loaded from the checkout too, so `toolkit[<kit>]` installs
only the kit's dependencies.

#### Pins *(owner: A)*

Runtimes install exactly the versions in the repository's `uv.lock`. The workspace lock covers
every plugin extra and every kit's dependencies (see "Toolkit and kits"). CI tests the plugins
with it, and through toft the kits that have the interface. The kits' own tests run with the
toolkit's lock, `toolkit/uv.lock`, which may have another version of a package both use: 8 of 94
today, such as oracledb, 3.4.2 here (the db plugin's cap) and 26.2.0 there.
- Extras that can't be installed together are declared in `[tool.uv] conflicts` (for kits,
  `scripts/gen_kit_extras.py` finds and declares them; there are none today). They are the
  only reason an `auto-*` runtime is ever created.
- Nothing syncs `--all-extras`: main would get the packages of all 183 kits. The checks and
  the tests use the hand-written extra `all` (`uv sync --all-packages --extra all`).
- The package store can always be refilled identically, offline machines included.
- When toft and a plugin both pin a version, the pin applies where either applies
  (`(m1) or (m2)`; no marker at all when one has none).
- A plain library added by hand (`--package`) is not in the lock. It is resolved within the
  lock's versions where they overlap, and `runtimes show` marks it "not pinned".

#### Network settings

uv reads the proxy variables already in `ENV_ALLOW` (`HTTPS_PROXY`, `SSL_CERT_FILE`, ...)
and the index variables (`UV_INDEX_URL`, `UV_EXTRA_INDEX_URL`, `UV_INDEX`,
`UV_DEFAULT_INDEX`) from main's variables *(call)*. The index variables reach only toft's
own uv calls, never a project's task, whose code would see any login in their URLs *(ticket
37 review)*. They are the same for every tenant,
because one console serves them all *(owner)*; per-tenant network settings are not in v1.
No new setting is stored. Their values never
reach an error, a report or run history: uv's output is redacted first, including the URL of a
`name=URL` index entry (`UV_INDEX`), where a token may sit in the path. `NO_PROXY` names hosts
and is not redacted.

uv writes an index's URL into `uv.lock`, which git keeps, path and all; it drops only a login
*(ticket 38 review)*. So a credential goes in the URL's user part, or in
`UV_INDEX_<NAME>_USERNAME` and `UV_INDEX_<NAME>_PASSWORD` for a named index (they reach
toft's uv calls as the index does), never in the path:
- An index URL whose path holds what looks like a credential is refused before uv starts
  (`INDEX_TOKEN_IN_PATH`): a token core's redactor knows by its shape (GitHub, Slack, AWS, a
  JWT, `sk-`), or a long random piece (16 or more letters and digits, mixed, between `-`,
  `_`, `.` or `/`) *(call)*. A short segment such as `/T0KEN/` looks like a word: it is let
  through and stays in `uv.lock`.
- Output hides each index URL's path under its host (all but its last segment), with and
  without its login, so a file uv fetches below it shows nothing of it.
- A backstop: after each uv call, `pyproject.toml` and `uv.lock` are searched for every
  login and password the index and proxy variables hold. When one is found, both files are
  put back as they were before the call, and the call fails with `UV_WROTE_SECRET`.

A project's own code never runs with the index variables *(ticket 38 review)*. toft's sync
runs in steps. With them, `uv sync --no-install-local` locks and installs every package but
the project's own (the project, its workspace members, its path sources), and
`uv pip install` puts their build backends (`[build-system] requires`, and `editables`) in
the venv. Then, with none of them and offline, `uv sync --frozen --offline
--no-build-isolation` builds and installs the project's own packages and drops the backends.
`storage.uv` refuses `uv sync`, `uv build` and a `uv pip install` of a folder or sdist of
this machine, and runs `add`, `remove` and `version` with `--no-sync`, then toft's sync.
Known limits, where code that is not toft's still runs with the variables *(call)*:
- a dependency published only as an sdist is built in the first step: its `setup.py` or
  build backend can read them. `--no-build` would close this, but a package with no wheel
  could then not be installed at all;
- uv builds the project itself to lock it when its metadata is dynamic
  (`dynamic = ["version"]`), in `lock`, `add`, `remove`, `tree`, `export` and the first step.

### The worker: running one ticket

`python -m toft.worker` is part of the main package, so every runtime has it.
- **Start.** `storage.env_spawn` starts it with a clean environment: the `ENV_ALLOW` system
  variables, `TEMP`/`TMP`/`TMPDIR` set to the ticket's temp scope, and no `TOFT_*`.
- **The channel** (`toft.dispatch.channel`). Main and the worker exchange length-prefixed
  frames on the worker's stdin and stdout: `TFT`, one kind byte (`T` ticket, `Q` request, `B`
  batch, `R` result), the payload's length (4 bytes, big-endian, at most 64 MiB), then the
  contract's JSON. A larger payload is refused both ways, when it is written and when it is
  read (`FRAME_TOO_LARGE`). The worker checks its result before it sends it: one over the
  limit goes back as a failed result carrying `FRAME_TOO_LARGE`, without its report, value
  and child runs, and with its effects unless even they are over the limit (the error then
  says they were dropped). Bytes that are not a frame are `CHANNEL_CORRUPT`. Values never
  travel in frames: they are Arrow IPC files in the temp scope (`toft.dispatch.values`). Main's
  end is `WorkerChannel(process)`: `send_ticket`, `request` and `receive`. Its other refusals
  *(settled in ticket 22's review)*: a second ticket on one channel is `TICKET_USED` (a worker
  runs one ticket); a request or a receive after the final result is `CHANNEL_CLOSED`; a
  process started without a stdin or stdout pipe is `NO_WORKER_PIPE`; writing a frame of a
  kind that is none of the four is `UNKNOWN_FRAME_KIND`.
- **Keeping the protocol channel clean.** First, it takes its own copies of stdin and stdout
  for the channel. Then it points file descriptor 0 at the null device, and descriptor 1 (and
  `sys.stdout`) at stderr, so a driver, a plugin or a process it starts that prints or reads
  cannot touch the channel. That output reaches the owner: main copies the worker's stderr to
  its own (a terminal, or a notebook cell's output).
- **Reading the ticket.** It reads exactly one ticket frame and closes stdin, unless the call
  opens a cursor, which reads its requests there (see "Cursors"). It checks the schema version
  (`TICKET_VERSION`), then that it has main's toft version and every plugin version the
  ticket names (`RUNTIME_STALE`). A plugin the ticket names that is not installed here at
  all is left to the next step, which says `PLUGIN_NOT_INSTALLED`: installing it is the fix,
  not a rebuild.
- **Its Dispatcher.** It builds a Dispatcher for the ticket's tenant name with:
  - the modules the ticket names: its operation, children, answers and deferred writes. A
    managing module comes from `toft.modules`; a plugin `<name>` is imported as
    `toft_<name>` and its `MODULE` read. A module that is neither is `PLUGIN_NOT_INSTALLED`
    (the hint names `toft runtimes install`); one that fails to import, or a plugin whose
    `MODULE` is not its spec, is `PLUGIN_BROKEN`. It imports no other module *(ticket 99)*:
    a call into one that the ticket does not name was `NOT_GRANTED` before that too;
  - **ticket-backed stand-ins** for every main-side operation (see the next section);
  - a buffering `RunStore` whose records go back in the result.
- **Running.** It dispatches the ticket's operation with its params and the input value. It
  writes output values as Arrow IPC files in the ticket's temp scope (`VALUE_NOT_ARROW` for
  anything else, `VALUE_NOT_WRITTEN` when the temp scope is gone or its drive is full; the
  call fails, its effects still go back), and the result envelope to the saved stdout. Then
  it exits 0, unless the call opened a cursor (see "Cursors").
- **A refused ticket still gets a result.** A wrong version, a missing plugin or any other
  refusal comes back as a failed result for that ticket, so main learns why. Only a stream
  that never carries a whole ticket ends without one: exit 2, the reason on stderr, and
  `RUNTIME_CRASHED` in main.
- **What is not an `Exception`** *(settled in ticket 22's review)*. A `KeyboardInterrupt`, or a
  plugin's own `BaseException`, raised in the call fails it with `UNEXPECTED_ERROR`, naming
  its type only; the effects it already asked for and its child runs still go back. A
  `sys.exit` in the call ends the worker (`RUNTIME_CRASHED` with its code); one while a plugin
  is imported, or a `KeyboardInterrupt` then, is `PLUGIN_BROKEN`. A last guard around the
  worker prints the type and file:line of anything that still escapes (a `sys.exit` with a
  message included), never its message, and exits 1.
- **`--doctor`** imports toft, every installed plugin (a `toft-<name>` distribution that
  needs toft) and the packages they need that are installed here, and prints a JSON object
  (`toft`, `python`, `packages`: name to version, `failed`: name to the error's type, never
  its message; a `ModuleNotFoundError` adds the missing module's name from `exc.name`,
  `ModuleNotFoundError: duckdb`, so the owner knows what to install, and a plugin whose
  `MODULE` is not a `ModuleSpec` is `NO_MODULE_SPEC`). The JSON goes to the saved stdout, as
  a call's result does: what an import prints goes to stderr. An import that calls
  `sys.exit` or raises `KeyboardInterrupt` is a failure like any other. It exits 1 if
  anything fails to import. `storage.env_doctor` runs it, and treats a doctor whose stdout is
  not exactly one JSON object as failed *(settled in ticket 22's review)*: an import that
  calls `os._exit` ends the process before it can write one.

### Child calls inside a runtime

Plugin code is unchanged: it calls `context.dispatch(...)` as it does in main. Inside a
runtime, the worker's Dispatcher handles each child call one of three ways:
1. **A runtime operation listed in `children`:** it runs in the runtime. Examples:
   `dataset.write` called by `db.fetch_all(to=...)`, and a shortcut's `download` and
   `files.fetch_*`.
2. **A main-side read listed in `answers`:** it gets the stored report. Examples:
   `vault.resolve`, `vault.secret`, `storage.path` and `dataset.contract_rules`. The runtime
   machinery treats every answer as the answered operation's report and never looks inside it.
3. **A main-side write listed in `deferred`:** it is recorded as an effect and returns at once
   with `{"deferred": true}`, plus the ids its `defer` allocated, if any. Main applies it after
   the call, and its report, with the id main gave it, comes back in the call's `effects`
   (ticket 18 tests this with a test sink's `sink.label`). Examples: `artifacts.register`,
   and `storage.write_file` for a file a `download` staged in the temp scope.

Anything else is refused with `NOT_GRANTED`. The hint names the operation, and says which
plugin's `plan()` must declare it. Matching is exact on (module, operation, params), with one
exception: a deferred write may grant a folder (`path_under=`) instead of one path. Then an
operation whose file names are only known at run time (downloads, attachments, a kit's
outputs) can write any file under that folder, once per file.

How matching works:
- Calls are compared as `call_of(caller, operation, parsed params)`, so a param left out at
  run time matches its default in the plan.
- A folder grant matches only `storage.write_file`. Its `path` must name a file inside the
  folder, read by storage's own rule for a path in a scope (`relative_parts`: `/` or `\`
  between names, no root, drive or `..`, and every name one Windows keeps as it is, so
  `a.csv.`, `a.csv ` (Windows drops the dot or space), `CON` or a NUL byte is no file and is
  refused). A `staged` or `from_file` must be a file staged inside the ticket's own temp
  scope. Every other param must match the plan. A folder grant's one write per file keys
  each name as storage spells it: composed (NFC), then casefolded on Windows and macOS
  (`same_name_key`), so `out\a.csv`, `out/./a.csv` and `out/a.csv` are one file, and so are
  `é` written as one character and as `e` and a combining mark *(ticket 18 review)*.
- **A value of the call in a file's name** *(ticket 122's review)*. The files of a folder grant
  that the plan can name are in the grant (`DeferredGrant.files`), a kit's outputs too, and the
  runtime sends such a path as it is; of any other file it scrubs the name and keeps the folder,
  and of where a file is staged it keeps the call's temp folder and the name `Delivery` gave it,
  which no other `Delivery` of the job uses. So a day's rows, bound by that day, are written to
  `orders_{date}.csv`, and main never has to tell `a-1.csv` from `a-2.csv` by what a scrubber left
  of them. A name only the job knew that held a value is `VALUE_IN_FILE_NAME` (INVALID_INPUT; the
  hint: give a `to_name`): main neither guesses the file nor receives the value. No run of the
  call keeps a path that holds one, or a part of it, as the rest would say which value it was:
  what asks about the name and what refuses it no more than what writes it (`mark_names`).
- **Each deferred grant allows one write.** A second write that matches only a used grant is
  `NOT_GRANTED`, and the hint says the grant was already used: plan one `defer` per write. A
  folder grant allows one write per file path; a second write of a file the call already
  wrote (a fixed `to_name` for two sources, or `Report.csv` and `report.csv` where case is
  ignored) follows the grant's planned `if_exists`, as a file already there would: `fail`
  is `FILE_EXISTS` (CONFLICT; the hint names a `to_name` template and the other two
  rules), while `overwrite` and `skip` let storage apply the rule in order, so the later
  file wins or the first is kept *(ticket 21's review)*. Two identical `defer` calls are
  two grants, so the call may make that write twice: each `defer` counts. Main checks the effects against the ticket the same
  way when it applies them, so an effect without a free grant is never applied.
- **Allocated params are main's.** A deferred write matches with the grant's allocated ids
  filled in, so the runtime leaves those params out; a value it passes is replaced with
  main's id.
- An operation the runtime has no handler for is `NOT_GRANTED` too, never
  `UNKNOWN_OPERATION`.
- A deferred write cannot carry an in-process value (`VALUE_NOT_DEFERRABLE`): the runtime
  stages the data in its temp scope and passes `staged`.
- Stand-ins are not recorded in the runtime's run history. Main records the real calls: the
  questions when it plans, and the writes when it applies them.

### Results, effects and run history

The result envelope (`toft.contracts.RuntimeResult`, schema version 1) holds:
- `ticket_id`;
- the outcome (status, report, warnings, errors, metrics, classification, artifacts);
- the output value's file, if any;
- the child runs' records, already sanitized in the runtime with `core.params.sanitize`, each
  with its start and end time by the runtime's clock (`started_at`, `finished_at`);
- `effects`, in order.

The report and every other value in the envelope are JSON values. A report that holds a value
JSON cannot carry (a datetime, a Decimal) fails the call with `NOT_JSON`: the message names
"the report of <operation>" and the value's type, never the value. The envelope still carries
the effects and the child runs, since the runtime already accepted those writes, so main
applies and records them as for any failed call.

When the worker exits, main:
1. **Checks the envelope.** It accepts exactly one envelope per ticket, only from the process
   it started for it. Anything else is refused with `TICKET_MISMATCH`: a result for another
   ticket, or anything the worker sends after its result. A result is applied once, in its
   own call, and the run records that it was: applying the same envelope again is
   `RESULT_APPLIED`, and in another call `TICKET_MISMATCH`, so no effect runs twice *(ticket
   18 review)*.
2. **Records the child runs** under the parent run, with `caller` and `parent_run_id`, as if
   they had run in main, before any effect is applied, so history shows them in the order
   they ran. Each keeps the runtime's start and end time, held within the parent's window
   (from its start to now): a time outside it is clamped to its edge, since a runtime's clock
   is not main's. A record that is not one the worker writes (a field missing or of another
   type, the result of another run) is not recorded: `RUN_RECORD_INVALID` warns, its hint
   naming `toft runtimes doctor NAME, then toft runtimes reset NAME` *(ticket 18 review;
   ticket 27 review; ticket 28 review)*.
3. **Applies the effects in order,** each as a child dispatch from the effect's module, through
   the normal gates, and only those the ticket allowed. Files that follow each other, for one scope
   and by one rule, go in parts of up to 100 and of 128 MiB together, each part one
   `storage.write_staged` *(ticket 99)*: every file still takes its own free grant, and what is said of
   it is the same. A Ctrl-C waits for the end of the part, so that history is right about each of its
   files; the call then ends as cancelled, and says how many files are there. The first effect that does not fully
   succeed stops the effects after it, since they may depend on it: a FAILED effect and a
   PARTIAL one (applied in part) alike, read from the effect's status, not its errors. The
   call is then PARTIAL and gets every error and warning of that effect; an
   `EFFECTS_SKIPPED` warning says how many were not applied *(ticket 18 review: the owner's
   call)*. A call that failed still gets
   the effects it asked for before it failed: the runtime recorded them, so main applies them,
   and the call stays FAILED with its own error first. The applied effects' reports (a
   PARTIAL one's included) go
   in the call's report as `effects`, in order. When any of them is a `storage.write_file`,
   the report also gets `files` (`download_report`): one row per file written, with
   `source`, `to_scope`, `to_dir`, `to_name`, `size`, `sha256` and `action`. So every call
   that writes files lists them, whichever module made it. The existing `ARTIFACT_MISSING` /
   `artifacts.doctor` path covers a registration that failed after a Delta commit.
4. **Returns the outcome.** The value is read from its Arrow IPC file (memory-mapped). Storage
   discards the call's temp scope when the value is released, or at the latest when the
   session ends.

Failures:
- **A worker that dies** (crash, killed, non-zero exit without an envelope) fails the call with
  `RUNTIME_CRASHED`, the exit code, and the hint "Fix the runtime: `toft runtimes doctor
  NAME, then toft runtimes reset NAME`" *(ticket 27 review; ticket 28 review)*.
- **Ctrl-C in main** kills the worker, and the run is recorded as cancelled.
- **A temp scope that cannot be removed** (on Windows, a file still open in it) is a
  `TEMP_NOT_REMOVED` warning, naming the folder to delete. The call keeps its result.

Run history keeps `runtime` and `ticket_id` (in `history_keys`), never the ticket.

### Cursors (`fetch_many`)

`fetch_many` works like a DB-API cursor *(owner)*: each call returns the next batch. So a
cursor must keep its place between calls, and it does so in the worker *(call)*, or in main
for a source that runs in main (see "A cursor main holds" below):
- **Opening.** `fetch_many` is planned and ticketed like any call. The worker runs it up to
  the first batch, sends that batch, and waits. It keeps the connection and the source's
  position. Each batch frame names an Arrow file in the call's temp folder that holds its
  rows. The worker serves requests until the source runs out, a `close` request arrives, or
  its stdin ends (main went away): it then closes the cursor, sends the final result and
  exits. It reads every request through the buffered stream that read the ticket. A batch
  that cannot be sent (over the frame limit, or its file not written) closes the cursor and
  fails the call, keeping its effects.
- **The next batch.** The cursor's id is the `fetch_many` run's id. `cur.fetch_many()` calls
  `Dispatcher.next_batch(<id>, size)`, and `cur.close()` calls `Dispatcher.close_cursor(<id>)`.
  The Dispatcher hands both to the executor, which asks the open worker for the next batch
  over its stdin. Nothing is planned and no ticket is made. The request carries only a size,
  so it grants nothing: children, answers and deferred writes are still only the ticket's.
  `cur.fetch_one()` and `cur.fetch_all()` work the same way. An id with no open cursor is
  refused with `CURSOR_NOT_FOUND`; a size under 1 with `INVALID_PARAMS`, and the cursor stays
  open.
- **Batches.** Each batch comes back as an Arrow IPC file in the temp scope, with a short batch
  message (rows, done). The batch in which the source runs out is the last one: it says
  `done`, and the cursor closes with it. To say so the cursor reads one batch ahead, unless the
  source knows that it may have more (`may_have_more`, an API whose answer names its next page
  *(ticket 74)*): it is then read on only when the next batch is asked for, and the last batch
  may hold no rows. After that, like a DB-API cursor, fetches return an
  empty table with the columns; after `close()` they raise `CURSOR_CLOSED`. The final
  envelope, with the effects and the child runs, comes when the cursor closes, and main
  applies it then.
- **Closing.** The cursor closes when:
  - the source runs out;
  - `close()` is called, or the cursor object is garbage-collected (closed at the
    session's next call, or when it ends);
  - no request comes for `RuntimesConfig.cursor_idle_s` (600 seconds; for a cursor main
    holds, its module's `FetchConfig.cursor_idle_s`, closed at the session's next call);
  - the session ends, or its environment changes (`toft.use(environment=...)` closes the
    cursors its old handlers held);
  - Ctrl-C answers the CLI's `more?` prompt: the command's session ends, as when the answer
    is no, so the run is `success` and its effects are applied (Ctrl-C *during* a batch is
    another case: see "Run history").

  Then the worker sends the final envelope and exits, and storage discards the temp scope.
  Closing twice, or after the cursor ran out, does nothing. If the source fails in a batch,
  the cursor closes as FAILED, and the effects deferred until then are still applied. A later
  batch that asks for a call the ticket did not grant fails the same way, with
  `NOT_GRANTED`. A source whose own cleanup fails is a `SOURCE_NOT_CLOSED` warning (its type
  only): the rows already read are complete. An open cursor object keeps its session alive.
- **A cursor main holds** *(ticket 31's review, call)*. A source that runs in main
  (`runs_in = "main"`: dataset's lake rows, ADR 0004) opens its cursor in main when main calls
  `fetch_many`, with no runtime, no plan and no ticket. Main's Dispatcher holds it beside the
  cursor's run (`toft.dispatch.fetch.HeldCursor`, over the same `SourceCursor` a runtime
  keeps) and serves each step from memory: for dataset, the Delta scanner's batches. It
  closes as a runtime's cursor closes: when its rows run out, on `close()` or a dropped
  `Cursor`, when its source fails (FAILED with the source's error), and when the session ends
  (`Dispatcher.close` closes it before the handlers stop). Its idle time is its module's
  `FetchConfig.cursor_idle_s` (600 seconds): it holds no process, so no watch thread closes it
  early; the next safe point (the session's next call, or a step on any cursor) closes a
  cursor idle that long, with the `CURSOR_IDLE_CLOSED` warning on its run, and a later step on
  its id says why (`CURSOR_NOT_FOUND`, naming the module's `cursor_idle_s`). Each cursor main
  holds gets a handler of its own, started for it and shut down when it closes, as a ticket
  gets a runtime of its own: cursors open at once each keep their source's state (what its
  `source_report` says). Rejected: the module's shared handler, whose state a second cursor
  would overwrite; and `RuntimesConfig.cursor_idle_s` for both, which would tie the
  Dispatcher, a core package, to the runtimes module's config.
- **Only a top-level call opens one.** A child `fetch_many` is refused with
  `CURSOR_IN_CHILD` (PERMISSION): nothing lets a handler step a cursor (`next_batch` and
  `close_cursor` are the session's, through the Dispatcher), so one a handler opened would
  stay open until its session ends. A handler reads every row with `fetch_all`, or the first
  with `fetch_one`. One exception *(ticket 74)*: a runtime call that is a `fetch_many` itself
  may give its own child's cursor as its own, which is how a shortcut's `fetch_many` reads the
  file it downloaded. Main steps and closes that cursor as the call's, so nothing stays open.
- **A `fetch_many` in main may hand its cursor off** *(ticket 72)*. One that only finds out what
  to fetch (`query.fetch_many`: a saved query's SQL, its profile, its binds) gives a `HandOff`
  as its value: an operation and its params. The Dispatcher makes that call as a top-level
  one, whose run is the cursor. The caller gets the opened call's result, with the first
  call's warnings and what its report adds; when the opened call fails, the first one failed
  too, and its failure is what the caller gets, naming the opened run. The params handed over
  are not recorded with the first run; the opened run keeps the first one's id (`handed_by`),
  and `runs.show` and a wide `runs.list` say what it is about by the first one's params. One
  step only, from a fetch_many in main to a fetch_many (`INVALID_HAND_OFF`), and a child that
  would hand off is `CURSOR_IN_CHILD` still.
- **One thread per cursor.** A `Cursor` takes no lock. Two threads using one cursor race: a
  `close()` in one can run while the other's batch is being read, and the cursor's
  `to_arrow()`, rows and batches can mix steps from both. Use each cursor from one thread, or
  hold a lock around every call on it.
- **Run history.** A cursor is one run. It is recorded when it opens and finished when it
  closes, with rows and batches in its metrics. Next-batch requests are not separate runs.
  Ctrl-C during a batch records the run as cancelled and drops its effects.
- **A runtime with an open cursor is busy.** It is not changed until the cursor closes
  (`RUNTIME_BUSY` after `busy_wait_s`).
- **The trade-off.** Secrets stay in the worker's memory while the cursor is open, not for one
  call only.
- **`fetch_one` and `fetch_all` open no cursor.** The worker stops after the first row, or
  after everything, and exits.
- **The CLI** can't keep a cursor past one command (see "The fetch verbs work like a DB-API
  cursor").

### Single use, spelled out

- **The ticket never touches disk.** It exists only in main's memory and on the worker's
  stdin. It is never logged, never stored, and never put in errors or results. A job's grant
  record, which holds no secret, is stored so another session can finish it (see "Jobs
  outlive the kernel" under Sessions).
- **One worker process per ticket.** The worker reads the ticket once, runs one call (or
  serves one cursor) and exits.
- **Main accepts one final envelope per ticket, only from that process.** A cursor's batch
  messages come before it and grant nothing. Answers match exactly. Anything not in the ticket
  is `NOT_GRANTED`.
- **Secrets live only in the worker's memory, for one call or one open cursor.** The worker's
  errors go through the same rules as main's: no secrets, connection strings or bound values.

### The `runtimes` module (main)

#### Config, catalog and artifacts

`RuntimesConfig(ModuleConfig)`: `default="default"`, `auto_install=True`,
`auto_create=True`, `busy_wait_s=60`, `cursor_idle_s=600`, `keep_unused_days=30`,
`expire_after_days=None` *(call; the owner: no expiry by default; 0 means none too)*. With
`auto_install` or `auto_create` off, the call fails with `FEATURE_MISSING` and a hint naming
the exact `runtimes install` command. `busy_wait_s` and `cursor_idle_s` must be above 0 and at
most `threading.TIMEOUT_MAX` (the longest wait a thread can be given); anything else is
`INVALID_CONFIG` when the config is made, with that range in its hint.

`RuntimeCatalog` (`catalogs/runtimes.sqlite`) has a `runtimes` table: name, scope, status
(`building|ready|broken|expired`), how it was made (`auto`, `manual` or `pipeline`, with the
pipeline's name), features and packages (JSON), toft version, built_at, expires_at,
created_at, last_used_at and last_error_code.

Runtimes are registered as artifacts of type `runtime`.

#### Expiry *(owner)*

A runtime's expiry comes from `runtimes create --expires-after DAYS`, or else
`expire_after_days`; none by default. `runtimes install NAME --expires-after DAYS` sets it
later, and `0` means it never expires (at create too). It counts from the last build, so a
reset starts it again.
- **Past it, the runtime is never selected.** Its status becomes `expired`, and a call that
  needs its features installs them elsewhere, as if it didn't exist.
- **`default` and pipeline runtimes are rebuilt instead** (`env_reset`) before their next
  use. Progress says why.
- **`runtimes gc` removes the other expired runtimes** (with `--dry-run`), like unused `auto-*`
  ones. `toft doctor` lists them before that.
- With pins from the lock (option A), a rebuild gets newer versions only after the lock
  changes. Expiry matters most for libraries added by hand, which are not pinned.

#### Made by hand *(owner)*

`runtimes create NAME`, then `runtimes install NAME ...`:
- a feature (`db[oracle]`) or a kit (`--kit fixedwidth`) is looked up in the plugin catalog,
  its requirements are installed through storage, and the runtime is marked as able to run
  it;
- a plain library (`--package requests`) is installed and marks nothing.

Everything goes through storage's environment operations, like an automatic install.

#### Operations

| Operation | Tier | What it does |
|---|---|---|
| `runtimes.list` | S0 | name, features, status, size (`storage.show --size`: human in the table, and bytes too in `--json`), last used |
| `runtimes.show NAME` | S0 | `runtime.toml`, installed packages and versions, recent runs (the last 10 whose history records `runtime=NAME`, through `runs.list --where`), whose it is, and whether it is the default one |
| `runtimes.plugins` | S0 | the processor catalog: plugins and kits, their features, one-line help |
| `runtimes.explain OPERATION [--param value ...]` | S0 | plans a call without running it. Shows the features, the runtime it would use, what it would install, and the profile, scope and operation names it would be allowed. Never values. |
| `runtimes.create NAME [--features ...] [--expires-after DAYS] [--dry-run]` | S1 | a new runtime, made by hand |
| `runtimes.install NAME [FEATURES...] [--kit KIT ...] [--package PKG ...] [--expires-after DAYS]` | S1 | e.g. `toft runtimes install default db[oracle] dataset --kit fixedwidth`; `--expires-after` sets the expiry (`0`: none) |
| `runtimes.uninstall NAME [FEATURES...] [--kit ...] [--package ...]` | S1 | |
| `runtimes.reset NAME [--dry-run]` | S1 | delete and rebuild from `runtime.toml`; the expiry starts again |
| `runtimes.doctor NAME` / `runtimes.test NAME PLUGIN` | S0 / S1 | `storage.env_doctor` / `env_test`, under a use lock |
| `runtimes.download [FEATURES...] [--kit ...] [--package ...]` | S1 | fill the store ahead of time, for example before going offline |
| `runtimes.remove NAME [--dry-run]` | S2 | trash a runtime (`toft storage gc --older-than 0s` frees the disk now). `default` can only be reset (`DEFAULT_RESET_ONLY`). |
| `runtimes.ensure`, `runtimes.conflicts` | S1 / S0 | *hidden, a child's alone:* make a call's runtime ready without running the call (`pipeline.prepare`), and refuse a job whose features the checkout says can't be installed together (`pipeline.save`). *(ticket 92)* |
| `runtimes.gc [--dry-run]` | S1 | remove expired runtimes (except `default` and pipeline runtimes, which are rebuilt), `auto-*` runtimes and those of pipelines that were never saved, both once unused for `keep_unused_days`, runtimes of pipelines that no longer exist, runtimes a stopped remove left marked (`REMOVING`), and store wheels no runtime uses |
| `runtimes.doctor` (no name) | S0 | stale, broken, expired, unused or half-removed (`REMOVING`) runtimes, unpinned packages, store size, each with its fix |

QoL: names complete in the shell, `@last` works, and `toft doctor` includes
`runtimes.doctor`.

#### Settled when it was built (Task 14)

The `runtimes` module's catalog, config, plugin catalog and runtimes made by hand.

- **Several values.** The generic CLI takes several values for any tuple or list param: a
  positional one takes one word each (`nargs="*"`), a flag is repeated (`action="append"`), and
  one JSON list still works. So `toft runtimes install default db[oracle] dataset --kit
  fixedwidth`, and `create NAME --features F --features G`. In Python the fields take a list or
  a tuple, never one string.
- **Name.** NAME is the last segment of the scope `runtimes/NAME`, so `create` checks it against
  storage's segment rule (`toft.core.names.validate_segment`) and refuses `store` before
  anything is made (`INVALID_NAME`, with a name to try that no runtime has: `Dev` with `dev`
  taken offers `dev-2`). A name not found suggests the closest one in any case (`DEV` finds
  `dev`).
- **Reset and download** *(ticket 26 review)*. `reset NAME [--dry-run]` and `download` are
  built with the runtimes made by hand, as thin calls to `storage.env_reset` and
  `env_download`, so the hints that name them work. A create storage refused leaves the
  runtime's folder with no `runtime.toml`; `env_reset` reads that as an empty definition, so
  `reset` builds the runtime with toft alone, ready to install into. `create --dry-run` says
  what it would install and its expiry, and changes nothing.
- **Order.** `create` checks the name, the expiry and the features first, then makes
  `runtimes/store` through `storage.create` if `storage.show` says it is missing (a store made
  meanwhile by another create, `SCOPE_EXISTS`, is fine), then `runtimes/NAME`, then the catalog
  row (`building`), then the `runtime` artifact, then `env_add`. The artifact comes before
  `env_add` (not after), so a runtime kept broken is still an artifact and `@last` finds it. An
  active `runtime` artifact of this module with that name but no row (left behind) is archived,
  with an `ARTIFACT_REPLACED` warning; likewise a `runtimes/NAME` runtime scope with no row (a
  create stopped before its row was written) is taken over, with a `RUNTIME_ADOPTED` warning,
  instead of failing with `SCOPE_EXISTS`. A runtime left with no artifact (its `create` failed
  to register one) gets it at its next change; when that fails too, `ARTIFACT_MISSING` warns.
- **Status.** A runtime is `building` while storage changes it, and its row is read back from
  `storage.env_status` after each change. When storage refuses before it changes anything
  (`ENV_CONFLICT`, `PACKAGES_UNAVAILABLE`, `INVALID_PARAMS`, `FEATURE_UNKNOWN`,
  `NOT_IN_RUNTIME`, `BAD_PROCESSOR`), a runtime keeps its status; any other failure marks it
  `broken`, a run stopped outright (Ctrl-C) too. Either way `last_error_code` records the code: the error's,
  `UNEXPECTED_ERROR` for a bug (as its run records it) or `INTERRUPTED`. When the change worked
  but the read-back failed, the runtime is `ready` with the features and packages the change
  reported, and a `RUNTIME_UNREAD` warning says why. A failed `create` keeps the runtime
  (broken); its hint names the `runtimes install` command that finishes it, and says when the
  expiry it asked for was not set (`runtimes install NAME --expires-after DAYS` sets it). The
  runtime's change lock (Task 15a, below) goes around this one place where a runtime changes.
- **Kits.** A kit's feature is `toolkit[<kit>]`. In a checkout without the toolkit plugin,
  installing one is `KIT_NOT_READY` (the hint says how to run the kit on its own).
- **A broken plugin or kit.** One whose `pyproject.toml` is missing, can't be read, or lacks
  `[project]` or its `[tool.toft]` / `[tool.kit]` table is left out of the catalog with a
  `BAD_PROCESSOR` warning (`plugins`, `create` and `install` pass it on) that names the file
  and how to restore it (`git checkout -- FILE`). A kit, or a plugin uv can still read, blocks
  only itself: only installing that one fails. A plugin whose `pyproject.toml` uv can't read
  (missing, not TOML, no `[project]` with a name and a version) stops every change to every
  runtime, *(ticket 26 review)*: a runtime installs toft from the checkout, a uv workspace whose
  members are every plugin, and uv reads every member's `pyproject.toml` whatever it installs
  (uv 0.13; only `--no-sources`, which drops the editable installs, avoids it). So `create`,
  `install`, `uninstall`, `reset` and `download`, and storage's `env_*` operations under them,
  refuse with `BAD_PROCESSOR` before anything changes; a ready runtime stays ready, and
  `plugins`, `list` and `show` still work. `BAD_PROCESSOR` is one of the refusals that keep a
  runtime's status.
- **Hints and paths** *(ticket 26 review)*. Every command a hint of the runtimes module or of
  storage's `env_*` operations names parses with the CLI (a test reads them all), with the
  runtime's own name where it is known. uv names files by their whole path: where its text
  reaches an error or run history, storage writes the home folder as `~`
  (`toft.core.paths.home_hidden`), and `env_status` reports `source` that way too.
- **`show`** reads `storage.env_status` (no process starts). When storage can't answer, it
  shows the catalog row as a `PARTIAL` result with storage's error as the warning.

#### Settled when it was built (Task 15a)

Choosing a runtime and making it ready; 15b runs the call.

- **Locks.** A shared lock built from exclusive OS locks (`toft.core.locks.try_lock`, moved
  out of storage so storage and runtimes both use it; the OS drops it when a process dies).
  Runtime NAME's lock folder is `tenants/<t>/temp/runtimes/NAME/`: the module's own, in the
  tenant's temp folder like storage's `temp/sessions/`, never in a runtime or store scope,
  where storage alone writes. A lock makes what is missing of it, the tenant's `temp/` too
  (at 0700), but nothing above `temp/` (`LockFolder` carries that bound). A change holds
  `change.lock` from start to end. A use lock takes it for a moment, locks its own
  `use-<ulid>.lock`, then releases it, so no call starts while a change waits or runs. Before a
  change touches the runtime it waits until no `use-*` file is held, removing the ones nobody
  holds (their process died). Windows locks per handle and POSIX `flock` per open file
  description, so the locks hold between threads of one process too (an `fcntl` record lock
  would not; checked on Linux). A use lock is released once: `release()`, the end of a `with`
  block, or garbage collection (`weakref.finalize`), so a call can hand it to the cursor it
  opens. Both waits (for another change, then for the calls and cursors using it, in this
  process too) end at `busy_wait_s` with `RUNTIME_BUSY`, whose message says whether a change or
  calls (how many) hold it and whose hint says what to close. Each wait says on stderr when it
  starts (`runtime NAME: waiting for 1 call or open cursor using it to end (up to 60 s)`, `...
  waiting for another command changing it (up to 60 s)`). A folder that can't be written is
  `RUNTIME_LOCK_FAILED`, naming it; one whose path is too long is `PATH_TOO_LONG`
  (`toft.core.paths.path_too_long`, shared with storage). The retry loop is
  `toft.core.locks.wait_for`, which storage's session and store locks use too. A job goes on when
  its kernel is killed, and the kernel's use lock went with it: so a change waits for the jobs that
  run in the runtime without their main too (`sessions.jobs_left`), and its `RUNTIME_BUSY` names
  their runs. It goes by whether the worker runs, not by the job's record: a cancel takes the job's
  end first, and the worker has 5 s to stop after that. Where the system does not say whether a
  worker runs (its process number is another program's now), the message says so and names the
  `toft runs cancel` that frees the runtime *(ticket 92)*.
- **`ensure_runtime(context, features, *, runtime=None, made_for=None, takes_over=None, exact=False) -> Ready`**
  (`ensure.py`), which the executor calls with the module's context; `Ready` holds the row,
  the use lock, what was installed and the warnings. Ready rows past their expiry are marked
  `expired` first (only while their expiry is the one read, so a runtime another process
  rebuilt meanwhile stays ready). Then: the plan's runtime, else `select`, else `default`.
  With `made_for` the plan's runtime is a pipeline's own: found by whose it is, made with
  exactly its features, and filled when a revision needs more; with `exact` what the call does
  not need goes last (`env_remove`), when nobody else uses the runtime, as "Each pipeline's own
  runtime" says.
  Without `made_for` it must exist (`RUNTIME_NOT_FOUND`, checked before its lock is taken,
  so a typo leaves no lock folder) and have every feature, else `FEATURE_MISSING` with
  nothing installed. The runtime's change lock is taken, the runtime
  looked at again under it (a selected one that changed meanwhile gives way to `default`),
  calls waited for only when something must change, so a call that waited for another's
  build changes nothing, then the lock is turned into the call's use lock with no change in
  between. `ENV_CONFLICT` on `default` makes `auto-<hash>` in one build with exactly the
  features; on any other runtime it is the call's error. Each change drains first, so its
  progress line comes after any wait.
- **Rebuild and sync,** for any runtime `ensure` uses, each one change with a line on stderr.
  Rebuilt (`env_reset`): a row still `building` once its lock is free (its builder died; it
  is marked broken, `INTERRUPTED`, first), a `broken` one, one past its expiry, one built from
  another checkout (`env_status`'s `source` drift). Synced (`env_sync`): one built for another
  toft version, whose plugins' `pyproject.toml` changed, or whose venv is gone. A selected
  runtime is never expired (it is not chosen); an expired `auto-*` runtime needed again after
  an `ENV_CONFLICT` is rebuilt like `default`, rather than failing. A broken runtime that was
  never built, whose first build storage refused before it changed anything (KEEPS: an
  `auto-*` whose features clash among themselves, a store empty while offline), is not
  rebuilt: the next call runs that `env_add` again (`building it, as its first build was
  refused (CODE)`, or `installing F`), so a clash stays a broken runtime, never a ready empty
  one.
- **Auto flags.** `auto_install` governs installing into `default`, `auto_create` making
  `default` or an `auto-*` runtime. With `auto_install` off, a `default` the first call makes
  holds toft alone and that call fails, so what `default` holds never depends on which call
  came first. An `auto-*` runtime is made for its features and gets them; a pipeline's own
  runtime is made and filled on its run whatever the flags say (it is built for the pipeline,
  and a hand-made one would be a manual runtime that `select` picks). `FEATURE_MISSING`
  (category NOT_FOUND) says which flag stopped it, then gives the command, which the CLI
  parses as it is: `toft runtimes install NAME F...` or `toft runtimes create NAME
  --features F ...`.
- **Progress** (stderr, also in a notebook): `runtime NAME: creating it with toft only
  (first runtime call)` / `... for F, which runtime default can't take (ENV_CONFLICT)` /
  `... for its pipeline alone`, `installing F (first use)`, `rebuilding it, as <why>`, `syncing it, as
  <why>`, and the waits above, each before the step it waits for. A runtime handed to a call
  gets `last_used_at`.
- **Expiry after create.** `runtimes install NAME [--expires-after DAYS]`, passed on to
  `env_add(expires_after_days=...)`: `None` keeps it, `0` clears it (storage used to refuse 0),
  1 or more sets it. One typed `int | None` was chosen over a separate `runtimes expire`
  operation (a handler and a CLI verb for one field) and over a `clear_expiry` flag (two
  params for one value). `create --expires-after 0` overrides the config: no expiry. The
  config's `expire_after_days = 0` means the same (no expiry), as on the command line.

#### Settled when it was built (Task 15b)

Running a call in a worker; cursors are 15c.

- **`RuntimeExecutor(context)`** (`executor.py`, `ModuleSpec.executor` of the runtimes
  module) runs a call: `storage.temp_create`, the plan, `ensure_runtime`, `storage.env_spawn`
  of `python -m toft.worker`, one ticket out and one result in over `WorkerChannel`,
  `apply_result`, then the value read from its file. `Ready.lock` is released in a `finally`.
  The ticket names the runtime the call runs in (`Ticket.runtime`), so the worker's hints name
  it. The executor reports where it ran the call in `Outcome.placement`, a `Placement`
  *(ticket 27 review: not `execution`, a word the glossary keeps from runs)*: `runtime`,
  `installed` (comma separated, ending "and N more" past the 200 characters history keeps)
  and `ticket_id`, failed calls too once the runtime was chosen (`EXECUTOR_HISTORY_KEYS`,
  its fields).
  The Dispatcher adds them to the report only under keys the handler's report does not use,
  and keeps the executor's values in run history on top of the handler's own keys. `wrap`
  and `plain` leave out the keys the executor added when they choose a report's shape
  (`DispatchResult.executor_keys`, since 15c; `ExecutionResult.own_report()`), so a listing
  stays `Rows` and a table. The inline executor sets none: there is no runtime to name, and plugin tests compare reports
  whole. A value main cannot read back (outside the temp scope, not Arrow)
  fails the call on top of what was applied, whose effects and files stay in the report. A
  call that opened a cursor was refused (`CURSOR_NOT_READY`) until 15c built cursors.
- **Shared with the inline executor** (`toft.dispatch.calls`): the plan and ticket, the
  NOT_JSON check, and `TempScopes`, which holds a call's temp scope for the call and for the
  value read from it (a holds count, a finalizer on the value, a queue for values released
  inside a call drained at main's next safe point, TEMP_NOT_REMOVED when it stays). Every read of a
  value file named by a runtime goes through `value_path`, which refuses a NUL byte with a
  plain check before it resolves the path.
- **The tickets name main's plugin versions:** each `toft-<name>` distribution the ticket's
  calls name (the modules the worker loads), so `RUNTIME_STALE` covers plugins.
- **The worker's process** (`storage.procs`). Windows: a venv's `python.exe` is a launcher
  that starts the base interpreter, so the process is created inside a job object of its own:
  `kill()` ends the job, the real Python and whatever it started included. *(Changed by ticket
  110: it was created suspended, put in the job, then resumed, and main killed in between left
  it suspended for good.)* Windows puts it there as it creates it
  (`PROC_THREAD_ATTRIBUTE_JOB_LIST`, Windows 10 and Server 2016 or later), which Python's own
  `CreateProcess` can't ask for, so toft makes that one call itself (`storage.job_objects`),
  in the place of the private method in which `subprocess.Popen` makes it *(call)*. Everything
  else (the pipes, `poll`, `wait`) stays Python's. A `Popen` that calls that method in another
  way than CPython 3.12.15 does is refused before a process is made (`PYTHON_NOT_SUPPORTED`),
  so an update of Python can't quietly start workers outside their jobs, and every test that
  starts one says so. Rejected: a starter of toft's own on documented calls alone, which would
  need no private name but its own pipes, `poll`, `wait` and time-outs, for a method that
  3.12, which gets security fixes only, has not changed on Windows since May 2023.
  Chosen over
  killing the process tree (a pid can be reused between finding and killing it, and a child
  started in between is missed) and over starting the base interpreter `pyvenv.cfg` names
  (that relies on the launcher's undocumented set-up). It runs in a new process group
  without a console window. POSIX: a new session; `kill()` signals the group while the
  process is not yet reaped. Either way Ctrl-C in main's console reaches main only.
- **stderr** *(changed: a job's output now goes to its run log, which a live call follows)*
  is a pipe that main copies to its own `sys.stderr` as it comes, decoded as UTF-8
  (the worker writes UTF-8 whatever the console's code page): a terminal, or in a notebook the
  cell's output. `RUNTIME_CRASHED`'s hint says the worker's words are above.
- **Bounds and stops.** After its result the worker has `EXIT_WAIT_S` (30 s) to end its output
  and exit; otherwise it is killed and its result still applied, with a `WORKER_NOT_EXITED`
  warning. The result is complete and checked (its ticket, nothing after it), and what the
  runtime did for it is done. This rests on two rules: a runtime's durable writes are
  registered in main (they are effects in its result, which main applies and records), and
  running a call again must not write twice what a result already applied. Dropping the
  result would break both: its writes would go unregistered, and the call run again for them
  would write them twice. A worker whose output ended without a result gets as long before
  it is killed. A channel failure (`CHANNEL_CORRUPT`, `TICKET_MISMATCH`, `FRAME_TOO_LARGE`)
  kills and reaps the worker, and a batch frame for a ticket that opens no cursor is
  `TICKET_MISMATCH`. Every path after the spawn kills the worker (harmless once it exited),
  reaps it, and closes main's ends of its pipes once no helper thread reads them. The channel
  decides for stdout (`close_pipes`): its drain may still read it when something outside the
  worker holds the pipe open, and then it stays open, since closing a stream another thread
  reads waits for that read.
- **What a call started, by OS.** Windows: it ends with the call on every path, after a
  normal exit too: the kill ends the worker's job, and a job whose last handle goes ends what
  it holds, so it is the same for a job that outlived its main *(ticket 110: such a job's
  leftovers ran on before)*. A program that a handler of someone's own opens from a worker (an
  editor, `os.startfile`) therefore closes as the call ends; toft opens editors and VS Code,
  and runs uv, git and a project's tests, from main, where none of this holds. POSIX: main signals the worker's process group only while
  the worker has not been reaped (after that its group id may belong to another process), so
  a kill during the call (a timeout, a channel failure, Ctrl-C) ends what the worker started,
  but a process the worker leaves running after a normal exit keeps running, as does one
  that started a session of its own. No plugin starts processes: Task 16b checked by
  searching `plugins/` for `subprocess`, `Popen`, `os.spawn*`, `os.fork`, `os.exec*`,
  `os.system`, `os.popen` and `multiprocessing`, and found none (`echo` is the only plugin).
  So there is no `starts_processes` flag and no `waitid` path. Ending a group after a normal
  exit needs the leader kept unreaped until then (`os.waitid` with `WNOWAIT`), and macOS has
  no `os.waitid`: the first plugin that starts processes owns that change, in its own task
  (the plan's rule under Task 16).
- **When main dies as it starts a worker *(ticket 110, call)*,** the worker ends by itself, at
  every step up to the whole ticket, so no later session has a process to look for and none is
  ever ended by a guess at whose it is (a pid is used again within seconds, and another
  builder's or home's worker looks the same). Windows: every worker's job object ends what is
  in it once its last handle closes, and main holds that handle before there is a process: main
  dies, the worker dies. That holds until a job's worker is given a handle of its own, the
  moment it can outlive main. From there on, and on POSIX from the fork, its stdin does it:
  main's end of the pipe closes with main, and a worker that reads the end of its stdin before
  a whole ticket exits (code 2) as soon as its Python runs, a tenth of a second or so after its
  creation. Nothing bounds a start: a worker that takes 30 s (a virus scanner) is left alone by
  every session, and a main that is only slow holds the pipe open, so its worker waits.
  Rejected: sweeping up suspended processes (what makes one certainly toft's, before it ran a
  line?), and putting a process that already runs in its job (what it started before then is
  outside it).
- **When main dies without warning *(call, ticket 27; changed by ticket 30)*,** a job runs on
  to its end (see "Jobs outlive the kernel" under Sessions): on Windows its job object is
  named, and the worker holds a handle to it, so it lasts as long as the worker, and what the
  worker leaves running ends with it; on POSIX it leads a session of its own. A cursor, and a
  job whose deferred write holds a secret, close with main instead. Windows: main holds their
  job object's only handle. POSIX:
  the worker keeps stdin open, and a thread watches it for its hang-up while a batch (or such
  a job) runs (poll; kqueue on macOS, whose poll says nothing of a pipe polled for no
  event); once it hangs up and the call has not ended within `STDIN_GRACE_S` (5 s), the
  worker ends at once, with its process group when it leads one. Main passes no pid.
- **Ctrl-C.** Main exchanges frames on a helper thread and waits in 0.1 s steps (a blocking
  pipe read cannot be interrupted on Windows): KeyboardInterrupt kills the worker, the run is
  recorded `cancelled`, the temp scope discarded, the runtime released, and it is raised on.
  Accepted gap: a Ctrl-C from the moment `env_spawn` has started the process (its child run
  included) until `Worker` (`process.py`) holds it leaves the process to its collection.
  That limits itself: collecting the process object closes main's ends of its pipes, the
  worker reads no ticket and exits with code 2, and on Windows the job handle's finalizer
  ends the job.
- **`TOFT_DEBUG`** cannot reach the worker through its environment (no `TOFT_*` there, and
  `env_spawn` keeps it that way): main passes `--debug`, and the worker prints where a bug
  happened, file and line only.
- **A session dropped without `close()`** closes when it is dropped: it holds its facades
  weakly (they hold it), so it is in no reference cycle. One a user's own cycle keeps alive is
  closed by `close_dropped`: at once outside any call, else at the next top-level dispatch or
  at exit, never inside another session's call when the cyclic GC runs there.
- **`Grants.use`** holds a lock from looking a grant up to marking it used, so two threads in
  a runtime never take one grant twice.
- **The drift test runs before the change lock** (it ran under it in 15a). `ensure` looks
  at a ready, unexpired runtime with `storage.env_status` before it takes the lock; a look
  that finds no drift stands under the lock while the runtime's row (status, build time,
  toft version, features, packages) is the same, so calls with nothing to change never queue
  on the lock just to look. A look that finds drift, or a row that changed meanwhile, is
  looked at again under the lock. Chosen over a cache per runtime, which would have to notice
  changes to the checkout's `pyproject.toml` files that the look reads anyway.

#### Settled when it was built (Task 15c)

Cursors in a runtime.

- **An open cursor holds its worker, its runtime and its temp scope** until it closes. A cursor
  call runs as any call does up to the worker's first message, and a cursor ticket's first
  message may be its result: the worker refused the ticket (`RUNTIME_STALE`, say), or the
  source failed or was empty before its first batch. That result is applied and no cursor
  stays open. A first batch that says `done` closes the cursor at once. `next_batch` is one
  request and one answer on the same channel; an answer that is the result (the batch could
  not be sent) closes the cursor. Every close receives the final result (asked for with a
  close, unless the last batch came), stops the worker, releases `Ready.lock`, applies the
  result in main and lets go of the temp scope. A runtime with an open cursor is busy:
  `RUNTIME_BUSY`'s hint says to close its open cursors, and the change goes through after.
- **Bounds.** A batch has none: a slow query is not a fault, and Ctrl-C works at once. A
  close has none either, as a one-shot call's result has none: a user's `close()`, the
  safe-point close of a dropped cursor, the result after a `done` batch and
  `Dispatcher.close()` all wait for the worker's answer (in short steps, so Ctrl-C works), so
  a slow source cleanup keeps its effects. Only the idle watch's close is bounded, because it
  must free the runtime: it has the exit wait (`EXIT_WAIT_S`, 30 s), and a worker that does
  not answer in time is killed and the cursor fails with `CURSOR_NOT_CLOSED`, its effects
  dropped (the rows already fetched are complete). An answer that arrived while it was being
  killed still counts: only its exit was slow. (15c first bounded every close; the review's
  ruling kept the bound for the idle close only.)
- **Failures.** A batch file name main can't take (`value_path`: `..`, an absolute path, a NUL)
  closes the cursor FAILED with `VALUE_NOT_IN_TEMP`; main still asks for the result, so its
  effects apply. A worker that dies is `RUNTIME_CRASHED`, whose hint says where its stderr
  went; the cursor closes FAILED with its lock and scope freed and nothing applied. Ctrl-C
  during a step kills the worker, frees the runtime, discards the scope and drops the cursor
  without its effects; the run is `cancelled`. Main tries for a cursor's lock between short
  sleeps, so Ctrl-C is felt while the idle watch holds it: the run is `cancelled`, and the
  cursor is left to the watch, which stops its worker, and to the executor's `close()`. A
  wait for a lock, even a short one, cannot be interrupted on Windows: Ctrl-C is raised as the
  wait returns, so a wait that got the lock would leave it held with nobody to let it go. A
  try does not wait, and Ctrl-C lands in the sleep between tries, the lock not taken. (15c
  first waited in short timed waits; round 2 of its review found that window.) The executor's
  `close()` abandons what main's Dispatcher left open (it closes its cursors first) and
  neither raises nor hangs: an abandon that fails is logged by its type, and a cursor whose
  lock is still held after `JOIN_S` (5 s; its worker is already killed) is dropped without
  it, with a warning.
- **Batch files are removed once released; batches do not hold the scope.** A batch's table
  (`TempScopes.batch`) gets a finalizer that only queues its file, removed at the executor's
  next step, so a long cursor keeps about two files on disk: the batch in use and the one
  just released. The scope goes when the cursor closes, even under a batch table still
  mapped. If the OS refuses that (Windows may, for a mapped file; the machine it was built on
  did not), it is `TEMP_NOT_REMOVED`, left for the session's sweep, never an error. Chosen
  over batches holding the scope as a call's value does: the scope would outlive the cursor
  for as long as the user keeps its last batch, and a close could never say it was clean.
- **The idle watch.** One thread per open cursor, which sleeps until the cursor's deadline:
  its last request plus `cursor_idle_s`. A step moves the deadline when it starts and when it
  ends, so a long batch is not idle time; a wake that finds the deadline moved sleeps again,
  which does what a generation number would. Chosen over a `threading.Timer` per request (a
  thread started and cancelled on every batch). The watch ends when the cursor ends, however
  it ends (an event set by every close and drop). When it wakes with no request since, its
  thread does the worker side of the close: the close request, the final result within the
  exit wait, the worker stopped and `Ready.lock` released, so the runtime is free and the
  secrets are gone at once. It keeps the result on the cursor's record and puts the cursor's
  id, with why it ended, on the Dispatcher's release queue (`release_cursor(cursor_id,
  reason)`). The main side (apply the result, let go of the scope, finish the run with a
  `CURSOR_IDLE_CLOSED` warning) happens at the next safe point through the normal
  `close_cursor`, which takes the kept result instead of talking to the worker. Nothing on
  the watch's thread touches a catalog, applies an effect or records a run. One lock per
  cursor orders the two: a wake during a step does nothing (it waits for the lock in one short
  step only; the step moves the deadline), and a step that finds the worker side closed fails
  with the reason and leaves the close to the queue. It queues the cursor again, which does
  no harm (closing a cursor no longer open does nothing), in case the watch's entry was
  drained before the Dispatcher held the cursor.
- **How the executor reaches the release queue.** It keeps one bound method,
  `context.dispatcher.release_cursor`, taken when it is built: it already holds its module's
  context, so nothing new is imported and the executor factory's signature stays as it is.
  `release_cursor` only puts on a thread-safe queue. Rejected: a callback passed through the
  factory (a signature change for one queue), and the watch calling `close_cursor` itself
  (it would apply effects and record a run on its own thread, inside whatever call main is
  in).
- **An idled id says so.** The Dispatcher remembers the reason of each cursor it closed from
  the queue (the newest 256) and answers a later step on that id with it: `CURSOR_NOT_FOUND`,
  "cursor <id> was closed: it got no request for 600 s", with a hint that names
  `cursor_idle_s` and `toft runs show <id>`. The code stays `CURSOR_NOT_FOUND`, so
  `Cursor.close()` still treats the cursor as gone. The general `CURSOR_NOT_FOUND` hint names
  the idle close too.
- **A report's shape comes from the handler's own keys.** The Dispatcher records the report
  keys the executor added (`DispatchResult.executor_keys`, in process only, never
  serialized), and `wrap` and `plain` leave out exactly those. A handler whose own report has
  a `runtime` key keeps one shape inline and in a runtime.
- **The echo source plans its `register`** as a deferred effect, so a cursor's registration is
  applied when the cursor closes, as a real source's deferred write would be.

#### Settled when it was built (Task 16a)

Maintenance operations, list size, recent runs, completion.

- **Where.** `reset`, `check`, `test`, `fetch`, `remove` and `gc` are `maintenance.py`,
  registered in `MODULE` with the others. `change` and `remove` share one way into a runtime
  under its change lock (`RuntimeChanges.drained`: drain, then read the row again).
- **Storage operations added or extended.**
  - `storage.trash` of a runtime scope (only its owner, the runtimes module, may trash one)
    also drops the runtime from `store.toml`'s users, under the store's lock, and deletes its
    `env_test` logs, `temp/envs/test-<runtime>-*.log`. Trash was extended rather than
    `env_remove`, because a removed runtime has no environment left to change, and the trash
    is the one step every removal takes. It runs after the scope is in the trash, so a busy
    store, a `store.toml` that can't be written (an `OSError`: a reader has it open, a full
    disk) or a store folder that is a link out of the tenant (`STORE_USERS_STALE`), or a log
    that can't go (`TEST_LOG_LEFT`), is a warning, never a failed trash. The store is found as
    the env operations find it (`scopes.scoped` with `runtime_writer`, the runtimes module as
    the requester), never by its bare folder.
    Runtime and plugin names may hold a `-`, so a log that may be a longer runtime's
    (`test-dev-x-echo.log` while `dev-x` exists) stays when `dev` goes. The dry run says how
    many wheels name the runtime and which logs would go.
  - `storage.env_gc_store` (new, above) deletes the wheels no runtime uses. It goes by the
    runtime scopes that exist, not by `store.toml` alone, so a user a busy store left there
    does not keep a wheel. Ruling (fix round 1): a wheel gets a grace period, so what
    `runtimes download` fetched ahead (offline prep) and the pytest wheels `runtimes test`
    fetched survive a gc soon after. Its age counts from when storage last fetched it:
    `store.toml` records `fetched_at` (storage owns that file and its readers ignore unknown
    fields), set by every fetch that needs the wheel, present or downloaded, so fetching it
    again re-arms it. A wheel with no recorded time counts as fetched now, so the first gc
    after the upgrade keeps it, and records now for it.
  - `storage.show --size` reports a scope's bytes (`fsutil.tree_size`: links and junctions
    counted as themselves, never followed; the trash uses it too). *(Ticket 49:)* it counts with
    no catalog open, and warns `SIZE_INCOMPLETE` when a folder can't be read, or
    `SCOPE_FOLDER_MISSING` when the scope's is gone. `runs.list --where
    KEY=VALUE` filters on a key run history keeps, compared as text; `true` or `false` (any
    case) match a yes/no value, which SQLite would otherwise read as 1 or 0.
- **How store users are dropped.** Storage does it, inside the trash of the runtime's scope:
  the runtimes module never reads or writes `store.toml`.
- **The order of a remove.** `default` is refused first (`DEFAULT_RESET_ONLY`, from the
  `default` config), then an unknown name (`RUNTIME_NOT_FOUND`, before any lock, so a typo
  leaves no lock folder). Then, under the change lock: drain (`RUNTIME_BUSY` after
  `busy_wait_s`; nothing is stopped or killed), the row marked `broken` with the code
  `REMOVING` (no call picks it, and a remove killed from here on leaves it for the next remove
  to finish; never `building`, which a call would rebuild), `storage.trash` as owner (store
  users and test logs with it), the runtime's active artifact (`artifacts.remove`; archived
  ones stay, as history), and the catalog row last. Storage refusing the trash on purpose (a
  `HandlerError` that is not `INTERNAL`) puts the row back as it was (storage puts back what it
  moved). Anything else proves nothing: a bug's `UNEXPECTED_ERROR`, Ctrl-C, or any failure
  once the scope is in the trash leaves the row as marked (`broken`, `REMOVING`; the
  failure's code is the remove's error and its run's), and its hint says to run the remove
  again, which finds the scope in the trash already (`SCOPE_NOT_FOUND` is no error then) and
  finishes. A marked row is the remove's alone (fix round 2): rebuilding it would fail once
  its folder is in the trash, and overwrite the mark, or bring back a runtime its owner asked
  to remove. So `ensure` (the plan's runtime, a pipeline's own, an `auto-*` target after
  `ENV_CONFLICT`: before the change lock and again under it), `doctor NAME` and `test` (before the
  use lock and again under it), every change (`RuntimeChanges.change`: `reset`, `install`,
  `uninstall`) and `create` refuse it with `RUNTIME_BEING_REMOVED` ("runtime X is being
  removed, or a remove of it stopped part-way", hint "If a remove is running, wait for it;
  otherwise finish it: toft runtimes remove X", which adds that gc finishes it too)
  and leave the row as it is. A runtime
  `select` chose that was marked since gives way to `default`, as one that no longer fits
  does. Last, with the change lock released, the lock folder goes
  (`locks.remove`: it takes the change lock again and deletes the files nobody holds); one
  another process holds stays, with the reason in the report's `note` ("use-x.lock is held
  by a call or an open cursor", "another process holds its change lock", or "another
  process has a file in it open"), and `gc` deletes it later (it deletes every lock folder
  whose runtime has no row; those that stay are in its report, `lock_folders_kept`, each
  with its reason) *(ticket 28 review: no reason is only logged)*. Deleting `change.lock` let two
  processes lock two files at one path on POSIX, so `toft.core.locks.try_lock` now refuses a
  lock on a file that was removed between its open and its lock, and a lock whose folder a
  remove deleted makes it again.
- **The disk.** A removed runtime's files stay in the tenant's trash until `toft storage gc`
  empties it; `remove`'s and `gc`'s reports say so (`note`), with the size, and name the
  command that frees the disk now: `toft storage gc --older-than 0s`, which empties the
  tenant's whole trash. A plain `toft storage gc` empties only what went there `trash_days`
  (7) ago or more, so it frees nothing right after a remove *(ticket 28 review)*.
- **No restore.** `storage.trash` returns a `restore` command, but `toft storage restore`
  refuses a runtime's scope for anyone but the runtimes module (`SCOPE_OWNED`), and no runtimes
  operation restores one, so `remove`'s report leaves the command out. Its `note` says how to
  make the runtime again instead: `toft runtimes create NAME --features F ...
  [--expires-after DAYS]`, then `toft runtimes install NAME --package P ...` for its
  packages. The days (fix round 2) are the ones it was made with: its expiry counts from its
  build, so they are the gap between `built_at` and `expires_at`, which the row keeps; a row
  with no build time gives the days it had left, rounded up, and none left gives no flag. The
  note says which. That build installs from the
  store and records the runtime as its wheels' user again (`env_add`'s fetch).
- **gc.** It removes, each with its reason: expired runtimes (not `default`, a pipeline's own or
  one a pipeline's latest document names, which are rebuilt), `auto-*` runtimes (made by `auto`) whose last use (else build, else
  creation) is `keep_unused_days` or more ago, pipeline runtimes whose `made_for`
  (`pipeline:<id>`) `artifacts.get` no longer finds, those of a pipeline that was never saved
  (`draft:<name>`) as an `auto-*` one, runtimes a remove that stopped left
  marked (`REMOVING`, reason "a remove that did not finish"; ruling, fix round 2: someone
  asked to remove them, so gc finishes the job through the same code, whether their folder
  is in the trash already or not; `default` is never marked, as `remove` refuses it before
  anything), then the wheels no runtime uses whose
  last fetch is `keep_unused_days` old (the younger ones are listed under `kept`). An
  archived pipeline keeps its runtime: it can be restored, and gc must not break the restore
  (`artifacts.get` still finds it). A lookup that fails any other way keeps the runtime, with
  a warning carrying the lookup's code and hint, and the result is PARTIAL. Each
  runtime goes through `remove`'s code and is looked at again as soon as gc holds its change
  lock, before it waits for the calls using it, so one a call took (or a reset rebuilt) since
  gc listed it stays at once, with no wait; it is looked at once more after the wait. One that
  another process removed meanwhile is gone, as gc wanted: no warning. A runtime it can't
  remove (busy first of all) is a warning naming it, and gc goes on; the result is then
  PARTIAL. Each busy runtime waits
  `busy_wait_s`. The dry run locks nothing and lists runtimes and wheels in one table (`kind`,
  `name`, `reason`, `bytes`; a wheel's reason says its age); its store part counts the
  runtimes it would remove as gone.
- **doctor NAME and test** hold a use lock, as a call does, so no change runs while the doctor run or
  the tests use the runtime. They read the row again under the lock: a runtime removed between
  the first read and the lock is `RUNTIME_NOT_FOUND` with close names, not storage's error, and
  the lock folder the lock made again is deleted at once (`locks.remove`; not making it at all
  would need a lock that never makes its folder, for this one race; one a call holds
  meanwhile stays, and the error's hint says so, with why). A doctor run that does not
  pass is PARTIAL, with storage's warnings (or `RUNTIME_DOCTOR_FAILED` when storage gave
  none; ticket 28 review: not `CHECK_FAILED`, which is the data checks'). `test` of a plugin
  the checkout lacks is `FEATURE_UNKNOWN`, before any lock, with close names and `toft
  runtimes plugins`; PLUGIN completes from `runtimes.plugins`. Both share `RuntimeUse`, a
  base without `RuntimeChanges`, since they never change a runtime.
- **fetch** (`download`) makes the store if it is missing and checks the features against
  the catalog first (`FEATURE_UNKNOWN` fetches nothing). It records no runtime as a user, so
  `gc` deletes what was fetched ahead once that fetch is `keep_unused_days` old, unless a
  runtime installed it meanwhile. `storage.env_download` reports the wheels no runtime uses
  (`unused`), and the note counts those and names the install that keeps them (`toft
  runtimes install NAME <the features> [--package ...]`); when runtimes use them all there is
  no note *(ticket 28 review)*.
- **list size** costs one `storage.show --size` per runtime, which walks its folder (about
  0.2 s for 13,000 files on the Windows machine it was built on). uv installs files as hard
  links to the store's cache where it can, and the walk counts a file once per runtime that
  links it, so `list`'s, `remove`'s and `gc`'s bytes can overstate what `toft storage gc`
  frees; the README says so. A runtime storage can't
  measure has no size, with `SIZE_UNKNOWN`, whose hint fits why: a half-removed one
  (`REMOVING`) is not measured, and says to finish the remove; a folder that is gone says to
  remove the runtime; otherwise storage's hint, or the doctor. The plain table shows the
  size people read and leaves `bytes` to `--json` (`toft.cli.render.for_people`, which drops
  `bytes` from a table whose every row has `size`, storage's trash listings too)
  *(ticket 28 review)*.
- **Completion** reads the `runtime` artifacts (`artifacts.find`), not `runtimes.list`, so a
  Tab press never walks the runtimes' folders; a runtime whose artifact is missing
  (`ARTIFACT_MISSING`) does not complete until its next change registers one. `@last` already
  worked for the `runtime` type.

#### Settled when it was built (Task 16b)

`explain`, `doctor`, the POSIX check and the end-to-end test.

- **explain plans as the executor does.** `explain_plan` (`toft.dispatch.calls`) finds the
  handler (`UNKNOWN_OPERATION` with a close name), parses the params as a top-level call
  would (its own `INVALID_PARAMS`, never a value), and runs `Planner.for_explain` as the
  plugin. Only the executor's module may call it (`NOT_EXECUTOR`, like `dispatch_for`):
  planning asks main's questions in the plugin's name. A main-side operation gets no plan:
  explain says it runs in main, and nothing more, unless its work is one runtime call
  (`Handler.runtime_call`: a saved query's fetch is db's). Then it plans that call, and `calls`
  names it *(ticket 72)*.
- **The explain planner names what it leaves out.** It fetches no secret and grants no write,
  and now records both, by name: `Plan.would_ask` (the `vault.secret` answers) and
  `Plan.would_defer` (the writes, `download_targets`' folder write included).
  `Plan.profiles` names the profiles planned. None of them reaches a ticket; a plan that may
  run leaves the two empty. A call that is a dry run itself (`dry_run=True` in its params) is
  never granted a write, so explaining it names none: `explain_plan` passes the call's
  `dry_run` to `Planner.for_explain`, and `defer` records `would_defer` only when it is false
  (a child planned for it is the same).
- **The runtime is foreseen, not ensured.** `ensure.foresee` runs `ensure_runtime`'s rules
  (choice, `default`, `auto_create`, `auto_install`, a named or pipeline runtime, `REMOVING`,
  rebuild and sync) without taking a step, and refuses what an archived tenant would
  (`TENANT_ARCHIVED`): it reads the catalog and the chosen runtime's
  `env_status`, marks nothing (not an expiry, not a lost build) and takes no lock. `would` is
  one sentence: `create runtime default with toft only (first runtime call); then install
  echo into it`, `sync runtime default first, as plugins/echo/pyproject.toml changed; then
  install ... into it`, `use runtime dev`, or `stop: CODE: message` with that error as a
  warning (its hint is the fix) on a successful explain. `on_conflict` names the `auto-*`
  runtime an `ENV_CONFLICT` in `default` would make, only when `default` would install. What
  it says can change before the call runs (the note says so).
- **The CLI takes the operation's own flags** (`toft runtimes explain echo.register --name
  x`), as the operations table says. Explain's `params` field carries the field metadata
  `params_of` (`"operation"`), the one thing `toft.cli` reads for it: the words after
  OPERATION go to OPERATION's own generated parser (`_add_field` over its params class), so they take its
  flags, its types (a list as a repeated flag) and its help (`toft runtimes explain
  OPERATION --help`); the global flags among them stay global. What its own command refuses
  is refused with the same message and hint, as OPERATION's own `INVALID_PARAMS` (the hint
  names its own command's help, `toft GROUP OP --help`, which lists the same flags; ticket
  28 review): a flag
  with no value, a flag it does not know (only the first unknown `--flag` is named, with the
  close one: `--expires_after`: "Did you mean `--expires-after`?"; any other word may be a
  value, so it is counted, never shown), a positional field given as a flag. The CLI then
  types them as the call would (`parse(..., from_cli=True)`). `@last` in them resolves as in
  OPERATION's own call: `Session._shortcuts` goes into a `params_of` field's dict with the
  named operation's fields (the CLI and the Python API alike). A required param it lacks is
  asked for in a terminal. Plain words need no quotes, so one line runs in bash, cmd.exe and
  PowerShell 5.1. `--params` stays the fallback (as Task 14 kept JSON next to the portable
  forms): `KEY=VALUE`, repeated and merged, before or after OPERATION, or one JSON object
  (ticket 28 review: a repeat kept only the last), but not with its flags (`INVALID_ARGS`). The Python API takes the dict:
  `runtimes.explain(operation, params={...})`. Completion offers OPERATION's flags after it.
- **Names, never values.** `params` is a secret field, so run history keeps it redacted;
  the history keys are `operation` and `runs_in` (not `runtime`, which would put explains
  among `runtimes show`'s recent runs). Scopes are the values of the grants' params
  that complete as `scope`; `reads` are the answered and would-be-answered operations,
  `children` and `writes` the rest. The answers' reports (a profile's settings) never reach
  the result. Operation names complete in the shell (`complete="operation"`, no `@last`).
- **doctor reports each runtime's first problem**, in the order a call or gc meets it, with a
  command that fixes it: half-removed (`REMOVING`: `remove NAME`, or `gc`); expired (`default`
  and pipeline runtimes: `reset NAME`, which their next use does anyway; others: `gc
  --dry-run`, then `gc`, or `reset NAME` to keep it); unused (what `gc` would remove, with its
  reason: `gc`); broken (`reset NAME`); then, for a ready runtime, its `env_status`: stale
  (`reset NAME`; its next use syncs or rebuilds it first anyway, as there is no `runtimes
  sync`) and unpinned packages. A `building` row is no finding while someone holds the runtime's
  change lock: a change runs. With nobody there its process was killed, and it is a broken one
  *(ticket 92)*. gc's rules are one class (`GcRules`) and the stale reasons one
  function (`ensure.behind`), so doctor says what gc and a call would do in the same words.
- **The store's size** is always in the report (`store_bytes`, `store_size`; none before the
  first runtime), and a finding (`STORE_LARGE`) only past 2 GiB, so a healthy store does not
  make `toft doctor` exit 5. A runtime doctor can't look at (storage refused `env_status`) is a
  finding with storage's code and hint; the doctor itself succeeds. So is each warning
  `env_status` gives (`LOCK_UNREADABLE` for an unreadable `uv.lock` or `pyproject.toml`, fixed
  by `reset NAME`). Every finding, the store's included (`runtime` null), is in `findings`,
  and `found` counts them, so `--json` readers see what `toft doctor` prints. When the pins
  can't be read (`pins_read` false) every package looks loose, so doctor gives no unpinned
  finding: storage's warning says what to fix. When `uv.lock` names no installed version the
  unpinned fix asks for one (`NAME==VERSION`). It changes nothing and takes no lock, so it may
  read a runtime a step behind a change that runs; the next doctor sees it.
- **Unpinned packages get a fix that clears them.** `storage.env_status` no longer counts a
  package given one exact version as not pinned (it cannot drift), and gives `pin_now`, so the
  fix is `toft runtimes install NAME --package "requests==2.32.3"` with the versions installed
  now (`runtimes show` marks such a package pinned). Before the change the fix could never
  clear the finding.
- **Fix lines quote with one helper** (`toft.core.shell.quoted`, used by doctor, a remove's
  `note` and storage's `PACKAGES_UNAVAILABLE` hint). Double quotes when nothing in the value
  expands there (no `"`, `$`, `` ` ``, `\`, `%`, or `!` other than `!=`): that one form pastes
  into bash, zsh, cmd.exe and PowerShell, and a marker's single quotes
  (`requests==2.32.3; python_version >= '3.12'`) stay inside it. Otherwise single quotes
  (POSIX shells and PowerShell; not cmd.exe, nor PowerShell 5.1 around a double quote), or
  POSIX quoting when the value holds both. No form works in every shell for a value with a
  double quote in it; the README says so next to the fix lines.
- **What a worker leaves running (POSIX).** The search found no plugin that starts processes
  (see "What a call started, by OS"): nothing was added for it. The rule stays in the plan for
  the plugin that first does.
- **The end-to-end test** (`tests/e2e/test_runtime_e2e.py`, marker `e2e`) shares one home and
  one runtime per module: its module fixture (`world`) sets its own home and makes every call
  while it is set up. Every test still gets the root conftest's per-test home, so an e2e test
  that does not ask for `world` can never reach the real TOFT_HOME (a test checks it).
  `runtimes download echo` is the only network step. Then `UV_OFFLINE=1` is set, as asked,
  though storage's `ENV_ALLOW` drops it for uv and its installs are `--offline` from the store
  anyway; what really shuts the network is every proxy (`HTTP_PROXY`, `HTTPS_PROXY`,
  `ALL_PROXY`, both cases, `NO_PROXY` removed) pointing at a closed port, which uv obeys, so
  any download fails. `echo.register`, `echo.env` and `echo.token` then run through the real
  executor, storage, uv and worker. The secret marker travels as `echo.token`'s secret param
  (a fixture added for it). Since Task 17b a profile's secret travels too: the profile is
  added in main through `vault.add` with a `MemorySecrets` store, and `echo.secret` and
  `echo.probe` run in the real runtime, which reads the vault's answers from the ticket (see
  "Settled when it was built (Task 17b)"). It takes
  about 20 s on the Windows machine it was built on: the fetch about 9 s (9 wheels, about 30
  MB), the first call about 6 s (it builds the venv). CI's e2e job no longer accepts "nothing
  collected" (exit 5). Locally, the full and affected runs are `-m "not integration and not
  e2e"`, and `pytest -m e2e` runs on its own.

## Plugins and processors

### Who does what *(owner)*

| Part | Its job | It never |
|---|---|---|
| **Processors: modules (plugins) and kits** | Do the work: connect, fetch, download, read files into Arrow, convert and repair files, check data, write lake tables | choose where a file lives, or write into a folder except through storage |
| **Pipeline** | Helps with data: chains processors in saved, reviewable documents, and shapes the data between steps (SQL, map, trim) | owns files or folders, or reaches a source except through a processor |
| **Storage** | Manages files and folders: scopes, paths, copying files in, moving, trash, temp scopes, and each folder kind's interface (a project's tasks, like a Makefile; a runtime's environment) | reads, converts or reshapes data |
| **Runtimes** | Give processors an environment with their dependencies, and a single-use ticket | process data themselves |
| **Managing modules** (tenants, vault, runs, artifacts, notebook, sessions) | Hold the catalogs: who, which secrets, what ran, what exists | process data |

What follows from it *(call)*:
- **`storage.write_parquet` moved to `files.write`.** Turning Arrow into a Parquet file is
  processing. Storage keeps `storage.write_file`, which takes bytes or a staged file. The
  move came with the files plugin (Task 24a). The old name answers with the new one
  ("storage.write_parquet moved: use files.write"; `MOVED_OPERATIONS` holds such names).
- **Kits never pick paths.** toft gives a kit its input and output paths, and storage moves
  the outputs into place.

### Rules every plugin follows

#### Layout (the toolkit is the template *(owner)*)

```
plugins/<name>/
  pyproject.toml     name "toft-<name>"; base dependency: toft only
                     [project.optional-dependencies]: `run` (execution dependencies, e.g.
                     pyarrow, deltalake) and one extra per engine, named after its platform
                     (`oracle`, `postgres`, `sftp`)
                     [tool.toft]: title, summary, module, tags, features (extra -> help)
  README.md          generated above the notes markers, hand-written below (as in the toolkit)
  src/toft_<name>/
    __init__.py      MODULE = ModuleSpec(...)
    configs.py       module config and connector configs (light)
    params.py        Params classes (light)
    handlers.py      handlers with `runs_in` and `plan()` (light: no driver at import time)
    cli.py, facade.py
    types/<engine>/  driver code, imported lazily inside on_init or on_handle
  tests/             unit tests with fake drivers, never shipped
```
- **The light part** is everything outside `types/`. It imports with only `toft` installed.
  This is what main installs and imports *(owner: an importable catalog interface plus
  config)*.
  - A CI job installs main with no extras at all, imports every plugin's `MODULE`, and
    builds the CLI and completion from it (`test_plugins_import_without_drivers`).
- **The README is generated** from `[tool.toft]` and the `MODULE`'s operations. Its table has
  a "runs in" column. The generator is ported from `toolkit/template/gen_readmes.py`, and
  `--check` runs in CI (`uv run python scripts/gen_plugin_readmes.py --check`) *(call)*.
- **Import rules:** see "Import boundary". The roots (`toft.cli`, `toft.api`,
  `toft.session`, `toft.modules`, `toft.worker` and the others listed there) may import a
  plugin's `MODULE`, `cli` and `facade`, as they do for modules.

#### Features

- **The base feature `<plugin>` installs the plugin with its `run` extra.** A plugin with no
  execution dependencies has an empty `run` extra.
- **An engine feature is `<plugin>[<platform>]`.** A profile's platform names the feature
  directly. The plugin whose `ModuleSpec.connector_configs` contains that platform owns it, so
  `planner.profile("erp")` on an `oracle` profile adds `db[oracle]`.
- **A kit's feature is `toolkit[<kit>]`:** its own dependencies (see "Toolkit and kits").
- **Dependency bounds.** Every dependency has a lower bound and a cap on the next major (as in
  the toolkit). The versions runtimes install are the ones in the repository's lock (see
  "Pins").

#### The same verbs for every module that connects to something *(call)*

db, httpapi, transfer and mail use the same verbs with the same meaning. This carries the
owner's fetch standard over to the operations that aren't fetches.

| Operation | Runs in | Tier | Gives |
|---|---|---|---|
| `connector_schema(platform)` | main, hidden | S0 | the `ConnectorConfig` fields, so `vault.add` and `vault.edit` can check connector values without importing the plugin |
| `probe(profile)` | runtime | S0 | logs in, runs one trivial call, and says what the login may do. `vault.test` child-dispatches it. |
| `list(profile, ...)` | runtime | S0 | what exists at the source: tables, remote files, messages (a report) |
| `show(profile, ...)` | runtime | S0 | one thing in detail: columns, DDL, a file's details (a report) |
| `fetch_one`, `fetch_many`, `fetch_all` | runtime | S0 | Arrow |
| `download(..., +FileTarget)` | runtime | S1 | files in a scope |

A module leaves out a verb that makes no sense for it (httpapi has no `list`). It never adds a
synonym.

#### Calls between processors

- **A runtime operation child-dispatched from main** (for example `vault.test` → `db.probe`,
  or `query.fetch_all` → `db.fetch_all`) is planned and ticketed exactly like a top-level call.
- **A child planned inside a runtime call runs in that same runtime,** for example a
  shortcut's `download` and `files.fetch_*`.
- **A deferred write may grant a folder** (`path_under=`) instead of one path, so a `download`
  or a kit, whose file names are known only at run time, can write any file under it, once
  per file. Every other match is exact, and each exact grant allows one write (see "Child
  calls inside a runtime").

### The plugin catalog

`runtimes.plugins` lists every plugin and kit with its features and one-line help, from
`[tool.toft]` (`[tool.kit]` for kits) and the plugin's `MODULE` *(owner: "a catalog interface
to select which package to install")*.

### The plugins at a glance

| Plugin | Features (dependencies) | Runs in a runtime | Runs in main | Catalog, scope | Artifact types |
|---|---|---|---|---|---|
| db | `db` (pyarrow), `db[oracle]` (oracledb), `db[postgres]` (psycopg), `db[sqlite]` (none) | probe, list, show, fetch_*, download | connector_schema | none | none |
| dataset | `dataset` (pyarrow, deltalake, duckdb) | stats, check, reconcile, inspect_tables; fetch_* and write as a job's step | fetch_*, write (ADR 0004) and download *(ticket 122)*, show, history, tables, facts, columns, annotate, contract, contract_rules, drop, restore, doctor | DatasetCatalog; lakes | lake_table |
| files | `files` (pyarrow), `files[excel]` (openpyxl), `files[xml]` (defusedxml) | fetch_* | show, write (Parquet, CSV, JSON, XML, Excel), pack, unpack | none | none |
| query | `query` (none): a job whose plan asks `query.text` gets it | none | save, show, list, search, diff, rename, text, compare and binds (hidden: of a text that is not saved), draft, drafts, typed, remember (hidden), fetch_* (its child `db.fetch_*` runs in a runtime) | QueryCatalog; `query` | query |
| httpapi | `httpapi` (pyarrow) | probe, fetch_*, download | connector_schema | none | none |
| transfer | `transfer[sftp]` (paramiko) | probe, list, download, fetch_* (shortcut) | connector_schema | none | none |
| mail | `mail` (pyarrow), `mail[owa]` (none), `mail[ews]` (exchangelib) | probe, list, download, fetch_* (shortcut) | connector_schema | none | none |
| toolkit | `toolkit` (none), `toolkit[<kit>]` (that kit's dependencies) | kits whose dependencies main lacks | list, show, bundle, verify, cache, doctor, and kits whose dependencies main has | `toolkit` | none |
| backup | none | none | create, list, restore, take_secret, prune, delete, doctor | none | none |
| lookups | `lookups` (none): a job whose plan asks `lookups.get` gets it | none | set, get, list, remove, search, copy, doctor (grows into Dictionaries, later phase) | LookupCatalog | none |
| pipeline | `pipeline` (pyarrow, duckdb, defusedxml) | run, as one job in its own runtime `pipeline-<name>` | run when every step can, save, load, list, show, runs, diff, rename, prepare, record_run, and the direct functions *(owner)* | PipelineCatalog | pipeline |
| docs | `docs` (none) | none | new, add, list, search, show, edit, draft, save, name_version, versions, diff, kinds, set_kind, set_kind_many *(ticket 138)*, set_fields, rename, archive, unarchive, delete, restore, gc, doctor; the library's add, list, show, rename, set_source, delete, restore and put_back *(ticket 53)*; later context | DocsCatalog; `library` | document, library_file |
| work | `work` (none) | none | list, search, show, counts, create, update, set_status, undo, doctor; initiatives, initiative_show, _create, _update, _set_status, _link, _unlink, _counts | WorkCatalog | task, initiative |
| schedule | `schedule` (none) | none | list, show, create, update, remove, put_back, notes, import, free, unplanned, undo, doctor; names, read, set_aside, undoable and import_sent (hidden) | ScheduleCatalog | schedule_entry |

Six plugins (query, backup, lookups, docs, work and schedule) have no execution part of
their own, so they never
start a runtime themselves; query's fetches child-dispatch db's, which do. They are still
plugins, so main's package stays small and every module has the same shape.

## How data moves *(owner)*

### The flows

| Flow | Operations | Takes | Gives |
|---|---|---|---|
| **External → Arrow** | `<module>.fetch_one`, `fetch_many`, `fetch_all` | a source: a profile plus a query, an endpoint or a remote file | Arrow in memory, in the caller. The main notebook processes it however it likes. |
| **External → file** | `<module>.download` | a source, and where to write: a storage scope, a folder, a file name | files in that scope |
| **Internal file → Arrow** | `files.fetch_*`, `dataset.fetch_*` | a file in a storage scope, or a lake table | Arrow in memory |
| **Lake table → internal file** *(ticket 122)* | `dataset.download` | a lake table, or a query over the lakes | one Parquet or CSV file in a scope, as strict as the lake, written in main |
| **Outside file → internal file** | `storage.copy_in` | a path outside toft (a local folder, a network share) and where to put it | the file in a scope (see "Files from outside toft") |
| **Outside file → Arrow** | `files.fetch_*(outside=...)`, a shortcut | a path outside toft | Arrow in memory. The file is copied into the call's temp scope first. |
| **Internal file → internal file** | `files.unpack` / `files.pack` natively; a kit for special handling | a file in a scope, and where to write | files in a scope |
| **Arrow → internal** *(call)* | `files.write` (a file), `dataset.write` (a lake table) | a table, and where to write | a file or a lake table |

- **The rule.** An operation that reads data and returns it as Arrow is a `fetch_*`. An
  operation that brings files in from a source is a `download`, and so is the one that writes a lake
  table's rows as a file *(call, ticket 122)*. Nothing else uses those names.
- **Reports are not data *(call)*.** Listings and descriptions (`list`, `show`, `probe`,
  `history`) return small reports (`Rows`, `Item`), as `runs.list` does, even though
  `to_arrow()` works on them. So do `dataset.check`, `reconcile` and
  `stats`, and so does a kit.

### The fetch verbs work like a DB-API cursor *(owner)*

```python
cur = s.db.fetch_many(profile="erp", sql="select * from orders", size=1000)  # first 1,000
cur.fetch_many()   # the next 1,000
cur.fetch_one()    # the next row
cur.fetch_all()    # everything left
cur.close()
```

- **`fetch_all(...)`** returns the whole result. It stops at the module's `max_rows`: the call
  is then PARTIAL with `TRUNCATED`, and the hint suggests `fetch_many` or `to=`.
- **`fetch_one(...)`** returns the first row as a one-row table, then closes the source: a
  database cancels the query, and an API asks for the first page only. With no row it returns
  an empty table that keeps the columns *(call)*.
- **`fetch_many(..., size=None)`** opens a cursor and returns its first `size` rows (default:
  the module's `fetch_size`, 10,000 *(call)*). Each later call on the cursor returns the next
  `size` rows, until it is empty.
- **One implementation per module *(call)*.** A module writes one method, `batches(params,
  context)`, that yields `pyarrow.RecordBatch`es. A shared base in `toft.dispatch`
  (`FetchHandler`) builds the three operations from it. No module writes its own cursor.
- **The cursor lives in the runtime's worker,** which stays open while the cursor does, or
  in main for a source that runs in main (see "Cursors (`fetch_many`)").
- **In the CLI *(call)*,** a cursor can't outlive the command. In a terminal,
  `toft db fetch-many --size 1000 ...` shows 1,000 rows and asks whether to show more. With
  `--json`, or outside a terminal, it returns the first batch only.

### Files: scope, folder and name

Every file a processor reads or writes is named the same way: the storage scope, the folder
inside it, and the file name *(owner: "path, file name and such")*. Two shared params classes
in `toft.dispatch` hold them *(call on the names)*.

#### Reading a file (`FileSource`)

| Param | Default | Meaning |
|---|---|---|
| `scope` | required, unless `outside` is given | the storage scope |
| `dir` | `""` | the folder inside the scope |
| `name` | required, unless `outside` is given | the file name, or a pattern such as `orders_*.csv` |
| `outside` | `None` | a path outside toft instead of a scope. The file is copied into the call's temp scope first. |
| `format` | from the extension | `csv`, `json`, `jsonl`, `parquet`, `xlsx` or `xml` |
| `columns` | all | the columns to read |
| `csv`, `excel`, `json`, `xml` | `{}` | that format's options (below) |
| `add_file_column` | `None` | a column name; each row then records the file it came from |

- **A pattern reads several files as one table,** in name order. Files whose columns differ
  fail with `SCHEMA_MISMATCH`, naming the first file that differs *(call)*. No match fails
  with `FILE_NOT_FOUND`, and close names are suggested.
- **Planning.** A read is planned as `ask storage.path(scope, dir/name)`, or
  `ask storage.path(scope, dir)` for a pattern. `OTHER_TENANT_PATH` and the scope's rules are
  checked there.
- **`outside`** is planned with `planner.stage(path)`: storage copies the file into the call's
  temp scope (`storage.copy_in`, with its outside-path checks) before the worker starts. It
  never copies during `runtimes.explain` or a dry run. The copy is named
  `files.staged_name(outside)`, the file's name made safe (`in.csv:hidden` is
  `in.csv_hidden`), and the job reads it through `files.staged_file(request, outside)`. The
  file's identity (device and inode), size and change time are compared before and after the
  copy, and the copy's size with the file's: any change is `SOURCE_CHANGED` (CONFLICT), so a
  file written to while it is copied is never read torn *(ticket 21's review)*. A file saved
  twice within a step of its disk's clock has one time, so the copy begins once a later write
  would show (`toft.core.paths.at_rest`): a file that was written a moment ago is waited for,
  20 ms at most, or 2 s on a disk that keeps times in whole seconds (FAT, an old server), and
  200 of them once. Reading a file, an SQLite profile's file, an open `docs edit` and a kit's
  large input begin so too. *(mend, 27 Dec)* Rejected: to read the source again and compare, which
  costs a 2 GB file its whole time once more. *(PR 7a1 final review)* The copy is
  the plan's last step, in the `FetchHandler.stage_source` hook the verbs plan after the
  source's `plan()` and `fetch_all`'s `to=` write, so a call that write refuses
  (`LAKE_NOT_FOUND`, `CLASSIFICATION_BLOCKED`) asks nothing and copies nothing. (Calling
  `super().plan` before `planner.stage` in the source's `plan()` would not do it: the
  source's `super()` is `FetchHandler`, and `fetch_all` plans its write once the source's
  plan has returned.) `planner.stage` itself still copies at once, so a plan can stage a file
  and then plan a child that reads it (a shortcut's download).
- **In the CLI,** a file can be given as one `dir/name` argument, split at the last `/`
  *(call)*: `toft files fetch-all landing 2026/12/orders.csv`. The `json` options block is
  `--json-opts` there, because `--json` is the global flag. Only an option block (a `Config`
  field) may share a global flag's name (`json`, `tenant`, `environment`, `help`, `version`):
  `Dispatcher.register` refuses any other param named so with `PARAM_NAME_RESERVED`. An option
  block's lists arrive from the CLI's JSON as tuples, and the blocks cross to a runtime and
  back unchanged.

#### Writing files (`FileTarget`)

| Param | Default | Meaning |
|---|---|---|
| `to_scope` | required | the storage scope. It must exist; if it doesn't, the hint names `toft storage create`. |
| `to_dir` | `""` | the folder inside the scope, created if missing |
| `to_name` | the source's own name | the file name. Required when the source has no name of its own (rows from a database); a terminal prompts for it. |
| `if_exists` | `"fail"` | `fail` (`FILE_EXISTS`, listing the files), `overwrite`, or `skip` (for a download repeated every day) |
| `dry_run` | `False` | list what would be written, and write nothing |

- **Names can be templates *(call)*.**
  - `to_dir` may use `{date}`, `{time}` and `{run_id}`. They are known when the call is
    planned, so the grant names one exact folder: `to_dir="orders/{date}"`. The plan has one
    time, main's local time when planning started; the ticket carries it (`planned_at`), and
    the runtime fills the same folder with `planned_dir`, however long after midnight it
    runs.
  - `to_name` may also use the source file's `{name}`, `{stem}` and `{ext}`, known only at run
    time: `to_name="{stem}_{date}{ext}"`.
- **Names from outside are untrusted.** A remote file name, an attachment name or a
  `Content-Disposition` header keeps only its last segment. Characters Windows forbids are
  replaced. A name that is empty, reserved (`con`, `nul`, ...) or too long is refused with
  `INVALID_NAME`. Storage checks again that the final path stays inside `to_dir`.
- **Two files of one call that land on one name** (`Report.csv` and `report.csv` on Windows) are
  refused before the first is read (`INVALID_PARAMS`), whatever `if_exists` says: `overwrite`
  would lose one of them, and say nothing *(ticket 75)*. When only the job learns which files
  there are (a pattern over a remote folder), the job refuses them, and there too `fail` lists
  the files already there before anything is downloaded, and `skip` downloads only the rest
  (`Delivery.already_there`). The hint gives `to_name`'s `{name}` or `{stem}`, unless those are
  the same for both (`a:1.csv` and `a_1.csv`): then a call for one with a `to_name` of its own,
  and another for the rest.
- **Every write goes through storage.** The processor writes into the call's temp scope.
  After the call, storage moves each file into place through a deferred `storage.write_file`
  with a folder grant (`path_under=to_dir`), one write per file, which main applies in parts
  (`storage.write_staged`). Temp scopes and `files/`
  share a disk, so the move is an `os.replace`.
- **The same checks as a lake write:** the source's classification against the scope's,
  `if_exists`, and `dry_run`. The write is deferred with the source's classification, so
  storage's own gate checks it in main when the file is moved (`CLASSIFICATION_BLOCKED`, or
  the recorded override with `allow_classification`).
- **The report lists each file:** where it came from; where it went (`to_scope`, `to_dir`,
  `to_name`); its size and SHA-256; and what happened (`written`, `overwritten` or `skipped`).
  Main adds them to the report of every call that wrote files through storage, a `download`
  included, as `files`: rows of `source`, `to_scope`, `to_dir`, `to_name`, `size`, `sha256`
  and `action`, built by `download_report` from the `storage.write_file` effect reports when
  it applies them. A download says nothing of how many files it wrote: a write can still be
  refused, and only main knows. The files a job left as they were (`skip`) are rows too,
  `skipped`, with the size and no SHA-256, since a nightly call would else read every file it
  has: the first 1,000 of them, and `LIST_SHORTENED` for more.

#### Format options *(call)*

Each format has a frozen options class in `toft.dispatch`, passed per call the way db takes
`oracle={...}`. At least:
- `csv`: `delimiter=","`, `quote='"'`, `header=True`, `encoding="utf-8"`, `skip_rows=0`,
  `null_values=("",)`;
- `excel`: `sheet=None` (the first; a name, or a position from 0), `header_row=1`,
  `range=None` (`B2:F100`, its first row the header; not with `header_row`), `skip_rows=0`;
- `json`: `records=None`, the path to the list of records inside the document;
- `xml`: `records` (required), the repeating element as a path of element names
  (`orders/order`, or `//order` at any depth), and `types={}`;
- `parquet` (writing only): `compression="zstd"`.

An option block that doesn't apply (an `excel` block for a CSV) is refused with
`INVALID_PARAMS`.

### The download verb

`<module>.download(<the module's source params>, +FileTarget)` brings files in from a source.
It works like `dataset.write` *(owner)*: storage is the gate, and the module never writes into
a user scope. Everything under "Writing files (`FileTarget`)" applies.

### Files from outside toft *(owner)*

`storage.copy_in` copies a file or folder from an outside path (a local folder, a network
share) into a scope. It streams, has a size cap (`StorageConfig.max_copy_bytes`), and
refuses paths inside `TOFT_HOME` or another tenant. The owner decided: copy by default, move
only when asked, no links. How each is built is in "Settled when it was built (Task 22)"
below.
- **Copy, by default.** toft then controls the bytes, and the original is untouched.
  - Big files are made bearable: progress on stderr, `dry_run` shows the size first, and in a
    terminal it asks before copying more than `StorageConfig.copy_warn_bytes` (1 GiB).
- **Move, only when asked** (`mode="move"`), for drop folders.
  - It is instant on the same disk.
  - Across disks it copies, checks the SHA-256, then deletes the original.
- **No links.** A linked file would break "storage is the only gate": toft would vouch for
  bytes anyone can change. On Windows, symlinks need admin rights or Developer Mode, and a
  hard link shares edits made in place.
- **For a file too big to copy on every read,** the `outside=` shortcut's hint points to the
  proper flow: copy it in once with `storage.copy_in`, then read it from the scope as often
  as needed.

#### Settled when it was built (Task 22)

`storage.copy_in(scope, source, path=None, allow_classification=None, if_exists="fail",
mode="copy", confirm=False, dry_run=False)`.

- **Where it goes** *(Ticket 49:)* `path` is the target itself. One that ends in `/` is the folder to
  put it in, under the source's own name: a file or a folder, a copy, a move or a dry run. The gate
  and the names are tested on the whole path, as before.
- **Names.** `if_exists` (`fail`, `overwrite`, `skip`) replaces `overwrite`, the vocabulary of
  every storage write; `--overwrite` on the CLI points at `--if-exists overwrite`. A folder with
  `overwrite` is merged (put back as it was if the merge fails); with `skip` its existing files
  stay and are listed in `skipped`, as does a file that appears while the prompt waits
  (`write_atomic` says `skipped`: `files: 0`, nothing deleted) or, in a folder, before the
  merge reaches it (the merge looks at each target again under `skip`, and `files`, `bytes`
  and `skipped` count what it did). A destination folder that appears meanwhile is refused
  under `fail` with the `FILE_EXISTS` a folder there before gets (Windows refuses the rename
  onto it as access denied, which is never reported as `RESOURCE_BUSY`), and merged under
  `overwrite` and `skip`. Every target of a merge is
  checked before the prompt and in a dry run: a folder or link where the source has a file, or a
  file or link where it has a folder, is `FILE_EXISTS` before anyone is asked (the merge checks
  again, for what changes meanwhile). `StorageConfig.max_unpack_bytes` is renamed
  `max_copy_bytes` (10 GiB), the name of what it caps; the files plugin's unpack limit is its
  own. A move on one disk copies nothing, so the cap counts only bytes copied.
- **What a move takes.** Only an outside source: a scope's files leave through the trash, so
  `mode="move"` of `SCOPE:PATH` (or a path into this tenant's `files/`) is
  `MOVE_NEEDS_OUTSIDE_SOURCE`, with the hint to copy, then trash. Never into a temp scope
  (`MOVE_INTO_TEMP`: it is discarded with its call). Never a link, a junction or a folder holding
  one (`MOVE_SOURCE_HAS_LINKS`; a pipe or device inside is `NOT_A_FILE`), checked with `lstat`
  before anything moves. A folder moves only to a free name (`if_exists` other than `fail` is
  `INVALID_PARAMS`), and all of it moves: nothing is skipped as a copy skips `.git` or `.venv`,
  and its empty folders move too (the listing holds folders, staging makes them, and the
  re-listing compares them). A folder that can't be listed (or a file in it looked at), first
  or again before the original goes, is `MOVE_NOT_PERMITTED`, naming the folder, with nothing
  moved.
  `planner.stage` never passes `mode`.
- **Same disk.** A rename (`os.replace`), except for a file another name shares (a hard link)
  or, on POSIX, another user owns: renaming keeps those shared, so they are copied instead.
  A hard link never gets that far: on `TOFT_HOME`'s volume, the only one a rename reaches,
  it is `HARD_LINKED_FILE`, alone or in a folder, before anything moves (a dry run says so
  too); on another volume a move is a checked copy anyway. A file another user owns, alone
  or in a folder, is copied (the cap and the prompt apply), then its original goes. On POSIX
  the group and other write bits are cleared after the rename; a chmod that fails then
  is a `MODE_NOT_CHANGED` warning on a successful result (hint: `chmod go-w PATH`), never
  FAILED, as the original name is gone by then. On Windows the file keeps its own ACL, which is
  one more reason copy is the default. A file another program holds open is `RESOURCE_BUSY`
  (Windows errors 32 and 33, sharing and lock violations), and a rename refused for permission
  (a read-only drop folder, another user's; Windows error 5, access denied)
  `MOVE_NOT_PERMITTED`: no copy falls back, as the delete would fail too. Windows also says
  access denied of a folder holding an open file, so that hint says to close such a program.
  Other storage operations keep `busy_error`'s default, where 5 is busy too.
- **A source that can't be read.** Opening or reading a source file another program holds
  open is `RESOURCE_BUSY` with `busy_error`'s hint, which names Excel (it holds a CSV it shows
  with no sharing, the commonest case of an outside read); any other permission error is
  `SOURCE_NOT_READABLE` (PERMISSION, hint: make the file readable to you). Both name the
  file: the source as given, or a folder's file as `PATH (in SOURCE)`; a folder's copy fails
  the same way through its staging, and nothing is copied. Python's `open()` reports a
  sharing violation as errno 13 alone, as it reports access denied, so
  `toft.core.paths.held_open` (Windows errors 32 and 33, `WIN_HELD_OPEN`) opens a file named
  by such an error again through Windows' own `CreateFile` to tell them apart; `busy_error`
  counts a file `held_open` as busy for every caller, and the files readers use the same test.
- **Across disks** (`EXDEV`). The copy hashes the source as it reads it, then the staged copy is
  read again and its SHA-256 compared (`MOVE_VERIFY_FAILED`, INTERNAL), and the source's size
  and change time compared with those from before the copy, and a folder's listing with the
  one copied (`SOURCE_CHANGED`, CONFLICT; a folder's hint says a file was added or changed in
  it). Either removes the copy and leaves the original untouched. Only then does the copy go
  into place and the original go, file by file, each one's size and change time compared again
  just before its delete, then its emptied folders. An original that was not at rest
  (`toft.core.paths.seen`, see "Backup") is read once more there and goes only when its SHA-256 is
  the copy's; at rest means ten minutes here, as the drop folder may be a server's, with a slow
  clock. The original of a file that `--if-exists skip` left out of the scope stays. A file moved
  this way reports its
  `sha256`. A copy is checked too when it stages an outside file for a call
  (`planner.stage`: identity, size and change time before and after, `SOURCE_CHANGED`; see
  "Reading a file (`FileSource`)", `outside`) *(ticket 21's review)*.
- **An original that can't go** makes the call PARTIAL, through storage's `PARTIAL` report
  marker (popped into the result's errors, as `WARNINGS` is into its warnings), with
  `ORIGINAL_KEPT` (CONFLICT): the message says how many of a folder's files stayed, the hint
  names the original with the home folder as `~` and says the copy is complete and verified.
  A file that changed after its check stays too, named in the message, and the hint says to
  copy it in again with `--if-exists overwrite`. What stays is never chmod-ed. The report's
  `original_kept` holds the same path.
- **The size prompt.** In a terminal (stdin and stderr), a copy of more than
  `StorageConfig.copy_warn_bytes` (1 GiB) asks `Copy 3.4 GiB from SOURCE into SCOPE:PATH?
  [y/N]` (`Move` for a move that copies), after every check (source, gate, classification,
  `if_exists`, a merge's targets, cap) and before the first byte. No is `COPY_NOT_CONFIRMED`
  (PERMISSION; hint `--confirm` or `--dry-run`, or, in a child call such as `planner.stage`'s,
  which has no `--confirm` of its own, to copy the file in first with `toft storage copy-in
  SCOPE PATH --confirm`). `confirm=True` skips it; a caller off a terminal is not asked and
  proceeds, so scripts never hang. A rename is never asked about. The prompt also fires inside
  `planner.stage`'s child call, in main, where nothing is held while it waits; into a temp
  scope it says why, never the scope's id: `Copy SOURCE (3.4 GiB) into this call's temp
  folder, to read it? [y/N]` *(PR 7a1 final review)*.
- **The cap.** `COPY_TOO_LARGE` gives sizes as people read them, `SOURCE holds 12.3 GiB,
  over the 10.0 GiB copy limit` (or `grew past the ... copy limit while it was copied`).
  When the two would read the same, both are in bytes: `holds 10,737,418,241 B, over the
  10,737,418,240 B copy limit`, never "10.0 GiB, over the 10.0 GiB" *(PR 7a1 final fix)*. A
  folder's hint says to copy a smaller folder or raise `StorageConfig.max_copy_bytes`, a
  file's names that limit and its value to raise *(PR 7a1 final review)*.
- **Dry run** runs the same checks, asks nothing, moves nothing, and reports `dry_run`, `files`,
  `bytes`, `size` (readable), `would_prompt` (whether this call would ask) and `mode`.
- **Progress** goes to stderr only when it is a terminal, for copies of more than an eighth of
  `copy_warn_bytes`, at most once a second: `copying 1.2 GiB of 3.4 GiB (35%)`, then `copied
  3.4 GiB`; never in a report or a log. `human_size` and the writer, `Progress`, live in
  `toft.core.sizes`, which the runtimes module uses too.
- **Run history** keeps `files`, `bytes`, `classification` and `mode`.

### Shortcuts: the flows, combined *(owner)*

A shortcut does several flows in one call, for convenience. It is planned as those flows, as
child calls, so each step shows in run history under the shortcut's run, and each step can
also be called on its own.

| Shortcut | Planned as |
|---|---|
| `fetch_*` on a remote file, e.g. `transfer.fetch_all(profile="sftp1", dir="out", name="orders.csv")` | `download` into the call's temp scope, then `files.fetch_*` from it. Storage discards the temp scope when the fetch is done. |
| `files.fetch_*(outside="C:/exports/orders.csv")` | `storage.copy_in` into the call's temp scope, then the read |
| `fetch_all(..., to="sales.orders")` on any source | the fetch, then `dataset.write` as a child |
| `files.fetch_all(scope, dir, name, to=...)` | what the old `dataset.ingest` did |
| `files.unpack` / `files.pack` | read the archive, write its members (or the archive) through `FileTarget` |

- **Remote files with a shortcut:** `transfer` (a remote file), `mail` (an attachment) and
  `httpapi` (an endpoint that returns a file, with `format="csv"`, `"xlsx"`, ...).
- **One file per remote shortcut *(call)*.** If the selection matches more than one file, the
  call fails with `MULTIPLE_FILES`, listing them. The hint says to `download` them, then read
  them together with `files.fetch_*` and a name pattern. The download refuses before it reads
  a byte.
- **Built once in dispatch *(ticket 74)*:** `toft.dispatch.shortcuts` plans and runs both
  children, and `toft.dispatch.downloads.Delivery` is how a `download` writes, into a scope or
  for a shortcut. A module names its download (`FetchHandler.remote_file`). `downloads` also
  holds what every `download` shares when only the job learns what the source calls its file:
  its params (`DownloadInto`), `fixed_name`, `source_name`, how a message shows a source's name
  (`shown`) and a dry run's answer (`would_download`); a list of files brought one after another
  within the call's limits (`Downloading` *(ticket 75)*); and
  `toft.dispatch.profiles` a module's reading of its profile (`Profile`, `planned_profile`,
  `job_profile`) and the refusals of its settings (`port_setting`, `no_secret`, ...). The limits
  (`max_rows`, `fetch_size`) are the calling module's, never files', and without the files
  plugin the call is `NEEDS_FILES`.
- **A shortcut takes the read options** of `FileSource` (`format`, `columns`, `csv`, `excel`,
  ...) and passes them to `files.fetch_*`.
- **The format is known at plan time *(call)*:** from `format=`, or else from the file name's
  extension. Then the planner can add `files[excel]` for `.xlsx`.

### Shared params and planning (no copies) *(call)*

`toft.dispatch` holds the bases every module extends:
- **A module's source params** name what to read: a profile and a query, an endpoint, a remote
  file, a scope and a path. `FetchHandler` adds the verb's own params:
  - `fetch_many`: `size`;
  - `fetch_all`: `max_rows`, and the lake target `to`, `mode="append"`, `keys=()`;
  - all three: `allow_classification=None`;
  - and for a calling operation alone: `to_parquet`, below.
- **A file two calls share** *(ticket 83)*. An operation whose child makes or takes too many
  rows for a value passes a file's name instead: `fetch_all`'s `to_parquet` writes the rows to
  it as they come, and `dataset.write`'s `parquet` reads them from it. It is a path inside the
  caller's own temp scope and nowhere else (`toft.dispatch.values.shared_file`): the scope made
  with `calls.own_temp` in main, the job's in a job. Without one it is `NO_CALLER_TEMP`, and
  outside it `PATH_OUTSIDE_SCOPE`. A person can pass neither (`INVALID_PARAMS`).
- **No min and max in a Parquet file DuckDB filters** *(ticket 83's review)*. Parquet leaves NaN
  out of them, and DuckDB skips row groups by them, so `f != 5` lost the NaN rows. Delta's log
  has the same gap, holds an infinity as null and rounds a decimal of more than 15 digits: a
  table with such a column is given to DuckDB without the log's bounds, and Arrow, which skips
  by each file's own, gets it right.
- **`FileSource`, `FileTarget` and the format options:** see "Files: scope, folder and name".
- **`FetchConfig`:** `max_rows=1_000_000`, `fetch_size=10_000`. Every fetching module's config
  extends it.
- **`planner.fetch_targets(params, classification=None)`:** `to` → `child("dataset.write",
  table=to, mode=mode, keys=keys, allow_classification=allow_classification,
  classification=<the rows' level>)`. In the runtime `fetch_all` dispatches that child with
  the source as a `pyarrow.RecordBatchReader` and returns the write's report, never the rows
  it was told to write (see "Settled when it was built (Task 18b)").
- **`planner.download_targets(params, classification=..., sources=(), level_from=None)`:**
  checks that the
  scope exists (`ask storage.show`) and that the filled `to_dir` is a folder a grant can match, then
  `defer("storage.write_file", scope=to_scope, path=to_dir, path_under=to_dir,
  if_exists=if_exists, classification=<the source's level>,
  allow_classification=...)`. It returns the filled `to_dir`. With `sources`, the source
  names of the files when the plan knows them (`db.download`'s objects), each is named as
  the job will name it (`files.target_name`): two of one name (`a.csv` and `d/a.csv`, or
  `a.csv` and `A.CSV` where file names fold case, `files.NAMES_FOLD_CASE`) are
  `INVALID_PARAMS`, and under `if_exists="fail"` every one already there is `FILE_EXISTS`,
  listed together, before any runtime starts *(ticket 71's review)*. With `level_from` (what
  set the level), a level the scope does not take is `CLASSIFICATION_BLOCKED` in the plan too
  *(ticket 74)*. `{date}` and `{time}` take the
  plan's time (`planner.planned_at`; a test patches `planner._local_now`). In the
  runtime, `planned_dir(params, request)` fills `to_dir` with the plan's run id and time
  (`request.planned`, from the ticket), so the handler writes under the granted folder,
  never one filled with the runtime's clock; `planned_name(params, request, source_name)`
  fills `to_name` the same way, and `planned_path(params, request, source_name)` joins them
  into the `storage.write_file` path (just the name when `to_dir` is empty).
  `staging_file(request, name)` is where the call stages a file before that write: a
  writable path in its temp scope, `name` made safe. All raise `NOT_PLANNED` outside a
  planned call. `row_files.row_format(fmt, options).write(batches, sink)` writes record
  batches to a staged file as Parquet, CSV, JSON, JSON Lines or XML as they come, for
  `files.write` and `db.download` alike. Each option block's `validate_for_writing` refuses
  the options that only say how a file is read (CSV's `skip_rows`, `types` and a quote other
  than `"`) and what would break the file (a delimiter a number may hold), and `ParquetOptions`
  a codec Parquet lacks, all `INVALID_CONFIG` *(tickets 71 and 36)*. The run-time `storage.write_file` repeats `if_exists`,
  `classification` and `allow_classification` exactly; only `path` and `staged` (or
  `from_file`) differ, per file.
- **`planner.stage(path)`:** copy an outside file into the call's temp scope before the call.
- **Classification.** A fetch sets `Outcome.classification` from the profile (part of the
  `vault.resolve` answer), or from the scope or the lake for internal reads. A file copied in
  from outside is `internal`, as `copy_in` rates it.

## Vault and connectors (module `vault`, main)

- **`VaultCatalog` per tenant.** A profile holds name, platform, non-secret settings, secret
  references (one keyring entry: service `toft/<tenant>`, user the profile's id),
  `environment` (optional; the param is `tag`),
  connector config values (validated against the engine's `ConnectorConfig` class),
  classification and archived_at.
- **Resolution in a session with environment E** returns profiles tagged E or untagged, and
  refuses others with `PROFILE_WRONG_ENVIRONMENT`. A session with **no environment resolves
  only untagged profiles** *(call: running against prod must be a deliberate choice)*.
- Environment names follow the tenant name rule. There is no fixed list.
- `VaultConfig.classification_by_environment` defaults to `{prod: confidential, uat: internal,
  dev: internal}`. A level missing from it defaults to `internal`.
- **Operations:** `add`, `edit`, `show` (never secrets), `list`, `archive`, `test`, and portable
  export and import (encrypted).
- **`vault.resolve` and `vault.secret` stay child-only.** The planner calls them for
  `planner.profile` (see "Planning a call"). In a runtime they are answered from the ticket.
  The shape of their answers is vault's contract; the runtime machinery treats every answer as
  the answered operation's report and never looks inside it.
- **`vault.test`** child-dispatches `<module>.probe`, which goes to a runtime.
- **`vault.add` and `vault.edit`** check connector values with `<module>.connector_schema`. The
  module is found from `connector_configs` in the registered specs (`dispatcher.modules()`,
  as storage reads `owns_scope`).
- **Connector configs layer** class defaults < the profile's `connector` values < per call
  (`oracle={...}`, `postgres={...}`).
- **Artifacts.** Profiles are artifacts of type `profile`.
- The vault is built (Task 17a: profiles, secrets and the planner's answers; Task 17b:
  `vault.test`, encrypted export and import, `vault.doctor`). Runtime unit tests use the real
  vault with a memory store (`toft.testing`), and the end-to-end test takes a profile's
  secret through a real runtime (see "Settled when it was built (Task 16b)", the end-to-end
  test).

#### Settled when it was built (Task 17a)

Profiles, secrets and the planner contract. `vault.test`, export and import, `vault.doctor`
and the end-to-end secret path are Task 17b.

- **The tag field.** A profile's environment is the param **`tag`** (`--tag prod`), in
  `vault.add`, `vault.edit` and `vault.list`: `environment` is a global flag
  (`PARAM_NAME_RESERVED`). Reports keep the key `environment`. A tag follows the tenant name
  rule; `vault.edit --tag ''` makes a profile untagged. A new tag never lowers the
  classification: it becomes the stricter of the old one and the new tag's default (pass
  `--classification` to lower it).
- **Operations and tiers.** S0: `show`, `list`, `resolve`, `secret`, `secret_env`. S1: `add`,
  `edit`, `archive`. `resolve`, `secret` and `secret_env` are child-only and hidden.
  `add(name, platform, settings={}, secret=None, tag=None, connector={},
  classification=None)`; `edit(name, settings=None, secret=None, connector=None, tag=None,
  classification=None)`: `None` keeps a value; `settings` and `connector` are merged into the
  profile's, and `KEY=null` removes a key. Names are unique among active profiles; an archived
  profile's name can be added again, as a new profile with a new id (`PROFILE_ARCHIVED` says
  so).
- **The answers.** `vault.resolve(name) -> {platform, settings, connector, classification,
  environment}`. `vault.secret(name) -> {secret}`: `{"secret": None}` for a profile that never
  had one; `SECRET_UNAVAILABLE` (hint `toft vault edit NAME --secret -`) when its store entry
  is gone. `vault.secret_env(names)`: the report is `{"names": [...]}`, the variable names
  only; the value is `{VAR: text}` with `<PREFIX>_<SETTING>` (the setting's name in upper
  case; `true`/`false` for a boolean) and `<PREFIX>_SECRET` only for a profile with a secret.
  The prefix is the project's, as approved. A variable two prefixes would give (`API` +
  `x_host` and `API_X` + `host`) is refused with `SECRET_ENV_CLASH`, naming the variable and
  both profiles, never overwritten. All three apply the environment rule, so a wrong
  environment fails while a call is planned, before any worker starts, and `storage.run`
  fails before its task starts.
- **Run history.** `vault.secret` and `vault.secret_env` keep no report key; the secret param
  of `add` and `edit` is a secret field. A value under a key that names a secret
  (`password`, `passwd`, `pwd`, `secret*`, any case; *widened in the final review:*
  `passphrase`, `token` and `*_token`, `api_key`/`apikey`, `private_key`/`privatekey`,
  `credential`/`credentials`, while `token_url` or `keyspace` are no secret's name) in a
  param's mappings, at any depth (through nested mappings, lists and tuples), is redacted in
  every operation's run history (`toft.core.redact.is_secret_name`), so a refused setting is
  never kept either.
- **Settings are never secrets.** Each setting is a name of letters, digits and `_` (it
  becomes `<PREFIX>_<SETTING>`) with one text, number or true/false; a key matching
  `is_secret_name` is refused with `SECRET_IN_SETTINGS`, which names the key, never the value.
  Two names that differ only in case (`host`, `HOST`) would be one variable:
  `SETTING_NAME_CLASH`.
- **The secret store.** `SecretStore` (`get`, `set`, `delete`) in `toft.vault.store`; the
  OS keyring in `vault/types/keyring/store.py` imports `keyring` lazily. An entry is service
  `toft/<tenant>`, user the profile's id (stable across edits; a re-added name gets a new
  id, so an old entry never answers for it). *(Ruled in the final review, reversing ruling
  A7's "archive keeps the entry":)* `vault.archive` deletes the profile's entry, since
  nothing reads an archived profile's secret (there is no unarchive, and backup's restore
  puts secrets back from its export); a delete the keyring refuses is the warning
  `SECRET_NOT_DELETED` (naming the service and user to remove by hand), never a lost
  archive, and a profile without a secret never asks the store. `vault.import`'s `replace`
  deletes the old profile's entry the same way, after the new profile is in. A keyring
  failure is `KEYRING_UNAVAILABLE`, naming the failure's type only. *(Ruled in the final
  review:)* that is any exception a backend call raises, not only keyring's own
  `KeyringError` (Windows' backend lets win32's error through): the store is a reporting
  boundary around a driver. On Windows' backend (`WinVaultKeyring`, by class name) a secret
  over 2560 bytes as UTF-16 (Credential Manager's limit, 1280 characters) is refused before
  it is kept, `SECRET_TOO_LONG`, also when keyring's `ChainerBackend` passes calls on to it;
  a secret is never split across entries. A private key is a secret like any other, kept as its
  file's text with its passphrase, if any, on the line after: an Ed25519 one fits, most RSA ones
  do not *(ticket 75)*. A secret that is not text (a lone surrogate, from
  a broken paste or bytes that are not UTF-8) is refused on every backend, `SECRET_NOT_TEXT`:
  Credential Manager would keep it but never give it back, and keyring re-reads the
  tenant's entry on every later write. If an export's stage can't be removed after a failed
  write, `EXPORT_NOT_WRITTEN`'s hint names it. Tests give the
  store in `VaultConfig.secret_store` (a Python-only field): `toft.testing.inline_session`
  uses a `MemorySecrets`, and the root `conftest.py` sets `PYTHON_KEYRING_BACKEND` to
  keyring's fail backend, so a missed injection fails loud.
- **A failed add leaves nothing.** `vault.add` writes the row, keeps the secret, then
  registers the artifact (child dispatch). If keeping or registering fails, the row and the
  secret are undone. `vault.edit --secret` keeps the new secret first (a refused store
  changes nothing), then updates the row; *(ruled in the final review:)* if the update
  fails, the old secret is put back, or the new entry deleted when there was none. `archive`
  sets the artifact's status to `archived`; a classification change is passed to the
  artifact. Either failing is a warning, never a lost change.
- **Connector values: one core operation.** A module that lists `connector_configs` adds
  `toft.dispatch.connector_schema_handler(<module>)` to its handlers and gets
  `<module>.connector_schema(platform, values=None)` (S0, hidden): `{platform, fields: [{name,
  type, default, help}]}`, or with `values` the class's own `from_dict` check
  (`INVALID_CONFIG` with the close name). `vault.add` and `vault.edit` child-dispatch it to
  the platform's owner, found by `toft.dispatch.platform_owner`, the one lookup the
  planner uses too. **A platform has one owner** *(ticket 74)*: a second module that
  names it is refused when it registers (`PLATFORM_EXISTS`), for a profile has one plugin's
  settings, feature and probe. `connector_schema` also gives the platform's `form`
  (`ConnectorConfig.profile_form()`): the settings its profiles take, each with a help text and an
  example, and its secret in words, so that no page has a table of platforms *(ticket 97)*. An unowned platform is `PROFILE_PLATFORM_UNOWNED`, with the
  close name and the platforms there are. The internal `echo` plugin owns platform `echo`
  (`EchoConnector`), for tests.
- **Connector fields are tuning knobs, so each has a default.** A profile may leave every
  connector value out (`from_dict` refuses a missing field without a default); connection
  details (dsn, host, service, user) go in the profile's settings. `Dispatcher.register`
  refuses a `ConnectorConfig` field without a default (`CONNECTOR_FIELD_WITHOUT_DEFAULT`,
  naming the module, platform and fields).
- **Generic CLI.** *(Added in the final review:)* a field marked `confirm`
  (`metadata={"confirm": True}`) is typed twice in a terminal, at the prompt and for `--NAME
  -` read from a terminal (a pipe gives one line, read once); a mismatch asks again, three
  times at most, then fails `CONFIRM_MISMATCH` (nothing was done). Fields are asked in their
  declaration order. An optional choice (`Literal[...] | None`, e.g. `--on-conflict`,
  `--classification`) lists its choices in help and completes them on Tab, as a bare
  `Literal` does. A field marked `ask` (`metadata={"ask": True}`) is asked for in a terminal
  when it is optional and left out; Enter leaves it out, and a secret field is typed hidden.
  `vault.add`'s `secret` is one: outside a terminal, or with Enter, the profile has no
  secret, and the report's `note` says how to give one (`toft vault edit NAME --secret -`).
  A mapping param with text keys (`settings`, `connector`) takes a repeated `--settings
  KEY=VALUE`, as `runs.list --where` does; each VALUE is JSON when it is JSON and every
  number in it reads back the same (`1521`, `2.5`, `true`, `null`, `[1,2]`), else the text
  as typed: `3.10` (a version), `1e3`, `-0`, `01` and `True` stay text, never silently
  changed, and so does JSON nested too deep for Python to read. One JSON object still works.
- **Completion and `@last`.** Profile names complete from `artifacts.find type=profile` (as
  runtimes do) and take `@last`; `--platform` completes from the registered
  `connector_configs` keys.

#### Settled when it was built (Task 17b)

`vault.test`, export and import, `vault.doctor`, the facade keyword rule and the end-to-end
profile secret. The vault's own README (`src/toft/vault/README.md`) says the same for the
person using it.

- **`vault.test(name)`**, S0: it finds the platform's owner (`platform_owner`) and
  child-dispatches its `<module>.probe(profile=name)`, a runtime operation, so
  planning it applies the environment rule and puts the secret in the ticket. The report is
  `{name, platform, ok, ...}` plus the probe's other keys; a probe's failure is the probe's
  own code and hint. An owner without a probe is `PROBE_MISSING` (UNSUPPORTED; the hint: the
  plugin does not support `vault test` yet, use the profile in a call). The `echo` plugin's
  `echo.probe(profile)` reports `{platform, ok: true, has_secret}`, never the secret, and its
  `echo` extra (empty) is the feature a profile on the `echo` platform plans (`echo[echo]`).
  `echo.secret` on a profile without a secret is `NO_SECRET` (hint `toft vault edit NAME
  --secret -`).
- **The export envelope** (`vault/portable.py`): `TFTVAULT` | version 1 | scrypt log2 N, r, p
  (a byte each) | salt (16) | nonce (12) | AES-256-GCM ciphertext and its 16-byte tag. scrypt
  is `hashlib`'s, N = 2^17, r = 8, p = 1, with `maxmem` set from them (128·r·(N+p+2)); the
  passphrase is NFC-normalized and UTF-8 encoded. The whole 40-byte header is the AEAD's
  associated data. A reader checks the magic, then the version, r, p and log2 N (14–20)
  before it derives a key: a crafted header can't ask for gigabytes (`EXPORT_UNSUPPORTED`). A
  wrong passphrase and a changed header or body are one error, `EXPORT_NOT_DECRYPTED` (hint:
  check the passphrase; the file may be damaged). `cryptography` (main's extra) is imported
  only when an export is sealed or opened (`NOT_INSTALLED`, with the command that installs toft).
- **The document** is main's shape at schema version 2: `format = "toft.vault.profiles"`,
  `schema_version`, `exported_at`, `profiles` (each `id`, `name`, `platform`, `environment`
  (the tag), `settings`, `connector`, `classification`, `secret` or null, `needs_secret`).
  *(Added in the final review:)* `id` is the profile's id where it was exported, an additive
  field (readers ignore unknown fields, so schema 2 stays); `vault.import` ignores it.
  Readers ignore unknown fields and refuse other versions (`EXPORT_UNSUPPORTED`, with how to
  get one this toft reads). Schema 2 is always encrypted; plain JSON at schema 2, a
  non-export, a file over main's `MAX_IMPORT_BYTES` (10 MiB, refused before it is read) and
  duplicate names are `EXPORT_INVALID`. Main's old metadata-only export (plain JSON, schema
  1) is read without a passphrase: `params` become settings, `environment` the tag, an
  archived profile is refused (`PROFILE_ARCHIVED`), and *(ruled in the final review)* a
  profile with `rebind_required: true` (it had a secret) needs it set again, while `false`
  or no flag has none.
- **`vault.export(passphrase, path=None)`**, S1: the passphrase is a required secret param
  (asked hidden in a terminal; empty is `INVALID_PARAMS`). *(Ruled in the final review:)* it
  is marked `confirm`, so a terminal asks for it twice (a typo would seal the export with a
  passphrase nobody knows), and `path` is declared before it and marked `ask`, so a terminal
  asks for the file first; the handler's path checks still run after both prompts. With
  `path` it writes a new file: staged beside it (`0o600`), then `os.replace`; an existing
  file is `FILE_EXISTS`, a path in a git worktree (a folder with `.git` above it)
  `PATH_IN_SOURCE_TREE`, a missing folder `FOLDER_NOT_FOUND`, each before any secret is
  read; a folder that refuses the stage or the move is `EXPORT_NOT_WRITTEN` (RESOURCE,
  naming the file and the error's type; the stage is removed). Without `path` a top-level
  call is `EXPORT_PATH_REQUIRED`; a child gets the encrypted bytes as the call's value,
  which the Dispatcher never records (for backup, Task 35). Active profiles only. A profile
  whose keyring entry is gone is exported without a secret, `needs_secret: true`, and listed
  with a `NEEDS_SECRET` warning. Run history keeps `path` and the count.
- **`vault.import(path=None, passphrase=None, on_conflict=None, dry_run=False)`**, S1, plus
  `data` (bytes; internal and secret, so only a module passes it and no run keeps it).
  *Settled when it was built (ticket 19):* the bytes are the call's value
  (`context.dispatch("vault.import", blob, ...)`, `Request.value`), not a `data` param, as
  `vault.export` gives them back as its value: a value is never a param, so no run, log or
  repr ever holds it, and a value from a top-level call is refused (`INVALID_PARAMS`: a
  person names a file). *(ticket 79:)* Backup's restore does not import: it passes export's
  value to `vault.restore_secrets` (see "The restore path").
  Exactly one of `path` and `data` (`INVALID_PARAMS` with the hint `--path FILE`); a missing
  file is `FILE_NOT_FOUND`, one that can't be read `IMPORT_NOT_READ` (RESOURCE, naming the
  file and the error's type). `path` is `ask` and asked first. `passphrase` is optional,
  secret and `ask`: a terminal asks for it (Enter for none), and an encrypted file without
  one is `PASSPHRASE_REQUIRED`. Every entry is checked before any is written, with
  `vault.add`'s rules (name, tag, settings, classification, the platform's owners and
  `connector_schema`); `local` is `PLATFORM_REMOVED` (hint `toft storage copy-in`), there and
  wherever a profile's platform is looked up *(ticket 75)*. A
  refused entry is a warning with its code and fix, listed in `refused`, and the call is
  PARTIAL; the rest import. A name an active profile has is a conflict: without
  `on_conflict` the call writes nothing and fails `PROFILE_EXISTS`, listing the names (hint
  `--on-conflict skip|rename|replace`). `skip` keeps the one here; `rename` takes the first
  `<name>-N` (N from 2) that no profile here, no entry of the file and no other rename has;
  `replace` archives the one here and its artifact first (the new artifact takes its name),
  then adds the new one; if that fails, the old profile and its artifact are active again.
  *(Ruled in the final review:)* when the incoming entry needs a secret it lacks
  (`needs_secret`) and the profile it replaces has one, that secret is carried over to the
  new profile's id (read before anything changes; a dry run counts on it, and only an entry
  that turns out gone leaves it in `needs_secret`); an entry without a secret on purpose
  replaces it with none. Then the old profile's entry is deleted. Each entry goes in through
  `vault.add`'s own path (`VaultHandler.insert`: row, secret, artifact, undone together), so
  a failed entry is refused and leaves nothing. *(Ruled in the final review:)* an entry that
  needs a secret (`needs_secret`, no `secret`) is added with `has_secret` and no keyring
  entry, so `vault.secret` gives `SECRET_UNAVAILABLE` with the edit hint and `vault doctor`
  lists it until it is set; an entry with a secret stores it, and one with neither has none.
  `dry_run` reports `added`, `renamed` (`{from, to}`), `replaced`, `skipped`, `refused`
  (`{name, code}`), `needs_secret` and `conflicts`, and writes nothing; without
  `on_conflict` its conflicts are a `PROFILE_EXISTS` warning and the call is PARTIAL. The
  report also says `path`, `schema_version` and `encrypted`; the call's artifacts are the
  new profiles'.
- **`vault.doctor`**, S0, reads only and never shows a secret. Findings, each with its fix:
  `SECRET_STORE_UNUSABLE` (the store's new `SecretStore.unusable()`: `KeyringStore` names
  keyring's fail or null backend, `MemorySecrets` is always usable), `SECRET_UNAVAILABLE` (a
  secret whose entry is gone; `toft vault edit NAME --secret -`), `PROFILE_PLATFORM_UNOWNED`,
  `PROFILE_CONNECTOR_INVALID` (the plugin's `connector_schema` refuses the values now) and
  `PROFILE_ARTIFACT_MISSING` (`toft artifacts doctor`). An unusable store, or one that fails
  to answer, is one finding, not one per profile. The report is `{profiles, secret_store,
  findings, found}`, as `runtimes.doctor`'s plus `secret_store` (`usable`, `code`, `why`,
  `fix`). *(Ruled in fix round 1:)* an unusable store is a finding (a warning, with its fix)
  only when an active profile has a secret; otherwise only `secret_store` says so, so `toft
  doctor` on a fresh headless machine whose profiles hold no secret exits 0 (it exits 5 on any
  warning). A `PYTHON_KEYRING_BACKEND` that does not load (keyring raises `ImportError`,
  `AttributeError`, `ValueError` or `RuntimeError`: its `load_env` catches only `KeyError`) is
  a reason in `KeyringStore.unusable()` and `KEYRING_UNAVAILABLE` from `get`, `set` and
  `delete` (one loader, `_backend()`), naming the variable and the error's type, never the
  variable's value; a `vault add --secret` that meets it leaves nothing.
- **The restore path** *(ruled in the final review, for Task 35)*. `vault.import` is for
  moving profiles to another tenant or machine: it adds new profiles with new ids, so it
  can't restore a backup, whose catalogs already hold every profile (every name would be a
  conflict). Backup's restore copies the catalogs back (`vault.sqlite` and `artifacts.sqlite`
  with the rest, so each profile's row and artifact return with its id), then passes the
  export's bytes and passphrase to a child-only vault operation, `vault.restore_secrets`
  *(built in ticket 79)*. It writes
  each entry's secret under the entry's `id` when an active profile has that id, and reports
  the rest: an entry whose id no active profile has, and a profile that needs a secret no
  entry gives. A restore that leaves the secrets out asks `vault.secrets_here` for its dry run and
  `vault.note_secrets` at its end *(ticket 143)*: child-only for the backup module too, they say which
  profiles have an entry in the store, and the second notes in the catalog which have none.
- **The facade keyword rule.** An operation whose suffix is a Python keyword gets a trailing
  underscore as its facade method, for every module: `s.vault.import_(...)`. The CLI and the
  operation name keep `import`.
- **The end-to-end profile secret.** `tests/e2e/test_runtime_e2e.py` adds a profile on the
  `echo` platform in main (`vault.add`, with a `MemorySecrets` store: never a keychain), runs
  `echo.secret` and `echo.probe` in the real runtime (which installs `echo[echo]` from the
  store, offline), and checks that the secret reached the worker (its length), that no file
  under TOFT_HOME holds its bytes and that no run holds it.

#### Settled when it was built (ticket 19's review)

- **The flag stays `--tag`.** The profile's environment is `environment` everywhere (the
  catalog, `Profile`, an export, every report), but the param is `tag`: `environment` is the
  CLI's global flag, the session's own (17a).
- **No secret where it does not belong.** Credentials live only in the profile's secret.
  `SECRET_IN_SETTINGS` refuses a setting whose name names a credential (core's
  `is_secret_name`; `secret` or `token` anywhere; a word that is `pw`, `pwd`, `passcode`,
  `key`, `apikey`, `userpass` or `credential(s)`, or starts with `pass` or `auth`) and a text
  value core would hide from any output (`redact`: a URL with a login, an Oracle
  `user/password@host`, a connection string, `password=...`, a bearer token, a token known by
  its shape), by `add`, `edit` and `import`; its hint says `--secret -`. Run history keeps the
  names of `settings` and `connector` only (core's `names_only` param metadata), succeeded or
  refused. Config's unknown-field error never repeats the key. A params object's `repr` is
  what run history keeps of it, for every params class.
- **Child-only from every entry point.** `Dispatcher.session_call` runs only what the session
  runs for itself (`Handler.session_runs`); any other child-only operation is `CHILD_ONLY`
  there too, so a notebook never reaches `vault.secret`.
- **Names without case.** Profile names compare casefolded, as artifacts': `vault.add Erp`
  with `erp` active is `PROFILE_EXISTS` naming `erp`, and an import's `ERP` is a conflict.
- **Plugin duties at register.** A module with `connector_configs` and no
  `<module>.connector_schema` is refused by `Dispatcher.register`
  (`CONNECTOR_SCHEMA_MISSING`). A probe's report must say `ok`, a yes/no
  (`PROBE_REPORT_INVALID` otherwise).
- **Reads touch nothing.** `vault.show` names no artifact, so `@last` never moves on a show.

### Copy without showing *(owner)*

`vault.copy(profile, field)` (S1, main only) puts one secret on the clipboard without
showing it (see "The console", "Security"). It is the console's copy button and works
from the CLI too. The value never appears in a result, a run or a log; the run records the
profile name and the field.

#### Settled when it was built (ticket 97)

- **Another process holds it.** A clipboard's text outlives a command, so a small program of its
  own (`vault/types/clipboard/holder.py`, the standard library alone) gets the secret through its
  stdin, puts it there, and takes it off after 30 seconds if it is still toft's. It knows that by a
  random number beside the text (Windows), the clipboard's change count (macOS) or by owning the
  selection (Linux): it never reads what somebody else copied.
- **What each system is asked.** Windows: `ExcludeClipboardContentFromMonitorProcessing`,
  `CanIncludeInClipboardHistory` 0 and `CanUploadToCloudClipboard` 0. macOS: the
  `org.nspasteboard.ConcealedType` and `TransientType` marks, which clipboard managers follow; the system has no
  history of its own. Linux: `x-kde-passwordManagerHint` = `secret`, over X11 or XWayland.
- **A page asks no keyring.** What the vault's screen shows of a secret is a word: `set`, or that
  the profile's last test found it gone. What names a profile is told by each module that keeps
  such names (`<module>.names_profile`), and what a module can't read is told as such
  (`NAMES_NOT_TOLD`), never as nothing.
- **Three answers, not two.** The secret is on the clipboard, or nothing of it is, or nobody can tell
  (`CLIPBOARD_UNSURE`): what puts it there ended, or gave no answer. On macOS the text has a mark of
  its copy (a pasteboard type with a random name), so what a late `osascript` left is taken off again.
- **A holder that ends with the terminal**, in a Windows job object that lets no process out, is a
  warning (`COPY_ENDS_WITH_MAIN`), as it is of a job (`JOB_ENDS_WITH_MAIN`).
- **An archive can name the profile by its id** (`id`), as the console does: a page that is out of
  date archives no other one that was added under the name since (`PROFILE_CHANGED`).
- **A secret's field shows nothing**, not even how long the secret is, in the vault's forms and in the
  run form: beside it stands `typed, hidden`. Archiving a profile deletes its secret, so its yes has a
  key of its own (`Alt+Y`) and its notice has no Undo.

## Dataset (`toft-dataset`)

Ported from `git show dc3289409f21:src/debox/lake/` and `src/debox/datasets/quality.py`.

### Config, catalog and lakes

- **Config.** `DatasetConfig(FetchConfig)`: `write_batch_rows=100_000`. A check's
  `sample_rows=20` comes with the check (ticket 33), not before.
- **Catalog.** `DatasetCatalog` (`entries`: a table's note and contract, by the lake's scope
  id and the table's folder), written only in main (see "Contracts").
- **Lakes** are storage scopes of kind `lake`, owned by `dataset` (see "Lakes").
- **Facade:** `s.dataset` and `toft.dataset` (the current session's), wrapped by
  `DatasetFacade`: every operation, and `s.dataset["alias.table"]` for a table's rows.
- **CLI.** `toft dataset stats|check|reconcile|annotate|contract|doctor ...`. Rules come inline as
  JSON (`--rules`), or from a TOML file with the `[[rules]]` format (`--rules-scope` and
  `--rules-file`). A failed check exits 1 and prints its verdicts.

### In main

- **Lake reads and writes *(owner, ADR 0004)*.** `fetch_*` and `write` run in main when
  called from main: a notebook reads a lake table into Arrow and saves Arrow back without a
  worker start, and `download` writes one to a file *(ticket 122)*. deltalake is installed in main
  for this, and only dataset imports it. In a
  runtime they are a job's step (see "In a runtime"). This changes what was built. `show`
  and `history` run in main the same way, so opening the Lakes screen starts no job *(owner)*:
  its summary and its check, which read a whole table, are the jobs it has *(ticket 69)*.
  `fetch_many` from main keeps its cursor in main's memory (see "A cursor main holds" under
  "Cursors (`fetch_many`)") *(ticket 31's review)*.
- `tables(lake=None)`: the lakes' folders that hold a Delta log (`storage.list(kind=lake)`,
  `storage.path`), joined with their `lake_table` artifacts.
- `newest(tables)`: S0, hidden: the newest version of each table, or the version `@N` names, with its
  `version_id` and when it was committed, from the log's folder and one commit. It opens no table
  (see "Which pipelines are behind" for what it costs) *(ticket 129)*.
- `contracts()`: S0, hidden: the tables whose contract looks at a table (a relationship rule), each
  with those tables, whether they are there for it, and whether a write must have them. It reads the
  catalog, and looks at each of those tables' folder *(ticket 129)*.
- `annotate(table, note, was=None)`: a note kept with the table, shown by `dataset.show`. With
  `was` it is kept only in the place of that note (an empty one: of none), else it is
  `NOTE_CHANGED` and nothing changes: for who edits a note they read a while ago *(ticket 69)*.
- `contract(table, rules=None, rules_scope=None, rules_file=None, clear=False, replaces=None)`:
  rules stored with the table, shown by `show`, replaced by the next `contract`, and removed
  with `clear=True`. `replaces` is the id of the contract it is for (an empty one: of none), else
  it is `CONTRACT_REPLACED` *(ticket 69)*. Rules come inline or from a TOML file in a scope, as
  `check`'s do, and are parsed and validated in main. The rule schema is plain Python. `annotate`
  and `contract` refuse a missing table with `TABLE_NOT_FOUND` *(Task 21a)*.
- `read_rules(scope, path)`: S0, hidden, child-only. It reads a TOML rules file (at most 1 MiB:
  `RULES_TOO_LARGE`; `RULES_UNREADABLE` when it is missing or not UTF-8 text) through
  `storage.path` and parses it with `core.rules`, and `check` plans it. *(Task 20b)*
- `contract_rules(table, lake_id, stamp=None)`: S0, hidden, child-only. A write and a
  `check` without rules ask it, in a job while planning; it runs in main. A write asks by the
  contract's `stamp` (see "Contracts") *(ticket 34's review)*.
- `show` reads the note and the contract from the catalog itself, as it runs in main
  *(ticket 34: debox planned a hidden `entry` operation, which nothing needs here)*.
- `facts(tables, marks=[], compare=False)`: S0, hidden, reads only. What a list of tables shows of
  each: what `show` does, with the columns' names alone, the note's first 300 characters and the number of
  the contract's rules. It opens a table's log only when its `mark` is another than the one
  given, stops after 0.3 s with what is `left` to ask for, and gives a table it can't tell of its
  own error. With `compare` it opens none, and tells only whether each still has its mark: a page
  that then asks `show` reads a long log once *(ticket 69)*.
- **Which contract was checked** *(ticket 69)*. A contract has an id of its own each time it is
  set; one that an older toft stored has none, and goes by a digest of its text, which a note's
  edit doesn't change. Whether a write tested a version's rows by the contract is said by that
  version's own commit, and by nothing else: it holds the contract's id (`toft.contract`) and which
  warn-level rules the rows broke (`toft.broken`: each one's place and count, `4:- 2:6`, where `-`
  could not run; never a name or a value). So `contract.tested` is true only where toft knows it. A
  comparison of times or of version numbers was tried first and was wrong three ways: a contract
  set in the second of the write, a table that another program made anew (version 0 again), and
  older files brought back. A version has a `version_id` for the same reason: a digest of its log
  entry, whose files no other commit names, or the table's own id once the entry was cleaned up.
  `check`, when it checks the table's own contract, keeps `checked_as` in run history (the
  contract's id, the version it read and its `version_id`): the newest check of what a table is now
  is found by it, and one of other rows or rules is not taken for it.
- **How the rules went** is in run history too, of a check and of a write, as in the commit
  (`broken`), so it is known after the console's memory of the job is gone *(ticket 69)*. A write
  keeps its table's `table_id` (the lake's scope id and the folder): a lake's alias may change.
- `drop(table, dry_run=False)`: waits for the table's writes and holds off new ones (see
  "Contracts"), then `storage.trash` as owner,
  then tags the
  `lake_table` artifact `trash-<trash_id>` and archives it (Task 18b: not `artifacts.remove`,
  so `restore` brings that one back), and
  marks the table's catalog entry (its note and contract) with the trash id, which hides it
  (Task 21a). Delta handles live in short-lived workers or, in main, only for one
  read or write, so `RESOURCE_BUSY` on Windows becomes rare. It stays mapped.
- `restore(trash_id, allow_classification=None)`: `storage.restore` as owner, then the
  `lake_table` artifact tagged with that trash id is made active again and untagged, or one is
  registered anew if there is none. The catalog entry marked with that trash id is unmarked
  before `storage.restore` runs, and marked again when that refuses: the contract is live
  before the table is back, so no write finds the table without it *(ticket 34)*.
- `doctor(lake=None, deep=False, repair=False)`: what is in a lake's folder besides tables,
  catalog and artifact drift, and `CONTRACT_ORPHAN` for a note or contract whose table is
  gone (its lake's scope id or its folder), all in main with no driver. Only `deep=True` child-dispatches the hidden
  runtime operation `dataset.inspect_tables(lake)`, which opens each table. It is the
  lake-health test: "check" means quality rules everywhere. See "Settled when it was built
  (Task 21b)".

### In a runtime

`fetch_*` and `write` run here only as a job's step; called from main they run in main
(see "In main"). All plan read paths with `ask storage.path(lake, name)` as dataset.

| Operation | Plans as well | Was |
|---|---|---|
| `fetch_*(table=None, sql=None)` | exactly one of `table` or `sql` (`TABLE_OR_SQL`); `table="alias.table@N"` reads version N. `sql` plans a read path for every active lake of the tenant (views over every table, as on main). | `read`, `sql` |
| `write(table, value, mode="append", keys=(), dry_run=False, allow_classification=None)` | the lake's classification (`ask storage.show`); `ask storage.path(..., write=True)` unless `dry_run`; `ask dataset.contract_rules(table, lake_id, stamp)` and each relationship target's read path; refused with `DRY_RUN_CHILD_WRITES` when its parent is a dry run and it is not; for a new table, `defer artifacts.register(type=lake_table, name=table)` | |
| `stats(table)` | | |
| `check(table, rules=None, rules_scope=None, rules_file=None)` | the rules (inline, or `ask dataset.read_rules`), and each relationship target's read path; `table="alias.table@N"` reads version N | |
| `reconcile(left, right, keys, group_by=(), measures=(), exclude=(), float_tolerance=1e-9)` | both tables' read paths | |
| `inspect_tables(lake)` | hidden, for `doctor(deep=True)`; the lake's read path | |

- **`write`** takes a Table or batches, with `mode` `append`, `overwrite` or `merge` (a Delta
  upsert by `keys`).
- **`ingest` is gone.** Reading a file into the lake is `files.fetch_all(scope, dir, name,
  to=table)`, a shortcut over `files.fetch_all` and `dataset.write`.
- **Classification.** The value's classification is the producer's (a parent's
  `Outcome.classification`, or `internal` for a top-level value). It is compared with the
  lake's level, which came from the plan.

### Stats, check and reconcile

They return reports, not data.
- **`stats(table)`:** a per-column summary (type, min, max, ...), from DuckDB `SUMMARIZE` over
  every row, with an exact `null_count` from one more aggregate over every column (SUMMARIZE's
  `null_percentage` rounds one null in 200,000 to 0.00) and `approx_distinct`, SUMMARIZE's
  estimate of the distinct values, named so as it is no exact count.
- **`check(table, rules)`:** runs quality rules and returns each rule's verdict with up to 20
  violating sample rows.
- **`reconcile(left, right, keys)`:** compares two tables, or two versions of one
  (`"sales.orders@3"`). It reports rows only in left, rows only in right, and rows whose
  non-key columns changed, with counts and samples; `group_by` and `measures` add exact
  group sums. A difference, duplicate keys included, is `TABLES_DIFFER` (see "Settled when it
  was built (Task 20c)").

### Quality rules

The rules are the old six (`not_null`, `unique`, `accepted_values`, `range`, `relationship`,
`freshness`) and the old `sql` rule, so old TOML rule files keep working, plus three more:
`row_count`, `columns` (expected names and types) and `expect` (a boolean expression). Each has
`level="error"|"warn"`, default `error`. Their semantics are the old code's.

The engine is `toft.core.rules` *(owner)*: the rule definitions, their validation, their
compilation (`compile_rule`, to a `Query`) and `evaluate`, with `toft.core.dsl` for `expect`
(see "`toft.core`"). It imports no driver: it runs the compiled SQL on a connection its
caller opens. The `sql` rule is checked with `toft.core.sql`. Dataset calls `evaluate` with
its own sandboxed DuckDB for `check` and contracts, and the pipeline's `check` step calls the
same `evaluate` with its own, so a rule means the same thing in both and no rule code is
copied. Each rule gives one `Verdict`.

**An `expect` rule with a condition that names no column is refused when it is new**
*(2026-12-25)*: given to `dataset.check`, inline or in a rules file, and as a contract is set. It is
the same for each row, and nearly always a column's name in quotes, which is a text:
`"Trạng thái" != 'cancelled'` passed whatever the table held, and `==` failed for every row. Which
conditions those are is the same as for a pipeline's steps (see "Settled when it was built", ticket
88), two constants such as `1 == 1` among them, and the refusal comes while the call is planned,
before a runtime starts. `core.rules.constant_rules` tells them.
- **The hint names the column that was meant,** or one that is close to it (`Did you mean`). A name
  that an expression can write goes without quotes. Any other can't be renamed, as a pipeline's step
  would: the rule is on a lake table's own column. So the hint shows an `accepted_values` rule and a
  `sql` rule with that name in it; every type but `expect` takes a name as it is. *Rejected:* a way
  to quote a column in an expression, as in the pipeline's steps.
- **Its columns are read for that hint alone,** from the table's Delta log. A contract with good
  rules opens no table still, and for a table that can't be opened the rule is refused with a hint
  that names no column.
- **`load_rules` takes such a rule.** It knows no columns, and the pipeline's `check` step calls it
  before its own refusal, whose hint has the `rename`; a refusal there would hide the better one.
- **A contract that has one since before keeps it,** and it means what it meant: no write starts to
  fail. `dataset.show` says which rules they are and what to write (`CONTRACT_RULE_CONSTANT`), so
  the console's page of the table does too. `dataset.doctor` finds them in every table, without its
  columns, as it opens none: a rule that always passes fails nowhere, so nobody would look at that
  table for it. Neither changes one: which rule was meant is the owner's to say. A write and a check
  of the contract say nothing of it, as they tell how the rules went, on each run anew.
- **Putting a contract back is not setting a new one.** The console clears one without a question,
  as its Undo brings it back, so `contract` takes `put_back` for rules that the table had: they are
  read as stored ones are. Without it, Undo would be refused and the other rules lost.

### Contracts

- **Every write to a table checks its contract before committing:** `dataset.write`, a
  pipeline write, and anything else that writes the table (they all go through
  `dataset.write`). There is no bypass flag. A link in a lake is no table for any operation
  (`TABLE_IS_LINK`), as writing through one would change the table it leads to under a name
  that has no contract *(ticket 34)*. An append or overwrite of a table with no contract opens
  no DuckDB and waits for no other write: it is as it was before contracts. *(Ticket 87)* A
  merge does both, contract or not.
- **The key.** A note and a contract are one catalog entry, keyed by the lake's scope id and
  the table's folder name, never by `alias.table`: `storage mark --alias` and
  `storage rename` keep them, and a new lake given an old alias inherits nothing. `show`
  finds the lake by alias through `storage.list` when it runs; `contract_rules` is given the
  lake's scope id by the write or check that found it.
  The exception is a `relationship` rule, whose `to` names its other table by alias: after
  that lake's alias changes, the target is not found, so every write to the table (and a
  `check` of its contract) is refused, naming the rule and how to update the contract
  (fail-closed), until the contract names the table as it is now. The contract keeps each
  target's lake (its scope id) beside its rules, so an alias that another lake has taken since
  is refused the same way, never read, and the refusal says which alias the table's lake has
  now, or what restores the table (or its lake) from the trash. A `warn` rule whose target is
  gone cannot run, so it lets the write through with its warning *(ticket 34's review)*.
  *(Final review:)*
  `contract` looks each target up when it is set, so a typo is refused then
  (`TABLE_NOT_FOUND` or `LAKE_NOT_FOUND`, with the close name), not on the next write.
- **Drop and restore.** `drop` marks the entry with the trash id (hidden from `show`, writes
  and `check`); `restore` unmarks it. A new table made under a dropped one's name, then given
  a note or a contract, replaces the marked entry, with a `DROPPED_ENTRY_REPLACED` warning
  that names the trash id.
- **The contract is checked where the write runs** (main, or a runtime for a job's step),
  with rules that came from main
  (`ask dataset.contract_rules`).
- **Verdicts.** A rule at level `error` refuses the write with `CONTRACT_FAILED` and the
  findings, and nothing is committed. A rule at level `warn` lets the write through with a
  `CONTRACT_WARNING`, also when it cannot run at all (an overwrite drops its column): its
  verdict is a failed one that says so, and an `error` rule that cannot run refuses
  *(ticket 34's review)*. A failed contract is returned, not raised, so the report keeps the
  verdicts (as a failed `check` does).
- **How a write is checked.** It evaluates the contract on the table as it would be after the
  write:
  - **append:** existing plus new rows;
  - **overwrite:** the new rows;
  - **merge:** the existing rows no new row matches, and each new row once, or as often as
    the table has its key: a merge updates every match *(ticket 87)*.

  It does this for every rule, before committing, in the same sandboxed DuckDB *(call: one
  meaning for every rule; checking a large table costs a scan per write, which is
  acceptable)*. A `relationship` rule checks against the other table's current version; one
  whose `to` is the table itself reads the table as the write would leave it.
- **No write commits under other rules than those it tested** *(ticket 34's review)*, in main
  or in a job, and there is no flag around it. The table's locks (OS locks,
  `toft.core.locks`) are files in the lake, in `toft.locks/<table>/` beside the table:
  - *A write* holds a lock of its own from before it reads the contract until it has
    committed. Many are held at once: a table with no contract takes many writes.
  - *What changes a table's contract or its place* (`contract`, `drop`, `restore`, the
    doctor's repair) holds the change lock. It waits up to 5 seconds for the writes under way,
    then gets `TABLE_BUSY`, which names their runs and `toft runs cancel`; a write that starts
    meanwhile waits for it (up to a minute). So a contract is refused, never hours of work at
    their end, and a table that is dropped is never made again by a write that was going on:
    one that found the table and finds it gone is `TABLE_GONE`.
  - *A job* reads the contract while it is planned, and may start to write much later (a
    runtime to install, a slow source). Each change gives the contract a new stamp
    (`contract-<id>.stamp` beside the locks) before it changes the catalog. The job asks for
    the rules by the stamp it finds once it holds its own lock, so only the contract it was
    planned with has an answer: another one is `CONTRACT_CHANGED`, before the write takes a
    row. Main would have to be asked otherwise, and a worker asks main nothing.
  - *The OS frees a lock* when its process ends, so a writer that was killed, or lost, blocks
    nobody, and no run history is read to tell who is writing.
  - *A dry run* commits nothing, so it holds nothing.
- **One checked write at a time.** A write to a table with a contract, and every merge, also
  holds the table's write lock from the schema check, after its rows are staged, to after the
  commit, so two writers cannot both pass a `unique` rule with the same rows, nor both add a
  new key. The second waits up to a minute, then gets `TABLE_BUSY`, which names the first
  one's run and what it does *(ticket 87)*: the holder of the write lock holds a use lock
  beside it, `use-<run>-<mode>.lock`.
- **What a contract does not stop.** It is a check, not a permission: anyone who can write
  the lake's folder can change a table without toft.
- **The rows are read once.** A `RecordBatchReader` value is spooled to Parquet in the call's
  temp folder; the contract's view and the write both read that file as an Arrow dataset
  (DuckDB reads no file: only Arrow data is registered). So are the rows of a `parquet=` file,
  though they are in a file already *(ticket 83)*: the copy has been through the cast below, and
  nothing can change it between the test and the commit, while another program can write to the
  caller's. It costs the rows' size on disk until the call ends, for a table with a contract
  and for every merge *(ticket 87)*. *(Final fix:)* The rows are staged
  through the write's own cast (`Fit`), a Table's as a reader's, so the contract checks the
  values the table will hold: two `timestamp[ns]` values in one microsecond are one value
  to a `unique` rule, as they are in the table. A value the cast refuses is refused while
  staging, before the contract runs; `TIMESTAMP_TRUNCATED` counts what staging cut, once.
- **Codes.** `CONTRACT_FAILED` (`CONFLICT`), `CONTRACT_WARNING`, `TABLE_BUSY` (`CONFLICT`),
  `TABLE_LOCK_FAILED` (`RESOURCE`), `DROPPED_ENTRY_REPLACED` and `ENTRY_NOT_MARKED`
  (warnings), and `DRY_RUN_CHILD_WRITES` (`INVALID_INPUT`) for a child write that is not a
  dry run under a call that is one. `CONTRACT_CHANGED` (`CONFLICT`) for a job whose contract
  changed after it was planned. *(Final review:)* `TABLE_GONE` (`CONFLICT`) for a table
  dropped as its write began (or removed by hand while a checked one ran), and `CONTRACT_UNREADABLE` (`CONFLICT`) for a stored
  contract that cannot be read (see "Settled when it was built (Task 21a)").
- `dataset.doctor` reports `CONTRACT_ORPHAN` for an entry whose table is gone, and
  `ENTRY_TRASH_GONE` for an entry `drop` marked whose trash entry is gone (as it does the
  archived artifact); `repair=True` removes them (Task 21b).

### SQL

`dataset.fetch_*(sql=...)` runs one `SELECT` only (the old statement-type check, now
`toft.core.sql`) in the old DuckDB sandbox (`sandbox_statements`): UTC timestamps, no
extension installed or loaded on its own, spill files under the call's temp folder (and
DuckDB's `secret_directory` and `home_directory` there too, so no setting shows the user's
own folders, such as `~/.duckdb/stored_secrets`), files only in the allowed folders (for a fetch none: DuckDB allows its own spill folder and no
other), and external access off. Last comes
`lock_configuration`, so DuckDB refuses to change any setting after it: turning external
access off alone locks only the folders and itself, and `TimeZone` or extension autoloading
could be set again. Each active lake's tables are views `"<alias>"."<table>"` (see "Settled
when it was built (Task 19)").

**Run history keeps the query *(owner, 2026-12-22)*.** A fetch's `sql` is recorded as typed,
through the secret scrubber (`toft.core.redact`): a token, a password or a connection string
in it is hidden, and so is the password that a statement sets (`ALTER USER a IDENTIFIED BY x`,
`ALTER ROLE a PASSWORD 'x'`, the login of a database link), in a comment, a string or a statement
that was refused too *(since 2026-12-26; what history held before stays as it is)*. A value whose
quote is never closed (`password='x`) is hidden to the end of its line. The half of a
statement (`identified by tiger` alone) reads as English, and stays. A value it quotes
(`WHERE customer = 'ACME'`) is kept with it. What the run keeps of a refusal is toft's own: the
line, the column and the name that is wrong, and none of DuckDB's words *(ticket 121)*.

**An older version is a part of the table's name *(ticket 124)*:** `sales."orders@3"`, a view that
is made only when a query names it. What a person must never get is the newest version for one they
named. Two ways were tried:

| | A: `sales."orders@3"` | B: `sales.orders AT (VERSION => 3)`, DuckDB's own clause |
|---|---|---|
| Runs as it is written | yes: a view of that name | no: DuckDB refuses the clause for a view, so toft would have to change the text, and the lines and words of a refusal would be of another text |
| In the CLI, Python, run history | the name `fetch-all sales.orders@3` has, but for the quotes | a second way to write it |
| Mistaken | another name is no table: refused | a clause that is lost in the change reads the newest |
| In a longer query | a name, wherever a table stands | after the table's short name: `sales.orders o AT (VERSION => 3)` |

A won. No table's own name can hold an `@` (`is_table_name`), so the names never meet. Which
versions a query names is read from the query as DuckDB parses it (`toft.core.sql.tables_read`),
not from its text: a string, a comment, a column and a `WITH` of that name open nothing. Only the
named ones are opened, so a table's 10,000 versions cost nothing, and they are opened first: one
that can't be read refuses the query (`TABLE_VERSION_NOT_FOUND`, `TABLE_UNREADABLE`,
`TABLE_VERSION_INVALID`) at the place that names it, before another table is opened. It is no
`TABLE_SKIPPED`, which is for the tables that no query named. `sales.orders@3` without its
quotes, `"sales.orders@3"` and `AT (...)` are refused, with the name to write in the hint. The
newest version of a table is looked up once for a query, and the report's `versions` has the
older ones as `sales.orders@3`. The level is the strictest active lake's, as without a version.

*Measured (5 million rows of 3 columns, two versions):* a statement over an older version costs what
one over the newest does: the first 10,000 rows after 0.2 s, a hundred such batches in 0.3 s, with
about 100 MB more held than before. An `EXCEPT` of two versions had its first rows after 0.8 s, a sort
of one after 0.5 s and a join of the two after 0.3 s, and held 450 to 650 MB: DuckDB's own work, up to
its limit. Past that it spills into the call's temp scope (`temp/scopes/<id>/duckdb/`), which is gone
with the last batch, a close or Ctrl+C. The table's files are the same before and after.

### Settled when it was built (Task 18a)

The plugin, its packaging and `dataset.write`, with reads, `show` and `history`. Task 18b
builds `tables`, `drop`, `restore`, `fetch_all(to=)`, completion, the facade and the user
docs.

- **Packaging.** First-party plugins go in the root `main` extra, from the workspace, never
  in the base dependencies. `toft.modules.MANAGING` holds the managing modules. The worker
  imports only what its ticket names *(ticket 99)*: a managing module by `managing(name)`, any
  plugin, a first-party one too, as `toft_<name>`. `MODULES` is `MANAGING` plus the first-party plugins' `MODULE`s, built on
  its first read (a module `__getattr__`), so reading `MANAGING` imports no plugin. Main
  without its plugins is `NOT_INSTALLED` (hint: `uv sync --all-packages --extra all`, the one command that
  installs toft: uv removes what a command leaves out, so a part of it would take the rest away). `inline_session`
  registers once a module `toft.modules` already lists (the same `ModuleSpec`); another
  module with that name is `MODULE_EXISTS`.
- **The module.** `MODULE = ModuleSpec("dataset", DatasetConfig, ..., owns_scope=False,
  artifact_types=("lake_table",))`: storage gives lakes to `dataset` (`LAKE_OWNER`), and the
  module has no scope of its own. `DatasetConfig.write_batch_rows` is the most rows
  `dataset.write` passes to deltalake per batch; a bigger batch, or a reader's, is cut, and one
  of fewer than 5,000 rows is joined with the next *(ticket 83)*.
  `sample_rows` (the violating rows a check keeps per rule, 0 to 1000) comes with the check
  (ticket 33). The operations ticket 31 builds run in main (ADR 0004); deltalake is imported
  only in `types/delta/`.
- **Table names.** `table="alias.table"`, split on the first dot (aliases have no dots).
  `alias.table@N` names version N, for every read and `show`: `version` is a reserved global
  flag, so no operation has a `version` param. One parser, in the plugin's light part, refuses
  a version that is not a whole number or is above 2^63 - 1, a Delta version's limit
  (`TABLE_VERSION_INVALID`, hint `alias.table@3` and `toft dataset history`), `@N` on `write`
  and `history` (the same code), and a table name outside the lake alias rule or a Windows
  device name (`INVALID_NAME`).
- **Finding a table.** `plan()` and the runtime make the same calls: `storage.list(kind="lake")`
  maps the alias to its scope (`LAKE_NOT_FOUND`, with the closest alias), `storage.show` gives
  the lake's effective `level`, and `storage.path(scope, table)` the folder, a write path only
  for a write that is neither a dry run nor explained. A read, `show` and `history` check
  while planning that the folder holds a Delta log: `TABLE_NOT_FOUND`, with the closest table
  names, before a runtime starts. An `@N` read opens the newest version first, so a damaged
  log is `TABLE_UNREADABLE` whatever N is. N above the newest is `TABLE_VERSION_NOT_FOUND`,
  naming the newest, before deltalake looks for it (it can search for a huge N for minutes);
  an older N whose log entry is gone is the same code.
- **Arrow opens a table's files itself,** but on Windows. deltalake's own dataset has Arrow's
  threads read them through Python, and those threads read on after a read has ended: a
  `fetch_one` drops a scan that is under way. Python ends a thread that asks for it once the
  process ends. That crashed the process on Linux, its output complete, and on macOS the process
  never ended. On Windows it does no harm, and there a table whose files Arrow holds open can't
  be dropped (`RESOURCE_BUSY`), so its files are read deltalake's way. Arrow follows a `..`,
  which deltalake does not, so a log that names a file outside the table's folder is
  `TABLE_UNREADABLE`, on every system.
- **deltalake is loaded on a thread that stays,** on Windows. Its memory allocator (mimalloc, in
  deltalake 1.5.1 to 1.7.0 at least) counts on the thread that loaded it: once that one has
  ended, a later thread crashes the process, whatever it asks of deltalake. Calls come on
  threads that end: a script's own, or the console's for a doctor. So a call that is the first
  to need it, and is not on the main thread, has it imported on a thread of toft's own, which
  waits until the process ends.
- **A table's files are looked at, not the driver's error** (ticket 109). deltalake, Arrow and
  DuckDB give a missing, a locked and a damaged file the same few exception types, other ones on
  Windows than on Linux, and their text holds paths and values. So each reader (a fetch by name,
  a query's view, `stats`, `check`, `reconcile`, a contract, a merge) looks for the files its
  version names before it reads one: the name and the size of each, and that none is outside the
  table's folder, by its path in the log or behind a link (45 ms for 1,000 files). A path's place
  is worked out as deltalake does it: a table that deltalake reads whole is never refused for its
  names (it keeps the `:` of a partition column's name in the log, and escapes it on Windows'
  disk). Its merge can't take such a path, so that is `TABLE_NOT_WRITTEN`. A read that fails all
  the same opens the files to see why. Each cause is `TABLE_UNREADABLE` with a message, a category and a hint of its own: missing,
  another size than the log says, unreadable (`EXTERNAL`), held open by another program
  (`RESOURCE`), not to be read by you (`PERMISSION`). The error counts files and names none, as a
  partition's folder holds its value. What no look explains is told by the exception's type, and
  its hint is to run it again first.
  DuckDB's failed scan has the type of a query's own fault (`InvalidInputException`). For toft's
  own queries the tables' rows are then read once more, to tell which it is; a user's query may
  read any number of tables, so there DuckDB's text says which, by the name toft registered its
  view with, and with any other text the error stays `SQL_ERROR`.
  Whether a table is there is toft's own look too, on every system the same one: a folder that
  may not be looked into is `TABLE_UNREADABLE`, never `TABLE_NOT_FOUND`, and so is a write where
  a file has the name of the table's folder or of its log's.
  A read keeps the table it opened to its end. When files are missing and the table is no longer
  there, or another one is (its Delta id tells), it is `TABLE_GONE`, and its files are in the
  trash; missing files of a version that is not the newest may have gone with a vacuum, and the
  hint says so.
  deltalake takes a log entry of no bytes for a version that changed nothing, and gives fewer
  rows. So the sizes of the entries a version is made of are looked at as it is opened, in one
  listing (20 to 30 ms for 5,000), and an empty one is `TABLE_UNREADABLE`. One that a checkpoint
  took in is needed by `history` only.
  A log that names no version is what a killed first write leaves: the next write makes the
  table, and a contract it has is tested on the new rows alone.
  A log's file that can't be opened is told in the same way. Of an older version, `@N`, whose log
  entries are there, a damaged one is `TABLE_UNREADABLE`, and only one that is gone is
  `TABLE_VERSION_NOT_FOUND`.
- **`dataset.write`** (S1):
  - `merge` without `keys` is refused while planning with `INVALID_PARAMS`, and `keys` with
    another mode with `KEYS_NEED_MERGE`. How it merges is under "Settled when it was built
    (ticket 87)".
  - The value is a `pyarrow.Table` (or `RecordBatch`) from the top level, and may be a
    `pyarrow.RecordBatchReader` only from an operation running in the same runtime: a
    top-level value travels to the runtime as an Arrow file. Anything else is
    `VALUE_NOT_ARROW`; from the top level its hint says to pass a table, and to read a
    `RecordBatchReader` into one with `value=reader.read_all()`.
  - *(Ticket 83)* An operation that runs the write as its child may give the rows as `parquet`
    instead: a Parquet file in its own temp scope ("A file two calls share", under "Shared
    params and planning"). With a value too it is `INVALID_PARAMS`, as it is from a person.
  - *(Ticket 83)* **Memory.** Pieces of about 16 MiB go to deltalake, and the next waits while it
    holds three. Each write counts what it holds itself, on an Arrow memory pool of its own:
    the process's is every call's. A row group's rows are counted from the first 16 MiB of
    rows, never from the first batch: one wide row first would make a group of every few rows,
    and a Parquet file takes 32,767 groups.
  - *(Ticket 83)* **After the commit nothing fails the write.** When the artifact can't be
    registered the outcome is `partial`: the report has `table`, `version` and `rows` as ever,
    and the error's hint says not to write them again. An artifact another first write
    registered meanwhile is taken (`artifacts.ensure`, which registers, or gives the module's
    active one of the name): in a job too, where main registers after the job is over, so a
    pipeline may write one new table twice *(ticket 103)*.
  - A new table is one with no active `lake_table` artifact of exactly its name, in plan and
    runtime alike: `artifacts.find(type="lake_table", name=table, exact=True)`, because a
    plain `find` matches a part of a name and keeps the newest 100. Its artifact is a
    deferred `artifacts.ensure(type="lake_table", name=table)` without an id.
  - The value's level is its producer's: the internal `classification` param a calling
    operation sets (Task 18b), else `internal` for a top-level value. `check_classification`
    compares it with the lake's level in `plan()` (PR 6a review: `CLASSIFICATION_BLOCKED`
    comes before a runtime starts, a value is sent or an SQL fetch's query runs; explain
    refuses it as it refuses a merge without `keys`), and again in the runtime.
  - A value with no columns is `NO_COLUMNS` (INVALID_INPUT, hint "Pass a table with at
    least one column."), before Delta sees it *(PR 7a1 final review)*. *(Final fix:)* Delta
    takes `a` and `A` as one column, so names repeated exactly or ignoring case, among the
    columns or the fields of a struct (also one in a list, map or dictionary), are
    `DUPLICATE_COLUMNS` (INVALID_INPUT, naming each by its path, "id twice; s.a and s.A",
    hint "Rename or drop one of each pair, then write again."), the same for the dry run
    and the write.
  - `overwrite` replaces the columns too; an append whose columns differ is `SCHEMA_MISMATCH`,
    naming the columns, hint `--mode overwrite`. So is an append whose column does not fit the
    table's type (`columns.fits`), naming the column and both types. *(Final fix:)* A column
    of a type Delta has none for (`columns.held`: float16, time, duration, interval, a decimal
    of more than 38 digits, a union, also inside a list, map or struct) is
    `TYPE_NOT_IN_DELTA` (UNSUPPORTED). One refusal names every such column, "t is
    time64[us] and d is duration[us], which a lake table can't hold" *(part 5: an Excel
    sheet's time and duration were refused one retry at a time)*, with the hint "Cast them
    first: for a CSV, Excel, JSON or XML file, its `types` option (e.g. a time of day as
    `string`); for a Parquet file or a table you pass, cast the columns before you write
    them; or leave them out." (a Parquet file has no `types` option). An Excel duration read
    as `string` is Python's text for it (`1 day, 2:00:00`). It comes before an append's
    columns are compared and before deltalake sees a row (it refuses them with an error
    that names no column); a cast pyarrow has no kernel for is the same code. A dictionary's values are cast to their plain type before it
    is decoded (pyarrow has no `take` for a string view). A value that does not fit
    its column is `VALUE_DOES_NOT_FIT`, a null in a required column `NULL_IN_REQUIRED_COLUMN`,
    and a timestamp's part below the microsecond is cut with `TIMESTAMP_TRUNCATED`. See "A
    lossless append" under the final review's settlements. Each commit carries its run id
    (`toft.run_id`).
  - The report is `table`, `version`, `rows`, `mode`, `created` and `dry_run`, all history
    keys (with `table_id`, `contract_id` and `broken`, see "Which contract was checked"), plus
    `classification_override` when `allow_classification` let the rows in.
    `created` means the write registered a new `lake_table` artifact (no active one had the
    table's name), not that the folder was new. *(PR 6a review)* Changing a lake's alias
    (`storage mark --alias`) orphans its tables' artifacts, which are named `alias.table`:
    `dataset.tables` then shows the tables `registered: false`, the next write to one says
    `created: true` although the table already had versions, and the old names stay active
    (and offered by completion) until `dataset.doctor --repair` (Task 21b) renames or archives
    them. Its
    metrics are `rows` and `batches`. `version` is the one this write committed, also past
    another writer's commit: deltalake moves the `DeltaTable` it writes through to its own
    commit. A table's first write has none to pass and reads the version again.
  - `dry_run=True` finds the table, checks the classification, checks that Delta has a
    type for every column (`TYPE_NOT_IN_DELTA`) and that an append's columns fit the table's, then tries them on an empty copy of the table in the call's
    temp folder (so it is `SCHEMA_MISMATCH` exactly when the write would be). It casts every
    batch as the write would (so `VALUE_DOES_NOT_FIT`, `NULL_IN_REQUIRED_COLUMN` and
    `TIMESTAMP_TRUNCATED` come exactly when the write's would), counts the rows and reports
    the version a write would make. It asks a read path, writes nothing and defers nothing.
  - deltalake's messages can hold row values, so a failed write names the exception's type
    only: `VALUE_STREAM_FAILED` when the value's producer failed (a producer's own `HandlerError`
    passes through), `TABLE_NOT_WRITTEN` for deltalake's own failures (a `DeltaError`, an
    Arrow error, the file system's `OSError`, or the bare `Exception` deltalake 1.7 raises).
    Anything else is a bug: the
    Dispatcher's `UNEXPECTED_ERROR`, which names its type. A value that does not cast never
    reaches deltalake: the write's own cast refuses it first (`VALUE_DOES_NOT_FIT`).
    *(Ticket 87:)* the message says when the table refused it: a CHECK of its own, or
    `delta.appendOnly`. A data file a merge or a contract can't read is `TABLE_UNREADABLE`, and
    no hint advises replacing the table. A partition column of bytes is `BINARY_PARTITION`
    (`UNSUPPORTED`), for every mode: deltalake reads other bytes back.
    *(Final fix:)* deltalake makes a table's folder before it reads a row, so a first write
    that fails would leave an empty folder, which the doctor calls `STRAY_ENTRY`. The write
    notes whether the folder was there; on any failure it removes the folder only if this
    write made it, no Delta log is in it, and it is empty (`_remove_made`, as `write_lock`
    does). A folder that holds a file stays: it may be a concurrent first write's, so a
    large first write that fails after deltalake flushed part files leaves them.
- **Reads.** `dataset.fetch_*(table)` are the built fetch verbs; their report is the `table`
  and the `version` read, and `source_classification` gives them the lake's level.
  `dataset.show(table)` reports `table`, `lake`, `scope`, `version`, `rows`, `files`, `bytes`,
  `columns` (`name`, `type`), `level` and `artifact_id`, from the Delta log; it never reports
  a file's minimum and maximum values. `rows` is null when a file's rows are not in the log.
  It also says when, how and by which run the version was made (`at`, `operation`, `run_id`;
  `outside` when its commit names no run of toft's), its `version_id`, whether that write tested
  the contract the table has now (`contract.tested`, `broken`), what holds of such a test for a
  while only (`fresh_for_s`, by its strictest freshness rule; `others`, the tables that its
  relationship rules name), and a `mark` that is another once anything it reports is: the table,
  its note, its contract, its lake's scope or level, its artifact. So a page asks for it all again
  only then *(ticket 69)*.
  `dataset.history(table, limit=50)` reports `versions` (`version`, `at`, `operation`, `rows`
  written, `run_id`), newest first, never an operation's parameters, which can hold values.
- **In core and storage.** `FetchHandler.source_classification(params)` sets the level of what
  `fetch_one` and `fetch_all` return. An open cursor's batches carry no level (`BatchMessage`
  has no field for it): main gets it on the cursor's run when the cursor closes, and nothing
  in main reads a batch's level. `storage.show` and `storage.list` report `level`, the
  effective level, next to the scope's own `classification`.
- **`fetch_all(to=)`** plans the real `dataset.write` as its child, whose plan checks the
  target. (Task 18b made it write; it refused at run time until then.)

### Settled when it was built (Task 18b)

`tables`, `drop` and `restore`, `fetch_all(to=)`, completion and `@last`, the facade, and
explain in `inline_session`.

- **`dataset.tables(lake=None)`** (main, S0): one row per folder of a lake that holds a
  `_delta_log` (other folders and files are not tables), sorted by lake alias then table:
  `lake` (the alias), `table` (`alias.table`), `artifact_id` (its active `lake_table`
  artifact, exact name), `level` (the lake's effective level) and `registered` (false for a
  folder with no active artifact; its next write registers it). The artifacts are read with
  one `artifacts.find(type=lake_table, limit=10_000)`; when that list is cut at its limit, a
  table it missed is asked on its own, so a cut list never makes a table look unregistered.
  History keeps the params and the `tables` count, never the list. `lake=` takes an alias
  (`LAKE_NOT_FOUND` with the closest one). A lake whose folder is gone lists nothing, and is a
  warning, `LAKE_FOLDER_MISSING` as doctor has it *(ticket 69)*: it is no new lake.
- **`dataset.drop(table, dry_run=False)`** (main, S1): finds the table as a read does
  (`TABLE_NOT_FOUND`, `LAKE_NOT_FOUND`; `@N` is `TABLE_VERSION_INVALID`), then
  `storage.trash(scope, path=table, lake_table=True)` as the owner, then `artifacts.tag`
  with `trash-<trash_id>` (one word, 32 characters: within the 50 a tag may have) and
  `artifacts.set_status(archived)`. The tag ties the artifact to that drop: a later table of
  the same name, dropped too, has its own. The folder moves first: a busy table
  (`RESOURCE_BUSY`, Windows error 32) leaves the artifact as it was, and a failed tag or
  archive after a good move is an `ARTIFACT_MISSING` warning whose hint names the
  `artifacts tag` and `set_status` commands still to run. The report is `table`,
  `scope`, `bytes`, `artifact_id`, `dry_run`, and, for a real drop, `trash_id` and `restore`
  (`toft dataset restore <trash_id>`). `dry_run=True` reports what would go and changes
  nothing. The archived artifact is the run's artifact.
- **`dataset.restore(trash_id, allow_classification=None)`** (main, S1): the trash item must be
  a dropped table (an item `storage.trash_list` marks `lake_table`: a folder trashed from a
  lake): `TRASH_NOT_FOUND` with the
  closest dropped table's id, or `NOT_A_LAKE_TABLE` with the `storage restore` hint. Then
  `storage.restore` as the owner; its `RESTORE_CONFLICT` gets a hint a dataset user can follow
  (drop the new table of that name first), since a lake table takes no `--as` or `--to`; of
  `LAKE_NOT_FOUND` storage's own says it (restore the lake first, or give it its name again).
  The artifact: the one tagged
  `trash-<trash_id>` (`artifacts.find(type=lake_table, tags=[...], status=all)`), made active
  (`reactivated`) and untagged (a failed untag is `ARTIFACT_TAG_LEFT`); without one (the
  drop's tag failed, or the table had no artifact), an active one of that exact name
  (`active`), else `artifacts.register` (`registered`); a failure is `ARTIFACT_MISSING`
  (`artifact: missing`). Never the newest archived artifact of the name: after drop, write
  again and drop, that one is the later table's. The report is
  `trash_id`, `table`, `scope`, `artifact_id`, `artifact`, plus `classification_override`.
- **The archived artifact outlives an emptied trash.** `storage.gc` removes storage's own
  artifacts only, and `artifacts.remove` is the owner's: a dropped table's archived
  `lake_table` artifact stays until `dataset.doctor --repair` (Task 21b) removes the ones
  whose trash entry is gone.
- **`fetch_all(to=)` writes.** The plan refuses `max_rows` with `to` (`INVALID_PARAMS`: `to`
  writes every row; the module's `max_rows` caps returned tables only), plans the source, then
  `fetch_targets`. In the runtime the source becomes a `pyarrow.RecordBatchReader` (its first
  batch read for the schema, the rest as the write reads), passed as the value of the
  `dataset.write` child with `table`, `mode`, `keys`, `allow_classification` and
  `classification`. The call's report is the source's plus `written` (the write's report),
  its metrics the write's, its value none (from Python, `Session.run` returns the report), its
  classification the rows' level. A source that fails mid-stream fails the call with its own
  error, the source closed, and nothing is committed.
- **The rows' level reaches the write.** `dataset.write` has an internal `classification`
  param (a calling operation's only; top level is `INVALID_PARAMS`). The level must be in the
  child's grant, which matches every param exactly, so it has to be known while planning; the
  18a hook, `FetchHandler.source_classification(params)`, is asked only once rows are read. So
  `FetchHandler.planned_classification(params, ask)` (a classmethod, default None) gives it
  from main's answers, asked with `planner.ask` while planning and with the ticket's answers in
  the runtime: the same calls, so plan and run agree. The dataset plugin's `Rows` gives the
  lake's level from the calls `plan()` makes anyway. `fetch_all(table="conf.t",
  to="internal.t")` is `CLASSIFICATION_BLOCKED` unless `allow_classification`.
- **A refusal says what set the level** *(PR 6a review)*.
  `FetchHandler.classification_origin(params, ask)` (a classmethod, default None, asked as
  `planned_classification` is) names it in a few words; `fetch_all(to=)` passes it to the child as the internal `level_from`, and
  `dataset.write`'s `CLASSIFICATION_BLOCKED` hint starts "The rows are <level> because of
  <level_from>.". The SQL fetch names its strictest visible lake (the first by alias among
  the strictest), and its own report carries it as `strictest_lake`.
- **A level the plan never saw fails closed.** Once the first batch is read, `fetch_all(to=)`
  asks `source_classification`. A level stricter than the planned one (or any level, when
  none was planned) is `CLASSIFICATION_NOT_PLANNED` before the write is dispatched: the
  source is closed, nothing is written, and the call keeps the source's level. A planned
  level stricter than the source's is allowed: the rows are written at the planned level.
- **A source with no records writes nothing** *(PR 7a1 final review)*. Its first batch has
  no columns (a JSON `[]`, an empty JSON Lines file, XML whose records' parent is empty), and
  no table can take that: `fetch_all(to=)` dispatches no write, so the table is left as it
  was, and succeeds with `NO_RECORDS`, "<source> holds no records: nothing was written to
  <table>", adding "; an overwrite with no records leaves any earlier rows in place" when
  `mode` is overwrite (true whether the table exists or not, so nothing looks it up). Its
  hint is the source's own fix, `FetchHandler.no_records_fix(params)` *(ticket 31's
  review)*: the files plugin's "Nothing to do if the export was empty today; otherwise check
  the file and its records option.", a database's its query's, and by default "Nothing to do
  if the source was empty this time; otherwise check that the call reads what you meant (its
  params), and run it again.". `written` has a write's keys: `rows` 0, `version` None (none
  was made), `created` false. `FetchHandler.source_label(params)` (default "the source")
  names the source; the files plugin's names the file, or "every file <pattern> matches".
- **A child write's own `dry_run`** plans no deferred `artifacts.register` (it would never be
  applied), so a parent's explain lists none.
- **`@last` and completion.** A real write to an existing table lists its artifact on the run
  (`Outcome.artifacts`), so `@last` finds it through `artifacts.recent`; a new table's joins
  through the applied register. `table=` and `to=` complete as `lake_table` (the active
  artifacts' names); `lake=` completes the lake aliases (`storage.list(kind="lake")`) and
  offers no `@last`: an alias is no artifact's name (storage's `lake` artifact is named by its
  scope), so `@last` there is `NOT_AVAILABLE`. `restore`'s `trash_id` completes as
  `dropped_table`: the trash items restore takes (those `storage.trash_list` marks
  `lake_table`), never a file's or another scope's, and no `@last`.
- **The facade hook.** `ModuleSpec.facade` wraps the module's own group facade: the session
  calls it once with the generic facade. The dataset plugin's `DatasetFacade` (its `facade.py`)
  delegates every operation and adds `s.dataset["alias.table"]` (`@N` too), the value of
  `fetch_all(table=...)`. `toft.dataset` is the current session's (`toft.init()`), as every
  group is; there is no `toft.Datasets` class *(ticket 31, call: the group already is one)*.
- **The CLI cannot write a value.** `Handler.value_required` (a hint) makes main refuse a
  top-level call with no value right after its params parse, before planning and without a run
  (`VALUE_REQUIRED`); a child call is not refused, so `fetch_all(to=)` still plans its write
  before any row exists. `dataset.write`'s hint names `s.dataset.write(...)` and `toft
  dataset fetch-all ... --to alias.table`. The CLI never has a value, so it refuses such an
  operation itself (`OperationInfo.value_required`, the same error) before it prompts for a
  missing param or opens a session.
- **Explain in tests.** The explain handler and its report live in `toft.dispatch.explain`;
  the runtimes module's `runtimes.explain` adds the runtime part, and `inline_session`'s
  stand-in executor module has an `explain` of its own without it.

### Settled when it was built (Task 19)

SQL over lake tables: `dataset.fetch_*(sql=...)`, with the statement test in core.

- **Params.** The fetch verbs read `table=None` (positional, as before) or `sql=None`:
  exactly one, else `TABLE_OR_SQL` while planning (with neither, or both); a blank `sql` is
  `INVALID_PARAMS` while planning too. `show`, `history` and `write` keep `table` required.
- **One read path per active lake, no scratch database (A7).** The plan asks
  `storage.list(kind="lake")` once and a read `storage.path(scope)` for each lake that is not
  archived; the runtime asks the same (`refs.visible_lakes`). Nothing persists between
  calls: no scratch file, no session-wide connection.
- **One connection per call** (`types/duckdb/engine.py`), opened when the first rows are
  asked for and closed on every path (done, refused, failed, stopped early, a cursor closed).
  It runs `sandbox_statements(allowed=[], temp=<the call's temp folder>)` first, so its
  only files are its spill files in `<temp>/duckdb` (DuckDB allows its spill folder on its
  own; with the temp folder allowed, a query could list and read it), and no setting changes
  after them (`lock_configuration`). The runtime lists
  each lake's table folders and registers each table as a view `"<alias>"."<table>"`
  (identifiers quoted, a `"` doubled) over the table's latest Arrow dataset, made by
  deltalake (`types/delta`): DuckDB's own file system never touches a lake.
- **The statement test runs where the read runs,** on that connection
  (`toft.core.sql.single_select`): in main for a read from main, in the runtime for a
  job's step. (This changes what was built, where a refused statement cost a runtime
  start.)
- **Fail-closed classification (C6).** The result's level is the strictest of every active
  lake the query can see, even for `SELECT 1` and for a lake with no table: telling which
  tables a query reads would take a parse. It is known while planning from the lake list's
  `level`, so `planned_classification` and `source_classification` give the same level, and
  `fetch_all(sql=..., to=...)` carries it into its `dataset.write` child
  (`CLASSIFICATION_BLOCKED` into a laxer lake unless `allow_classification`). Results are
  over-classified, never under.
- **A table that cannot be read is skipped,** with a `TABLE_SKIPPED` warning naming the table
  and the error's code or type (never its message), so one broken table does not break every
  query; the skipped table is no view. The warning reaches the call through a new fetch hook,
  `FetchHandler.source_warnings()`, asked once the source is closed (as `source_report`), on
  every verb's result, a failed one's and a cursor's close.
- **Errors.** `sql_error` maps DuckDB's errors (see "`toft.core`"); a failure while the
  result streams comes through Arrow as an `OSError` carrying DuckDB's message, so it names
  DuckDB's kind when that is on the allowlist (`the query failed (Conversion Error)`), else
  `OSError`, and keeps nothing after it. A query that is wrong as it is written says the line, the
  word and a sentence *(ticket 121)*, as a refused statement of a database does (see "db"):
  `line 2: regin: there is no such column`, `NO_SUCH_COLUMN`. The place is DuckDB's own: with
  `errors_as_json`, which only the connection of a person's query sets, an error is data with the
  first byte and the length of what it is about (UTF-8, from 0). A query that is asked for as rows
  has none, so a refused one is asked once more behind `EXPLAIN`, which runs nothing, and the place
  is counted back. Some functions are DuckDB's macros (`list_max`), and a place can be one in the
  macro's own text: it counts only when the wrong name stands there, and with no name only when the
  query calls no macro. With no place (a name in `EXCLUDE` or `USING`) the word is said and no
  line. The rest of DuckDB's words is dropped: what no sentence is for says `DuckDB cannot run it as
  it is written (Binder Error)`, as `SQL_ERROR`. A step of a pipeline and an `sql` rule keep
  DuckDB's words, as before.
  An unknown table gets the
  closest view in the hint (`Did you mean "sales"."orders"?`), else the views it can read; an
  unknown function (an extension's, as `delta_scan`, or a misspelt one) gets a hint that the
  sandbox runs DuckDB's built-in functions only; an unknown column points to
  `toft dataset show`. A sandbox refusal is `SQL_SANDBOX_REFUSED`
  (PERMISSION); anything but one `SELECT` is `READ_ONLY_SQL`.
- **The report** is `versions`: each view's `alias.table` and the version it read. `read` is a short
  text of those the statement names, `sales.orders@2 (the newest then), sales.orders@1`: a level may
  have a thousand tables, and run history keeps short texts only. An open cursor has the report as
  well (`FetchHandler.reports_at_once`). The rows stream from DuckDB's Arrow reader in batches of the module's `fetch_size`; `max_rows`,
  `fetch_one` and a cursor work as for a table.
- **A result may show the call's temp path.** `current_setting('temp_directory')` and
  `duckdb_settings()` are ordinary SELECTs, so a query can return the call's spill folder
  as a value. That is the caller's own folder for one call, not a secret. The sandbox
  refuses listing or reading the call's temp folder; only DuckDB's spill folder inside it,
  which holds this query's own spill files, stays open to DuckDB.
- **DuckDB 2 or later.** The plugin's `run` extra and main's extra both need
  `duckdb>=2.0,<3`: DuckDB 1.1 has no `allowed_directories` setting, so every query would
  fail, and DuckDB 1 has no `to_arrow_reader`, the reader the engine streams from (DuckDB 2
  deprecates `fetch_arrow_reader` for it).

### Settled when it was built (Task 20a)

The expression language and the rule engine in `toft.core`.

- **`ExpressionError`** is a `HandlerError` (`INVALID_INPUT`, `EXPRESSION_INVALID`) and always
  has a hint: the allowed functions for an unknown one, the close names (else the available
  columns) for an unknown column. Its messages speak of "the expression". `parse(expr)` checks
  syntax only; column names are checked when it compiles.
- **One language (ticket 80, superseding `predicate_to_sql` and `parse_predicate`).** Their
  comparisons, `and`, `or` and `not` are folded into `to_sql`, and their syntax check into
  `parse`, so `expect` takes the whole language, `in` included. `parse` is what `expect`
  rules use when they load, and a rule that names a variable is refused then.
- **`compile_rule(rule, now, *, view, columns, views)`** returns a `Query(sql, binds, kind)` for
  all ten types: `rows` (the SQL selects violating rows), `count` (`row_count`) or `schema`
  (`columns`: no SQL). `view` is a view name, quoted by the compiler.
- **`statement(con, place, rule, now, *, rows, others, views)`** returns the same query as a person can
  run it: the values in its text, the tables by the names given *(ticket 124; see "The Lakes screen")*.
- **`evaluate(con, view, rules, now, *, sample, views, unable=None)`** returns `Verdict`s (`rule`, `type`,
  `name`, `level`, `passed`, `violations`, `sample`; `to_dict()`), and an optional `detail`
  (left out of `to_dict()` when empty): a failed `row_count` counts as 1
  violation with `detail` such as `3 rows, min 5`. `sample=0` still counts.
  A rule that cannot run is a `RuleNotRun`: the error, with the rule's `place` and what may
  be said of it without repeating the rule (`safe`, `safe_hint`); `unable` makes a verdict of
  it instead. `rule_is_wrong` is False for a query that was cut short (an interrupt, no memory
  left), which refuses a write at either level *(ticket 34's review)*.
  An error about the SQL text or schema is `INVALID_RULES` naming the rule; a sandbox refusal is
  `SQL_SANDBOX_REFUSED`; any other driver error names its type only. Samples pass through
  `json_safe` (Decimal as text, dates as ISO text, bytes as hex).
- **`parse_rules_toml(text, *, source)`** reads `[[rules]]`; a TOML error names `source`
  (a display name, never a host path) and the line. TOML dates become ISO text.
  `load_rules(rules)` only validates (no I/O); a `relationship`'s `to` may not name a version.
- **Ages take seconds** (`90s`), so an old `max_age = "90s"` still loads.
- **Core imports only `toft.core.*`.** `scripts/architecture.py` refuses any other toft
  import in a file under `src/toft/core/`, and `toft.dispatch` and `toft.contracts` import
  only the core packages (see "Import boundary").

### Settled when it was built (Task 20b)

`dataset.stats`, `dataset.check` and `dataset.read_rules`.

- **Where it lives.** `quality.py` holds the two handlers and the verdict-to-outcome rules;
  `types/duckdb/engine.py` gains `profile` (now `stats`) and `check`, which open one sandboxed DuckDB
  connection per call, register the table as view `data` and each relationship target as
  `__to_N`, and close it on every path.
- **A failed check is returned, not raised.** An error-level rule that fails gives
  `Outcome(status=FAILED, report, errors=(RULE_FAILED,))`: the Dispatcher drops the report of a
  raised error, and the verdicts are the point. `RULE_FAILED` (`CONFLICT`) names the rules
  by place and kind, with violation counts, as `CONTRACT_FAILED` does *(ticket 34's review)*:
  a rule's name may hold a value, so no message repeats it and run history keeps `<1 value>`
  for it, as for its bounds. Names and sample rows are in `report["verdicts"]`. A
  failed `warn`-level rule is a `RULE_WARNING` and the call succeeds. The CLI prints a failed
  call's report (stdout) beside its errors (stderr) and exits 1; `s.dataset.check(...)` raises
  `OperationError` whose `.result.report["verdicts"]` holds them.
- **Rules.** Neither `rules` nor the file pair checks the table's contract (Task 21a), and is
  `RULES_REQUIRED` only when it has none; both is `INVALID_PARAMS`; one of `rules_scope`/`rules_file` is
  `INVALID_PARAMS` naming the other. Inline rules are validated while planning, so a bad rule
  starts no runtime. A relationship's `to` with `@N` is refused by `load_rules`
  (`INVALID_RULES`, naming the rule) before the target is looked up.
- **Classification** of a check is the strictest of the table's lake and its relationship
  targets' lakes. A `sql` rule sees the table as view `data`, plus the
  views of the relationship targets the same check reads (`__to_N`: it shares their
  connection, and splitting it would reorder or repeat work); every target's level counts in
  the result's classification. It never sees other lake tables. Profile's is the table's lake.
  Metrics: `rules`, `failed` (error-level), `warned` (warn-level).
- **Facade.** The dataset facade returns `columns` and `verdicts` as `Rows` with no import of
  `toft.api`, which a plugin may not have: they are tables the operations declare
  (`Handler.tables`). `table` and `version` stay on `rows.result.report`. A module's face that
  makes records with no operation has them shown so by `Facade.as_rows(records, columns)`.

### Settled when it was built (Task 20c)

`dataset.reconcile`, ported from the old `datasets/reconcile.py` (#34) without its publishing.

- **Where it lives.** The handler is in `quality.py` beside `Profile` and `Check`; the SQL is
  `types/duckdb/reconcile.py` (the light part never imports duckdb) and `engine.reconcile`
  registers the two sides and calls it. The result is a report, not a published dataset.
- **The four fixes.** The sides are views `__left` and `__right`, so one table at two versions
  works; the temp tables are `__toft_cl`, `__toft_cr` (and `__toft_cm`, `__toft_cg` for
  the mismatches and groups), so no table or column of a user's clashes; a `float_tolerance`
  that is not finite or is negative is `INVALID_PARAMS` while planning, so the SQL never sees
  `inf` or `nan`; and `TABLES_DIFFER` replaces `RECONCILE_DIFFERENCES`.
- **A difference is returned, not raised.** `Outcome(status=FAILED, report,
  errors=(TABLES_DIFFER,))` (category `CONFLICT`), like a failed check, so the report
  survives; from Python it is an `OperationError` whose `.result.report` holds it. The message
  counts value, key-only and group differences and the duplicate keys of each side, numbers
  only. Duplicate keys count as a difference; they are reported, then left out of the rest of
  the comparison.
- **The report.** `left`, `left_version`, `right`, `right_version`, `matched`, `summary`
  (exact counts), `duplicate_keys` (`left`, `right`), `mismatches` (`key` as column to value,
  `column`, `left_value`, `right_value`; a key one side lacks has column `<row>`) and `groups`
  (`measure`, `group`, `left_value`, `right_value`, `difference`). Each list is capped at
  `sample_rows` (the counts are not) and passes through `core.rules.json_safe`. The metrics are
  the summary's integers. `mismatches` and `groups` are declared tables (`Handler.tables`), so
  a facade gives them as typed `Rows`; `key` and `group` are declared `dict`, compact JSON text
  in Arrow.
- **Errors.** `keys` must not be empty, and `group_by` and `measures` go together
  (`INVALID_PARAMS`); a key, group or measure column missing from either table is
  `UNKNOWN_COLUMNS` with did-you-mean over the columns both have; a measure must be an integer
  or decimal column. A DuckDB failure while comparing keeps only its type (`sql_error`), as it
  can hold values; its hint says a value did not fit (a ConversionException or
  OutOfRangeException: a decimal too wide for the common scale, an overflowing sum) or the
  data could not be read (anything else: no memory or disk left). A data file that can't be
  read is `TABLE_UNREADABLE`, naming its table (ticket 109).
- **`exclude`.** It skips a column's value comparison only. Excluding a key, group or measure
  column is accepted: a key still matches rows, and a group or measure column still builds the
  group sums (nothing refuses it, as a key such as a load id may be excluded by design in the
  row hash). A name that is not a column of both tables is ignored, with an
  `EXCLUDE_NOT_FOUND` warning that names it and suggests a close column; `summary` lists only
  the columns it skipped.
- **A group only one side has** is reported whatever its sum (even an all-NULL one).
- **A failed comparison** keeps no value, and its hint names `exclude`: a decimal too wide for
  `DECIMAL(38, s)` at the wider scale is `SQL_ERROR` with the error's type only, and a sum that
  overflows is `NUMBER_OVERFLOW` *(ticket 88)*.
- **Classification** is the strictest of the two tables' lakes.
- **Params** take lists from Python (`keys=["id"]`); the CLI repeats the flag.

### Settled when it was built (Task 21a)

Notes and contracts, and the contract every write checks. `dataset.doctor` came next (Task
21b). *Ticket 34 ported both; where toft differs, the text below says what toft does.*

- **Where it lives.** `catalog.py` holds `DatasetCatalog` (one table, `entries(lake_id,
  folder, note, rules_json, updated_at, trash_id)`, primary key `(lake_id, folder)`);
  `contracts.py` holds `annotate`, `contract` and `contract_rules`, all in main;
  `rulesets.py` holds what a contract and a `check` share (rules inline or from a file,
  their targets, how a message names them); `handlers.py`'s `Write` checks the contract;
  `locking.py` holds the table's locks; `types/delta/tables.py` gains `staged`,
  `fit_for_write` and `count`; `types/duckdb/engine.py` gains `contract`, which
  runs on `connected(spill)`, the one sandboxed connection every DuckDB of the plugin is.
- **The key** is the lake's scope id (`refs.Located.lake_id`, from `storage.list`) and the
  table's folder name. An alias change or a scope rename keeps a table's entry. A
  relationship rule's `to` stays an `alias.table` the user wrote, and `rules_json` keeps the
  scope id of its lake beside the rules (`{"rules": [...], "lakes": {to: id}}`,
  `rulesets.contract_targets`) *(ticket 34's review)*; a target not found while
  planning a write, or a check of the contract, keeps its code (`LAKE_NOT_FOUND`,
  `TABLE_NOT_FOUND`) and says which rule of which contract to update.
- **A note** is stripped; an empty one clears it; more than 4000 characters, or a lone
  surrogate, is `INVALID_PARAMS`. An entry with neither a note nor rules is deleted. A note,
  or a text in a contract's rule, that holds a credential beyond doubt
  (`toft.core.redact.holds_unmistakable_credential`) is `SECRET_IN_TEXT`, naming the rule by
  its place and kind: both are kept and shown as given *(ticket 34)*.
- **Drop and restore** (ruling C4). `drop` marks the entry after the trash. The table is in
  the trash by then, which is the drop, so a mark that fails is an `ENTRY_NOT_MARKED` warning,
  not an error, and the drop's report (its `trash_id`, `restore`) stays; the entry stays live
  (fail-closed: a new table of the name is checked against it), and the doctor finds it.
  `restore` unmarks it, then runs `storage.restore`, then marks it again when that refused
  (`RESTORE_CONFLICT`). Both hold the table's change lock from first to last, so no new table
  of the name comes between the trash and the mark, and no write finds a table and not yet
  its contract *(ticket 34)*. A restore changes no row, so it runs no check.
- **The order of a checked write.** The write's own lock and the contract; the rows staged
  once, cast to the table's types (staging reads only the producer, so a slow source keeps no
  other write waiting); the table's write lock (neither lock for a dry run); the schema check
  (`SCHEMA_MISMATCH` comes before the contract), the contract, then the write. Every handle (the DuckDB connection, each Parquet reader) is closed and the
  staged file removed before the call's temp folder goes.
- **The view by mode.** Append: the current version's Arrow dataset `UNION ALL BY NAME` the
  new rows; overwrite, or a new table: the new rows. The two views it is made of have a name
  no rule can know (an id in it), so a `sql` rule reads what a check of the contract gives it:
  `data` and the targets *(ticket 34's review)*. Relationship targets are views `__to_N`
  at their current version and are planned (`TABLE_NOT_FOUND` before a runtime starts).
- **The locks** are a `toft.core.locks.LockFolder` in the lake, `toft.locks/<table>/`: the
  change lock `change.lock`, a `use-<runs>.lock` for each write under way (named by the run
  that started it, then the write's own), `write.lock`, and the contract's stamp. In the
  lake, as a worker reaches the lake and never the tenant's temp folder; beside the table and
  not in it, so a drop holds them while the table's folder moves (Windows moves no folder
  with an open file in it), and a refused first write leaves no folder. No table's name holds
  a dot, so none is taken for one. The folder stays when its table is dropped *(ticket 34's
  review; a `_toft_write.lock` in the table's folder before)*.
- **A link is no table** *(ticket 34)*. A link or junction in a lake (`TABLE_IS_LINK`, or
  `PATH_OUTSIDE_SCOPE` when it leads out) is refused by every operation that names a table,
  left out of `tables` and of the SQL views with a `TABLE_SKIPPED` warning, and a finding of
  the doctor: through one, a write would change another table and never see its contract.
- **`CONTRACT_FAILED`** is returned with `report = {table, version (the table's, unchanged),
  verdicts, dry_run, mode}`. Its message is `<n> contract rule(s) failed on <table>: rule 2
  (unique): 3 violations; ...`: each rule by its place and kind, with a count. Run history
  keeps messages, and a rule's name, bound or list may hold a value, so none is repeated
  *(ticket 34; debox named the rule's label)*. The verdicts, with names and samples, are in
  the report, which history does not keep. Its hint says how to read the verdicts and how
  to check the table with other rules. *(Final review:)* `fetch_all(to=)` dispatches its
  write with `check=False` and returns the write's outcome as its own: the source's report
  with `written` (the write's report, verdicts included), the write's errors and warnings,
  its status and its classification, which is the strictest of the source's and the
  write's.
- **Classification** of a checked write's outcome is the strictest of the lake's level, the
  rows' level and each relationship target's: the verdicts' samples hold all three.
- **Metrics** of a checked write add `rules`, `failed` and `warned` to `rows` and `batches`;
  the report adds `verdicts`. A write with no contract keeps its old report and metrics.
- **A dry-run parent's child write** (ruling C7). A top-level call's planner is a dry run
  exactly when the call is, and a child's planner keeps its parent's (`call_dry_run`). So
  `Write.plan` refuses `planner.call_dry_run and not params.dry_run` with
  `DRY_RUN_CHILD_WRITES` before a runtime starts; a top-level write and its explain are never
  refused, and explaining such a parent refuses as running it would.
- **Settled in the final review.**
  - *The schema first.* A checked write compares the value's schema with the table's
    (`SCHEMA_MISMATCH`) before it stages any row, for a Table and a reader alike, so a reader
    of other columns is refused unread and waits for no lock. Under the lock it checks again
    only when the table changed meanwhile, or staging changed the rows' types
    (`tables.unchanged`) *(PR 7a1 final fix)*.
  - *A rule that cannot run.* An error the engine raises while it evaluates a contract's
    rule (the column is gone, a type does not fit) says it is the table's contract's:
    `rule 1 (not_null) of <table>'s contract cannot run on the table`, without the engine's
    words when they repeat the rule, and the hint says how to set the contract
    again and how to try rules with `check --rules`. A `warn` rule that cannot run is a
    `CONTRACT_WARNING` (in a check of the contract, a `RULE_WARNING`) that names it the same
    way. A `check` with rules given keeps the engine's message, and refuses at either level.
  - *A table that goes during its write.* A drop waits for the write (`TABLE_BUSY`), so only
    one that ends before the write holds the table comes in between: the write looks whether
    the table is there before and after it takes its lock, and one that went is `TABLE_GONE`.
    So is a table removed by hand while its checked write ran: a write would make a new
    table, without what the contract tested. A folder removed by hand before a write begins
    keeps its live entry, and the new table its contract. A lock file that cannot be made or
    opened is `TABLE_LOCK_FAILED`. A dry-run drop takes no lock.
  - *A contract that cannot be read.* `DatasetCatalog` reads stored rules once, in `_read`:
    rules that are not JSON, JSON `null`, or rules `core.rules.load_rules` refuses are
    unreadable. `entry()` (the write's and `check`'s lookup) raises `CONTRACT_UNREADABLE`
    (`CONFLICT`) with a hint to set the contract again or clear it, never the stored text, so
    a write stays fail-closed; `show` shows `contract: {unreadable: true}` with a
    `CONTRACT_UNREADABLE` warning.
  - *A replaced dropped entry.* `DROPPED_ENTRY_REPLACED` names `toft dataset restore
    <trash_id>` only while `storage.trash_list` still lists that trash item; once it is gone
    the warning says the old table cannot come back and that nothing is to be done.

### Settled when it was built (Task 21b)

The dataset doctor and `inspect_tables` (ruling A8b: `toft doctor` stays cheap and offline).

- **Where it lives.** `doctor/` holds `dataset.doctor` (main, S0) and
  `dataset.inspect_tables` (hidden, runtime, S0) in `operations.py`, what they read of the
  lakes and the trash in `lakes.py`, the findings in `folders.py`, `catalog.py` and
  `artifacts.py`, and the repairs in `repair.py`; `types/delta/tables.unopened` opens a table.
  `toft.core.paths` holds `LAKE_TOML` and `OS_LITTER`, which storage and dataset share.
- **Offline by default.** The doctor makes every check that needs no driver in main. Only
  `deep=True` child-dispatches `inspect_tables` per lake that has tables; without it the report's
  `not_opened` counts them and a note (`report["notes"]`, which `toft doctor` shows and does
  not count as a finding) names `toft dataset doctor --deep`. Only an inspect
  that never ran its worker ends the deep pass *(fix round 1)*: its result names no runtime
  (planning, creating or installing it failed: the runtimes executor adds `runtime` to a
  result only once the runtime is ready) or it failed with `SPAWN_FAILED`,
  `RUNTIME_NOT_BUILT` or `PATH_TOO_LONG` (no worker could start in it). The lakes left are
  then one `INSPECT_SKIPPED` warning with that call's code and hint. Any other failure (a
  worker that crashed, a lake folder `inspect_tables` cannot list) is that lake's
  `INSPECT_FAILED`, by code or type only, and the next lake is still opened.
- **The checks.** A lake's folder: `STRAY_ENTRY`, `BAD_TABLE_NAME` (`refs.is_table_name`),
  each naming the path quoted (`!r`: a name is whatever its maker typed), 20 of each a lake
  and then a count *(ticket 34)*. A link or a junction is a `STRAY_ENTRY` that says so;
  `lake.toml`, `OS_LITTER` and `toft.locks` are known. A folder with a Delta log is a table;
  what is in a folder is never listed. `LOCKS_BLOCKED`: what stands in `toft.locks` where a
  table's locks go and can be none (a file for a folder; a folder, a link or a read-only file
  for a lock), as every write of the table is then `TABLE_LOCK_FAILED`; never repaired.
  `LAKE_FOLDER_MISSING`: the
  lake's folder is gone (never repaired; the hint says put it back or trash the lake), and
  while it is, every finding of that lake is listed without its repair: a folder moved away
  may come back with its tables. *(Final review:)* `LAKE_UNREADABLE`: listing the lake's
  folder, a folder in it or what is in it raised `OSError` (named by type only), or a link
  stands in the folder's place; the doctor holds that lake's repairs the same way and goes
  on with the lake's other entries *(ticket 34)* and the other lakes. What stands at a
  table's place and cannot be read is never taken for a table that is gone: its entry is no
  `CONTRACT_ORPHAN`, and its artifact is not repaired. Every
  lake's folder is checked, also in a narrowed run, so a held lake is known. The catalog
  (`DatasetCatalog.entries`, one SELECT; a row whose rules are not JSON is listed with no
  entry): `CONTRACT_ORPHAN` (a live entry
  whose lake or folder is gone), `ENTRY_TRASH_GONE` (a marked entry whose trash id
  `storage.trash_list` no longer lists), `CONTRACT_TARGET_GONE` (`contract_targets`, the
  write's own lookup, refuses a target: its message and hint for a `NOT_FOUND`, so a gone
  table counts as well as a gone alias, and the code alone for one that is there and can't
  be read), `CONTRACT_UNREADABLE` (rules that are not JSON, JSON `null`, or
  that `core.rules.load_rules` refuses: by code or
  type only, never repaired, and the other checks still run; `set_rules` replaces damaged
  rules, so setting the contract again or clearing it puts it right, while `entry()` raises
  `CONTRACT_UNREADABLE` with the same hint, so a write stays fail-closed), and
  `CONTRACT_RULE_CONSTANT` (an `expect` rule that is the same for each row, from before a new one
  was refused: never repaired) *(2026-12-25)*. The artifacts
  (`artifacts.find` per status, `manage.FIND_LIMIT`, newest change first; `DOCTOR_LIST_CUT`
  at the limit): `ARTIFACT_TRASH_GONE` (archived,
  tagged `trash-<id>`, none of its trash items left), `ARTIFACT_STILL_ARCHIVED` (the same, but its
  table is there and has no active one: a restore was cut short, and the repair makes it active, which
  keeps its tags, description and links) *(2026-12-29, ticket 99)*, `ALIAS_ORPHAN` and
  `ALIAS_ORPHAN_AMBIGUOUS`.
- **A lake in the trash** *(final review; ticket 34; a note since 2026-12-28, ticket 99)*. A finding
  whose lake is not among the active lakes looks for the lake's scope id in `storage.trash_list`
  (its rows carry `scope_id`). One it does not find is a lake gone for good: the hint says so and the
  repair removes or archives. One it finds is a lake in the trash, whose restore brings its tables
  back to their notes, contracts and artifacts. All that a repair would change of such a lake
  (`CONTRACT_ORPHAN`, `ENTRY_TRASH_GONE`, `ALIAS_ORPHAN`, `ARTIFACT_TRASH_GONE`) is one note,
  `LAKE_IN_TRASH`: the lake's name and scope id, how many tables' notes or contracts and how many
  artifacts wait for it, and the command that brings it back (`toft storage restore <trash_id>`). Two
  lakes of one name are two notes; one that nothing waits for has none; `--lake` for another lake
  says nothing of it. No repair is given any of it. Once the trash is emptied, each is a finding again,
  with its repair.
  - *What it was, and why it changed.* Until ticket 99 each was a finding without its repair, whose
    hint said to restore the lake or to wait until the trash is emptied. So `toft doctor` exited 5 for
    as long as the trash kept `sales` (7 days), with several findings and nothing for the owner to do.
    Exit code 5 says that there is something to do, so what waits is a note, as a run that has gone on
    for over a day is.
  - *What stays a finding* is what has something to do that isn't about the trash:
    `CONTRACT_TARGET_GONE` of a live table whose contract names a table of the lake (every write to it
    is refused until the lake is back or the contract is set again). `CONTRACT_UNREADABLE` and
    `CONTRACT_RULE_CONSTANT` are looked for in active lakes only, as `toft dataset contract` reaches no
    table in the trash: such a contract is one of those the note counts, and a finding once the lake is
    back.
  (debox asked `artifacts.get` for the scope's artifact, which toft keeps, archived, after the trash
  is emptied.)
- **An artifact's lake.** `artifacts.register` takes `tags`, and a write's or a restore's
  register tags the artifact `lake-<scope id>` in the same call. A `lake-` or `trash-` tag is
  toft's only when an id follows the dash (`toft.core.ids.is_id`: trash ids and scope ids
  are `new_id()` values), so a user's `trash-later` is never taken for a drop's. An
  `ALIAS_ORPHAN`'s lake is
  its tag's; an older artifact with none falls back to the lakes that hold a table of its
  folder name, and two such lakes is `ALIAS_ORPHAN_AMBIGUOUS`, never repaired. It is renamed
  only to a table that is there: when its lake no longer holds the table, or the lake is
  gone for good, the repair archives it (its hint says the lake is gone for good; a lake in
  the trash keeps it, as above). Of two orphans that would take one new name, the
  newest takes it and the other is archived; a name that has an active artifact already
  archives the orphan.
- **Repair.** `repair=False` lists; each finding's hint says what the repair would do.
  `repair=True` (`TENANT_ARCHIVED` on an archived tenant) removes orphaned and trash-gone
  entries (`DatasetCatalog.remove`, only if the row is still as it was read, and, for an
  orphan, if there is still no table, with the table's change lock held), removes
  trash-gone artifacts and renames or archives alias orphans, through the artifacts
  operations as their owner. A trash-gone entry is removed even when a table of its name is
  there *(fix round 1 ruling, reversing the scope's unmark)*: after a purge that is a new
  table, which must not get the old note and contract; a restore whose catalog commit failed
  sets them again by hand, as the hint says. The report's `repaired` lists `{code, what, done}`; a repair that fails is a
  `REPAIR_FAILED` warning with its code only. Folders and contracts are never repaired.
- **Report and history.** `{lakes: [{lake, scope, tables, opened, issues}], repaired,
  not_opened, notes?}`; findings are warnings; metrics `lakes`, `tables`, `issues` (and
  `repaired`). The doctor keeps no history keys (its report names tables);
  `inspect_tables` keeps `lake`, `tables`, `opened`. `BAD_TABLE` has the message
  and the hint of a read of the table (`TABLE_UNREADABLE`, or `TABLE_NOT_FOUND` for a log with no
  version), never deltalake's (it can hold paths and values); each data file is looked for, and
  none opened.
- **A narrowed run.** `lake=ALIAS` (`LAKE_NOT_FOUND` with did-you-mean otherwise) checks that
  lake's folder and keeps the catalog and artifact findings of its scope id; a finding of a
  lake that is gone shows only in a run of every lake.

## Files and fetchers

### files (`toft-files`)

Ported from `git show dc3289409f21:src/debox/modules/files/`.
- **Config.** `FilesConfig(FetchConfig)` with `max_unpack_bytes=10 * 2**30` and
  `max_shared_strings_bytes=512 * 2**20`, the files module's own guards. Both came with
  Excel's size checks (Task 23b's fix round, amending A7, which had left `max_unpack_bytes`
  to unpacking); unpacking uses `max_unpack_bytes` too. `storage.copy_in`'s cap is
  `StorageConfig.max_copy_bytes` (renamed from `max_unpack_bytes` in Task 22), so the two never
  share a name.
- **In a runtime:** `fetch_*(+FileSource)`. Internal or outside file → Arrow.
  - Formats: CSV, JSON, JSON Lines and Parquet (pyarrow); `.xlsx` and `.xlsm` with
    `files[excel]`; XML with `files[xml]` (see "Settled when it was built (Task 23b)").
    JSON, JSON Lines and Parquet are main's old `file.ingest` readers; the old CSV reader was
    DuckDB, which files may not import, so CSV is rewritten on
    `pyarrow.csv` with the old reader's guarantees (see "Settled when it was built (Task
    23a)").
  - It plans the read path as `FileSource` says. Inside a shortcut, the file is in the call's
    own temp scope, which the ticket already holds.
  - Why a runtime, even for CSV *(call)*: one route for every format (Excel and XML read
    through their features' packages), and a shortcut runs it as a child in the runtime it is
    already in. A notebook reading a CSV pays for a worker start; measure it along with the
    warm-worker question (see "Left to the builder").
- **In main:**
  - `show(scope, dir, name)` (S0): kind, size, level, members, and a preview for text, CSV,
    JSON and Parquet (pyarrow is in main). It was `inspect`. See "Settled when it was built
    (Task 24a)".
  - `write(value, format="parquet", csv={}, parquet={}, json={}, xml={}, excel={},
    +FileTarget)` (S1): Arrow → a file.
    It replaced `storage.write_parquet` *(call: storage only manages files)*. pyarrow is in
    main, so a notebook's table never travels to a runtime to be saved. Formats *(owner)*:
    Parquet and CSV (pyarrow), JSON, JSON Lines *(call)* and XML (the standard library), and
    Excel (openpyxl, which main installs: ADR 0006). JSON is written from record batches with
    the standard library *(owner: DuckDB may be imported only by dataset and pipeline)*.
  - `pack(scope, dir, names, allow_classification=None, +FileTarget)` (S1): a zip of files,
    folders and patterns in `dir`. `to_name` is the archive's name, ending in `.zip`. See
    "Settled when it was built (Task 24b)".
  - `unpack(scope, dir, name, to_scope, to_dir="", if_exists="fail", dry_run=False,
    allow_classification=None)` (S1): `FileTarget` without `to_name`, because members keep
    their names. A zip or tar; every hostile case (a path out of its folder, a link, a bomb,
    a lying header, a name Windows refuses, two names one file where case does not matter)
    fails before the first write, the members are written through one
    `storage.write_files`, and lakes are refused. See "Settled when it was built (Task 24b)".
- **Large files.** `storage.write_file` accepts a staged file as well as bytes, so large files
  are never held in memory.

#### Settled when it was built (Task 23a)

`files.fetch_one`, `fetch_many` and `fetch_all` over `SourceParams(FileSource)`, which adds
`classification`, a level only a calling operation sets. CSV, JSON, JSON Lines and Parquet;
Excel and XML came with Task 23b (below).

- **Where.** `storage.path`'s read answer says `scope` (the scope holding the path), its
  `kind`, its `scope_level`, and `level`, the level of what is under the path. No scope nests
  in another (`SCOPE_NESTED`), so `level` equals `scope_level`; both are kept, for a reader to
  rate its rows by the one it means. A file's rows take that level, an outside file's are
  `internal`, and a level the caller passes (`classification`) is kept when stricter, so a
  shortcut reading its own download in its temp scope keeps its source's level. The origin
  passed to a `to=` write is `scope:<scope>`, `outside`, or a shortcut's own words
  (`profile erp`). A lake's files are refused
  in the plan (`LAKE_FILES_REFUSED`), and a missing file is `FILE_NOT_FOUND` with up to three
  close names and the `toft storage search` that lists the folder.
- **Patterns.** `name` with `*`, `?` or `[` is one folder's regular files, matched with
  `fnmatch` (case follows the platform), sorted by code point; dotfiles, `*.part`, folders and
  links are left out (`LINKS_SKIPPED` counts links). A file that has exactly that name wins
  (`Invoice [2026-01].csv`), in fetch, show, unpack and pack alike: the read asks for the
  folder (main and the runtime ask the same), then looks for the file in it. Storage gated
  the folder only, so the file wins only when it is a regular file, as a pattern reads: a
  link with that name is never followed (show and unpack say it is a link). A `[` name that
  finds nothing says `[` starts a pattern and `[[]` matches a literal `[`; a close name is
  never the name given. The plan lists them, so explain fails as
  the run would. The format is `format`, the pattern's extension or the files' own
  (`FORMAT_MIXED`, `FORMAT_REQUIRED`; the CLI asks for the format in a terminal and runs the
  call again). The files must share their column names (order may differ: each is put in the
  first file's order), else `SCHEMA_MISMATCH` names the file and the columns. A pattern's
  level is the level of the scope holding its folder: it reads that folder's files only.
- **Outside.** The Dispatcher binds `outside` before the call is planned, explain too
  (`runtimes.explain` binds it as a call does), and refuses there another tenant's folder
  (`OTHER_TENANT_PATH`) and anywhere else in `TOFT_HOME` (`INSIDE_TOFT_HOME`: this tenant's
  scopes, read by scope and name, and toft's own state). Where a path lies comes from
  `toft.core.paths.locate` and `refuse_other_tenant`, which `copy_in` asks too, with one
  `OTHER_TENANT_PATH` text. Then files' outside validation (`files.validate_outside`, which
  `planner.stage` runs too, and the read runs before it looks at the format) refuses a folder
  (`OUTSIDE_NOT_A_FILE`) and a missing file (`FILE_NOT_FOUND`; one written like `SCOPE:PATH`
  is told to use `scope=` and `name=`), explain and dry run included. A run hands `copy_in`
  the absolute path, so `outside=` can never be read as `copy_in`'s `SCOPE:PATH` (a side door
  into a lake's Parquet). The runtime reads `files.staged_file(request, outside)` (the copy
  `copy_in` made); a missing copy is `STAGED_FILE_MISSING`. Every outside read warns `READ_FROM_OUTSIDE` with the hint to copy the
  file in once. A file whose format nothing says is `FORMAT_REQUIRED`, in a scope or outside,
  and the CLI asks for it as for a pattern.
- **CSV.** Every column is read as text (`pyarrow.csv`, rows numbered in order), then cast by
  a plan made from every value of every file read: a leading zero keeps numbers text; whole
  numbers are `int64` (`decimal128(38, 0)` past it); numbers with a point
  `decimal128(38, widest scale)`; what no exact type holds (39 digits or more, an exponent,
  NaN, infinity) stays text with `CSV_KEPT_AS_TEXT`, never a double; `true/false`, `t/f`,
  `yes/no` are bool; ISO dates, timestamps (UTC when every value has an offset; mixed stays
  text) and times are typed only when every value is a real one. `types` sets a column's type
  instead. The bytes are decoded strictly first (`ENCODING_MISMATCH` with the byte's offset
  and `cp1252` or `latin-1` when the whole file decodes as it). That pass also follows the
  quotes as pyarrow does (a quote opens a value only at its start, `""` is a quote inside one,
  the next quote closes it), one regex per stretch of whole values, and a quote still open at
  the end is `CSV_UNTERMINATED_QUOTE` naming the row it opened on (the last row pyarrow
  reads), rather than one value holding the rest of the file. `CSV_EMPTY`, `CSV_BAD_ROW`,
  `CSV_CAST_FAILED` name the file, the column and the row, never a value. Duplicate or empty
  header names become `a_2`, `column_3` (`COLUMNS_RENAMED`). Day-first dates (`02/01/2026`),
  which DuckDB guessed, stay text: the order cannot be told from the values.
- **JSON.** The old reader, with `types` setting single columns (an unknown one is
  `COLUMN_NOT_FOUND`) rather than the whole schema, `JSON_TYPE_WIDENED` naming the column in
  its message (one code), `NaN` and `Infinity` kept as text, half a character read as U+FFFD
  with `JSON_BROKEN_TEXT`, and no message quoting a value.
  Text is cast only into a column `types` sets: in a column the sample made a number or a
  bool it is `SCHEMA_DRIFT` naming its record, so `"0012"` never becomes 12. Decimals are
  `decimal128(38, widest scale)`, as CSV's *(PR 7a1 final review: a precision from the
  day's values made each day's file a new type, so a recurring `to=` load broke)*, and
  quantized at their column's scale; a value that does not fit is `SCHEMA_DRIFT`. So is every
  value after the sample that the column's type would change, and a key it has not, at any
  depth *(ticket 74's review: pyarrow alone read 10.75 into an int64 column as 10, and left a
  struct's new key out)*; a later number in a text column is its text, with
  `JSON_TYPE_WIDENED`. A pattern's columns are the keys of its first file with records; a later
  file with another key, or without one in any record, is `SCHEMA_MISMATCH` (A3); a file of no
  records adds nothing. `dotted` refuses a key `a.b` beside a nested `a: {b}`
  (`JSON_KEY_COLLISION`); a column of lists or objects is JSON text without a warning;
  `struct` takes its columns from every sampled record.
- **Report and history.** The report has `inputs` (`{path, bytes}` in the scope, or
  `{outside, bytes}`), `input_count`, `format` and the non-default `options`; `history_keys`
  are `format` and `input_count` (run history keeps scalars only, so `inputs` stays in the
  report), and the rows are a metric.
- **Wiring.** `modules.FIRST_PARTY = ("dataset", "files")`; the light-main test blocks each
  plugin's non-`run` extras (openpyxl, defusedxml) while importing its light part.

#### Settled when it was built (Task 23b)

Excel and XML, each behind its feature: `sources.FEATURES` maps `xlsx` to `excel` and `xml`
to `xml`, and the read plans `files[excel]` or `files[xml]` (from `format`, the extension or
the pattern's files), so a runtime installs what the call plans. (Main installs openpyxl too,
to write workbooks, never to read one: ADR 0006.) openpyxl and defusedxml are imported in
`types/excel/` and `types/xml/` only, where they are used. Every XML parse, a workbook's included, goes through defusedxml: a document
that declares entities or refers to an outside one is `XML_UNSAFE`, never expanded or
fetched. Shared by the readers in `reading.py`: `chunks`, `column_names`, `INT64`,
`unsafe_xml` and the text casts CSV and XML use (`cast_text`, `cast_failed`,
`no_typed_column`). A reader is `read(inputs, options, config, warn)`: it takes the module's
`FilesConfig` (`fetch_size` rows a batch, and the size limits) rather than the batch size.

- **Excel.** The old reader ported, on openpyxl in read-only, data-only mode, with its own
  pass over the sheet's XML (defusedxml `iterparse`, a row at a time) for formulas with no
  saved value (`FORMULA_NOT_CACHED`) and merged areas (`EXCEL_MERGED_CELLS`, the top-left
  value filled in). `.xlsm` is read as data; `.xls` is `XLS_NOT_SUPPORTED`, by its extension
  while planning and by its first bytes in the runtime. `sheet` is a name (any case) or a
  position from 0; a wrong one is `SHEET_NOT_FOUND` with the close name and the sheets.
  `range` and `header_row` together are `INVALID_CONFIG` (a range's first row is its header).
  Changed from the old reader, each named in the plugin's README:
  - the header's cells, up to the last one that is not empty, are the columns; cells right of
    them are counted in an `EXCEL_CELLS_IGNORED` warning (the old reader dropped them
    silently);
  - types come from a sample (10,000 rows, every workbook in order) and a later value the
    type cannot hold exactly is `SCHEMA_DRIFT` naming the sheet, row and column (the old
    reader truncated a time of day into a date column);
  - times are `time64[us]` and durations `duration[us]` (the old reader made them text, with
    a wrong mixed-type warning); `EXCEL_TYPE_WIDENED` is one code naming the column;
  - a text formula saved as empty (`t="str"`, empty `<v>`) is a value, not
    `FORMULA_NOT_CACHED`.
- **Excel's size limits** (fix round 1). A workbook is a zip of XML, and openpyxl holds the
  shared strings whole: a 0.8 MiB file whose shared strings declared 206 MiB cost 339 MiB,
  and a 10 KB one with a row of a million empty cells 307 MiB. zipfile never returns more of
  a part than its declared size, so `types/excel/package.py` checks the declared sizes
  before openpyxl opens the workbook:
  - a part over 1 MiB that unpacks to more than 100 times its zipped size is
    `WORKBOOK_UNSAFE` (spreadsheet XML zips to about a tenth), and so is a
    `[Content_Types].xml` declaring more than 16 MiB, before it is read: it is parsed whole to
    find the shared strings, and a workbook's is a few KiB *(PR 7a1 final review)*; so is a
    package that lists more than 10,000 parts, counted in its directory's own bytes before
    zipfile makes an object of each: the end record's count can lie (ticket 36);
  - parts declaring more than `FilesConfig.max_unpack_bytes` in all, or shared strings over
    `max_shared_strings_bytes`, are `WORKBOOK_TOO_LARGE`, the hint naming the field. The
    shared strings are the part `[Content_Types].xml` gives their content type (where
    openpyxl finds them) as well as `xl/sharedStrings.xml`, so renaming the part does not
    pass the check;
  - the sheet's own pass counts each row's cells as they start: past 16,384 (column XFD) is
    `EXCEL_ROW_TOO_WIDE`, naming the sheet and row. It holds for a part stored without
    compression, which no ratio catches.

  Each refusal comes in a fraction of a second, with no memory growth. A broken deflate
  stream (`zlib.error`, or `EOFError` for one that ends too soon) is `EXCEL_UNREADABLE`.
  openpyxl's warnings run under one catch (rows taken 256 at a time): one quotes a cell's
  value, and a runtime's stderr reaches a notebook. That one, a date serial out of range
  (read as the error `#VALUE!`), becomes an `EXCEL_DATE_OUT_OF_RANGE` warning naming the
  sheet and the first cell; the others say nothing about the data and are dropped.
- **XML** (G28). `records` is a path of local names (`orders/order`; `//order` or
  `feed//order` for any depth); a bare `order` is the root's, and `RECORD_PATH_NOT_FOUND`'s
  hint offers `//order`. A predicate, attribute, wildcard, axis or function is
  `XML_RECORDS_UNSUPPORTED`, refused by `XmlOptions` itself. `records` is required: a read
  without it is `INVALID_PARAMS` while planning (`sources.options`), with the block to pass.
  The path is followed one element at a time (each open element keeps the steps matched up
  to it), so a match costs the same at any depth; elements nested more than 256 deep are
  `XML_TOO_DEEP`, which bounds the stack a record's columns take. Records do not nest.
  - Columns: a child's text (`amount`), its attributes (`amount/@unit`), its children
    (`customer/name`), the record's attributes (`@id`), and text beside elements or a record
    of text alone (`#text`); namespaces left out. An element twice in one record, or two
    attributes of one local name, is `XML_REPEATED_ELEMENT`; its hint gives the `records`
    that reads a row per repeat. The walk keeps the names each open element of a record
    holds, so a repeated element is refused as it starts: `records` naming the list (the
    root) rather than its items fails at the second item, not after holding the document.
  - A record with nothing in it (no attribute, element or text) is not a row: an
    `XML_RECORDS_EMPTY` warning counts them and names the first.
  - Each file is read twice, streaming both times: first every file for its columns and its
    refusals (so a file that breaks a rule gives no row), then the rows, a batch at a time
    (`reading.chunks`), holding one record. Values are text; `types` casts as CSV does (`XML_CAST_FAILED` names
    the record; an unknown column is `COLUMN_NOT_FOUND`).
  - A pattern's columns are the first file with records' (A3, `SCHEMA_MISMATCH`). A file
    whose records' parent is there and holds no element (`<orders/>`) reads no rows; a
    parent holding other elements is how a typo in the last step looks, so it is
    `RECORD_PATH_NOT_FOUND`, with the close path and the elements that repeat. Broken XML is
    `XML_UNREADABLE` with its line and column.
  - expat reads UTF-8, UTF-16 and encodings of one byte a character. A file in a multi-byte
    one (Shift_JIS, EUC-KR) or one Python does not know is `XML_ENCODING_UNSUPPORTED`, naming
    the encoding the file declares, with the hint to save it as UTF-8. Only the parser's own
    errors are mapped: its events come from their own generator.
  - Measured on this machine: 200,000 records (18 MB) in 7 s, both passes, typed or not.
- **Report.** `options` lists the options given that differ from their defaults, and
  always `records`, which has none.
- **`FORMAT_MIXED`** names the kinds of file a pattern matched, by extension: "the pattern
  y/a_* matches .csv and .json files" (and "files with no extension").

#### Settled when it was built (Task 24a)

`files.write` and `files.show`, in main; `storage.write_parquet` retired. Built in toft with
ticket 36, which added JSON, JSON Lines, XML and Excel.

- **One writer per format, shared.** `toft.dispatch.row_files` writes record batches as CSV,
  JSON, JSON Lines and XML, and Parquet through pyarrow; `db.download` and `files.write` both
  use its `row_format`, so a query's rows and a table are one file. Excel is the files
  plugin's (`types/excel/writer.py`): only it may import openpyxl.
- **`files.write(value, format="parquet"|"csv"|"json"|"jsonl"|"xml"|"xlsx", csv=, parquet=,
  json=, xml=, excel=, allow_classification=, +FileTarget)`** (S1). `WriteParams(FileTarget)` makes `to_name` required: a value has no
  name to take, so `fill_name_template(source_name=None)` fills only `{date}`, `{time}` and
  `{run_id}`. A name holding a folder is `INVALID_PARAMS` (put it in `to_dir`), one
  `safe_name` would change is `INVALID_NAME`, and an extension naming another format is
  `INVALID_PARAMS` with the right name (`format` decides; an extension no format claims is
  kept). The value is a Table, a RecordBatch, a RecordBatchReader (as it is, so a
  producer's own error type survives) or any Arrow stream; anything else is
  `INVALID_PARAMS`, and none at all `VALUE_REQUIRED` (the CLI's answer too).
  - **CSV** maps `delimiter`, `header` and the first `null_values` (written for a null)
    onto the file. `encoding` is `utf-8` by default, `utf-8-sig`, which writes a BOM first
    (A10), or any text encoding Python knows. `quote`, `skip_rows` and `types` are for
    reading, so all three are refused with a hint (`INVALID_CONFIG`, as every option's
    mistake is), as are a delimiter that can stand in a number or a date written bare, is `"`
    or a line end, and a null string holding one: each would write a broken file without a
    word.
  - **Parquet** `compression` must be one of the codecs pyarrow writes (`none`,
    `snappy`, `gzip`, `brotli`, `lz4`, `zstd`, if built in), with the close
    name. Another format's option block is refused.
  - **JSON, JSON Lines and XML** (ticket 36) say a decimal and a 64-bit whole number digit
    for digit, and dates and times in ISO form. JSON has no way to say NaN, infinity, a map
    or a duration, and XML none for a control character or a column whose name can't name an
    element: each is refused, never changed. XML has no null either: a null and an empty
    text are both an empty element.
  - **Excel** (ticket 36): one sheet (`sheet`, `Sheet1` by default), the names in row 1. Text
    is always text: a cell starting with `=`, `+`, `-` or `@` is an inline string, never a
    formula. A number Excel can't hold digit for digit, NaN, a time with a zone, a date
    outside 1900 to 9999, text over 32,767 characters, more than 1,048,575 rows
    or 16,384 columns: refused, never changed. toft writes the rows into the sheet's part
    itself: openpyxl would round them to 16 digits and keep them in the system's temp folder.
    A `.xlsm` name is refused. Excel keeps a time to the millisecond: finer digits are cut,
    never rounded up (`23:59:59.999999` would be the next day, and on the last day of 9999 no
    date at all), and an `EXCEL_TIMES_CUT` warning names each column and how many of its
    values lost digits. Text that only looks like one of Excel's escapes (`_x000D_`) is written
    as Excel writes it (`_x005F_x000D_`), and the reader reads it back as it was.
  - **A column the format cannot hold** (CSV: a list, a struct, a map, bytes; Parquet: a
    union, a decimal of negative scale; JSON: a run-end-encoded column) is
    `TYPE_NOT_WRITABLE` naming each such column, found by opening a writer on an empty
    buffer per type, and giving it a row of nulls, before a row is read. Two columns of one
    name are `DUPLICATE_COLUMNS` in Parquet, JSON and XML (a CSV's or a sheet's reader names
    the second anew).
  - **A value that is none of its type** is `VALUE_NOT_WRITABLE` in every format: text that is
    not UTF-8 (a CSV would hold it, and no reader take it), a time of day past midnight. Each
    batch is asked with Arrow's own full validation (62 MiB in 0.04 s). So is a date past the
    year 32767 in a text format: pyarrow writes `<value out of range: ...>` for one.
  - **Order** *(call)*: the params, then `storage.write_file(dry_run=True)` as a
    child, then the write. A refused write, and a skipped one, read no row of the value (a
    stream stays unread), and a dry run stops there and makes no temp scope. Otherwise the
    file is made in a temp scope (`storage.temp_create`, the call's session), moved into
    place by `storage.write_file(staged=)`, and the temp scope discarded in a `finally` on
    every path (one storage can't remove is a `TEMP_NOT_REMOVED` warning; the session's
    sweep takes it later).
  - A value that fails while it is read is `VALUE_STREAM_FAILED` (INVALID_INPUT), naming the
    error's type only, as `storage.write_parquet` said it.
  - *(Fix round 1, changed in ticket 36:)* Bytes in a text format (`binary`, `large_binary`,
    `fixed_size_binary`, `binary_view`) are refused by their type, whatever they hold:
    `TYPE_NOT_WRITABLE`. A batch the writer still refuses (`ArrowInvalid`: a time zone it does
    not know) is `VALUE_NOT_WRITABLE`, naming the first column refused when each is written
    alone to a scratch buffer ("a value in `gap` can't be written as csv; nothing was
    written"), else "the value"; pyarrow's text is never used. Parquet's hint is "Cast the column to a type Parquet holds
    first.". A full disk (`ENOSPC`) is `DISK_FULL` (RESOURCE), hint "Free space on the
    disk that holds TOFT_HOME, then write again.". The temp scope goes on each path. A
    `ChunkedArray` (an Arrow stream of arrays) is `INVALID_PARAMS`, as any non-table is.
  - The report: `scope`, `path` (in the scope), `format`, `rows` (not for a skip),
    `bytes`, `sha256`, `action`, `classification` (`internal`: a user's own value) and
    `classification_override`. History keeps them but the override.
  - The facade's `write` takes the table first (`FilesFacade`, the module's `facade`
    hook): `s.files.write(table, to_scope="work", to_name="orders.parquet")`. The hints say
    `s.files.write(...)`, the session spelling every other hint uses; there is no
    `toft.api.files`.
- **`files.show(scope, dir, name)`** (S0). The kind comes from the extension (a read's
  formats, `zip`, and `tar` for `.tar` and its compressed forms), else from the first 64
  KiB: `text` when it decodes as UTF-8 (a BOM allowed) with no NUL, else `binary`. By kind:
  CSV, JSON and JSON Lines through their readers with the default options, their columns
  and first 20 rows; Parquet's columns and row count from the footer, and its first 20
  rows; text's first 20 lines (a table with one column, `line`); an archive's members,
  folders left out (name, bytes; the first 1,000 kept, the rest only counted in
  `members_total`); xlsx and xml only
  kind and size, with a `NO_PREVIEW` warning, hint "Read it with toft files fetch-many
  SCOPE PATH" (A9).
  - The preview is the call's `value`; the result's classification is the file's level.
    History keeps `scope`, `path`, `kind`, `bytes`, `level`, `rows` and `members_total`.
  - `returns = Returns.PREVIEW` (it was debox's `previews`): the CLI prints the preview after
    the report, a blank line between, and `--json` adds its rows as `value`, JSON-safe as a
    fetch's. In a notebook (fix round 1) the session returns a `Previewed` (`toft.api`),
    an `Item` whose `repr` and `_repr_html_` show the report and then the preview, and whose
    `to_arrow()` gives it (None when there is none); `.result` is as for any call.
  - It finds its file as a read does (`sources.one_file`, sharing `in_scope`'s refusals): a
    lake's files are `LAKE_FILES_REFUSED`, a missing file `FILE_NOT_FOUND` with close
    names, a folder `NOT_A_FILE`; a pattern is refused. A file held open or not readable
    fails with the readers' codes and hints (`ARCHIVE_UNREADABLE` and `FILE_UNREADABLE` for
    an archive and a sniffed file). Content the look can't read *(call)* is a warning with
    the reader's code and message, its hint adding where to pass the options `show` does
    not take; the kind and size are still reported. An archive is opened and listed as
    unpack does (`archives.opened`, `Archive.files`; final fix round): a broken one is
    `ARCHIVE_CORRUPT`, a tar whose end is not blocks of zeros included (tarfile stops
    without a word at a bad header, so the count was short), and the report then has no
    `members` and no `members_total`; `ARCHIVE_UNREADABLE` is for held open or not readable. A sniffed file is no exception (fix
    round 1): one whose bytes can't be read (an I/O error) is `binary` with a
    `FILE_UNREADABLE` warning; held open or not readable it still fails.
  - A CSV is typed from all of its values, so its preview reads the whole file. A preview
    holds 16 MiB at most (ticket 36, `PREVIEW_BYTES`): a longer row stops it early, and a
    file whose first row is longer has none, with `NO_PREVIEW` (Parquet still gives its
    columns and rows). Show runs in main, so the same bound is on what JSON it parses: a
    document over 16 MiB (one of 16 MiB took a few seconds and 0.9 GiB) is not opened
    (`NO_PREVIEW`), and of JSON Lines only the whole lines in the first 16 MiB are read.
- **The CLI splits `DIR/NAME`** for any params with `scope` (or, for a file on a server,
  `profile`), `dir` and `name` (G21), so `toft files show raw 2026/a.csv` works.
- **No `storage.write_parquet`.** Its name answers "storage.write_parquet moved: use
  files.write" in the Dispatcher, the CLI and the facade (ticket 36; debox kept a table,
  `MOVED_OPERATIONS`). Storage has one writer, `WriteFile`.

#### Settled in the final review (PR 7a1)

- **A file a reader can't open.** Every reader maps an error opening its file to its own
  `*_UNREADABLE` (`reading.unreadable`, the error's type only): a file another program holds
  open (`toft.core.paths.held_open`, as storage tells it) is RESOURCE, hint "Close the
  program that has it open (Excel holds a file it shows), then read it again."; any other
  permission error PERMISSION, hint "Make the file readable to you, then read it again.";
  anything else keeps the hint about a broken file or a wrong format.
- **Header names can be values.** A file with no header row read with `header=True` takes
  its first row for names, so no message lists a file's names whole: `COLUMN_NOT_FOUND`
  (`--columns`, `types`) gives only a close name (`reading.near_column`) and how many columns
  the file has; `SCHEMA_MISMATCH` names the differing columns only when the files share some,
  and otherwise "X shares no column with Y", CSV's hint adding `csv={'header': False}` as one
  cause.
- **Excel `types`.** `ExcelOptions.types` has CSV's meaning: a column it names is read as its
  cells' text (`cells.text`: `TRUE`, ISO dates, `2` for a whole 2.0) cast with
  `reading.cast_text`; a cell that does not fit is `EXCEL_CAST_FAILED` (`reading.cast_failed`,
  naming the sheet and the row), a name the sheet lacks `COLUMN_NOT_FOUND`. Such a column is
  never widened, and the hints of `EXCEL_TYPE_WIDENED` and `SCHEMA_DRIFT` name `types`.
- **A lossless append** *(PR 7a1 final fix, parts 2 to 4)*. deltalake casts an appended
  column to the table's type, also when that changes the value (1.5 into int64 is 1, a
  number into text is text), and on a first write it chooses Delta's types itself. So
  `dataset.write` decides both, in `types/delta/columns.py`:
  - *Types* (`stored`, `fits`). An append accepts exactly what Delta makes of the rows on a
    first write, plus lossless widenings. Delta's type for an incoming one (`stored`):
    - any timestamp is `timestamp[us]`: naive stays naive, and any zone becomes UTC;
    - `uint8/16/32` become the signed integer one size wider, and `uint64` becomes int64;
    - `string_view`, `large_string` and a dictionary of strings become string;
      `binary_view`, `large_binary` and `fixed_size_binary` become binary;
    - `date64` becomes date32;
    - every kind of list (`large_list`, `fixed_size_list`, `list_view`) becomes a list;
    - `decimal32/64`, and `decimal256` of at most 38 digits, become decimal128;
    - the same applies inside structs, maps and lists.

    A first write uses that mapping for the table's types (uint8 values up to 255 make an
    int16 column). An appended column fits when its mapped type equals the column's, or
    widens it:
    - integers: a wider one of the same sign;
    - floats: one as wide or wider;
    - decimals: one with at least the scale and the whole digits. An integer counts as a
      decimal of its whole digits (int64: 19). A `decimal128(38, S)` column, which cannot
      widen (`MAX_DIGITS`), takes any smaller scale or any integer.
    - timestamps: aware into aware (the same instant);
    - nested types: when their parts fit;
    - null: an all-null column fits anything.

    An unsigned integer also fits a signed column of its own width, which older tables
    hold. No integer fits a float, number and text never mix, and naive and aware never
    mix. A type Delta has none for (`held`: float16, time, duration, interval, a decimal of
    more than 38 digits, a union, also nested) is `TYPE_NOT_IN_DELTA` on any write, checked
    when the `Fit` is made, before the columns are compared. Anything else is
    `SCHEMA_MISMATCH` (`schema_mismatch` names missing columns, extra columns and every column
    that does not fit, with both types). The empty-copy probe then tries the cast types and
    catches missing and extra columns.
  - *Values* (`Fit`). Every batch is cast to the types it is written as, with `safe=True`,
    by `_Pieces` in the write and in the dry run's `count` alike. For an append those are
    the table's own types; otherwise the mapped ones. An integer reaches a decimal through
    `decimal128(38, 0)`, because pyarrow refuses int64 into `decimal128(38, 20)` even for 5.
    List views are rebuilt as plain lists first, because pyarrow 26.0.1 casts them wrongly
    (bad offsets, or `[[1]]` read back as `[[]]`), and every dictionary is decoded after its
    values are cast to their plain type (pyarrow has no `take` for a string view, and
    deltalake's writer panics on a dictionary of them). A cast pyarrow has no kernel for is
    `TYPE_NOT_IN_DELTA`. The outcomes:
    - A value the cast would change is `VALUE_DOES_NOT_FIT` (INVALID_INPUT), "a value in
      <column> (<type>) doesn't fit <table>'s <type> column; nothing was written", hint
      "Write it as a wider type (for a file, its `types` option), or replace the table with
      --mode overwrite.". The column is found by casting column by column. pyarrow's text,
      which holds the value, is never used.
    - A null in a column the table requires is `NULL_IN_REQUIRED_COLUMN` (INVALID_INPUT),
      naming the column and how many rows have none. The count covers a whole Table, but
      only "at least" for a reader, which is read a batch at a time. Hint "Fill or drop the
      rows with no <column>, or replace the table with --mode overwrite.". *(Final fix:)* So is
      a null in a field the table requires inside a struct, at any depth through structs,
      counted only where every struct on the way is there, and named by its path ("sales.t's
      s.t.x field is required"). deltalake checks no nested field itself. A struct is cast
      field by field into the table's fields, because pyarrow's cast refuses a required
      field that holds a null under a null struct, which a Parquet file puts there. Lists
      and maps are cast whole, so a null in a required list item stays `VALUE_DOES_NOT_FIT`.
      *(Final fix, part 5:)* With no table to append to (a first write, an overwrite), the
      rows' own schema says what is required, and the same check runs on it. deltalake
      stored a struct whose required field was null as a null struct, its other fields lost
      with no warning, and failed a top-level null unnamed (`TABLE_NOT_WRITTEN`). The
      message there is "the rows' own schema requires their s.x field, and 1 row has none;
      nothing was written to <table>", hint "Fill or drop the rows with no s.x, or make s.x
      nullable in the schema of the rows you write.": replacing the table would not help.
    - A timestamp's part below the microsecond is the one change made: Delta keeps no less,
      and a file (a SQL Server `datetime2(7)` export) has no other way in. It is cut and
      counted, and the warning `TIMESTAMP_TRUNCATED` names each column and how many values,
      on a first write and an append, and through `fetch_all(to=)`.

  A merge takes the types an append takes *(ticket 87)*: no other path reaches a table's rows
  with other types. A table's schema is read from its log (`pa.schema(table.schema()
  .to_arrow())`), which lists no data file.

#### Settled when it was built (ticket 87)

`dataset.write(mode="merge", keys=...)`, and the pipeline's `write` step with both.

- **One idea of a match.** deltalake merges, and DuckDB tests the contract and looks for a key
  that two new rows share, so both must find the same keys equal: null is null, any `NaN` is
  any other, `-0.0` is `0.0`, and everything else is its exact value once the rows are cast to
  the table's types. deltalake compares a `NaN`'s bits, so a float key goes through `nanvl`.
  A null needs `IS NOT DISTINCT FROM`, for which deltalake reads and holds every file, so only
  a key with a null among the new rows gets it. Null matches null, unlike in SQL, so that the
  same merge twice changes nothing.
- **Every merge stages its rows**, as a checked write does: a key two new rows share is
  `MERGE_DUPLICATE_KEYS` before the write lock is taken, by the key columns' names and a count.
- **It commits only on the version it looked at**, by the table's own id and its number, with no
  retry of deltalake's: that one commits an insert after another's delete, and a new table
  after another's. When the table changed, by an append that takes no lock or by another tool,
  the merge and its contract's test begin again, five times at most (`TABLE_BUSY`).
- **deltalake holds in memory every row of the files it reads** (some 0.6 GB and twice what
  those rows take). Its `max_spill_size` hardly lowered that and spills to the OS's temp
  folder, so it is not used. The plugin's README has the numbers.
- **Every new row can be in memory too**, at three times its size, by which side of the join
  deltalake chooses to hold. The README's rule counts both.
- **Writes that meet.** deltalake takes an append for a reader of the whole table, so any
  commit that removes files (a merge, an overwrite, a delete) refused an append still reading
  its rows, though it depends on none of them. toft marks an append's files (a random id in the
  metadata of a column, which the file's own Arrow schema keeps and the log does not), and on
  such a refusal commits the same files on the new version, without reading a row again. Not
  when the table's id, columns, partitions, properties or protocol changed, when the files lack
  a row, or when two texts of a partition would have one folder on this file system: then it is
  `TABLE_CHANGED` (`CONFLICT`), and its files are removed. An overwrite that keeps the columns
  goes through appends as Delta's own rules say; any other change is `TABLE_CHANGED`. So is a
  table's first write that another one beat, unless it is an append whose rows can be read
  again: deltalake would have replaced the other's columns. No commit is made twice: one whose
  answer was lost is found in the log by its run id.
- **Files no version names.** Those of a lost merge or overwrite stay, as nothing tells them
  from those of a write that another program has under way. The error and the README say so,
  and how to remove them (`vacuum(full=True)`, which leaves those of the last week).
- **Ctrl-C while deltalake writes** is answered once it is done, so a cancelled run may have
  committed. The write then looks for its run id in the log and says on stderr which version it
  made. The CLI's hint for a cancelled run asks for that look before the run is repeated.
- **A missing or damaged data file refuses a merge** (`TABLE_UNREADABLE`): a merge that found
  no match in it would add its rows a second time.
- **Its predicate holds values**: the smallest and the largest new key, in the table's log.
  `dataset.history` reports the rows a merge was given, and never the operation's parameters.

#### Settled when it was built (Task 24b)

`files.unpack` and `files.pack`, in main (PR 7a2), from the pre-flight's G23, G24 and A8.
Built in toft with ticket 36, on scoped paths; no scope holds another there, so what debox
did about a scope or a lake inside a folder is gone.

- **One ratio rule.** `toft_files/listing.py` (the plugin's light part) holds `RATIO = 100`,
  `SMALL = 2**20` and `expands_too_much(size, packed)`: more than `SMALL` and more than
  `RATIO` times `packed`. The workbook guard (`types/excel/package.py`) imports it; the codes
  stay each caller's (`WORKBOOK_UNSAFE`, `ARCHIVE_BOMB`).
- **`files.unpack`.** Formats by the extension: `.zip` and `archives.TARS` (`.tar`, `.tgz`,
  `.tar.gz`, `.tbz`, `.tbz2`, `.tar.bz2`, `.txz`, `.tar.xz`; a tar's compression is told by
  its first bytes, whatever its extension says), else `NOT_AN_ARCHIVE`. `files.show` uses the same `TARS`
  and the same `archives.BROKEN` (fix round 1: show had its own lists, with `.tbz2` and
  `.txz` that unpack refused). `archives` opens and reads an archive; what one may hold is
  `listing`'s to say, for pack too. The order:
  1. the params, then the target (`storage.path` of `to_scope`/`to_dir`: a lake is
     `LAKE_FILES_REFUSED`, a missing scope `SCOPE_NOT_FOUND`), then the source (found as
     `files.show` finds it: `LAKE_FILES_REFUSED`, `FILE_NOT_FOUND` with close names), before
     the archive is opened. One that can't be opened gives the readers' codes and hints
     (`ARCHIVE_UNREADABLE` for held open or not readable, else `ARCHIVE_CORRUPT`);
  2. the listing, one entry at a time (a tar reads a header at a time, so it stops at the
     first problem): at most `MAX_MEMBERS = 10_000` entries, folders counted
     (`ARCHIVE_TOO_MANY_MEMBERS`); the path (`ARCHIVE_UNSAFE_PATH`: a backslash, a leading
     `/`, a drive, `..`, an empty segment, or no name; a `.` segment is dropped, since `tar
     -czf x.tgz .` lists `./a.csv`; a zip's name is looked at as the archive gives it, in
     its directory and in Info-ZIP's Unicode field, since zipfile ends a name at a NUL and on
     Windows reads a backslash as `/`: refused, never repaired); each folder through
     `check_folder` and the name through `safe_name(name) == name` (`ARCHIVE_UNSAFE_NAME`); a link, a device or a FIFO, or a
     zip's folder that holds bytes, which would be lost (`ARCHIVE_UNSAFE_MEMBER`); an encrypted zip member (`ARCHIVE_ENCRYPTED`) or one
     compressed with a method zipfile does not read (`ARCHIVE_FORMAT_UNSUPPORTED`, both
     UNSUPPORTED; `lzma` is imported only where an xz archive is opened, never when the
     plugin loads, so on a Python built without it an xz tar, found by its first bytes
     whatever its name, and a zip member compressed with lzma are
     `ARCHIVE_FORMAT_UNSUPPORTED` with what to do, final fix round);
     then, for files, no two that are one file where case does not matter, keyed by
     `casefold()` on every system (`same_name_key` is the identity on Linux, and the archive
     could not be unpacked on Windows or macOS), after NFC, so `é` written as one character
     and as `e` and a combining mark collide as on macOS (APFS; final fix round), and no
     file another member needs as a
     folder (`ARCHIVE_UNSAFE_MEMBER`); then the sizes: a zip member past the ratio rule, and
     a tar's running declared total past it against the archive file's own size, is
     `ARCHIVE_BOMB` (every tar, compressed or not: a plain tar's sparse member declares
     more than the file holds too); the declared total past `max_unpack_bytes`
     `ARCHIVE_TOO_LARGE`. Folder entries are tested too, then left out. The listing itself is
     bounded (ticket 36): toft opens a tar's compression and hands the library no more than
     it may hold, so a header that asks for more than 1 MiB is `ARCHIVE_BOMB`, as is a tar
     whose bytes so far, headers included, pass the ratio rule; a zip's entries are counted
     in its directory's own bytes before zipfile makes an object of each, whatever its end
     record says; and a path of more than 100 folders or 4,096 bytes is
     `ARCHIVE_UNSAFE_PATH`;
  3. an archive with no file (nothing, or folders only) stops here: the warning
     `ARCHIVE_EMPTY` "the archive holds no files; nothing was written", and success;
  4. `storage.write_files(dry_run=True)` of every member's path under `to_dir` (scope,
     level, `if_exists`: `FILE_EXISTS`, a skip; `NOT_A_FOLDER`), before anything is copied
     out. `FILE_EXISTS`'s hint is storage's, after unpack's own flag: "Unpack into another
     folder with --to-dir FOLDER; or: Pass --if-exists overwrite ...". A dry run stops here,
     with no temp scope; so does a call whose every member is skipped. Its `actions` say
     which members to write: storage's word on each path, with `to_dir` normalized once
     after `check_folder` (`out/` and `out//` are `out`; fix round 2);
  5. every member to write copied into the call's temp scope at its path (tested by the
     listing, and again by storage where it lands), its bytes counted against its header:
     more or fewer is `ARCHIVE_SIZE_MISMATCH` (zipfile stops at the size a header declares
     without a word, so it is told of no limit and toft counts); no file is written over
     another there, so two members Windows reads as one (`ORDERS~1.CSV`) are
     `ARCHIVE_UNSAFE_MEMBER`; a full disk `DISK_FULL`; a path longer than
     the system allows (`core.paths.path_too_long`: Windows' long paths off, its default)
     `PATH_TOO_LONG` (RESOURCE) with `LONG_PATHS_HINT`, as storage's write gives it where the
     member lands (final fix round). Core can't tell whether long paths are on, so the dry
     run lists such a member as one it would write. The archive is
     closed before the next step, since a member may replace it (`if_exists="overwrite"`);
  6. `storage.write_files(staged=<the temp scope>)`. A failure once one is written is
     `PARTIAL` (fix round 1: storage's own, see "`storage.write_files`"): the error keeps
     its code and category, its message adds "N files before it were written", and its
     hint starts "Trash them with toft storage trash SCOPE PATH (each path in `written`),
     or keep them and run the call again with --if-exists RULE", the rule the call had
     (`overwrite`), or `skip` after `fail`. Nothing is deleted (A8). A file that came since
     step 4 is never replaced, but with `overwrite`: it is `FILE_EXISTS`, here or, before any
     write, as the call's error. A failure before any write is storage's error as it is.
  The temp scope is discarded in a `finally` (`TEMP_NOT_REMOVED` warning, as `files.write`).
  Two storage child runs whatever the member count (fix round 1: it was two per member,
  4,002 for 2,000 members).
  - Every member takes the archive's level (`storage.path`'s `level`), passed as
    `classification`, with `allow_classification`; `classification_override` is the one
    storage recorded.
  - Report: `scope`, `path` (the archive), `to_scope`, `member_count` (files in it; fix
    round 1, as pack's), `written` and `skipped` (paths in `to_scope`), `bytes` (written),
    `classification`, `classification_override`, `dry_run`. History keeps `scope`, `path`,
    `to_scope`, `member_count`, `bytes`, `classification`, `dry_run`; storage's two child
    runs keep their counts, and their params keep `names` as a count.
  - Messages name a member as the archive lists it (`repr`, cut at 120 characters), never
    its content; a broken archive names the error's type only.
- **`files.pack`.** `PackParams(FileTarget)` adds `scope`, `dir` and `names` (positional:
  `toft files pack raw in a.csv 2026 --to-scope work`; `dir` `.` is the scope's top
  folder) and `allow_classification`. Tab completes `dir` as a scope path and every word of
  `names` (a list positional takes all the words after it) as an entry of `dir`
  (`complete="dir_entry"`: a folder without its `/`, never a path into it, never a name
  already typed). A `scope_path` field beside a typed `dir` completes under it, as each
  such name is a path under `dir`; so does a `file`.
  - *(Ticket 36:)* storage's hidden `storage.entries(scope, dir, typed)` (S0) lists them: what
    is right in one folder and starts with the word typed so far, 200 at most, a folder
    ending in `/`. So Tab reads one folder, however large the scope; only a `file` is looked
    for in the folders below it too (`deep`). `NameSource` passes the word (`typed`), and
    `dir` when one is typed (`maybe`). The PATH of storage's `path`, `write_file`, `mkdir`,
    `trash` and `copy_in` completes the same way.
  - *(Ticket 49:)* `storage.browse(scope, dir, name, limit)` (S0) is what the owner looks through a
    scope with, in the console and as `toft storage browse`: one folder's entries with their size (of
    a folder: how many entries it has, 1,000 at most) and time, folders first, 200 at a time (1,000 at most). It lists any scope but a temp one, and
    says on its own row why an entry can't be opened. A link is listed as one, followed only to a
    place inside the scope, and never counted. The size of a file is asked of the file itself: on
    Windows the folder's entry is behind while a program writes it.
  - `names` are entries of `dir`: a name holding `/` or `\`, `.`, `..`, an empty one or
    none is `INVALID_PARAMS`. A pattern takes the files and folders it matches, leaving out
    dotfiles and `*.part` (a name given whole is taken whatever it is); a folder is packed
    with everything in it, each folder's entries in name order; a member named twice is
    packed once. A name that matches nothing is `FILE_NOT_FOUND` with close names; names
    that hold no file (an empty folder, links only) are `FILE_NOT_FOUND` "nothing to pack";
    a `dir` that is missing `FILE_NOT_FOUND`, and one that is a file `NOT_A_FOLDER`
    (CONFLICT, as storage's), whose hint splits it into the folder and the name.
  - Zips only: `to_name` must end in `.zip` (any case), else `ARCHIVE_FORMAT_UNSUPPORTED`
    (UNSUPPORTED). It is filled in and refused as `files.write`'s (`dispatch.files.own_name`), and
    defaults to `<dir's last folder, or the scope's last segment>.zip`, taken as it is,
    never filled (final fix round: a folder `orders_{old}` zips to `orders_{old}.zip`,
    where it failed with "to_name uses {old}" though no `to_name` was given).
  - A link, a Windows junction (which `DirEntry` calls a folder) or a special file is never
    followed: it is left out, and one `LINK_SKIPPED` warning names them (the first 10). The
    walk keeps where each file and folder really was, no link on the way, and `(st_dev,
    st_ino)` of each file's `os.lstat` (a `DirEntry`'s stat has no inode on Windows). A folder
    is listed, and a file opened, only while its scoped path still leads there; the scoped
    path itself follows no link swapped in as it opens (POSIX by `O_NOFOLLOW` beside a held
    folder, Windows by the path the open handle gives) and never waits for a pipe's writer
    (`O_NONBLOCK`; `NOT_A_FILE`). Once a file is open its `os.fstat` must match the walk's.
    What does not match was swapped, and is left out with the same warning. Its zip entry's
    time and mode come from that `fstat`, never from the path. The walk keeps its own stack,
    so no tree is too deep for it. Files with other names are `HARD_LINKED_FILE`, one
    refusal naming the first 10 and counting them all (a uv `.venv` holds thousands), and one
    whose name toft can't give back `ARCHIVE_UNSAFE_NAME`, before any is read.
  - Pack copies exactly the bytes it measured, the size the listing rules held it to (fix
    round 2), and opens each member with `force_zip64` from that size. A file that changes
    while it is packed is `FILE_CHANGED` (CONFLICT) naming it, hint "Pack again once nothing
    is writing to it.": one that holds more or fewer bytes than were measured, or whose size
    or modified time (in ns), asked of the open file, differs before and after it is read (a
    file rewritten in place may keep its size), or that was saved just before (not at rest,
    `toft.core.paths.seen`) and has another CRC when it is read once more. No zip is written,
    and the temp scope goes.
  - A lake is refused, as a read refuses it (`LAKE_FILES_REFUSED`).
  - The level is the scope's (`storage.path`'s `level`). It is passed to
    `storage.write_file` as `classification`, with `allow_classification`.
  - Order: the params; the files (listed and sized, none read), since the level decides
    whether the target takes them; `storage.write_file(dry_run=True)`; the archive being replaced
    (`if_exists="overwrite"`) is left out of the members, by which file it is, so it is
    never packed into itself; then the members held to
    unpack's listing (fix round 1, below). A dry run stops there; a skip packs nothing. Otherwise the zip is built in the call's temp scope (deflate,
    each entry a `zipfile.ZipInfo` built from the open file's `fstat`: its name, its mode
    bits, and its date from `_stamp`, which clamps it to 1980-2107 as
    `ZipInfo.from_file(strict_timestamps=False)` would; each file copied in chunks), moved into
    place with `staged=`, and the temp scope discarded in a `finally`. A file that can't be
    read is `FILE_UNREADABLE` with the readers' hints; a full disk `DISK_FULL`.
  - Report: `scope`, `to_scope`, `path` (the zip in `to_scope`), `members` (their paths in
    the zip; none for a skip), `member_count`, `member_bytes` (their size), `bytes` and
    `sha256` (the zip's; a skip's are what is there, a dry run's none), `action`,
    `classification`, `classification_override`, `dry_run`. History keeps the scalars
    (`members` is a list, so `member_count` is there, as a read's `input_count`).
  - Whatever pack writes, unpack accepts (fix round 1). `listing.packable` runs each
    member (its name in the zip, its size) through unpack's `Listing.add` before a file is
    read: the codes are the listing's (`ARCHIVE_UNSAFE_NAME`, `ARCHIVE_UNSAFE_PATH`,
    `ARCHIVE_UNSAFE_MEMBER`, `ARCHIVE_TOO_MANY_MEMBERS`, `ARCHIVE_TOO_LARGE`), the hints
    pack's ("Rename it, or leave it out of `names`; toft could not unpack an archive
    holding it."; split into several zips for the two limits). A file deflate shrinks by
    more than `RATIO` is `ZIP_STORED`, whatever its size, so every member and the total
    stay within the ratio rule: `packing._method` deflates the open file as zipfile does
    (`zlib.compressobj(Z_DEFAULT_COMPRESSION, DEFLATED, -15)`) and stops once the output
    so far times `RATIO` reaches the file's size, then rewinds it. Its cost, measured: 44
    MiB of CSV (3:1) packs in 3.28 s against 3.12 s, random bytes 1.23 s against 1.21 s,
    and zeros 0.28 s (read once to measure, then stored) against 0.25 s deflated.
- **Shared.** Both stage in a temp scope as `files.write` does (`dispatch.calls.own_temp`:
  made, and discarded with a warning when storage can't). `toft.dispatch.files.disk_full`
  (a download's too) and `reading.BROKEN_HINT` are shared; `sources.refuse_lake` is public for pack, and unpack's
  target refusal is it too, with its own reason and hint.

### db (`toft-db`)

Ported from `git show dc3289409f21:src/debox/modules/database/`.
- **Configs.** `DbConfig(FetchConfig)`. Connector configs:
  - `OracleConfig(arraysize=10_000, prefetchrows=10_001, fetch_lobs=False,
    call_timeout_ms=None, number_scale=10)`;
  - `PostgresConfig(itersize=10_000, statement_timeout_ms=None, number_scale=10)`;
  - `SqliteConfig()`.

  Precedence: class default < the profile's `connector` values < per call (`oracle={...}`,
  `postgres={...}`).

| Operation | Runs in | Tier | Plans | Was |
|---|---|---|---|---|
| `db.connector_schema(platform)` | main | S0 | none | |
| `db.screen(sql, platform)`: hidden, reads only | main | S0 | none | |
| `db.probe(profile)` | runtime | S0 | profile | `connection_test`, `permissions` |
| `db.list(profile, schema=None, pattern=None)` | runtime | S0 | profile | `catalog` |
| `db.show(profile, object)` | runtime | S0 | profile | `catalog` for one object, and `ddl` as text |
| `db.load_names(profile)`: a job | runtime | S1 | profile; defers `db.keep_names` | |
| `db.load_columns(profile, table)`: a job, `table` a number that `db.names` gives | runtime | S1 | profile; defers `db.keep_columns` | |
| `db.names(profile, since=None, table=None)` | main | S0 | none | |
| `db.object_names(profile, typed="")`: hidden, reads only: the kept names that Tab offers for `show`'s `object` and `download`'s `objects`. It asks no server, and makes and upgrades no catalog | main | S0 | none | |
| `db.forget_names(profile)` | main | S1 | none | |
| `db.doctor(repair=False)` | main | S0 | none | |
| `db.sqlite(profile, database, verb, schema=None, pattern=None, object=None, sql=None, binds={})`: hidden, child-only | runtime | S0 | none | |
| `db.fetch_*(profile, sql, binds={}, oracle={}, postgres={})` | runtime | S0 | profile; `fetch_targets` | `extract` |
| `db.download(profile, sql=None, objects=(), format="parquet", csv={}, parquet={}, +FileTarget)` | runtime | S1 | profile; `download_targets` | `extract` to a file, and `ddl` |

- **`download` formats:**
  - `parquet` or `csv` for the rows of `sql`, through the shared writer (`row_files`, ticket
    36). Each engine gives its columns first, as a batch of no rows, so bytes in a CSV are
    `TYPE_NOT_WRITABLE` before a row is fetched (SQLite types a column by reading it), and the
    hint is the platform's own cast (`RAWTOHEX(x)`, `encode(x, 'hex')`, `hex(x)`). A query has no name of its own, so `to_name` is
    required (`orders_{date}.parquet`). An ending that names another format is `INVALID_PARAMS`
    as the params parse, before the secret is read, with the right name and, for the other row
    format, the `format` to pass: `files.write`'s rule, one piece for both
    (`dispatch.files.refuse_other_format`) *(ticket 105)*.
  - `sql` for the DDL of `objects`: one file per object, as the old `ddl` wrote, named
    `{object}.sql` unless `to_name` says otherwise.
- **Tiers.** The fetches are S0: they read. Their children carry their own tiers, so an
  archived tenant still refuses the child `dataset.write`. The planner checks it: on an
  archived tenant, `planner.child` and `planner.defer` refuse a call that is not S0 with
  the dispatcher's `TENANT_ARCHIVED`, while planning, so `fetch_all(to=)` never reaches a
  runtime there (the runtime's own tenant is never archived: main checked it).
- **Connections.** One connection per call, or per open cursor. The worker exits afterwards,
  so there is no pool to manage.
- **An SQLite profile's file** is opened by the child `db.sqlite`, which takes it as an
  outside path (`Outside()`: one file, read). The planner binds it while planning the
  child, as the Dispatcher binds a call's (another tenant's folder and TOFT_HOME refused),
  and the ticket carries what it found (`Ticket.outside`); the runtime binds it from that,
  never against a home of its own, and refuses a file swapped in since *(ticket 70's
  review)*.
- **Nothing is made beside an SQLite profile's file** *(ticket 70's review)*. The file is
  someone else's, so it is opened read-only and immutable (`mode=ro&immutable=1`, through
  `read_only_uri(..., immutable=True)`): SQLite makes no -wal or -shm file beside it (a
  plain read-only open of a WAL-mode file makes both) and takes no lock. The trade-off:
  - SQLite reads the file alone. Writes another program still holds in a -wal or -journal
    file beside it are not read; the call's warning `DB_WRITES_NOT_READ` says so when
    either file holds anything.
  - With no lock, another program may write the file during the read. Its identity, size
    and last change are read before and after, and SQLite's own count of its writes in the
    file's header, which tells one whose time was put back (but in WAL mode, where SQLite does
    not count); any change is `DB_CHANGED` (CONFLICT, "run it again"), whatever the read made
    of it (a page read mid-write can look damaged).
  - Rejected: copying the file (and its -wal) into the call's temp scope and opening the
    copy. It would read every write, but it costs a whole copy of a file that may be large
    for a list of names, and the two files copied one after the other can disagree.
- **The connection refuses changes itself** *(ticket 70's review)*, since SQL run on it can
  undo what opened it read-only:
  - SQLite: `query_only` is turned off by a plain `PRAGMA query_only = OFF`, and
    `ATTACH 'file:X?mode=rwc'` (or `VACUUM INTO`, an ATTACH to SQLite) writes another file.
    An authorizer (`set_authorizer`) allows reads alone: SELECT, reading a table, functions
    (extensions are never enabled), recursive CTEs, transactions and savepoints, and the
    pragmas that only read (`table_info` and its kin; `user_version` and other settings read
    bare). It refuses every other action, an unknown one included.
  - PostgreSQL: the login's `default_transaction_read_only=on` guards db's own catalog
    queries only. Any statement can turn it off (`SET default_transaction_read_only = off`,
    `BEGIN READ WRITE`), so a call that runs the caller's SQL (`db.fetch_*`, `db.download`)
    has a guard of its own, the next point.
- **The caller's SQL can't write, short of the login** *(ticket 71, and its review)*. Three
  guards, then the login:
  - **Main screens the text** while planning (`toft_db.queries.screen_sql`), and the
    runtime again. It splits the SQL as the platform's parser does: comments (`--`, `/* */`,
    nested on PostgreSQL), quoted names, strings, Oracle's `q'[...]'`, PostgreSQL's `E'...'`
    and `$tag$...$tag$`. It refuses, as `READ_ONLY_SQL` (one code, category and hint
    wherever it is raised, core's `toft.core.sql.READ_ONLY_SQL`): a first word other than
    SELECT or WITH (and VALUES, PostgreSQL's TABLE), so SET, RESET, BEGIN and every DML or
    DDL statement stop there; on Oracle, `WITH FUNCTION` or `WITH PROCEDURE` at any depth
    and the `WITH_PLSQL` hint, in the SQL or in a comment (inline PL/SQL may declare
    `PRAGMA AUTONOMOUS_TRANSACTION` and commit a write of its own, which no read-only
    transaction stops); `NEXTVAL` outside strings and comments, which advances a sequence;
    and a quote or a comment that never ends, which would hide what follows. `db.screen` tells the
    console so before a question about production is asked, and refuses by the text what is left to
    the database here (`refuse_changes`: see "The Scratch page") *(ticket 123)*.
  - **The session refuses writes.** PostgreSQL runs the SQL only as the query of a
    server-side cursor, `DECLARE <name> CURSOR FOR <sql>`, inside `BEGIN READ ONLY`, which
    psycopg sends by the extended protocol: DECLARE takes one SELECT or VALUES (no data-
    modifying WITH: 0A000), the protocol runs one statement (42601), the transaction refuses
    a write a function makes (25006), and its mode can't change once it ran a query (25001).
    It ends in ROLLBACK, never COMMIT, so a `pg_notify()` the query sent is never delivered.
    Oracle runs it in `SET TRANSACTION READ ONLY`, which refuses DML and `SELECT ... FOR
    UPDATE` (ORA-01456), ends in a rollback, and refuses any change a function makes from
    inside a query (ORA-14551, ORA-14552); a cursor runs one statement. A read-only
    transaction can't read a table created or altered in the last seconds (ORA-01466): that
    is `TABLE_JUST_CHANGED`, whose hint says to run it again. SQLite: the authorizer above,
    and sqlite3 runs one statement at a time.
  - **No superuser.** A PostgreSQL superuser may write past a read-only transaction
    (`lo_export()` writes a server file, `pg_terminate_backend()` ends other sessions,
    `dblink` connects anew), so a fetch or a download
    refuses a login whose `rolsuper` is set (`SUPERUSER_LOGIN`, PERMISSION, hinting the
    read-only login recipe), and `db.probe` warns of it.
  - **What none of these stops**, and only a login that may only read does:
    - a stored function or procedure the login may EXECUTE that writes in a transaction of
      its own (Oracle's `PRAGMA AUTONOMOUS_TRANSACTION`), through another connection
      (PostgreSQL's `dblink`, `postgres_fdw`), or outside the database (server programs and
      files: Oracle's `UTL_FILE`, `DBMS_SCHEDULER`; PostgreSQL's `pg_read_file` kin for its
      roles that hold them);
    - PostgreSQL's advisory locks (`pg_advisory_lock`), which a query may take and which are
      held for the cursor's life (its connection closes when the call ends);
    - sequences a function advances, and anything else a function the login may call does.
    The README's "A login that may only read" gives the grants: PostgreSQL's
    `pg_read_all_data` or SELECT grants, Oracle's `CREATE SESSION` and `READ` grants, and no
    superuser, DBA or RESOURCE login.
  - Rejected: relying on the text screen alone (a parser to keep in step with each dialect;
    the servers refuse most writes already), and refusing every function call (a query
    calls functions all the time: `upper`, `coalesce`, `to_char`).
- **A refused statement says the line and the word** *(ticket 121)*: `line 14: REGIN: there is no
  such column (ORA-00904)`, as `NO_SUCH_COLUMN`. The error has the place as numbers too
  (`HandlerError.at`, `Issue.at`: `line` and `column`, from 1, and `length`, in letters of the SQL
  as it was sent), which run history keeps. A page marks exactly those letters: which words an error
  is about is read in one place, the server. Where the SQL ends too early they are its last word. The
  driver's message is kept nowhere.
  - **The place** is the driver's own. Oracle's offset (`_Error.offset`) counts bytes of UTF-8 from
    0, as `DBMS_SQL.LAST_ERROR_POSITION` says of itself; where no word starts at that byte it is
    read as letters, for a database that keeps another character set. 0 is no place: thin mode then
    gives the rows it read. PostgreSQL's `statement_position` counts letters from 1 in what psycopg
    sent, so the `DECLARE ... CURSOR FOR` before the text is taken off, and `$1` and `%` are read
    back as `%(region)s` and `%%`. Python's `sqlite3` has none (`sqlite3_error_offset` is not in the
    module), so toft asks SQLite for it, with EXPLAIN, which runs nothing. SQLite reads a word and a
    name in any case and says the wrong one back as the text writes it: toft writes half of the
    places in the other case, and the answer says in which half it is, until one is left. A sign or
    a number has no letters: there the text is cut short after each one, and the first cut that is
    refused in the same words is the place.
  - **No line is better than a wrong one.** An answer that fits none of the places (a name inside a
    view, a name without the letters a to z) is no place: the word is said and no line.
  - **The word** is said only when it is a plain name or a sign of the text, or a bind: a string, a
    number and a name in double quotes may be a value, and are marked and not said.
  - **The line is toft's own number** *(call, the mend `servers`)*. The scrubber took the 3 of
    `line 3: ...` for a bound value that was 3. The message says the number that `at.line` has in
    the open beside it, so hiding it hid nothing, and `line <redacted>` beside `at.line` told that a
    value was 3. Whoever scrubs an issue (`toft.dispatch.scrubbing`: a job's answer, run history, a
    call made again) tells the scrubber where that number stands, only when the message begins with
    `line N` and N is the issue's own line. A value found there and no further is let be; one that
    is more than the number goes whole, and so does each other place of the value. Rejected: a
    field of the contract that says which letters of a message are toft's own. It would trust
    whoever writes the message, and needs a new version of the schema.
  - **The sentences** (`toft.core.sql_text`, one `Fault` each) are for the commonest codes, by a
    table in each engine. A text with more `(` than `)` says so, whatever the code. Any other code
    says what it said before, with the line.
- **The names of a profile's tables that a tenant keeps** *(ticket 126)*, for an editor to offer: see "The
  names of a profile's tables" for the page.
  - **Where** *(call)*: a catalog of the plugin's own, `catalogs/db.sqlite`, made by the first load. A list
    belongs to a profile's id, so a rename keeps it, and another profile that takes the name gets none of it.
    Rejected: the vault's catalog, which is about what the owner said of a system (its address, its login,
    where the secret is) and is read by every call that logs in. It would hold what a server answered, and
    grow from kilobytes to megabytes. Rejected too: the query plugin's catalog. A query is one reader of the
    names among several (the Scratch page has none), the text a tenant writes would be with what an
    employer's server said, and that plugin would have to know how each engine is asked.
  - **Only main writes it.** The worker is of a runtime, which may have another version of the plugin. It
    writes each batch to a file in the job's temp scope, a line of JSON each, and one deferred call takes the
    whole of it, in one transaction, in the place of the old list. So a load that fails, is cancelled or is
    killed leaves the old list whole. Rejected: to put each batch in the catalog as it comes, as an editor
    would then offer half of a schema as if it were all.
  - **What is kept:** the schema, the name and the kind of each table and view; names and types of the columns
    of those that were asked about; when. Not kept: a row, a comment, a default, a key, a size, a setting of
    the profile. Where the login's own schema is called what its user is, as on Oracle, it is kept as "its
    own" with no name. On PostgreSQL a schema that is called as the login is, but is not the current one, is
    kept by its name, as any schema *(accepted)*. 100,000 tables at most, the login's own first, and the
    answer says when there are more. A name that can't be typed (with a line break in it, say) is left out,
    and how many were is said, of tables and of the columns of one.
  - **Synonyms and foreign tables are not among them** *(a wish)*. Many logins of an employer's Oracle are given
    synonyms instead of tables. `db.list` has them, but a synonym may stand for a package as well, and what it
    stands for is one more question to the server. PostgreSQL's foreign tables are in `db.list` neither.
  - **A name may be a secret itself** (a customer's, a project's). So no name is in a param, a report, an
    error, a log or run history: a table is asked about by its number, and a load says how many it read. What
    is forgotten or replaced is overwritten in the file.
  - **Whose names they are now.** The list has a digest of the profile's id, its platform and its settings. One
    that points to another server, database or login since is said to be `elsewhere`, and gives no name. A new
    secret, a test of the profile, its environment and its classification change nothing of it.
  - **A load that comes too late keeps nothing** *(call)*, ends well and says why (`NAMES_NOT_KEPT`): another one
    that was planned later has kept its names, the profile points somewhere else by now, it was archived, or
    the names were forgotten meanwhile. Two loads may overtake each other, from a terminal and a page or as
    the profile is edited between them, and the last one to end is not the one with the newer names. So the job is
    told which list there was as it was planned, and main compares, in the transaction that writes. The profile
    is read just before that transaction, as a dispatch within one is refused. A load that began before any
    names were kept knows of no list, so a forget meanwhile is nothing it could miss: it keeps its own.
    Columns are kept only when their table has none newer.
  - **Main takes nothing of the worker's file that it could not give again:** a name of half a letter, a number
    that SQLite has no place for, a file that ends before its end. Those are `NAMES_NOT_WHOLE`, and the old
    names stay.
  - **Columns are read when they are asked for,** one table at a time and once. Rejected: all of them with the
    load. 20,000 tables of 40 columns are 800,000 rows of a server's own catalog, and the owner writes a
    statement about three of them.
  - **Left over:** `db.doctor` names each list whose profile is archived or gone, and `--repair` forgets it. An
    archived tenant's names are read, and none are loaded. A backup has them, and a restore brings them back
    with the date they had, also in a new tenant.
  - **Personal keeps none** *(owner: "never in personal")*: `NAMES_NOT_AT_PERSONAL`. Promote and Use here
    copy artifacts, and this is none.
  - **When Sources come** *(later phase)* they keep a snapshot of schemas, tables, columns and DDL for each
    profile, and the names here are a part of the newest one. `db.names` then reads that, with the same answer,
    and `db.load_names` is a collect of names alone. The catalog's lists are not carried over: a list is what a
    server said on a day, and one load has it again.
- **Not ported *(call)*:** the old `--reuse` extraction cache. Extracts land in the lake, which
  keeps versions.

### query (`toft-query`)

Ported from `git show dc3289409f21:src/debox/queries/`; built in ticket 72.
- **Runs in main.** It has no execution part of its own.
- **Config.** `QueriesConfig(max_text_bytes=1_000_000)`, in bytes of UTF-8. `max_rows` and
  `fetch_size` are db's, because db does the fetching.
- **Storage.** A query's name, description, tags and status are its artifact's (type `query`),
  so a rename touches one catalog. `QueryCatalog` indexes revisions under the artifact's id,
  with the search index of each query's latest SQL. The SQL files live in the `query` scope
  (owner), one for each revision, `<id>/<rev>.sql`: named by the id, so no name has to be one
  a file system takes.
  - A save finds or registers the artifact first, and then holds the catalog's write lock over
    its file and the row that makes it count. A rename changes the artifact alone, and takes no
    lock of this catalog: it passes `artifacts.rename` the name it found (`expected`), so the
    second of two renames of one query at once is `QUERY_NOT_FOUND`. A save that fails takes its
    file back. One that fails, or whose process dies, leaves an artifact with no revision, listed
    as such, and a dead one can leave a file no row names. The next save of that name completes
    the one, and never writes over the other: it takes the file as it is when it holds the same
    text, and else the number after it, with a `REVISION_NOT_LISTED` warning.
  - The description of a query that was there changes last, compared with what it is then. So of
    two saves at once the last description given wins, whichever text is the latest. When that
    change fails the text is kept, and the save warns `DESCRIPTION_NOT_KEPT`.
  - The row keeps the file's size and sha256. A file changed or removed by hand is
    `QUERY_CORRUPT` when it is read, and never runs; saving its text again puts it back. An
    earlier revision's put back that way does not become the latest (`LATEST_KEPT`), so mending
    a file never changes which SQL runs.
  - A text the query has kept before is that revision again, and the latest one.
  - The search index holds text that is in no row: its words without their marks, and beside them,
    not indexed, the SQL that a search shows. So it is made again from the files, and
    each revision's sha256 tells whether it holds the right text (`IndexedCatalog`'s
    `index_in_step` and `rebuild_index(fill)`). A broken one stops no save: the transaction is
    made again without it, and the save warns (`SEARCH_INDEX_STALE`). *(Call: making it again
    within the save would keep the write lock for as long as reading every file takes.)*
  - From a tenant, `query.show`, `query.diff` and `query.compare` read personal's files through
    `storage.path("personal:query")`: a module may read its own scope of personal's from a
    tenant, in main, and no other. A job's plan is refused every one (`PERSONAL_NOT_COPIED`).
- **What a save refuses:** a name that breaks the row name rule (`BAD_QUERY_NAME`), too long a
  text (`QUERY_TOO_LARGE`), another engine than the query's (`ENGINE_MISMATCH`), SQL whose
  binds can't be read (`SQL_UNREADABLE`), and SQL that holds a credential for certain
  (`SECRET_IN_TEXT`): what `holds_unmistakable_credential` finds, with the password that a
  statement sets (one rule in core, which hides it in run history and logs too), and where only SQL
  holds one: after `IDENTIFIED BY` or `PASSWORD` with no statement before it, and as
  `user/password@host` or `password=...` in a string.
  It does not screen for one SELECT: db does at each run, and only its answer counts.
- **Binds** are what the SQL declares as its engine reads it (`toft.core.sql_text`, which db's
  screen reads with too): outside strings, comments and quoted names, `:name` on Oracle (in
  any case) and SQLite, `%(name)s` on PostgreSQL.
- **Operations:**
  - `save(name, sql, engine, file=None, description=None)`, which registers a `query` artifact.
    The SQL is `sql` or in `file`, an outside path read as UTF-8 (`SQL_NOT_UTF8`), so that no
    shell stands between a file and what is kept: Windows PowerShell 5.1 drops the double
    quotes of an argument;
  - `show(name, rev=None)`, `list`, `search(text)`, `diff(name, a, b)`, `rename(name, to)`. A
    search looks for each word in the names, descriptions and tags (as part of one) and in the
    latest SQL (as whole words), in any case and without marks: what has them as they were typed
    first, then a name. A diff is
    `difflib`'s, within a bound on its steps; past it the report says `coarse`;
  - `doctor(repair=False)`: the search index out of step (repair makes it again), files no row
    names (repair reads them in as revisions), revisions whose file is gone or changed, and
    from a tenant an outdated personal catalog;
  - `text(name, rev=None)`: hidden, child-only, for the pipeline planner. An unknown name or
    revision gives `QUERY_NOT_FOUND` (the old query module's code);
  - `fetch_*(name, profile, binds={}, rev=None)` and the db verb's own params, which replaces
    `run`. It reads the SQL, holds `binds` to the declared bind names exactly
    (`BIND_MISMATCH`), refuses a profile on another platform (`ENGINE_MISMATCH`), then runs
    the same verb on db with it as `sql`, so db's screen refuses what is no plain query
    (`READ_ONLY_SQL`), in a runtime. `fetch_one` and `fetch_all` child-dispatch it and return
    db's table.
  - `fetch_many` **hands its cursor off** *(call, ticket 72)*: it resolves the SQL and the
    binds in main, and the Dispatcher then opens a top-level `db.fetch_many` run with them
    ("Cursors", hand-off), which the caller steps and closes. A child `db.fetch_many` is
    `CURSOR_IN_CHILD`. Chosen because the cursor stays one run of db's, as every other cursor
    is, and no handler ever holds one. Rejected: a parent that returns its child's cursor
    unopened, which needs a way for a handler to hold a cursor it can't step; and no
    `query.fetch_many`, which would leave each caller to join `text` and `db.fetch_many`
    itself, past the bind and platform refusals.
- **Drafts** *(ticket 120)*. What is typed and not saved is one row for each query, by its id, one for
  the new query of the level (`new`), and one for the text of the console's Scratch page (`scratch`,
  ticket 123): `query.draft`, which is not recorded, changes that row in place. `query.drafts` lists
  them and `query.typed` gives one's text.
  - It is no revision. `show`, `text`, `search`, a fetch and so a pipeline, promote and "Use here"
    never see one. It holds half a statement as well: nothing reads its binds before a run or a save.
  - The rule of the two writers is docs' ("Knowledge base"), in `toft.dispatch.writing` for both. A save
    says which draft its text was (`base`, `writer`, `number`), and drops that one in its own
    transaction; one that somebody else typed meanwhile stays. The row stays when its text goes, so
    `edit` only goes up, and a late text brings nothing back. A page that closes as it saves sends its
    text once more, as a later one: what a query of the typed name holds by now is no draft of `new`.
  - A page saves by the query's name, and says which query it is of (`of`, its id). When another one has
    the name by now, the save is `QUERY_REPLACED`: the text stays the draft of the query it was typed
    for, and can be saved as a new one, which drops that draft (`draft`). A run of the saved text says
    it too (`id`, as a pipeline's run does), as the page looks for a new name every ten seconds alone.
  - No credential is kept, by the same test as a save's, and one in a string that is not ended yet is
    one too. The draft is the text without the lines that the credential stands on (`left_out`, and a
    warning that names them), so one that is typed slowly costs its line and no more, and what was kept
    of it before goes with the line. When the rest does not pass, or nothing is left, the text is
    refused. The draft of before then goes as well, unless the credential came whole in what is new: it
    may hold the first letters of it. The catalog overwrites what it deletes.
  - *(Call.)* The place is the catalog and no file beside the revisions: one row changes in place, in one
    transaction with the save, a backup has it, and an archived tenant refuses it as any change. After
    a restore the drafts are the backup's, and no text of a page from before follows them.
  - A draft whose query was archived or is gone stays, and `doctor` notes it (`DRAFT_LEFT`). It is no
    finding: only its writer knows whether to throw it away.
- **What a query was run with last** *(ticket 120)*: `query.remember` keeps the profile's name, the rows
  at a time and the kind of each value with the query, for its page. No revision, no run, and never
  a value; "null" and "an empty text" are values.
- **`@last`** is the query saved or renamed last: a read and a fetch name no artifact, as
  toft's other reads.
- **Levels.** From a tenant, personal's queries are read as `personal:NAME`; changing one is
  `PERSONAL_READ_ONLY`, and running one, by its prefix, through `s.personal`, or by asking for
  its text from another operation or a plan, is `PERSONAL_NOT_COPIED` (Copy to use), whose hint
  is `toft use personal:NAME`.

### lookups (`toft-lookups`)

Ported from `git show dc3289409f21:src/debox/registry/lookups.py`. Small named reference
values.
- **Everything runs in main.** `LookupCatalog`, with its search index of each lookup's name,
  description, tags and value.
- **Operations:** `set`, `get`, `list`, `remove`, `search`, `copy` and `doctor`. Planners read values
  with `ask lookups.get(name)`, which alone makes `lookups` a feature of the job (see
  "Planning a call: features"). History, diff, export and import are not ported *(ticket 73)*.
- **A value is JSON, at most 1 MiB** *(ticket 73)*. The param is `data` (`value` is
  dispatch's own keyword). A value JSON cannot hold is `INVALID_VALUE`. The Dispatcher's
  check of `data`'s declared type refuses a date, a set or bytes as the whole value, since a
  params field is never `Any`, and one nested deeper than core's `MAX_NESTING` (100), as
  `INVALID_PARAMS` with the JSON types or the limit in the hint (settled in review); JSON
  text given with `--json-value` is refused in the same words once read. A word on the CLI is text (`007`
  stays `007`). Run history keeps a value's size, never the value.
- **No credential in a lookup** *(ticket 73)*. A key that names or holds a secret, and a text
  that holds a credential (a URL with a login, a connection string, a token), is
  `SECRET_IN_SETTINGS`, by the vault's rule (`holds_credential`, `is_secret_name`).
- **Names are catalog rows, not files** *(ticket 73)*: the row name rule
  (`validate_row_name`), the segment's pattern without Windows' file rules.
- **Levels** as artifacts' *(ticket 73)*: from a tenant, `personal:NAME` reads personal's,
  read-only, by hand; list and search give personal's after the tenant's and leave an
  outdated personal out with a `CATALOG_OUTDATED` warning.
- **Copy to use** *(owner, 2026-12-22)*: a tenant's runs and jobs use only its own lookups.
  `get personal:NAME` with a caller (a plan's `ask`, another operation's call) is
  `PERSONAL_NOT_COPIED`, whose hint is `toft lookups copy personal:NAME`. `lookups.copy`
  (S1, main) copies the value, tags and description into the tenant, keeping
  `derived_from: personal:NAME` in the row (a lookup is no artifact, so there is no link);
  copying again refreshes the copy, and a lookup of that name that is no copy is never
  overwritten (`LOOKUP_EXISTS`, `--to` names the copy). `list` and `search` never give a value; a
  search's snippet is a few words around the match, and a lookup named by the words ranks
  first.
- **Doctor** *(ticket 73)*: `SEARCH_INDEX_STALE` (`--repair` makes the index again from the
  rows) and, from a tenant, `CATALOG_OUTDATED` for personal's.

### httpapi (`toft-httpapi`)

Ported from `git show dc3289409f21:src/debox/modules/api/`.
- **Features.** `httpapi`, with pyarrow for the result, and `httpapi[http]` for the platform:
  HTTP through the standard library as on main, so it installs nothing. The client itself is
  `toft.dispatch.http`, which mail uses too *(ticket 76)*.
- **Connector config.** `HttpConfig(timeout_s=30, retries=2, page_size=None)`. The module's own
  config caps what a server can send: `max_pages`, `max_page_bytes` and `max_download_bytes`.
- **Profile settings** *(ticket 74)*: `base_url`; `login` (`none`, `bearer`, `basic`,
  `api_key_header` or `oauth_client`) with that login's own settings; and one
  `header_NAME` for each header more. They are flat, and named so, by the vault's rules: a
  setting is one value, and none is named like a secret (the old `auth`, `token_url` and
  `headers` were).
- **Operations:**
  - `connector_schema` (main);
  - `probe(profile)` (runtime);
  - `fetch_*(profile, path, method="GET", params={}, body=None, paginate=None, format=None)`
    (runtime). It replaces `fetch`.
    - JSON is flattened to Arrow as on main, and the request templates are ported.
      `fetch_many` asks for pages as it needs them, and `fetch_one` asks for the first page
      only.
    - With `format=` (`csv`, `xlsx`, `parquet`, ...), the response is a file, and the call is
      a shortcut: `download` into the temp scope, then `files.fetch_*`. It takes the format's
      options (`csv={...}`, ...).
    - It plans the profile and `fetch_targets`. If a template refers to a lookup, it plans
      `ask lookups.get(name)`.
    - Two params more *(ticket 74)*: `binds`, whose values fill `{{name}}` in `path`, `params`
      and `body` as values (a bind in the path stays one part of it), as `{{lookup:NAME}}` is
      filled from a lookup; and `repeat_post`, which says a POST only reads, so it may be tried
      again. A GET always may. `body` is a JSON object or a list.
  - `download(profile, path, method="GET", params={}, body=None, +FileTarget)` (runtime, S1).
    `to_name` defaults to the name in `Content-Disposition`, else the URL's last segment. A
    `to_name` that needs neither is known while planning, so `FILE_EXISTS` is too; otherwise the
    job refuses a bad name before it reads the file, and storage a file already there *(ticket
    74)*.
- **A profile's calls go to its own address only** *(ticket 74)*: the scheme, host and port of
  its `base_url`. `path` is encoded part by part and can't name another. A redirect or a next
  page that leads elsewhere is `OFF_SITE_URL`, and is not followed; a GET follows five
  redirects at most on that address, a POST none. The one other place a secret goes is
  `oauth_client`'s own `login_url`. Both are reached through the proxy the computer is set up
  with, if any, which carries https unread and sees all of plain http: a secret sent over plain
  http is a `SECRET_NOT_ENCRYPTED` warning that says so. An address on the computer itself is
  never asked through a proxy.
- **A secret goes in headers only, and is never part of an address** *(owner, 2026-12-22)*. The
  logs of servers and proxies keep addresses. (`oauth_client`'s client secret goes in the body
  of its token request, and the token in a header.) An API that takes its key only there isn't
  supported. A param named like a secret, or a path or param that holds what can only be one, is
  refused while planning (`SECRET_IN_ADDRESS`), and the hint names `login=api_key_header`.
- **TLS is always verified** *(ticket 74)*. The old `verify_tls` is not ported: a company's own
  authority is added to the computer's trusted certificates, or named in `SSL_CERT_FILE`.
- **A server's answer is untrusted** *(ticket 74)*. Its size, as sent and unpacked, its pages,
  its nesting and its columns are capped; a page asked for twice is `PAGE_LOOP`, as are the
  same records twice in a row for `offset` and `page`; `offset` and `page` end at a page of no
  records or at the API's own `total`, never at a page that is only short; an answer that stops
  short is `RESPONSE_INCOMPLETE`, never a short table. An error names the status and the
  page, never the server's words. An answer that is no JSON, or nests too deep, has codes of its
  own (`ANSWER_NOT_JSON`, `ANSWER_TOO_DEEP`, external): `NOT_JSON` and `JSON_TOO_DEEP` are what a
  caller gave.
- **Not ported** *(ticket 74)*: `verify_tls`, `rate_limit_per_s` (a 429 is waited for instead)
  and `password_env`.

### transfer (`toft-transfer`)

Ported from `git show dc3289409f21:src/debox/modules/transfer/` (sftp).
- **SFTP only** *(owner, 2026-12-22)*. A file over HTTP is `httpapi.download`, or
  `httpapi.fetch_*` with `format=`: a web server has no standard way to list its files, so
  `transfer` could add nothing there, and one platform has one owner, whose settings and
  `probe` its profiles use. An `http` profile given to `transfer` is refused, with
  `toft httpapi download` in the hint.
- **Feature.** `transfer[sftp]` (paramiko) covers the `sftp` platform.
- **The `local` platform is gone *(call)*.** Outside files have one route, `storage.copy_in`,
  which reads local folders and network shares and already checks the path.
  `vault add` refuses one. A profile can still be on it, left by someone's own plugin that owned
  the platform, so a call that names one is `PLATFORM_REMOVED` too *(ticket 75)*.
- **Connector config:** `SftpConfig`, whose one knob is `timeout_s` *(ticket 75)*.
- **Profile settings** *(ticket 75)*: `host`, `user`, `port` (22), `fingerprint` and `base_dir`.
- **The server's key is pinned in the profile** *(ticket 75)*. `fingerprint` holds it as
  ssh-keygen writes it (`SHA256:...`): the old `host_key_sha256`, by a name the vault takes for
  no secret. It is compared before any login is sent. A profile with none is
  `HOST_KEY_UNKNOWN`, and `toft vault test` then shows the key the server presents, for the owner
  to compare with what its administrator says and to keep with `toft vault edit`. So it does for
  a `fingerprint` no key can have, which every other call refuses; another key is
  `HOST_KEY_CHANGED`. Nothing is trusted on first use, a runtime never asks, and no setting turns
  it off. The owner's `~/.ssh` (known hosts, keys, config) and ssh agent are never read.
- **The secret is a password or a private key** *(ticket 75)*, told by its `-----BEGIN` line,
  with the key's passphrase on the line after its last. The old `password_env` and key-file settings are
  not ported: a key is read from memory, and never from or to a file.
- **A server is untrusted** *(ticket 75)*. The names in a folder, the time its listing takes, the
  files and the bytes of a download are capped. A size is the open file's own, and one that comes
  short or grows is `SIZE_MISMATCH`. Links, devices and pipes are never read. An error never
  repeats the server's words, and a name is shown with `?` for a control character. paramiko's
  own time limits don't hold against a server that drips, so each step of it runs in a helper
  thread with a limit. Nor does it doubt a number it is told: a packet above 256 KiB (OpenSSH's
  own limit), a login's questions, a folder's names and a file's attributes are refused by the
  number the server claims, before the key is compared or after. Measured
  on a packet that claims 300 MB and on 2^32-1 questions: 43 and 44 MiB at the peak, where
  paramiko alone took all it was given (1.2 GiB, and 100 MiB more each second).
- **A name on a server is bytes** *(ticket 75)*. One that is no UTF-8 text is a file like the
  others, not an error for its whole folder: the byte is `\xe9` in a report, in `dir` and in
  `name`, and `_xe9` in the name of the file here. It is a lone surrogate inside the plugin,
  never in a param, a report or a catalog. A wildcard in `name` is always one, as in `files`: a
  file called `*.csv` can't hide the others, and is `[*].csv`.
- **Operations:**
  - `connector_schema` (main);
  - `probe(profile)` (runtime), the old `test`: it compares the key, logs in and opens the
    folder the profile starts in;
  - `list(profile, dir="", name=None)` (runtime, S0). `name` may be a pattern. It shows the first
    1,000 names, and counts them all;
  - `download(profile, dir="", name, +FileTarget)` (runtime, S1), the old `fetch`. `name` may
    be a pattern, and `to_name` defaults to each remote file's own name. What can be known of
    all the files is refused before the first byte (`FILE_EXISTS`, two of one name, a cap). One
    that then fails does not stop the others, and the call is partial; a lost connection does.
    A dry run asks the server nothing, so it can't say what a pattern matches, and its report
    says that a file that isn't there would fail *(ticket 75)*;
  - `fetch_*(profile, dir="", name, format=None, ...)` (runtime, S0): the shortcut for one
    remote file, with `FileSource`'s read options.

  The remote side is named like a file in storage, with `dir` and `name`, so the two read
  alike *(call)*.

### mail (`toft-mail`)

Ported from main's transfer `owa` type (`git show
dc3289409f21:src/debox/modules/transfer/types/owa.py`).
- **Features.** `mail` reads the rows of an attachment. `mail[owa]` is Exchange Online (what
  Outlook on the web shows) through Microsoft Graph, over HTTP with no driver, and `mail[ews]`
  adds exchangelib (Exchange on the organisation's own servers).
- **Sign-in, with nobody there** *(ticket 76)*. A job never asks. On `owa` a profile's `login` is
  `oauth_client` (the default: an app registered in the organisation's Entra ID signs in for
  itself, and the secret is its client secret) or `oauth_device` (a person signed in once, outside
  toft, and the secret is the refresh token that left: 90 days at most, and what a renewal gives
  is not kept, since a job can't write to the vault). Debox's `oauth_device` asked for a code
  while it ran; that half is gone, and its commands are in the plugin's README. The other settings
  are `mailbox`, `tenant_id`, `client_id`, and `login_url` and `graph_url` for Microsoft's other
  clouds. On `ews` they are `mailbox`, `server` and `user`, and the secret is a password, over
  NTLM and TLS alone; Exchange Online is refused there, as Microsoft is turning it off. An app
  that signs in for itself is held to one mailbox by a role in Exchange Online with a scope, and
  no `Mail.Read` in Entra ID, which would add every mailbox: the README gives the commands.
- **Only read** *(ticket 76)*. Every request to Graph is a GET. exchangelib can also delete and
  answer, so each request of its is looked at just before it leaves: one that is not of the five
  operations that read, or goes to another server than the profile's, is not sent. The same guard
  counts an answer as it comes, and hands exchangelib only whole ones: it would read what it can
  of a page that broke off. Where exchangelib is built otherwise than the guard knows, nothing is
  sent.
- **Which messages have attachments** *(ticket 76)*. The server's word for it is never taken: it
  says no of a message whose attachments are all marked as part of its text, as some programs mark
  a PDF. Graph brings each message's attachments along, a hundred messages a request, or is asked
  for each message's where it does not. On `ews` a search gives neither them nor a sender's
  address, so each page of a hundred messages is asked for again by their ids. A message that can't
  be read is listed with what is known of it, and a warning says so.
- **What a file is called** *(ticket 76)*. Two messages can each hold `invoice.pdf`, so a file is
  named after its attachment and its message: `invoice_20261204-3fa9c1d2.pdf`, the day it came and
  a short form of its id; the second of a name in one message ends in `-2`. It is always so, not
  only when two meet: then `if_exists="skip"` knows each again in every later call. `list` shows
  the same label, and `messages` takes it.
- **Operations:**
  - `connector_schema` (main);
  - `probe(profile)` (runtime);
  - `list(profile, folder="Inbox", since=None, query=None)` (runtime): messages, as a report, the
    newest 100. `folder` is a name or a path (`Inbox/Invoices`), and `query` words in the subject
    or the sender, matched by toft: the platforms' own searches find different things;
  - `download(profile, folder="Inbox", since=None, messages=(), query=None, attachment=None,
    +FileTarget)` (runtime, S1): attachments, optionally filtered by the `attachment` name
    pattern. It was `fetch`. Pictures shown in a message's text come only with a pattern, and a
    message or a cloud file's link that is attached is named in a warning *(ticket 76)*;
  - `fetch_*(profile, folder="Inbox", since=None, messages=(), query=None, attachment=None,
    format=None, ...)` (runtime, S0): the shortcut for one attachment, with `FileSource`'s read
    options.

## Toolkit and kits *(owner)*

A kit is a toolkit item (`toolkit/tools/<name>/` or `toolkit/utils/<name>/`). There are 183
today: 51 connection tools and 132 utilities. The toolkit is a separate project (`toft-kit`);
its folder rules are in `toolkit/tools/README.md`. toft reaches the toolkit only through the
`toolkit.*` handlers and the Dispatcher.

### What stays

- **A kit is still a quick-fix script *(owner)*.** `uv run csvdoctor.py ...` works on any
  machine, with its `.env`, its command line and its `--json` report, as today.
- **A kit never imports toft or `toft_kit`.** Its folder keeps exactly the files the toolkit
  README lists. Everything below lives inside `<name>.py`.

### What each kit adds: an importable interface, like a module *(owner)*

```python
@dataclass(frozen=True, kw_only=True)
class Config:          # its settings: what .env holds today (secret fields marked)
    host: str = ""
    password: str = field(default="", metadata={"secret": True})

@dataclass(frozen=True, kw_only=True)
class Params:          # its inputs: what the command line takes today
    source: Path = field(metadata={"file": "input"})
    out_dir: Path = field(metadata={"file": "output_dir"})
    delimiter: str | None = None

def process(config: Config, params: Params) -> dict:
    """The work only: no .env, no argument parsing, no printing, no choosing paths."""
```

- **Only the process *(owner: "drop the instant part, keep the process")*.** `process` gets
  everything as arguments and returns the report. It never reads `.env`, parses arguments,
  prints, or picks where files go. Whoever calls it decides the paths.
- **The standalone script becomes a thin shell over it.** The shared block (edited in
  `template/`, copied by `sync_common.py`) gains `run_standalone(Config, Params, process)`:
  `.env` → `Config`, the command line → `Params`, local paths as given, then `process`, then
  the report printed as today. A kit then writes only `Config`, `Params` and `process`.
- **Files are marked, not handled.** A `Params` field marked `file: input` is a file the kit
  reads, `file: output` one it writes, and `file: output_dir` a folder it writes into.
- **The light part.** A kit with the interface has a table `[tool.kit.interface]`, so toft
  knows it is ready, and its tier, without reading the script: `writes` (`true`, or `"fix"` for
  a kit that writes only when a target is named), `platform` when it has settings, and `settings`
  for a setting whose name differs in a profile. A kit imports its drivers lazily (the shared
  `need()`), so importing its script is cheap.

#### Settled when it was built (Task 32, ticket 77)

The kit interface in the toolkit. debox planned it as Task 32 and never built it; toft built
it as ticket 77, with the first batch of kits (csvdoctor, filecrypt, fixedwidth, jsonflatten,
netpath, pdftools, regextest, splitfile, xmltable).

- **`.env` keys follow the command line.** A `.env` key that is an argument's default is a
  `Params` field marked `env`: left out on the command line, it takes its `.env` value. An
  argument given always wins, even as `0`, empty or false. Main read some of them as
  `args.x or env.x`, so a `0` or an empty value there took the setting; now it is what the
  person typed (`fixedwidth --skip 0` skips none, `splitfile --max-files 0` allows no part,
  `jsonflatten --sep ""` takes the default dot, not `JSONFLATTEN_SEP`, and `netpath --count
  0` is refused: zero tries measure nothing). `Config` holds only the settings with no
  command-line twin, so five of the first batch have an empty `Config`.
- **`.env` paths are relative to the kit's folder**, as every kit's README already said. Run
  from another folder, a relative `CSVDOCTOR_FILE` (and the like) is now `FILE_NOT_FOUND`;
  before, it was read from the folder the person stood in.
- **The report is printed as before.** The kits keep their output, exit codes and `--json`
  `result`, failures included: a failure after some findings carries them (`with
  carrying(found):` in `process`), so the diagnosis, its warnings and `--json`'s `result`
  survive a refused write, unreadable XML, or Ctrl-C (exit 130). A missing input keeps the
  kit's own words (`run_standalone(..., missing=(message, hint))`), paths print as typed,
  and a `.env` value that cannot be read is reported after a missing input and after an
  input file that does not exist, as before.
- **Progress lines.** A kit that printed as it worked (netpath, regextest, pdftools' merge)
  takes `process(config, params, progress=None)` and calls `progress(line)` for each line;
  `run_standalone` passes a function that prints it at once. `process` itself never prints.
  Called from Python, `progress` is left out or is the caller's own.
- **Field metadata does what the hand-written code did.** `range` (a `.env` whole number's
  bounds, named in the message), `seconds`, `placeholder_ok` (a `<placeholder>` counts as
  unset), `by_hand` (a function of the given values that fills in a field a person left out,
  such as an output beside the input, so `process` always gets a real path; its docstring
  says how, for the README), `choices: False` (a `Literal` that takes any text, so the kit
  refuses it in its own words) and `command_line: False` (no argument of its own). The
  command line keeps its old ranges: a `.env` value's range does not bind the argument.
- **pdftools' outputs.** `-o` names a file for merge, pages, rotate, text and tables to
  `.xlsx` (`output`, marked `output`) and a folder for split and tables as CSV (`folder`,
  marked `output_dir`, with no argument of its own: `prepare` moves `-o` there). The
  command line is unchanged.
- **Help names the keys.** The help of an argument marked `env` ends with its `.env` key,
  which `setting_key` adds (`--skip SKIP  header lines to skip (FIXEDWIDTH_SKIP)`), so
  `--help` names keys that main's help left out.
- **Hints from `process`.** A failure raised with no hint takes its code's hint from
  `ERRORS` however `process` is called, and a hint written in `process` names the field and
  its flag (`given_as(Params, "force")` gives "`force` (--force)"). A setting that cannot be
  read says "Fix <KEY> in .env, or leave it empty for the default.".
- **The contract check runs for every kit**, tools included: a tool's `SHOW_INFO` and
  `SHOW_PERMISSIONS` are its own, and its `RULES` list `MISSING_INPUT` for a required field.

### How toft runs a kit *(call on the details)*

- **One operation per kit: `toolkit.<kit>`.** For example `toft toolkit csvdoctor ...`, or
  `s.toolkit.csvdoctor(...)` in a notebook. The `toolkit` plugin builds the handler from the
  kit's interface:
  - **params:** the kit's `Params` fields, checked like any toft `Params` (`INVALID_PARAMS`,
    prompts, completion). The first `file: input` field becomes a `FileSource`; a second, or
    one of several files, takes `SCOPE:DIR/NAME` or an outside path. The outputs become one
    `FileTarget`: its name is the main output's, and the others go beside it.
  - **config:** the kit's `Config`, filled from a vault profile (`profile=`) by field name.
    `[tool.kit.interface]` maps names that differ. Secret fields come from `vault.secret` and
    are never recorded; a kit with several takes them from one JSON secret.
  - **files:** storage resolves the inputs to read paths and gives the outputs paths in the
    call's temp scope. After the call, storage moves the outputs into place (`FileTarget`).
  - **tier:** S0 for a kit with no outputs, S1 otherwise.
  - **result:** the kit's report, as an `Item`, plus the files written.
- **Where it runs.**
  - In main, when every dependency is one main has: the standard library, `requests`,
    `cryptography`, `defusedxml`, DuckDB and pyarrow.
  - Otherwise in a runtime with the feature `toolkit[<kit>]`, which installs the kit's
    dependencies and records that the runtime can run it. It is planned like any call.
- **The catalog is light *(call)*.** `toolkit.list`, completion and `toft --help` read
  `[tool.kit]` with `tomllib`. A kit's script is imported only when its operation is planned or
  called: importing 183 scripts at start-up would be slow.
- **A kit without the interface yet** is listed, but calling it fails with `KIT_NOT_READY` and
  a hint to run it standalone (`uv run`). Kits get the interface in batches, the most used
  first *(call)*.
- **Pins.** Kits' dependencies are pinned like plugins' (option A): the plugin has an extra for
  each kit, which `scripts/gen_kit_extras.py` writes from the kit's own `pyproject.toml`
  (`--check` in CI), so `uv.lock` holds them.

#### Settled when it was built (ticket 78)

- **How an operation is made.** When the plugin loads, it reads the index of the kits and
  makes one handler class for each. The class's params are late (`toft.dispatch.LateParams`): the
  kit's script is loaded when the operation is described, planned or run, and never before. A
  generic `toolkit.run` with an alias for each kit was the other way: it would have given all
  kits one tier, one place to run and one name in run history. The numbers are in PR 76.
- **One bad kit breaks only itself.** A `[tool.kit]` that can't be read leaves its kit out, with
  a warning `toolkit.list` and `toft doctor` show. A script that can't be loaded is
  `KIT_BROKEN` when its operation is described or run, naming the exception's type and the line.
- **One index, `toolkit/kits.json`**, holds what toft needs of each kit's `pyproject.toml`,
  and what each plugin's extras are. `scripts/gen_kit_extras.py` writes it, and its `--check` in
  CI refuses an old one. Every toft command starts from this one file: reading the kits'
  183 files took about 80 ms of processor time a command, and the index takes 14. The index has each file's hash, and
  toft compares it when it uses the kit, so an edited kit never runs by the old index
  (`KIT_INDEX_STALE`, when its packages or its interface changed); `toolkit.list` and
  `toft doctor` read the kits themselves, and name each that changed.
- **What a kit says is shown, and not kept.** Its result, warnings and error message may hold
  data, so they are in the report alone. An error keeps its code, with the meaning and the hint
  that the kit's `ERRORS` table gives it. A param that holds data is marked `unrecorded`
  (regextest's lines).
- **What a kit prints is the run's log**, in main as in a job: scrubbed of the profile's secret,
  on stderr, never on stdout where `--json`'s document goes.
- **An input is looked at again after the run.** toft can't keep a script from writing to a
  file it may read, so one whose size, time or (up to 1 MiB) content changed fails the call
  (`KIT_CHANGED_INPUT`), and nothing the kit wrote is moved.
- **An output is refused before it is moved** (`KIT_OUTPUT_REFUSED`) when its name is one
  storage would not take (`../x`, `CON`, `a:b`, one not in composed form) or holds the profile's
  secret, when two are one file on Windows, or when it is a link, a hard link too, or lies
  outside the call's temp scope. Then none is moved. The error says which by its place, since
  history keeps it; the report's `file` has the name.
- **A `.env` setting's range is the setting's alone.** Through toft, as on the kit's own
  command line, it does not bind the argument the setting is the default of.
- **A kit's platform names its settings**, so `vault.add`, `edit` and `import` refuse a setting
  the kit has not (`SETTINGS_INVALID`). A connector's config says which settings its profiles
  take with `ConnectorConfig.profile_settings()`; None leaves it to the plugin that uses one.
- **A job defers a `storage.write_file` for each file.** One deferred `storage.write_files` can't take
  their place: only the kit knows its files' names, and a grant for a folder allows
  `storage.write_file` alone, matched file by file. Main writes them in parts of a hundred ("How long
  many small files take"). In main a kit's files are one call.
- **Three kits need only `tzdata`** (cronexplain, epoch, tzconvert). Main has it on Windows
  alone, so they run in a runtime everywhere.
- **Progress lines are not passed on yet**: a call's report comes when it ends.

### The main notebook's kits *(owner)*

- **Main adds `requests` and `cryptography`.** `re` is part of Python already.
- **Then 76 kits need nothing more:** 61 use only the standard library, 5 use `requests`, 6 use
  `cryptography` and 4 use DuckDB. The main notebook can call them with no install:
  `s.toolkit.regextest(...)`, `s.toolkit.netpath(...)`.
- **The others** (107 of 183) run in a runtime, after
  `toft runtimes install NAME --kit pdftools` or automatically, as any call does.

### Special file handling is a kit *(owner)*

Internal file → internal file is native for archives (`files.unpack`, `files.pack`). Files that
need special handling go through a kit, which is called like any processor, for example:
- `csvdoctor`: repairs a broken CSV into clean UTF-8;
- `filecrypt`: decrypts a file (its passphrase from a vault profile);
- `fixedwidth`: turns a mainframe extract into CSV or Parquet, using a layout file;
- `pdftools`: takes the tables out of a PDF;
- `xmltable`, `jsonflatten`: turn XML or nested JSON into CSV;
- `splitfile`: splits a big CSV.

`toft toolkit csvdoctor landing in/orders.csv --to-scope clean` reads the input through
storage, runs the process, and storage puts the repaired file in `clean`.

### The toolkit plugin (`toft-toolkit`)

- **Catalog operations, in main:** `list`, `show`, `bundle`, `verify`, `cache` and `doctor`,
  ported from the old toolkit operations. `bundle` was `fetch` *(call: "fetch" now means
  fetch_*)*.
- **One operation per kit:** `toolkit.<kit>`, in main or in a runtime (see "How toft runs a
  kit").
- **Bundles.** `toolkit.bundle` downloads uv, Python and wheels to build zips for other
  machines. That is its purpose, not a runtime install, so it isn't routed through
  `storage.env_download` *(call)*.
  - Its cache is `cache/` in the `toolkit` module scope. `TOFT_KIT_CACHE` moves the cache of the
    `kit` command, which knows no tenant, and never this one.
  - Zips go to `dist/` in that scope, or to a user scope through `storage.write_file`.
  - Both stay under `TOFT_HOME`.
- **The tool catalog *(owner)*.** The console's Tools screen lists every operation
  (`Dispatcher.operations`) and every kit, each with a run form built from its typed params
  (`params.describe`), and the presets saved for it (see "Runs"). Only kits that fit a
  flow run through toft; the rest stay in the toolkit and are run by hand. *(Calls, ticket 101:)*
  - The list is what a call at that level may name: not the operations toft hides, nor a tenant's
    own (`tenant.create`), which run at no level. An operation no form can call (rows for code, the
    owner's editor) is listed all the same, and its page says where it starts. A kit that is not
    ready has its standalone command there.
  - The list says of each whether it only reads, keeps the owner's data as it is, changes things, asks
    first, or asks twice: one rule of the server's, which every page uses. An operation that
    changes nothing toft keeps but loses something (`notebook.stop`) is marked with those that change,
    and so is an S0 one that changes something when a param asks it to (`Handler.changes_with`),
    which says so: "reads; --repair changes".
  - Loading the screen reads, and records no run. What a form holds becomes a preset or a command
    without a run too, and both ask for what history never keeps, such as a secret.
  - A preset runs from its own page, filled in, and not from the operation's form: that page runs it only
    as it showed it.

## Projects

A project is a storage scope of kind `project` (see "Where work runs" and "Project boundary
strength"). It has a kind (library, component, prototype, experiment, benchmark, script and
so on) and a stage, and the owner works on it in VS Code (ADR 0005).

### The project template *(owner)*

`storage.create --kind project` takes `ProjectConfig(python, dependencies, tasks, env, secrets,
purpose, classification, kind)`. It writes a project where everything is already connected,
then runs `git init` with one first commit. Without git installed it fails with
`NOT_INSTALLED` and a hint.

- **The package is installed into the project's own venv.** `pyproject.toml` has a build
  setting, so `uv sync` installs `src/<package>/` in editable mode and `import <package>`
  works in tests, notebooks, scripts and the debugger without path tricks. (The scaffold built
  in Phase 2 has no build setting; this changes it on purpose.)
- **In `pyproject.toml`:**
  - a `dev` dependency group: ruff, pytest, pytest-cov, ipykernel (so notebooks run on the
    project's venv) and debugpy (for debug runs), each with a lower bound and a cap on the
    next major;
  - `[tool.ruff]` with toft's own settings (line length 100, rules `E F I B UP SIM`);
  - `[tool.pytest.ini_options]` with `testpaths = ["tests"]` and coverage of the package;
  - default project tasks under `[tool.toft.tasks]`: `lint = "ruff check ."`,
    `format = "ruff format ."` and `test = "pytest"`. Tasks the owner passes in
    `ProjectConfig.tasks` are added next to them, and win on a clash.
- **`tests/`** with a `conftest.py` and one passing test for the package, so `test` succeeds
  from the start.
- **`.vscode/`:**
  - `settings.json`: the project's `.venv` as the interpreter, Test Explorer on `tests/`, ruff
    as the formatter on save, notebooks on the project's venv, caches hidden from the file
    tree; no path of the machine (uv is on the owner's own PATH, where toft found it);
  - `launch.json`: attach to a debug run toft starts (see "Secrets, debugging and VS Code"),
    and debug the current test file;
  - `tasks.json`: buttons that call `toft` by name, from the owner's PATH (outside the
    project's venv and variables), so their results are recorded: lint, format, test, sync,
    lock, add a package, and a debug run. They name the tenant or `TOFT_HOME` only when toft
    would not take them by default, and the file is then git-ignored. The template makes
    each button, and "attach", once its operation exists *(ticket 37 review)*;
  - `extensions.json`: the recommended extensions (Python, Pylance, Ruff, Jupyter).
- **Folders and files:** `src/<package>/`, `notebooks/`, `inputs/` and `outputs/` (data
  exchanged with main, git-ignored but kept as folders), `AGENTS.md` pointing coding agents
  at the context package and the project's rules, a `CLAUDE.md` that imports it, `README.md`,
  `CHANGELOG.md`, `.editorconfig`, `.python-version` and `.gitignore` (which also ignores
  `.toft/`).
- **No git hooks.** toft runs git with hooks off (see `storage.git`), so the template adds
  none; lint and test run as project tasks.
- **Extras per kind:**
  - `library`: ready to build (`storage.build`) and version; the CHANGELOG is used from the
    first release;
  - `script`: a command entry point (`[project.scripts]`) for the package's `__main__`;
  - `prototype` and `experiment`: a first notebook in `notebooks/`;
  - `benchmark`: a `benchmarks/` folder with one benchmark run by a `bench` project task.
- **The context package.** `storage.context SCOPE` writes read-only copies of the project's
  linked designs, documents and decisions, and its open tasks with their descriptions (where a task's acceptance criteria go),
  into `.toft/docs/` (git-ignored), refreshed on request and never read back (ADR 0003). The
  copies come from `docs` and `work` through child dispatch.
  - **Settled when it was built** *(calls, ticket 63)*: any link but `mentions` counts, whichever
    way it leads. The copy is what the document's page shows, a draft too, with what looks like a
    secret hidden. toft knows its own files by their first line and touches no other there.
    "Read-only" is the mark on the file, taken off for the refresh: no lock. A new project has the
    folder with a line on how to fill it, as its `AGENTS.md` sends agents there. A project whose
    `.gitignore` does not name the folder is warned of, and toft leaves that file to the owner.
  - **What is personal's is copied into a tenant's project only when the owner picked it**
    *(owner, 2026-12-25, ticket 63)*: a document, a design, a decision or a task that is linked to
    the project, or to a design it implements *(call)*. The box "Start a project" lists them with a
    box each, not ticked, and says where the copy goes; `toft docs start-project` and
    `toft storage context` take their names (`--bring`). What is not picked is said by name in the
    answer, and the folder has no word of it, its title in a link included. The design a project is
    started from always goes in. The choice is kept with the project in storage's catalog, never
    read from the folder (ADR 0003): a refresh brings the same ones and no new one, `--take-out`
    takes one out again, and a start that is gone on with after a kill keeps it. A copy says in its
    first lines that it is personal's. In personal's own projects everything linked is copied.
    The original of a copy that Use here made is offered nowhere *(call, ticket 98)*, as the tenant
    has its text: the link with a `revision` tells it, and any other link to it still counts.

`uv run` installs the `dev` group the first time a task runs, from the index, as projects
always do. A project's environment never installs from the package store *(owner: strict
separation)*.

### Running project tasks

`storage.run SCOPE TASK` runs a `[tool.toft.tasks]` entry in the project's environment with
its approved secrets. It records the exit code and fails with `TASK_FAILED` when the task
does. Secrets the project asks for must be approved first (`SECRET_NOT_APPROVED`).

- **What a task prints arrives as it is** *(mend `what-a-task-prints`)*. toft reads it through a
  pipe, and a Python on Windows writes a pipe in Windows' own encoding: `Xin chào, tiếng Việt`
  ended a task with a `UnicodeEncodeError` that ran well in a terminal. So a Python among what toft
  starts there writes UTF-8 (`PYTHONIOENCODING`, for its three streams alone: how it opens a file
  stays its own). What another program writes in Windows' encoding is read as that.
- **No line of a secret does** *(the same)*. A secret of several lines (a private key) is hidden by
  its lines too, for the terminal and the log show a program's words line by line, often with
  something before each. Of a JSON secret each password in it is one, by its name or its look. A
  line of fewer than 8 characters stays: it may be any text's. So it is wherever toft hides a
  secret: `toft.core.redact`, `parts`.

### Storage as the Makefile *(owner)*

Main runs everything a project needs through storage, so code in the project never needs
to reach toft. VS Code's buttons call `toft` by name from the owner's PATH, outside the
project's venv and variables.

| Operation | Tier | What it does |
|---|---|---|
| `storage.lint SCOPE [ARGS...]` | S0 | runs the project's `lint` task |
| `storage.format SCOPE [--check]` | S1 | runs the `format` task; `--check` only reports (passes `--check` to the task) |
| `storage.test SCOPE [ARGS...]` | S0 | runs the `test` task, extra arguments passed on (`-k name`) |
| `storage.debug SCOPE TASK` | S1 | runs a task under debugpy, waiting for VS Code to attach |
| `storage.git SCOPE ARGS...` | S1 | runs git in the project's folder: `status`, `diff`, `log`, `add`, `commit`, `switch`, ... |
| `storage.uv SCOPE ARGS...` | S1 | runs any uv command on the project (below) |
| `storage.add SCOPE PKG...` / `storage.remove SCOPE PKG...` | S1 | `uv add` / `uv remove`, then sync |
| `storage.sync SCOPE` / `storage.lock SCOPE` | S1 | `uv sync` / `uv lock` |
| `storage.upgrade SCOPE [PKG...]` | S1 | upgrades the lock (all, or the named packages), then syncs |
| `storage.outdated SCOPE` | S0 | the packages with newer releases |
| `storage.python_pin SCOPE VERSION` | S1 | pins the project's Python, then syncs |
| `storage.project_reset SCOPE [--dry-run]` | S1 | clears caches and makes `.venv` again from the lock; the old one stays until the new one is whole |
| `storage.build SCOPE` | S1 | `uv build` into `dist/` |
| `storage.project_status SCOPE` | S0 | Python, packages, outdated ones, git branch and changes, and the last lint and test results |
| `storage.command SCOPE ARGV...` | S2 | main's escape hatch: runs one command in the project's folder, recorded. uv and git stay on its PATH, so `command -- uv ...` goes around `storage.uv`'s refusals: that is what an escape hatch is for, and why it is S2 and recorded |
| `storage.open SCOPE` | S0 | opens the project in VS Code |
| `storage.context SCOPE [--bring NAME] [--take-out NAME]` | S1 | writes the context package; `--bring` and `--take-out` say what of personal's goes into it |
| `storage.project_update SCOPE [--dry-run]` | S1 | adds the template's missing parts to an existing project |

- **They run with the project's clean environment** and record the exit code. The task-based
  ones use the project's approved secrets and fail with `TASK_FAILED` like `storage.run`.
- **Status reads the project's own files** (the lock, `pyproject.toml`, git), so it stays
  right when the owner adds a package in VS Code's terminal. The last lint and test results
  are those of runs toft started.
- **A missing task** (a project made before the template) fails with `TASK_NOT_FOUND`. The
  hint shows the line to add, and names `toft storage project_update SCOPE`.
- **Every one of them refuses a scope that is not a project** (`NOT_A_PROJECT`), a runtime
  included.
- **`storage.uv`** runs uv on the project, never beyond it. The first argument must be a uv
  command, not an option. It refuses commands that reach beyond the project: `uv tool`,
  `uv self`, `uv cache`, `uv python install` and `uv python uninstall`, and `--project`,
  `--directory` or `--cache-dir` pointing at another folder (`UV_COMMAND_REFUSED`, with the
  hint naming what it may run).
- **`storage.git`** runs the git on the machine, with toft's safe settings: the repository's
  hooks and fsmonitor stay off, so a copied-in project can't make toft run a command hidden
  in `.git/config` *(call)*.
  - The first argument must be a git command, not an option, so a call can't switch hooks
    back on with `-c`.
  - `push` and `pull` use the owner's own git setup (credential helper, SSH keys). toft
    stores no git credentials.
  - Without git installed, it fails with `NOT_INSTALLED` and a hint, as project creation does.
- **`storage.project_update`** adds only what is missing: the build setting, the `dev` group,
  the ruff and pytest settings, the default tasks, `tests/`, `.vscode/` and the agent files.
  It never changes a line the project already has, and `--dry-run` lists what it would add.
  It commits nothing; the owner reviews the change with `storage.git SCOPE diff`.
- **`storage.open`** needs VS Code's `code` command. Without it, it fails with `NOT_INSTALLED`
  and a hint, and every other project operation still works.
- **Removed:** `storage.notebook`. Project notebooks run in VS Code on the project's venv.

### Secrets, debugging and VS Code *(owner)*

- **Secrets reach a project only through runs toft starts:** project tasks, tests, and debug
  runs. VS Code's own Test Explorer, terminal and notebooks get none. Project notebooks take
  their data from `inputs/`.
- **Debugging with secrets.** `storage.debug SCOPE TASK` starts the task under debugpy,
  listening on `127.0.0.1` and waiting for a client, with the approved secrets in its
  environment. VS Code's "attach" configuration connects to it.
- **One debug port per project** *(ticket 39 review)*. Chosen once when the project is made
  (at random from 20000-29999, so two tenants' projects seldom share one; never one another
  project of the tenant has), kept in the storage catalog (`project_ports`), written into
  the project's `launch.json` and used by `debug` (`--port` overrides it). Two projects
  debug at once, and project B's Attach never joins project A's waiting run with A's
  secrets. A project made before toft kept one gets one on its first `debug` or
  `project_update`.
- **debugpy has no authentication.** While a debug run waits, any process of the owner's can
  attach to it, and so reach its secrets. That is in line with "prevents mistakes, not
  hostile code" (see "Project boundary strength"): the port is on `127.0.0.1` only, and the
  run waits only while the owner debugs.
- toft never writes a secret into a project's files: no `.env`, no `launch.json` value.
- **`storage.open` hands VS Code main's variables without main's venv** *(ticket 39
  review)*: no `TOFT_*`, `VIRTUAL_ENV`, `UV` or `UV_*`, and main's venv off `PATH`, so VS
  Code's terminals and Python find the project's venv. Its buttons call `toft` by name: when
  main's venv held the only one (`uv run toft`), `PATH` starts with a folder holding that
  launcher alone, `temp/projects/<scope id>/launcher` (no python, no pip). With none to give,
  `open` warns `TOFT_NOT_ON_PATH`.

### Project QoL

- Scope names complete in the shell, `@last` works, and `--json` everywhere.
- In a terminal, `toft storage run SCOPE` with no task asks which task to run, and lists the
  default ones.
- The console's project page shows the status, the last lint and test results, git state,
  linked designs, tasks and initiative, the README and a read-only file tree, with buttons
  for these operations and "Open in VS Code".
- `toft doctor` reports projects whose template is missing parts, with the `project_update`
  command, and a missing `code` command (once: `notebook.doctor`'s `VSCODE_NOT_INSTALLED`).

## Pipeline (`toft-pipeline`)

### What a pipeline is

- **Its job: helping with data *(owner)*.** A pipeline chains processors (module operations
  and kits) in a saved, reviewable document, and shapes the data between steps. It reaches
  sources and files only through those processors.
- **A catalog of pipelines, run by hand *(owner)*.** A pipeline is a graph of steps (handles give
  fan-in, fan-out and joins). Saved pipelines are kept in the catalog and run when the owner
  runs them: `toft pipeline run NAME`, or `p.run()` in a notebook. There is no scheduler.
- **Two faces of one library.** Direct functions in `toft.pipeline`: each takes an Arrow
  table, or several for `join`/`union`, and returns an Arrow table; check functions return
  findings instead. Saved pipelines are built from the same steps.
- **Three ways to build one pipeline**, all saving the same document:
  ```python
  Pipeline("orders_daily", [source(...), trim(), map({...}), write("sales.orders")])  # list
  Pipeline("orders_daily").source(...).trim().map({...}).write("sales.orders")        # chain
  o = p.source(...); c = p.source(...); p.write(p.join(o, c, on="ID"), "x.y")          # handles
  ```
  In the list and chain forms each step takes the previous step's output. Handles allow
  fan-in, fan-out and joins. The names are `toft.pipeline`'s: `toft.pipeline.Pipeline`, and in a
  list `toft.pipeline.trim()`, as a direct function called without a table is a step
  *(ticket 84)*.
- **`p.dry_run(rows=None, vars=None)`** reads at most `rows` from each source (by default
  `PipelineConfig.dry_run_rows`, 1000) and runs every step, with `vars` as `p.run` takes them. It computes variables and
  evaluates checks and contracts, and writes nothing. For each step it reports the row count,
  output columns and types, 5 sample rows, timing, and check or contract findings. It says of
  which sources it read the first rows only, and beside each verdict on such rows that it is
  about those *(ticket 83)*. It works on
  a draft too: a pipeline with unsaved changes is passed as `document` (see "Running a
  pipeline: `pipeline.run`").
- **`p.save()`** stores the pipeline in the catalog as an immutable revision.
  `pipeline.load(name, rev=None)` returns it. `p.run(**vars)` executes it; a draft is refused
  with the hint `p.save()`. The CLI is `toft pipeline run NAME [--var k=v] [--rev N] [--dry-run
  [--rows N]]`. `pipeline.list()` and `pipeline.show(name)` list and show pipelines; `show`
  renders the step graph as text and gives each step's args. `pipeline.runs(name)` lists its
  real runs *(ticket 85)*.
- **A saved pipeline is self-contained.** It reruns from any notebook or the CLI with only
  toft, the lakes it names, the vault profiles it names and the saved queries it names, at
  the revisions it pinned (see "The pipeline document").

### Locality (decided by the owner)

**A pipeline is strictly local.** Only the source steps (`source`, `api`) reach a database or
other external system, to bring data in, through their processors. Every other step runs in
the pipeline's own process, in DuckDB or Python, and nothing else leaves the machine.
- **Slices and variables live only inside the pipeline**, in DuckDB and Python. They never
  reach a source query.
- **A source's binds are saved constants or `p.run(...)` overrides**, scalars bound by the
  driver, never slices.
- **Narrowing a pull** uses a scalar bind (`updated_at > :since`), and the pipeline filters
  further locally.

**Where it runs *(owner)*.** Lake reads and writes, DuckDB steps, XML steps, checks and
lookups all run in main, so a pipeline that reads lakes, reshapes the data and writes lakes
runs in main. A pipeline with a source step (a database, an API, a file read with
`files.fetch_*`) runs as one job in its own runtime. Either way it is one dispatch and one
recorded run.

### Approaches considered (what a saved pipeline is)

1. **A declarative document: JSON steps with safe expressions.** *Chosen by the owner*,
   provided the function coverage is wide. It is truly self-contained, diffable and safe to
   load, and a dry run can show every step.
2. **Saved Python (pickles or generated modules).** *Rejected:* it breaks when libraries
   change, can run anything when loaded, and silently captures notebook state.
3. **Declarative plus a `python` step naming a function in a project package.** *Deferred:* a
   possible later addition if the `sql` step proves too narrow. It ties a pipeline to one
   project's environment.

### The pipeline document

- JSON with `{"schema_version": 1, "name", "description", "vars": {...}, "steps": [{"id",
  "op", "inputs": [ids], "args": {...}}]}`. Step ids are generated (`s1`, `s2`, ...) unless
  the user names them. It may name the runtime it runs in (see "Each pipeline's own
  runtime").
- The document is validated when saved and when run. It must be acyclic, every input must
  exist, every op must be known, and every expression must compile, against its input's
  columns when they are known before the run. Loading or showing one that does not pass gives it
  with a warning that says why *(ticket 89)*: a rule that came later never makes a stored document
  unreadable.
- **Dates as words *(calls, ticket 128)*.** `@today`, `@yesterday`, `@today-7`, `@month` and `@last-month`
  are days, and `{date}` in the path of a `file` step is the day of the run.
  - **Version 2.** A document that has one is of schema version 2, as an older toft would take it for a
    text; any other stays 1, with the sha256 it had. Version 1 has no words: its `@today` is a text and its
    `{date}` those letters, for ever.
  - **One more `@` is the text** (`@@today`), and two braces the letters (`{{date}}`). So a document of
    version 1 has an equal in version 2, and is read as that: it runs, loads, is copied and saved again with
    the meaning it had. Rejected: a second meaning kept through every reader, which each would have to ask
    for; and the text as a date from the next save on, which emptied a table and said success. One that is
    given to be saved as version 1 with such a text is refused, with each place, as its writer may mean
    either.
  - **What a variable takes** its value in the document says. A day or a word: a day, a word or null, and
    no other text, as that matches no row. Another text: any text, letter for letter. Null: a word is a day
    and another `@` text is refused, as it is most likely a slip. A slice's: a word is a day, a slip is
    refused, and any other text is one: the slice says which column it cuts and not of what type, so only
    its rows could tell.
- **Settled when it was built *(ticket 81)*.**
  - **Bytes.** Its canonical JSON has sorted keys and no spaces, in UTF-8, and nothing is
    normalized: `1` and `1.0`, or `é` written two ways, are two documents. What would not
    come back as it was is refused: NaN, infinity, a whole number of more than 38 digits, a
    lone surrogate, a key written twice, a fraction a double can't hold.
  - **Reading.** It follows the contracts' rule: an unknown field is ignored, another
    `schema_version` is `UNSUPPORTED_SCHEMA_VERSION`. A field added later is written only when
    set, as `runtime` is, so older documents keep their sha256.
  - **A generated id is the step's place** (`s3` is the third step), or the next number free.
    An id is `[a-z][a-z0-9_]{0,40}` and no Windows device name, since the step's file has it.
  - **No credential, no loosened guard.** `allow_classification`, `password`, `dsn` and
    `connection`, in any case, are refused as arg names: a step's arg, or a field of an
    option block an arg declares. A key its owner names (a column, a lookup's key, a header,
    a bind) and a variable may be called anything.
    - **A text that is a credential beyond doubt** is refused in args, `vars`, the name and
      the description (`toft.core.redact.holds_unmistakable_credential`): a URL with a
      password in its login, a connection string with its password, the password that a
      statement of SQL sets, a token known by its shape, a real `Bearer` or `Basic` token, a
      private key. The scrubber's own rule (`holds_credential`) is not used here: it takes
      `where pass = 1` for a password, which does no harm in a log but would refuse an ordinary
      pipeline.
    - **By its name:** a variable whose name says password, passwd, pwd, secret, token or api
      key holds no text (null, given at run time, is fine). In a source step's mappings,
      `Authorization`, `Cookie` and `X-Api-Key` hold no value, and a name like those
      variables' no text; an option block's mappings are about columns, so they are free.
    - **Not seen:** a password typed alone, or inside an expression
      (`coalesce(password, 'hunter2')`). Nothing tells it from data.
  - **At most 4 MiB,** nested no deeper than a param (100, the document included).
  - **Ops.** Each step kind adds itself to `OPS` (`toft_pipeline.ops.register`) with its
    name, kind, inputs and args, a `Params` class; an op may also say its output's columns.
- **The catalog.** Revisions are rows in `PipelineCatalog`, written once and never
  changed: each is the canonical JSON and its sha256, which tells one document from another,
  numbered 1, 2, 3 within its pipeline *(ticket 82)*. A pipeline has a catalog
  entry and no folder *(owner; changes the earlier design, which kept revision files in a
  `pipeline` scope)*. `PipelineCatalog` indexes documents, revisions and the run index.
  Renaming, archiving and superseding a pipeline go through the artifacts catalog, as for
  every other kind.
- **Settled when it was built *(ticket 82)*.**
  - **The latest revision is the one saved last.** Saving a document the pipeline has kept
    before stores nothing and makes that revision the latest again.
  - **One `UPDATE` touches a revision:** saving a document whose sha256 is recorded puts back
    what was changed by hand in that row, so its text is the one that sha256 is of.
  - **A number is never used twice.** The next is one more than the highest of the latest,
    the revisions and the run index, so a recorded run never comes to mean another document.
    A query's number follows the same rule. It is written once, in `toft.dispatch.named`
    (`next_rev`), as is how both are found by their names and refused.
  - **A pipeline is kept under its artifact's id,** and its name is only the artifact's, so a
    rename changes one catalog. A document is given back under the pipeline's name now. The
    second of two renames of one pipeline at once is `PIPELINE_NOT_FOUND`, as a query's is.
  - **The artifact first, then the revision,** which alone is under the pipeline catalog's
    write lock. A first save that fails, or whose process dies, between them leaves an artifact
    with no revision: listed as such, and completed by the next save of that name.
  - **The stored text is hashed before it is read.** Another text is `PIPELINE_CORRUPT`. The
    hash does not cover the row's other columns, nor a text and a sha256 changed to match.
  - **A listing reads no document:** the schema version, the ops and the start of the
    description are columns too, so it says which pipelines this toft can't run.
  - **Saving is strict.** A field no document has is refused in a document given to be saved,
    and ignored, with a warning, in a stored one.
- **Source queries.** A `source` step with inline SQL stores the SQL text and the vault
  profile's name, never credentials, and no other key. `show` gives the SQL's sha256, which
  is computed: the document does not hold it.
- **Saved queries are pinned *(owner)*.** When a pipeline is saved, each saved query it names
  is pinned to its current revision: `pipeline.save` reads the revision with a child call to
  `query.show(name)` and stores the name and the revision in the step (`saved_query`, `rev`).
  At plan time the SQL comes from `ask query.text(name, rev=<pinned rev>)` and goes into the
  child's params. So a changed query never changes a rerun; saving the pipeline again pins
  the new revision.
  - **A pinned revision that is gone** (the query was renamed or removed) fails the plan with
    `QUERY_NOT_FOUND`, new to this design (the old query module's code, which `query.text`
    gives). The hint names the pipeline, the step and the revision. Saving the pipeline again
    is its way out only when a query has the name now, which it says first: that one is run then.
    With none, a save is refused too, so it says how to bring the query back *(ticket 103)*.
  - **A draft is not pinned yet,** so its dry run reads each saved query's current revision.

### Expressions

- The old DSL (`src/debox/mapping/dsl.py` in the old code) is ported to `toft.core.dsl` in
  Phase 6, where the `expect` rule (`toft.core.rules`) first uses it, and the pipeline
  imports it from there *(owner)*. It keeps its approach: expressions are parsed with `ast`,
  only allowed nodes and functions pass, and the output is DuckDB SQL. Nothing is ever
  `eval`'d.
- In Phase 9 its functions grow from 10 to a wide allow-list covering (ticket 80:
  `toft.core.dsl.FUNCTIONS`, which the core README's "Expressions" lists the same):
  - **strings:** trim, upper, lower, pad (`lpad`, `rpad`), replace, regexp extract and replace,
    split, concat, length, and slice (`slice(col, start, end)`, also on lists); kept from the
    old DSL: `substr`, `starts_with`, `ends_with`, `contains`;
  - **numbers:** round, floor, ceil, abs, safe divide (`safe_divide`), power, sqrt, log (`ln`
    and `log10`), exp;
  - **dates:** parse (`parse_date`, and `parse_timestamp` kept from the old DSL), format
    (`strftime`), truncate (`date_trunc`), add (`date_add`), diff (`date_diff`), extract; and
    `cast`, kept from the old DSL;
  - **conditions:** `case`/`when` (`case(when, then, ..., otherwise)`), `coalesce`, `nullif`,
    `in`, `between`; kept from the old DSL: `is_null`;
  - **hashing:** md5, sha256;
  - **JSON:** `json_get`, `json_valid`, `to_json`, `parse_json`;
  - **lists:** contains (`list_contains`), length (`len`), distinct (`list_distinct`), slice.
- **Arithmetic: `+ - * /` and `-x`** *(owner, 2026-12-23: "Add arithmetic", asked by ticket 86)*,
  and not `%`, `//` or `**`: the question named only these four. An `expect` rule has them too.
  - **The types are DuckDB's:** `/` always gives a DOUBLE, `0.1` is an exact decimal, a date takes
    a whole number of days, and text, booleans and lists are refused.
  - **A stored contract keeps its meaning.** New text with a number of more digits than Python
    keeps is refused; in a contract that was stored before, it is read as it was then, or every
    write of its table would stop. For the same reason the calls stay DuckDB's own, but where
    DuckDB would round a number to the type of another (below).
  - **Nothing is another number in silence** *(calls, ticket 86)*. A division by zero is
    `DIVISION_BY_ZERO`, whose hint is `safe_divide`, where DuckDB gives an infinite number or NaN.
    An overflow is `NUMBER_OVERFLOW`, of a DOUBLE as of a whole number, a decimal or a date.
    Neither names a value. A null operand gives null, whatever the others are.
  - **No number is rounded to the type of another** *(found in ticket 89's review, calls)*. DuckDB
    makes one type of two numbers before it compares them or takes one: `coalesce` of a
    DECIMAL(12,4) and a DECIMAL(38,2) made 1.2350 into 1.24, and a BIGINT was equal to the DOUBLE
    next to it. `coalesce`, `case` and `concat` of lists make a type with the most places of any,
    within 38 digits, or a DOUBLE beside one; a number it has not is `VALUE_NOT_TAKEN`, whose hint
    is the cast to write. Comparisons, `in`, `between`, `nullif`, `list_contains`, `contains` and the
    rules `accepted_values`, `range` and `relationship` compare the numbers as they are. So do
    they with the numbers inside lists, structs and maps. A HUGEINT, which DuckDB makes of a UBIGINT
    and a BIGINT, would go to a file as a DOUBLE, so those two are a DECIMAL(20,0). The pieces are
    in `toft.core.sql`, and the steps that make one column of two use the same. SQL that a person
    wrote (a `sql` step or rule, `pl.sql`) stays DuckDB's own.
  - **DuckDB says the type of each part** (`DESCRIBE SELECT`), and only where a digit may be lost
    is the SQL another than before: the rest keeps its text, its type and its speed. A save has no
    DuckDB, so it compiles the text without types. *Rejected:* working out in Python what type
    DuckDB gives each function, a second copy of its rules that would be wrong in silence; a cast
    of both sides to one type always, which refuses numbers that compare well, as no decimal holds
    each DECIMAL(38,2) and DECIMAL(12,4); and refusing every pair of types that could lose a digit,
    as each `sum` is a DECIMAL(38,s). *Measured:* on two million rows a comparison costs 0.1 to 0.3 s
    more, and the slowest `coalesce`, a DECIMAL(38,2) with a DOUBLE, 1.6 s.
  - **`json_get` loses nothing without a word** *(found in ticket 90's review, calls)*. DuckDB makes a
    DOUBLE of a number with a point, takes the first of two equal keys, and ends the query on one text
    that is no JSON, whose cause can't be told as its words have the text. Now a value has each digit of
    the text; a text that is no JSON is `JSON_INVALID`, and a key twice on the path `JSON_KEY_TWICE`,
    each with the number of rows. `json_valid(x)`, which is new, guards a row in a `case`.
    *Rejected:* null for a broken row, as the steps `json_flatten` and `json_explode` give. A step
    counts what it made null of and warns; an expression stands in a filter, a sum or a rule, where a
    null leaves the row out and nobody hears of it. It is what a division by zero does, and the way
    on is one call. The count is asked for after the failure alone, so it costs a good run nothing.
    *Rejected:* the first of two equal keys, said in the docs: refusing them costs under 0.1 s for a
    million rows, as one pattern looks for all that is rare. `NaN`, `Infinity` and `[1,]` are no
    JSON, as in the steps. The value is taken first, in DuckDB's `TRY`, and the rest is asked only of
    the rows that may need it: each JSON function holds what it read of some 2,000 rows, so the first
    form, with `json_valid` before all, took twice the memory. *Measured:* on a million rows of 200
    characters a `json_get` takes 0.25 s, and took 0.06 s; when each row has a long number, 0.6 to
    1.6 s. Rows of 40 kB need the memory they did.
  - **`parse_json` reads the whole text in the same way** *(call, 2026-12-25)*: DuckDB's `json` rounds
    a number too, and takes and refuses the same texts. Now a text that is no JSON is `JSON_INVALID`,
    with the number of rows, and every digit stays. All else is as `json` gives it, blanks left out:
    a pipeline that stored, compared or hashed the result gets another text only where digits were
    lost. So each long number is asked about on its own: `19.9900000000000000` loses nothing and stays
    `19.99`, as `json` writes it. *Rejected:* `CAST(x AS JSON)`, which is simpler and faster (0.06 s
    for a million rows) and keeps the text as it is: with its blanks each stored result would change,
    and two texts that differ only in blanks would no longer be the same. *Rejected:* every number of
    16 signs and more as the text has it, as in `json_get`: it changes `19.9900000000000000` and
    `1.2345678901234567e5`, which lost nothing, and saves 0.6 s of the 2.4 s below. A key twice stays
    there twice, as nothing is taken. Whether a number loses digits is asked before the text is gone
    over with marks: most long numbers are floats that a program wrote with no more digits than they
    need, and the marks took four times the memory, 2 GiB for lists of 1,536 floats, which is all that
    a step has. *Measured:* a million rows of 200 characters take 0.3 s, and took 0.1 s; when each row
    has a number that would lose digits, 2.4 s, and one that is only long, 0.9 s. 16,384 lists of 1,536
    floats take 22 s, and took 3 s, in the same 0.5 GiB.
  - **`to_json` of what is JSON keeps every digit too** *(call, 2026-12-26)*: DuckDB reads a value of
    the type JSON again and rounds it, so `to_json(parse_json(body))` lost what `parse_json` had
    kept. It is written as `parse_json` writes a text. A list, a struct or a map with JSON in it is
    written part by part, as DuckDB does it, for only its type says where the JSON is; `json_get`
    and `parse_json` read such a value through the same SQL. A value with no JSON in it has
    DuckDB's own `to_json`, as before. *Rejected:* an error for JSON in a list or a struct: it would
    stop pipelines that lose nothing. *Measured:* a million rows of 200 characters take 0.6 s, and
    took 0.3 s; 5.5 s when each has a number that would lose digits. In lists of ten, 3 s, and took
    0.8 s; 17 s with such numbers.
  - **A NaN or an infinite number is no JSON** *(call, 2026-12-27)*: DuckDB's `to_json` writes `NaN` and
    `Infinity`, which toft's own `parse_json` and other readers refuse. `to_json`, and `json_get` and
    `parse_json` of a value that is no text, fail with `JSON_INVALID` and the number of rows, and
    `json_valid` of such a value is false, so the same `case` guards all four. The files that toft
    writes and its contracts refuse them too. *Rejected:* null: an expression can't warn, so a value
    would go without a word. *Rejected:* a text, `"NaN"`: another type in the same column.
  - **Toft's own SQL raises them** with DuckDB's `error('...')`, and `Compiled.raises` lists
    what it may raise, so `sql_error` keeps those words and no others: a query a person wrote can
    raise any text, a row's value too.
- **A lookup** is `lookup('vat_rate')`: the one value kept under that name, bound like a
  variable's. The name is a text literal, so a run's plan knows every lookup it reads. Only a
  pipeline's step may name one; a mapping's values are the `lookup` step's (ticket 86)
  *(ticket 85, call)*.
- **Variables** are referenced as `:name`. Scalars are bound as DuckDB parameters. Lists and
  slice tables are Parquet files used as subqueries (see "Execution"). Values are never pasted
  into SQL. A run's report gives each variable's name and kind: no bound value reaches run history
  *(ticket 83)*, and of a date word the word and its day *(ticket 128)*. A dry run's report has the values
  too, under a key of its own that run history leaves out *(ticket 89)*.

### Step catalogue

Every step is also a direct function, but the sources, `write` and `var`.

| Group | Steps |
|---|---|
| Sources | `source(profile, query \| saved_query, binds)` (through `db.fetch_all`), `api(profile, ...)` (through `httpapi.fetch_all`), `file(scope, path, format)` (through `files.fetch_all`), `lake(table, version=None)` (through `dataset.fetch_all`) |
| Columns | `select`, `drop`, `rename`, `map`/`add` (expressions), `cast`, `reorder` |
| Cleaning | `trim` (all text or named columns), `blank_to_null`, `fill_null`, `standardize_case`, `dedupe(keys, keep="first"\|"last", order_by)`, `drop_empty_rows` |
| Rows | `filter(expr)`, `sort`, `limit`, `top_n(n, by, per=keys)`, `sample` |
| Combining | `join(left, right, on, how=inner\|left\|full\|anti\|semi)`, `union(by_name=True)`, `lookup(column, mapping, on_missing=error\|null)`, or `lookup(input, table, column=..., key=..., value=...)` with a second input to look in |
| Shape | `group_by(keys, agg={out: "sum(x)"})` with `rollup=True` / `cube=True` / `grouping_sets=[...]` and a `level` column, `pivot(on, values, agg)`, `unpivot(columns, name, value)`, `explode(list column)` |
| Analytics | `window` with `row_number`, `rank`, `dense_rank`, `lag`/`lead`, `first`/`last`, cumulative `sum`/`count`/`min`/`max`/`product`, moving average; `ratio_to_total(col, per)`; `pct_change(col, order_by, per)`; geometric mean (`geomean`), compound growth (`cagr`) |
| JSON | `json_flatten(column, prefix=None, depth=1, keys=None)`, `json_explode(column, path)` *(ticket 90)* |
| XML | `xml_get(column, path, out)`, `xml_explode(column, path, fields)`: parsed in Python with `defusedxml`; paths are an XPath subset (element steps, `//`, `@attr`, `text()`) *(ticket 91)* |
| Escape hatch | `sql("select ... from input")`; inputs are visible as views by step id, and as `input`, or `input_1`, `input_2` when there are several; only one `SELECT` statement is allowed, using the old statement-type check (`toft.core.sql`) |
| Checks | the rules of "Quality rules" but `relationship`, which reads another table, each `level="error"\|"warn"` (an error stops the run); they are compiled by `toft.core.rules` and run on the step's Parquet with the run's DuckDB, in the run's process (main or the pipeline's runtime), with no dataset call |
| Slices and variables | `slice(name, from_=step or table, where=expr, columns=[...], offset=, length=, distinct=True)`: an operation that cuts rows and columns out of its input and **stores the result under `name`, not in the step chain**. One column gives a variable: a distinct list (the usual case, for example the customer ids touched today) or a scalar. Later steps use it as `filter("id in :ids")`, or `:ids` in a `sql` step. A list compiles to a subquery over its Parquet file, and a scalar to a bound parameter. Several columns give a temporary table, visible by `name` to later `sql`, `join` and `lookup` steps for the rest of the run. `scalar=True` makes the one column a scalar *(ticket 89)*. `var(name, value)` sets a constant. Any variable can be overridden with `p.run(name=value)` |
| Writes | `write(table, mode=append\|overwrite\|merge, keys=...)` through `dataset.write`; `merge` is a Delta upsert by keys |

**Settled when it was built *(ticket 86, calls)*.** The plugin's README has each step's args and an
example.
- **`rename` maps `{old: new}`,** all at once, so two columns may swap names.
- **Every step keeps its input's order** unless it gives one of its own, and of rows that tie the
  one that came in first is first. DuckDB keeps an order through a scan and a projection only, so
  a join, a `dedupe` or a sort numbers the rows and puts them in order again. `sample` picks by a
  hash of that number, as DuckDB's own samples differ from run to run on several threads.
- **What DuckDB would settle by a cast is refused:** a join, a lookup or a union of a text with a
  number, and a join of a whole number with a DOUBLE.
- **A step gives the right value or an error, never another value.** Where columns of two types make
  one, its type keeps the most places of any, and a number that does not fit fails the step:
  DuckDB's own type for a DECIMAL(38,0) with a DECIMAL(10,2) rounds 19.99 to 20. A value given to
  `fill_null` or to a lookup's mapping is one the column holds with all its digits. The `cast`
  step reads the whole of a text: an offset is taken in UTC, and a text with more than a moment
  in it, such as `PM`, is none. `steps/types.py` has these rules once.
- **An input's id never hides another's place:** a step called `input_2` is refused as the first
  input of a `sql` step, as the same query would read other rows there than in a direct function.
- **A mapping has no order.** The document keeps its keys sorted, so `map` and `add` put new columns
  in the order of their names, in a direct function too; `select` gives another.
- **A name is never made twice or made up.** A step that would make two columns of one name, in any
  case, is refused as the pipeline is saved where its columns are known. A column that is
  calculated has a name somebody wrote (`COLUMN_NOT_NAMED`): DuckDB calls `status || 'x'` by its
  text, and a PIVOT's columns by the rows' values, and names go to run history and to a lake.
- **A lookup's null key gives null.** A key that is in the table twice fails, as one that is
  missing does; neither error says the key.
- **DuckDB reads a `sql` step's text when it runs.** Main saves a pipeline without DuckDB, so there
  only a blank text is refused.
- **A check hands its input's rows on.** A rule of level error that they break fails the step
  (`CHECK_FAILED`), so no later step runs and none writes; a rule of level warn is a
  `CHECK_WARNING`. A rule that can't be tested on them fails the step whatever its level: a check
  has no table of its own to keep, as a contract has. Errors name a rule by its place and type.
- **A dry run that cut a lookup's table warns of a missing key,** and gives null: the real run,
  which reads the whole table, may have it.
- **A join that makes more rows than both its inputs have** is a `ROWS_MULTIPLIED` warning: that
  comes only of a key that is in each of them more than once.

**Settled when it was built *(ticket 88, calls)*: shape and analytics.** The plugin's README has each
step's args, the functions and an example.
- **`agg` and `outputs` hold one call each, and nothing around it.** What the call takes is an
  expression over one row, compiled as any other; what is made of the result goes in an `add` step.
  An op names such args in `Op.calls`, so a wrong function, column or variable in one is refused as
  the pipeline is saved. *Rejected:* aggregates in the row language, where `price - sum(price)` would
  have to say over which rows. `toft.core.dsl` knows their names, to say where they belong.
- **A call that names no column is refused.** `count("Unit price")` is a text to an expression, and
  would count every row without a word. The hint gives the `rename` that makes the column one an
  expression can write. *Rejected:* a way to quote a column in an expression, which every step's
  language would need.
- **A condition that names no column, no variable and no lookup is refused too** *(2026-12-25)*, as a
  pipeline is saved, in a run and in a direct function. It is the same for each row, and nearly
  always a column's name in quotes: `"Trạng thái" == 'open'` made a `filter` drop every row, and
  `!=` keep every row, without a word. The language says which conditions those are
  (`Expression.constant_conditions`), and `expression_op`, by which every op with expressions is
  made, refuses them, in calls over many rows as well; the `check` step does it for its `expect`
  rules. The hint is that of a call that names no column.
  - *Two constants that no column is called as* (`1 == 1`, `'a' == 'b'`) are refused as well. As a
    pipeline is saved its columns are often not known (a lake's are once it is read), so toft can't
    tell such a text from a column's name; and a heading with one wrong accent is just such a text.
    Nothing is lost: what is always true can be left out, and a switch is a variable.
  - *What stays:* a constant as a value; a condition with a variable or a lookup, which may differ
    in the next run, and whose text may name the column it picks
    (`case(:by == 'region', region, country)`); and a text beside a column, `status == "amount"`,
    which may be a value.
  - *A pipeline saved before* with such a condition opens with a warning, and is refused as it runs.
  - *Rejected:* refusing it in `parse`. That knows no columns, so its hint could not name the one that
    was meant, and `dataset.check` and contracts read their rules by it: a stored rule means what it
    meant. They refuse a new one themselves (see "Quality rules").
- **No aggregate is DuckDB's own where that gives another number.** The median of a DECIMAL
  drops a digit (19.99 and 20.00 make 19.99), an average is a DOUBLE, and a sum of DOUBLEs differs
  from run to run on several threads. So `avg` and `median` of whole numbers and decimals are
  decimals, worked out digit by digit and rounded once, half away from zero: `avg` with ten places
  more than its values (fewer where less than 18 digits would be left before the point), `median` with
  one. DOUBLEs are added in the rows' order with Kahan's sum. Of values that are equal and not the
  same, 0.0 and -0.0 or two NaNs, `min`, `max`, `median` and the keys always give one. `geomean`,
  `product`, `cumprod`, the ratios and the growth rates are DOUBLEs.
- **A sum is a BIGINT, a DECIMAL of 38 digits or an error.** DuckDB's sum of whole numbers is a
  HUGEINT, which a Parquet file keeps as a DOUBLE. An overflow is `NUMBER_OVERFLOW` in all SQL of
  toft.
- **`level` is the bits of `GROUPING(keys)`,** the last key's the lowest: 0 is a plain row. A
  subtotal comes after its rows, and a null key before the subtotal. A key or an output called
  `level` is refused beside a roll-up.
- **A pivot's `values` are values of `on`, which the owner lists,** and not the column to add up, as
  it is in pandas: that one is in `agg`. A column's name must be written by somebody
  (`COLUMN_NOT_NAMED`). A row whose value is not listed fails the step (`VALUE_NOT_LISTED`): left
  out, its amount would be missing and nobody would see it. *Rejected:* a column for the rest, which
  no later step would know to add.
- **No row goes missing:** `explode` keeps the row of an empty or null list, with a null, and
  `unpivot` keeps nulls. A `filter` after it says so when they are not wanted.
- **`window` breaks ties by the rows' order,** so `lag` and a running total have one answer; `rank`
  and `dense_rank` go by `order_by` alone. `descending` is `sort`'s, which the ticket did not name.
  `first`, `last` and the aggregates are those of the whole group, not of the rows so far.
  `cumcount` counts from 1, as `row_number` does; pandas' counts from 0.
- **What has no value is null:** a ratio to a total of 0, a change from 0 or beside a null, and a
  growth from a start, or over periods, not above 0. A change is a part: 0.1 is 10 %.
- **Sizes.** On 1,000,000 rows of ten columns each step took 0.5 to 5 s and held 1.2 GiB at most, and
  four runs of one step gave the same bytes. A pivot goes through DuckDB's `PIVOT ... IN`: with a
  `FILTER` for each value, 300 values did not finish.

**Settled when it was built *(ticket 89, calls)*: slices and variables.** The plugin's README has
the args and an example.
- **An op says what its step makes** (`Op.makes`), from the args alone: a list, a scalar, a
  constant with its value, or a temporary table. So `slice` and `var` are ops like any other, and a
  new op costs what it did. What a step reads is found in its args: the variables in its
  expressions and its SQL, and the tables in its SQL and its `inputs`. *Rejected:* a list of names in
  the document's step, a new field that could differ from what the text says.
- **A step runs after each one whose name it reads,** wherever it stands in the document. The
  cycles this makes possible are refused with the names that make them. A `sql` step reads a table
  when a word or a quoted name of its text is the table's name, in any case and not after a dot:
  main has no DuckDB to ask. A column called so makes the step wait for the slice too, and be as
  strict as it; the README says to give a table a name of its own.
- **One set of names, in one case.** `vars`, `var` and `slice` may not make one name twice, and a
  source's bind has none of them. A temporary table stands where a step's id may (`inputs`, a
  view), so it is no step's id, nor `input` or `input_N`. A variable may be called like a step, a
  lookup or a column: `:x`, `lookup('x')` and `x` are three things.
- **`where`, then `distinct`, then `offset`, then `length`,** in the input's order; of equal rows
  the first stays. In a list and a scalar a null is no value, so it is left out before `distinct`:
  one null in a list would make `not in` keep nothing. A temporary table keeps its nulls.
- **A list may have no value:** `in` keeps no row, and `not in` each one. **A scalar has exactly
  one:** no row, or two, is `NOT_ONE_VALUE`. A dry run that cut the source takes null for no row,
  with a warning (`NO_VALUE_YET`), as the row may be past its cap. A scalar goes through Python to
  be bound, so a value that would not come back as it is (a nanosecond, a list) is
  `VALUE_NOT_READ`; a list's values never leave DuckDB.
- **A scalar has its column's type.** A parameter alone has the type of its value: 19.99 a
  DECIMAL(4,2), 7 an INTEGER, so `max(amount)` as a new column was of another width each day and its
  table refused it. So what a slice cut is read as `CAST($top AS DECIMAL(10,2))`, a null of a dry run
  too. DuckDB compares two DECIMALs of any width as they are. A text is not cast, as DuckDB compares a
  text parameter with a date, and a text column not. A value of the document, a `var` or a run has no
  column: it has the type DuckDB gives it by itself, also where it stands in for a slice.
- **A list holds values of one type,** as a file's column does: a mixed one is refused in the
  document and as it is given. A list of texts and a column of dates can't be compared, and the hint
  says what to cast.
- **`x in :list` finds the same number, never a close one.** DuckDB's `IN` over a subquery takes
  one type for both sides and rounds what doesn't fit it, without a word: 1.2350 was in a list of
  sums with 1.24. So the list is read as the type of `x`, and of its values only those that are the
  same number there; `x` is never cast. Of an expression and a `sql` step alike, only DuckDB knows
  the type of `x`, and it says so as it refuses to compare `x` with a type that nothing goes with:
  each use of a list is bound beside that type first (`types/duckdb/variables.py`). A whole DOUBLE is
  the number it is, and a fraction the one it is written as (`19.99` is the DECIMAL 19.99, which to
  Python it is not). It costs some 0.1 s for a million values beside two million rows.
  *Rejected:* `EXISTS` with `v = x`, which needs the text of `x`, and a `sql` step has none to
  give; and refusing the pairs of types that no DECIMAL holds together, as each `sum` makes one.
- **`:name` in a `sql` step** is a variable where a value begins: after an operator, a comma, an
  opening bracket or a word that a value follows (`and`, `limit`, `between`). Everywhere else the
  colon is DuckDB's own and the text goes to it as it is, also with a variable called so: in a
  text, a comment or a quoted name, after a value or a name (`{'k' :n}`, `l[1 :n]`, `total :n`,
  `a::int`), and as a bound of a slice (`l[:n]`, `l[1: :n]`). A `(` begins a value, so
  `l[1:(:n)]` is how to name the variable there, and an error about such a colon says it. An
  unknown name is refused only where a value begins. *Measured* against DuckDB 2.0.1's parser with
  400,000 random texts of its keywords, of which it reads 36,000: no colon that DuckDB reads as its
  own was taken, but beside a bare `*` in a slice, which its binder refuses. DuckDB's own `$1` and
  `?` are refused.
- **A list stands nowhere but as all of `in :ids` or `not in :ids`,** in brackets or not: anywhere
  else is `INVALID_PIPELINE`, with how to write it. In a `sql` step DuckDB would take
  `not in (:ids, 1)` and `= :ids` for one value: null when the list is empty, so no row was kept, and
  an error with two.
- **A step that reads a list puts its rows in order again:** DuckDB makes a join of `in` with a
  subquery, and gave even six rows in another order.
- **No source names a variable.** One is refused as the pipeline is saved when it names `x`, a
  variable in any case, and only then:
  - **In a source's SQL** where `:x` is a bind whatever the platform: on Oracle, on SQLite, and in no
    text of PostgreSQL's (`toft.core.sql_text.certain_binds`). A save doesn't know the profile's
    platform, and `':x'` in a text or a comment ran before there were variables here. A bind on one
    platform alone is told by the run, as it knows which (`BIND_MISMATCH`), before the database is
    asked.
  - **In any other arg,** a key too, and a slice's lake table: `{{x}}`, or `:x` as a whole part of it
    (`:x`, `/orders/:x`, `day/:x.csv`). `at 10 :x`, `10:30`, `{x}` and `:late` with no such variable are
    text, and are sent as they are.
- **A value given for a slice** stands in for it: the slice is not run and its lake table not read.
  It has no classification, as whoever gives it holds it already. A temporary table can't be given.
- **How strict:** what a slice makes is as strict as its rows, and a step as the strictest of its
  inputs and of the slices it names, in the plan and in the run. The step after a slice is no
  stricter for it.
- **A dry run shows the values** under `variable_values`, a key of their own beside `samples`: a
  list's first 20, and its count. It is not in `history_keys`, and a real run's is empty. In a job's
  answer a value given to the run is `<redacted>` there, as everywhere in it.
- **A text given for a variable is what its value in the document is.** `--var rate=2.50` and
  `rate=1e3` come as text, as JSON would not give them back as typed: a filter then failed with
  DuckDB's words, and an `add` wrote text into the lake. Where the document has a number, the text
  is that number: a whole one for a whole one, else the float that has every digit of it, else a
  decimal of at most 38. `true` and `false` go the same way. Any other text is `INVALID_VARIABLE`. It is
  done where a run takes its values, so the command line, the console and a notebook are alike, and
  a bind is no other: a text is above every number to SQLite. A slice has no value in the document, so a
  text stays one there.
- **The document's version stays 1:** a step of a new op is no new field. An older toft refuses the
  document at every save and run, and before a step runs: "`slice` is no op", or, when a step takes a
  temporary table among its `inputs`, that "its input `big` is no step here", which does not name the op.
- **`toft.pipeline.slice(table, ...)`** gives the rows it cuts, with their own column names. Its
  `where` has no variables, as no direct function's has.

**Settled when it was built *(ticket 90, calls)*: JSON steps.** The plugin's README has the args and
an example.
- **The keys are looked for as the step runs** (`Input.look`): a few rows of DuckDB's that Python
  holds, one question for each level of objects, before the step's own SELECT. The columns come in
  the order of their names, whichever thread found a key first. They are the one case where a
  column's name is not written by somebody: the ticket asks for it, and the README says that keys
  which are people's names go to run history as such.
- **`keys` is the way to the same columns every day.** `keys=["no", "customer.id"]` makes these
  columns, in this order, whatever the rows hold, so nothing is looked for first and a later step is
  tested against them as the pipeline is saved. A missing key is null, a broken row is null and
  counted as without `keys`, and other keys are left out. An entry is written as `path` of
  `json_explode` is, without the `$.`: one grammar, with quotes for a key that has a dot in it. None,
  one twice, and one that would be a column there is are refused as the pipeline is saved, and so is a
  `depth` beside them. *Rejected:* `json_get` in an `add` step, which was the advice before: it ends
  the run at one broken row or one key twice, where a step goes on and counts them; and then it
  rounded a long number too, and took the first of two equal keys, without a word.
- **At most 1,000 keys, of 1,000 characters each.** DuckDB goes through an object's keys once for
  each one asked for, so 2,000 rows of 1,000 keys take 5 s and of 4,096 over a minute; and an object
  that wide has values for keys, which belong in rows.
- **Another day may have other columns.** A later step that names a missing one is refused, and an
  append is `SCHEMA_MISMATCH`: nothing is written beside what was there.
- **Every new value is a text.** *Rejected:* a type found in the rows, which
  is another one the day a number is `"n/a"`, and rounds an id of 20 digits.
- **No digit is lost.** DuckDB reads a number with a point or an exponent as a DOUBLE:
  `19.990000000000000000001` became 19.99 without a word. So a number of 16 signs or more, or
  with an exponent of three digits, is put in quotes between two marks before DuckDB reads the text,
  and they are taken off what comes out. The mark is the MD5 of the row's own text, so nothing that
  stands in the text is taken for it. *Rejected:* a fixed mark, which a text can hold and then loses.
  A number in a text is not touched: where there is one, the texts are gone over as wholes. The SQL
  of this, and of what is no JSON, is `json_get`'s too (`toft.core.sql`).
- **A row that can't be read is null, counted and told.** DuckDB's own functions fail on broken JSON
  with the row's text in the error. It takes `NaN`, `Infinity` and `[1,]` for JSON, which a cast makes
  a number of that is none; they are looked for, and count as not read. Of an object with a key twice it takes the first and other
  readers the last, so neither is taken where the step looks into it. Which rows those are is asked
  of the text alone, level by level (`$.*`), before any key is looked for: a row that is not read
  gives no column, and its keys refuse nothing. `select` of an op may give a
  `Reading`: its query with what it could not read (`Unread`). The run tells it as `TEXT_NOT_READ`
  and as findings of level `warn`, which is what a check has, so run history and the console show
  them with no new field; a direct function gives a Python warning. *Rejected:* a column that marks
  the broken rows, which every later step and the lake would carry, and an error, which would stop
  a day's load for one row.
- **`json_flatten` keeps the text, `json_explode` puts the element in its place.** The first makes
  one row of one, and the text tells a null of the JSON from a key that is not there and from a
  broken row. The second repeats the row, and with it a text as long as all its elements.
- **A key that is an object in one row and something else in another** has, below `depth`, the
  columns of the object's keys and one of its own, for what is no object. An empty object is `{}`
  there. A key that is empty is a column with a `prefix`, and an object under one stays JSON:
  DuckDB has no path through it.
- **`path` is one place:** keys and places in a list from `$` down. DuckDB would take `$..a`, `$.*` and
  `[-1]` too, and give a list of what it finds, or null; those are refused as the pipeline is saved.
- **Sizes.** On 1,000,000 rows of 226 MB each step took 4 to 7 s of DuckDB's and gave the same rows
  each time. 200,000 levels of nesting, a text of 50 MB and a list of 1.2 million elements went
  through.

**Settled when it was built *(ticket 91, calls)*: XML steps.** The plugin's README has the args, the
paths and an example.
- **A path means what XPath says,** but for names: one is found without its namespace, as `file` finds
  the elements of an XML file, and a prefix in a path is left out. Capitals count. An attribute
  without a namespace comes before one in one, and two of one name are several values, as two
  elements are. `path` starts at the document, with `/` or `//`, and each of `fields` in the element,
  so `.//sku` is at any depth in it. What toft doesn't read (`[2]`, `..`, `.`, `*`, an axis, a
  function, `|`) is refused as the pipeline is saved, with the step that does it instead.
  *Rejected:* a mapping of prefixes as an arg; and ElementTree's own paths, which need a tree of the
  document, and end in no attribute and no text.
- **Every value is a text, as written,** with its white space: `trim`, `blank_to_null` and `cast` are
  steps already. An element's value is all the text in it, and `text()` its own, in one piece. An
  empty element or attribute is null, as a missing one is: a reader of the table can do nothing with
  the difference.
- **Of several, `xml_get` takes the first** in the document, as a step makes one row of one, and says
  in how many rows there were more. A path that ends with `[1]` says that the first is meant, and
  isn't counted: a warning that each day's run gives is one nobody reads. That is `(//total)[1]` in
  XPath, whose `//total[1]` is the first in each element. *Rejected:* an error, which would stop a
  day's load for one row.
- **A new column takes the place of no other** but the XML's, which goes: a field `id` would else
  overwrite the table's `id` without a word.
- **No row goes missing.** `xml_explode` keeps a row with no such element, or with no XML, with nulls
  in its fields, as `explode` and `json_explode` do. The XML column is not in its rows: each would
  repeat the whole document.
- **What a step says of its rows is a count,** as the JSON steps do it (`Unread`, with findings of
  level `warn`): how many hold no XML, are unsafe or take too much (`TEXT_NOT_READ`), have more than
  one value, and, when it is so of all of them, that nothing is at `path` or for a field
  (`TEXT_READ_IN_PART`, as `json_explode` says it of its path). The last two are the only sign of a
  path with a slip in it.
- **A document made to do harm is a null, and counted.** defusedxml stops at the first entity a
  document declares, and fetches nothing. toft refuses three more that it lets through: an
  attribute's default, which every element of the document would get (100 kB of it in 20,000
  elements is 2 GB to go through); the use of an entity that a DTD outside declares, which the parser leaves
  out of the text without a word; and size: over 256 elements in one another, as in the other
  readers, a tag or a comment over 16 MiB, which the parser holds whole with an object for each
  attribute, or too much that comes of it. What comes of it is counted as the memory it takes in
  Python, each row, value and text: 512 MiB at most, and 64 times the document, as elements in one
  another each give all the text in them.
- **There is no tree.** A document is followed as it is parsed, all of a step's paths at once, and
  only the values found are kept, so a step holds a document, its values and some 16 MiB of rows.
- **The encoding a document declares is not looked at.** The column is text, whatever the file was
  in, and a declaration of `utf-16` that a source left there would fail every row.
- **A batch has at most 10,000 rows and some 16 MiB,** coming in and going out: 10,000 rows of 1 MB
  are 10 GB. `toft.core.arrow.parquet_reader` reads a step's file so, for these steps and for
  `dataset.write` alike; no dataset scanner is in it. A file has a text that many rows share once,
  so a text column with a wide one is read as a dictionary and cut by what its rows take. One that
  is in many lists or structs is not found so: such a batch may be far larger.
- **Sizes.** On a busy computer, in one thread: 1,000,000 documents of 130 bytes in 70 s, some half
  of it to make a parser for each; 1,000 of 1 MB in 95 s (`xml_get`) and 275 s (`xml_explode`,
  12,000,000 rows of five fields). The memory grew by 40 to 200 MiB. One document of 50 MB takes less
  than a second when it is one text, and up to 50 s when it is 12 million elements; 630,000 order
  lines with four fields took 22 s and 270 MB. The most memory was 550 MB, for a text in 200
  elements in one another, which is then refused. 3 million attributes in one element, 100,000
  levels and a billion laughs are refused at once.

### Execution

- A run plans the steps in topological order. DuckDB-only stretches are compiled into SQL over
  views of their inputs and run in a sandboxed in-memory DuckDB, one per step *(ticket 83)*.
  Sources and writes run as their own operations through the Dispatcher, as the planned
  children of the run, in the pipeline's runtime, or in main. An XML step runs in the run's own
  process, a batch at a time, and a direct function with the same code *(call, ticket 91)*: an
  operation of its own would need a plan, a row in run history and a level for rows that never leave
  the run, and gives nothing that the run doesn't have.
- **Nothing is held in memory between steps (decided by the owner).** Every step's output
  (tables, slices, list variables) is written to a Parquet file in the run's temp
  scope, `<step-id>.parquet` *(owner: a pipeline has no folder)*. Memory holds only references:
  path, schema, row count and classification.
  - **DuckDB steps** read their inputs with `read_parquet` and write with `COPY ... TO`, so
    DuckDB streams and spills to its `temp_directory` instead of loading everything. The
    sandbox allows the step its inputs' files, those of the slices and lists it names, and its own.
  - **Python steps** (XML) read and write in record batches, never a whole table: they read a
    step's file as a write does, a few MiB at a time and letting go of what was read, and
    write with a Parquet writer. A pyarrow dataset scanner reads ahead and holds the rows (see
    "Settled when it was built" below).
  - **Sources** write their Parquet as they stream.
  - **Writes** read the step's Parquet into `dataset.write`, as a dataset or stream rather
    than one Arrow table.
  - **List variables are Parquet files too.** They are used as a subquery, their values never
    bound: `customer_id in :ids` compiles to
    `IN (SELECT "_list"."v" FROM read_parquet($ids) AS "_list")`, and the step's DuckDB reads a
    view of that file there, with the values as the type of `customer_id` *(ticket 89)*.
    Only scalars (constants, `p.run` overrides, one-value slices) are bound as parameters.
  - **A failed run keeps nothing *(owner)*.** The step files go with the temp scope when the
    run ends, failed or not. The report names the failed step, its error and the rows each
    earlier step produced, and the run's log keeps the rest.
  - **`pipeline.record_run`** makes a real run's row in the run index, as soon as the document is
    read and before the plan looks at a table, and ends it, in main. The run names it as the
    operation it ends with (`ends_with`), so the Dispatcher ends the row once however the run
    ends: failed at its first step, refused by its plan, or stopped. One whose process was killed
    is ended as `interrupted` when its session is finished; one killed before its document was
    read has no row, which that finish warns of *(ticket 85)*.
  - **A dry run's step files** are in its temp scope too. A dry run defers nothing, so it
    records no run.
  - **Settled when it was built *(ticket 83)*.**
    - **A batch is counted in bytes too.** pyarrow keeps what it has read of a file until the
      file is closed, a scan reads on until it holds 1 GiB that nobody has taken, and deltalake
      queues what it is given. So a lake read scans a table some 32 MiB of row groups at a time,
      two at once, and a write reads a step's file about 16 MiB at a time and waits for the
      writer. As it waits it hands deltalake batches of no rows: deltalake reads the rows on the
      threads it writes them with, so a wait that kept its thread could stop the writer it
      waited for. A dataset scanner over a step's file does neither: a step in Python needs the
      same care.
    - **Each SQL step gets a DuckDB of its own,** which may open its declared inputs' files, its
      own and its spill files (`allowed_paths`). A step's level comes from what it names, so free SQL
      must reach no others; on one connection for the run a query could find the other steps'
      files (`duckdb_views()`, `glob`). It costs some 40 ms a step.
    - **It has a memory limit** (`memory_bytes`): DuckDB's default is most of the machine's
      memory, and for wide rows it uses what it may. It needs room for some 25,000 rows a
      thread, so fewer `threads` need less.
    - **A column may be null as its input's may.** COPY marks a column required when DuckDB's
      planner sees that it holds no null now, and a lake table keeps that: the next day's null
      was refused. That optimizer (`statistics_propagation`) is off.
    - **A query runs on a thread of its own,** so Ctrl-C stops it within a second, however often
      it is pressed (`toft.core.sql.Stoppable`). dataset's queries (`fetch_*(sql=)`, a write's
      contract, `check`, `stats`, `reconcile`) run the same way.
    - **A refused write in a dry run is a finding,** and so is a check that rows break. The steps
      after it still run, on the rows the write was given: a failed contract, a level (`CLASSIFICATION_BLOCKED`), other columns
      (`SCHEMA_MISMATCH`) or a lake that isn't there changed nothing, whichever it is. The dry
      run ends as failed. A step of another kind that fails has no rows to go on with, so the
      run stops there.
    - **A dry run says what it did not read.** A source that gave as many rows as the dry run's
      cap is named in a `FIRST_ROWS_ONLY` warning, and `first_rows` stands beside each step and
      each verdict on its rows: a contract with `row_count` fails on 1,000 rows of 3,000.
    - **The report's rows stand apart.** `steps` and `writes` hold no row and no rule's own
      text, so run history may keep them; a dry run's `samples` and the `verdicts` of each check
      and contract hold rows, and it never does.
    - **A write that fails after its commit was written.** `dataset.write` then answers
      `partial`, with the table, the version and the rows; the report and the error list it as
      committed, and the run stops.
    - **Two columns of one name** are `DUPLICATE_COLUMNS`: DuckDB would rename the second.
  - **Direct functions** (`pipeline.trim(table)`) still take and return Arrow tables, because
    the caller passed one in. They keep their rows in memory and spill nothing: with no call
    dispatched there is no temp scope to spill to *(ticket 84)*.
- A run report lists each step's row count, timing and findings, plus each write's table and
  new Delta version. It is recorded in run history like any operation. Dry runs are labelled
  `dry_run` and never counted as real runs.
- **Writes in a run are not atomic across tables.** A failure stops later steps, and the report
  says which writes committed. *Call: Delta has no multi-table transaction; the report is
  honest instead.*

### Classification, sources and limits *(calls, from the builder check)*

- **The strictest classification travels with the data.** Every step's output carries the
  strictest classification of its inputs, including DuckDB, XML, join, union and slice steps.
  `dataset.write` then refuses a write into a lake below that level. A saved pipeline cannot
  store `allow_classification`: overriding it needs `p.run(allow_classification=...)` each
  time, so a saved document never loosens a guard on its own.
- **File sources are a storage scope plus a relative path** (`file(scope="inputs",
  path="2026/rates.csv")`), resolved and checked when the step runs. They never depend on the
  working directory.
- **A truncated source fails the run** (`SOURCE_TRUNCATED`) unless that step sets `max_rows`
  itself. Otherwise an overwrite or merge could silently commit partial data. The dry run's
  own sampling cap is exempt.

### Running a pipeline: `pipeline.run`

`pipeline.run(name=None, rev=None, vars={}, dry_run=False, document=None, rows=None,
allow_classification=None, id=None)` runs in main when every step can, and otherwise as one job
in the pipeline's own runtime *(owner)*.
- **It takes exactly one of `name` and `document`.** `name` (with `rev`) runs a saved
  revision. `document` is an unsaved draft, allowed only with `dry_run=True`; without it the
  call is refused with `INVALID_PARAMS` and the hint to save the pipeline first (`p.save()`).
- **`rows`** caps the rows read from each source in this dry run, and defaults to
  `PipelineConfig.dry_run_rows`. It too is refused without `dry_run=True`.
- **`id`** is the pipeline `name` has to be: `p.run()` sends the one `save` or `load` gave, so a
  name that is another pipeline's by now is `PIPELINE_RENAMED` and is not run *(ticket 85)*.
- **A dry run stays S1** *(owner)*: it is a flag on `pipeline.run`, not an operation of its
  own, so an archived tenant refuses it like any run.

Its `plan()` walks the document (the saved revision's, or the draft), which names everything:

| Step | Plans |
|---|---|
| `source(profile, query \| saved_query, binds)` | profile; `child db.fetch_all`. A saved query's SQL comes from `ask query.text(name, rev=<pinned rev>)` and goes into the child's params. |
| `api(...)` source | profile; `child httpapi.fetch_all` |
| `file(scope, path, format)` | `child files.fetch_all` |
| lake read | `child dataset.fetch_all` |
| `check(rules)` | no child: the rules, compiled by `toft.core.rules`, run on the step's Parquet with a DuckDB of the step's, in the run's process |
| `write(table, mode)` | `child dataset.write`, without a write answer when `dry_run` |
| step files | the call's temp scope (a run in main gets one of its own) |
| lookups in expressions | `ask lookups.get` |
| bookkeeping | `at_end(pipeline, rev)` for `pipeline.record_run`; `defer artifacts.link(type=produced_by, ...)` for each lake table, when the run is in main |

- **Every read and write goes through the `dataset.*` and `storage.*` gates,** as the planned
  children, answers and deferred writes above.
- **Its own runtime, one ticket *(owner)*.** As a job, the whole pipeline runs in one
  runtime with one ticket. Anything the document doesn't name is `NOT_GRANTED`: a pipeline can't reach a
  profile, table or file that isn't in its document.
- **A dry run writes nothing by construction:** it is planned without write answers or
  deferred writes.
- **How a run becomes a job *(call, ticket 103)*.** One operation runs in two places, and the
  document says where: a step of `source`, `api` or `file` makes the run a job, and so does a
  runtime it names. No param can say it before main has read the document. Compared:

  | | A. The plan says it (`planner.as_job()`) | B. `pipeline.run` in main calls a hidden `pipeline.run_job` | C. `pipeline.run` always runs in a runtime |
  |---|---|---|---|
  | One call, one recorded run | yes: the same dispatch goes to the executor | no: two runs; the job is the child's, so `runs cancel`, `runs log` and `@last-run` name another run than the caller has | yes |
  | A kernel that dies | the job is the run, and is finished as any job is | the parent is `interrupted` while its child goes on, and nothing ends it later | as A |
  | A pipeline without such a step | in main, as before | in main, as before | a worker's start and an install for each run, against the owner's word |
  | What dispatch must learn | a plan that is made twice, and a runtime that runs an operation of main's | nothing | nothing |

  **A is chosen,** as B breaks "one dispatch and one recorded run" where it matters most, when
  something stops, and C is what the owner refused. What the first plan heard goes into the second,
  so both are of one document.
  - **The run index is main's alone.** Main writes the row as the document is known, before a
    runtime is chosen or a worker started. Meanwhile the steps are in the job's progress:
    `pipeline.runs` reads it for a run that goes, whether the kernel that started it lives or not.
    They are written into the row as the run ends. *Rejected:* a deferred write for each step,
    which main applies only when the job is over.
  - **The links.** `pipeline.record_run` makes each lake table's `produced_by` link as it is told
    of the job's end, from its result or, when it left none, from its progress. It takes the tables
    from the write steps of the saved revision, never from what a job says it wrote. *Rejected:* a
    deferred write for each, as a link that can't be made would end the run `partial`, where in main
    it is a `RUN_NOT_LINKED` warning, and a job without a result would need this way too. Main
    never applied such a job's deferred registers either, so a new table it made has no artifact to
    link: `dataset.register(table)` (hidden, for a module) gives it one first. It links what the
    run index keeps of the run's writes, so whoever is told of the end next makes the links that a
    main killed right there did not.
  - **What it wrote is in run history too, as by a run in main** (an initiative moves by it). A
    job's calls come back with its result, so a stopped one's never do, and the write that makes a
    table has no artifact to name yet: for those, `pipeline.record_run` runs `dataset.register`,
    whose own run names the table *(ticket 92)*.
  - **What is lost:** a worker that is killed between a commit and the next line of its progress.
    The table has the version then, and its history the write's own id; the run index does not.
  - **Which runtime:** the pipeline's own, or the one its document names (below; ticket 92).
  - **A value given for a run** travels in the ticket, which is never stored, and in the calls the
    job makes, whose binds run history never keeps. A date, a time or a decimal reaches the job as
    what it is. The job's answer has `<redacted>` for it in each text, a dry run's samples too, as
    any job's answer has for a secret param; its rows are whole.
- **What a source takes *(call, ticket 103)*.**
  - **A bind is given a value by its own name:** `p.run(since="2026-12-01")` or `--var
    since=2026-12-01` gives the bind `since` of each source step that has one, as it gives a
    variable. The document's value is its default, and one that is null has to be given, as a
    variable's is (`VARIABLE_NOT_GIVEN`). A bind and a variable of one name are refused
    (`INVALID_PIPELINE`), so a name given never means both, and no variable of the pipeline
    reaches a query: not its value, not a slice, and not by its name. *Rejected:* `binds={"since":
    var("since")}`, which is a variable that reaches a query; and `s1.since`, which no keyword of
    Python's can be and which names a step the caller may not know.
  - **The document's `rev` of a saved query is what the last save pinned.** Saving pins the current
    revision again, whatever the document says, and says so when that moves one
    (`QUERY_PIN_MOVED`): a document loaded and saved unchanged is a new revision when a query of its
    has changed. The `sha256` decides whether it moved, not the revision's number, and the warning says
    whether it is another revision or another query of that name. A query of another engine than the
    profile's is `ENGINE_MISMATCH`, before the run.
  - **A database's own options are tested by db as the pipeline is saved** (`oracle={...}`, through its
    `db.connector_schema`, which needs no driver), whatever the profile's platform is, as a run
    refuses them too. The pipeline knows none of their names.
  - **The step keeps the pinned SQL's `sha256` too.** A query's name is free once it is renamed or
    archived, and another query of that name has revisions of the same numbers. Its SQL would run
    without a word; it is `QUERY_NOT_FOUND`, as a revision that is gone. *Rejected:* keeping the SQL
    itself in the document, which then has two texts to believe, and pinning the query's id, which
    says nothing to who reads the document.
  - **A bind takes what the source's operation takes:** text, a number, true, false or null. A date or
    a decimal given for one is `INVALID_VARIABLE`, with the conversion to write in the query, though a
    variable takes both.
  - **Binds are held to the SQL before the run** (`match_binds` in `toft.core.sql_text`, which the
    query plugin has too), a saved query's as the pipeline is saved.
  - **A `file`'s `path` is relative,** with `/` between its folders, and its last part may be a
    pattern (`2026/*.csv`). One that is rooted or names a drive is refused, not read as if it were
    inside the scope. The scope is asked as the run is planned (`PATH_OUTSIDE_SCOPE`).
  - **An option block is validated as the pipeline is saved** (`csv={"delimeter": ";"}` is refused,
    naming `delimiter`), and so is everything else that needs no profile: one of `query` and
    `saved_query`, a page rule of the wrong kind (`Paginate`, in `toft.dispatch.paging`, beside the
    files' blocks: a plugin can't import another's).
  - **Two downloads of one run** (`api` with `format`) each have a name of their own in its temp
    scope: a call that shares its rows as `s1.parquet` keeps its file as `s1.response.csv`.
  - **`SOURCE_TRUNCATED`** is for a source whose operation says it gave not all it had (`TRUNCATED`,
    or `partial`), in a real run, when its step has no `max_rows`. The three sources of today write
    every row into the step's file or fail, so it guards against one that would not.
  - **One run, one environment.** Each profile is resolved in the session's, as every call's is, so
    two sources can't be of two environments: the run is refused before its first step, with the
    vault's `PROFILE_WRONG_ENVIRONMENT`.
- **Settled when it was built *(ticket 85)*.**
  - **A run in main is held to its plan as a job is** (`planned_in_main`, see "Planning a call").
    The run goes by the answers its plan heard: the document, the names and the lookups as they
    were then, whatever is saved, renamed or set meanwhile.
  - **What main can know refuses a real run before its first step:** a table or a lake that is
    not there (or the version of one, `sales.orders@99`), and rows too strict for their lake. So a
    step can't read a table that an earlier step of the same run makes, and takes that step's rows
    instead. A dry run is for finding all that is wrong, so there it is that step's finding. As
    a job it can't find it again, as what the step's operation would ask was never planned past the
    refusal: the ticket carries it (`refused`), and the step's call is answered with it *(ticket
    103)*.
  - **A write is planned with the level of its rows,** which each source's plan says
    (`FetchHandler.planned_classification`). Rows that turn out at another level are not written
    (`LEVEL_NOT_PLANNED`).
  - **A variable with no value is refused** (`VARIABLE_NOT_GIVEN`): null in the document and not
    given, in a real run and a dry run. A comparison with null is never true, so the run would
    keep no rows and say nothing. A null that is given runs, with a `NULL_VARIABLE` warning.
  - **A value is kept nowhere,** and an unknown variable is refused by its place, since its name
    may be a value typed in the wrong place. What the document holds is its owner's saved text,
    and stays in the pipeline: run history keeps the revision, and not the document.
  - **The run index has a run from its start,** with what each step did as it ends (without its
    columns, and with the code alone of its error: its message may quote a secret, which the
    Dispatcher takes out of the run's own) and what was written, so `pipeline.runs` shows a run
    while it goes. Run history has
    the rest. A call refused for its own params (a mistyped name, revision or variable) is no run
    of the pipeline; one refused for what the document reaches is.
  - **Each lake table's `produced_by` link is made as the table is written,** so it stands when a
    later step fails.
  - **A tenant runs only its own pipelines:** one of personal's is `PERSONAL_NOT_COPIED`, and the
    hint is `toft use personal:NAME`. So is every `personal:` name in a plan *(owner, 2026-12-24)*: a
    profile's, a lake's, a scope's, a query's and a lookup's. The form of the name alone refuses it,
    so the refusal says nothing of what personal has.

### Each pipeline's own runtime *(owner)*

Each pipeline that runs as a job has its own runtime, named `pipeline-<name>`.
- **Main or job, one rule:** a run is a job when a step of it needs a runtime (`file`, `source`,
  `api`), or when its document names one. `pipeline.show` says it (`runs_in`), and
  `runtimes.explain` with what the job's runtime lacks. A dry run goes where a run goes.
- **What it holds:** exactly the features its saved document needs. The planner knows them,
  because the document names every source, profile and step.
- **Why its own:** a change to `default`, or to another pipeline, never changes what a
  pipeline runs with. A pipeline keeps the libraries it was built with until its document
  changes, so a rerun next month uses what the last run used *(call on the reasons)*.
- **When it is built:** on the first run, or ahead of time with `toft pipeline prepare NAME`
  *(call)*, so the first run doesn't wait for the install. A dry run uses the same runtime, so
  it tests what the real run will use.
- **`pipeline.prepare(name, rev=None, dry_run=False)`** (S1) gives `runs_in`, `runtime`,
  `features`, `installed`, `removed`, and with `dry_run` what a run `would` do first. It needs no
  value of a variable. What a step would be refused for, such as a table that is gone, is a
  warning, and then nothing is taken away, as what that step needs may be missing. So is why a
  stored document does not validate any more, as long as each step's call can still be planned; else
  prepare is refused in the words of its run. A pipeline that runs in main has nothing to build, and
  prepare says so *(ticket 92)*.
- **When it changes:** a new revision that needs more features installs them before its first
  run (`env_add`), waiting for running calls as any change does. A revision that needs the same
  features leaves it alone.
- **Taking a feature away waits for nobody and stops no run** *(ticket 92)*. A run that has all it
  needs goes at once with what is there. What the latest revision no longer needs goes
  (`env_remove`) at the next real run of it that has the runtime to itself, or at its `prepare`,
  which may wait for the runs there and is `RUNTIME_BUSY` after `busy_wait_s`.
  - It comes last. A rebuild, a sync and an install make the runtime whole and may download; taking
    away downloads nothing. A new version of toft with a new dependency would stop it otherwise.
  - One that fails is a warning of the run (`FEATURES_NOT_REMOVED`), and the next run tries again. If
    it left the runtime broken, the runtime is rebuilt at once, and only when that fails too is the
    run refused.
  - A dry run and an earlier revision take nothing away: one look at revision 3 must not cost the
    nightly run a build.
  - **What a run does not need is never what refuses it.** When the runtime can't be rebuilt or synced
    with all it holds (a feature's plugin is gone, a clash since an upgrade), or a feature of another
    revision can't stand beside what the run needs, those features go first, whichever revision
    runs. That is a change the run needs, so it waits as an install does.
  - A change that stops half way leaves the runtime `broken`, which the next run rebuilds and
    `runtimes doctor` names; it is never taken for whole.
- **Whose it is, its id says** *(ticket 92)*: the runtime is found by `made_for`
  (`pipeline:<id>`), never by its name.
  - A pipeline renamed keeps its runtime, which keeps its first name; `runtimes list` shows whose
    each one is, and which pipeline is archived. Another pipeline that gets the old name has a
    runtime of its own.
  - A pipeline has one. The catalog takes no second one with its id, so of two first runs at once,
    with a rename between them, one makes it and the other runs in that.
  - The name is taken from the pipeline's as the runtime is made. At 100 characters it is cut
    (a pipeline's name may have 100 itself, so what it has beyond 91 goes), and a dot at its end
    goes too: `orders.` has `pipeline-orders`. Where another runtime has the name, one made by
    hand or another pipeline's, the new one is called `pipeline-orders-2`.
  - A pipeline that was never saved has no id. A dry run of it makes `pipeline-<name>` for the
    name (`draft:<name>`, the whole of it), and the pipeline of that name takes that over at its
    first run once it is saved, whatever the runtime is called. One never saved is cleaned up as
    an `auto-*` runtime is. One whose remove stopped half way is not taken over.
  - One deleted and made again under its name is another pipeline: it gets another runtime, and
    `gc` removes the first. After a restore from a backup the first run builds it again, as any
    runtime is.
  - A revision that no longer needs a runtime runs in main, and leaves the runtime for the next
    that does. `prepare` names it with the command that removes it.
- **Nothing else uses it.** Selection skips pipeline runtimes, and a pipeline never uses
  `default` unless its document names it. Two runs of the same pipeline may share it at the same
  time. `runtimes install` and `uninstall` refuse it, as does a pipeline whose document names
  another's (`RUNTIME_OF_PIPELINE`); only its expiry is the owner's to set *(ticket 92)*.
- **Its features must install together.** There is no `auto-*` fallback, because one pipeline
  is one ticket in one runtime. With pins from the lock, a clash is known in advance (two
  features declared in `[tool.uv] conflicts`), so `pipeline.save` refuses it with
  `ENV_CONFLICT`, naming the features, before anything runs. It runs no uv, and it is all that
  save asks of a run: a pipeline whose table or profile is not there yet can be saved. One that
  names another runtime is asked too, as that is one runtime like any *(ticket 92)*.
- **The document may name another runtime instead** (`runtime = "erp-legacy"`, one made by
  hand), as long as it has every feature the plan needs *(call)*. A run neither makes it nor
  fills it: `RUNTIME_NOT_FOUND` and `FEATURE_MISSING` give the command that does. Such a
  pipeline always runs as a job, also when every step could run in main: who names a runtime
  wants it used *(ticket 92)*.
- **Expiry and cleanup.** An expired pipeline runtime is rebuilt before the next run, as
  `default` is, because nothing else may run the pipeline. `runtimes gc` removes the runtime
  of a pipeline that no longer exists (an archived pipeline keeps its runtime).
- **Cost.** One runtime per pipeline that runs as a job. uv links files from its cache, so each one costs
  little disk, but the first build of each takes time.

### Direct pipeline functions *(owner)*

Direct functions (`pipeline.trim(table)`, `pipeline.map(table, {...})` and the like) run in the
main notebook. They only shape data the notebook already holds, with DuckDB, pyarrow and
defusedxml, all in main (defusedxml is pure Python). No process starts per call. Their DuckDB
code lives in the plugin's `types/`, imported lazily. Saved pipelines run in main when every step
can, otherwise in their own runtime.

**Settled when it was built *(ticket 84)*.**
- **One op, one implementation.** An op's `select` makes the SELECT for a run's step and for the
  direct function, and the engine refuses the same of it in both. `OPS` alone gives an op its
  methods and its direct function, with a signature and help from its `Params` class.
- **A table in memory is made what a step's file would hold.** Parquet has fewer types than
  Arrow and DuckDB, so a direct function changes those columns as the file does, going in and
  coming out: a duration is its number, a HUGEINT (a sum of whole numbers) a DOUBLE, an ENUM
  text. Without that a step would give other types, and sometimes other values, than its direct
  function.
- **Two columns of one name in any case** are refused in what a source gives, not only in what a
  SELECT makes: DuckDB calls the second `A_1` as it reads them, in a run and directly.
- **A source and a write have no direct function that works on a table.** Each runs another
  module's operation, which is a dispatch. `toft.pipeline.lake(...)` and `write(...)` are steps
  for a list, and with a table they are refused, naming `toft.dataset.fetch_all` or
  `toft.dataset.write`.
- **An expression in a direct function has no variables:** `:since` is refused, with the hint to
  write the value.
- **An op and an operation may share a name** (`rename`): called with a param that only the
  operation has, or with nothing when that needs nothing, it is the operation, and else the op.
- **A check's findings are `Rows`,** as `dataset.check` gives its verdicts. A `relationship` rule
  is refused, in a pipeline too *(ticket 86)*: a step sees no table but its input.
- **Its DuckDB takes the session's `PipelineConfig`,** which the session gives the plugin's face
  (`Facade.module_config`).

### Config, operations and artifacts

- **Feature.** `pipeline`: pyarrow, duckdb, and defusedxml for the XML steps.
- **Config.** `PipelineConfig(dry_run_rows=1000, memory_bytes=2 GiB, threads=4)`: the last two
  are the most a step's DuckDB takes, and a direct function's.
- **Storage.** `PipelineCatalog` holds documents, revisions and the run index. A pipeline
  has no scope *(owner)*.
- **Artifacts.** Pipelines are artifacts, and runs link to them with `produced_by`.
- **In main:**
  - `save`, which validates the document and its DSL expressions (plain Python) and pins the
    saved queries it names (see "The pipeline document");
  - `load`, `list`, `show` (the step graph as text), `runs` and `diff`;
  - `rename(name, to)` (S1), in the artifacts catalog: revisions and runs stay as they are
    *(ticket 82)*;
  - `prepare(name, rev=None, dry_run=False)` (S1): builds or updates the pipeline's own
    runtime for that revision, through `runtimes` (and so through storage), so the first run
    doesn't wait for an install. `dry_run` lists what it would install;
  - `record_run`: hidden, what a run ends with: it writes the run index, as the run begins and
    ends (see "Execution");
  - `overview`: hidden, a read: what the console's list says of each pipeline *(ticket 102)*;
  - `uses(table=None, query=None, lake=None)`: hidden, a read: which steps of which pipelines read or
    write a lake table, or any table of a lake, or run a saved query, and which contracts look at it
    (see "Which pipelines are behind") *(ticket 129)*;
  - the direct functions.
- **`run`:** in main when every step can, otherwise in the pipeline's runtime; a saved
  revision or, in a dry run, a draft.

### Which pipelines are behind *(ticket 129)*

The one thing that must not happen is that a pipeline is called up to date when it is not, or when
nobody can tell. So nothing says "up to date". The best that is said is "no input is newer".

- **A run keeps what it read** *(call)*: of each lake table its version and `version_id`, in the step's
  line of the run index (`read`). An input is newer when the version there now is another one, and
  not one that the run wrote itself. Comparing the commit's time with the run's start was the other
  way: a clock that is put back, a table that is restored and one that is made anew each fool it. It
  is used only for runs from before, which kept nothing, and only one way *(owner's review)*: a later
  commit makes the input newer, and an earlier one settles nothing, so that is "not known" until the
  next run. The line of a step is JSON, so no migration is needed.
- **What it is compared with** *(call)*: the steps of the latest revision, as a run of the name runs
  those, and the newest real run that ended with `success`. A dry run is not in the run index. When
  that run was of another revision and nothing is newer, the list says of which. The newest is the one
  that came in last, and so is the last run that the list shows. By the clock, which this went by at
  first, a run from a clock that ran ahead stayed the last one until its time had come, as if the later
  ones had not been. No migration is needed for it: the index of a pipeline's runs has the row number
  of each, and SQLite gives a new row the next one. 200 pipelines with 1,000 runs each take 0.07 s
  where they took 0.01 s.
- **Not known** are a database, an address, a file, a lookup, a table whose log can't be read, a slice
  that the run was given the value of, and a step with an op, an argument or an expression that this
  toft can't read. It is said beside whatever is newer, and it wins over "no input is newer".
- **A contract that can't be tested** *(call)*: a pipeline that writes a table whose contract needs one
  that is gone would be refused, so it is "not known" too. A table that only a contract looks at is no
  input: new rows in it change nothing in what the pipeline writes.
- **One after another.** A pipeline that reads what another writes, while that other has to run, says
  "Run first: …", also through several. A circle of them ends. Another has to run when an input of it
  is newer, when its last good run was of another revision, and when its last run did not end well, or
  none ever did *(owner's review)*. One that nobody ever ran is a draft, and is not named.
- **In two places, in one wording.** `toft pipeline list` says it in a sentence, and the console on a
  line for each thing. `console/tests/inputs.json` has the cases both are tested by. For a program the
  list has `inputs_detail`, the state and the names, which plain output leaves out.
- **What it costs.** `dataset.newest`, a hidden read of dataset's, answers for all tables in one call.
  It lists the log's folder and reads the newest commit alone, so it opens no table; what it read of a
  commit is kept by the file's time and size. 500 tables take 0.3 s the first time and 0.2 s after
  (the review measured 1.0 s for a first time). 200 pipelines that read 401 of those,
  measured in turns with the code before it, medians of ten: the console's list 0.66 s as before at
  first, and then 0.48 s for 0.67 s, as the documents are read more lightly (`Step.stored`).
  `pipeline.list` 0.38 s for 0.04 s, and `toft pipeline list` as it is typed 3.9 s for 3.4 s. Most of
  that is the look at the 401 logs (0.3 s) and at each step's args (0.1 s), which has no short cut:
  args that this toft can't read may name any table. What needs names alone (completion, Global's
  count, `runtimes.gc`) leaves the inputs out (`inputs=False`, `--no-inputs`), and takes no longer
  than before.
- **Who uses a thing** goes by the latest revision of each active pipeline. One that can't be read is
  told as one that may: a question that left it out would be answered with less than toft knows. No
  link is made for it *(owner's review: "no new link type")*. The console asks before `dataset.drop`,
  before a lake goes to the trash (`storage.trash`) or gets another alias (`storage.mark`), and before a
  query is renamed, archived or superseded, as a pipeline finds a query by its name while that is
  active. Archiving a lake table's artifact changes nothing for a run, so it asks nothing.
- **Through a contract.** A write is refused when its contract looks at a table that is gone. So whoever
  writes `sales.facts` uses the table its contract looks at, and the contract is named by itself when no
  pipeline writes there. A tenant can't ask for personal's contracts, and says so.

## Backup (`toft-backup`)

- **Everything runs in main.**
- **Config.** `BackupConfig(dir="~/.toft-backups", keep_last=10, old_days=7)`. `dir` is an `OutsidePath`;
  one in a git worktree is `PATH_IN_SOURCE_TREE`. The CLI has no settings file, so the
  variable `TOFT_BACKUP_DIR`, when it is set, is `dir`'s default *(call, ticket 79)*.
- **Operations:** `create(passphrase, dry_run=False)` (S1), `list` (S0),
  `restore(name, passphrase=None, without_secrets=False, incomplete=False, dry_run=False)` (S2; one of the
  first two, but for a dry run), `prune(dry_run=False)` (S2), which keeps
  `keep_last`, `delete(name, dry_run=False)` (S2), which deletes the one named,
  `take_secret(name, profile=None, passphrase)` (S2), which puts one secret back, or all that are
  missing, and `doctor`.
- **Only the secrets are encrypted** *(owner, 27 December 2026)*. Whoever can read the folder of a backup
  can read the rest of it: the files, each query's SQL, the hosts and users of the profiles. The other way
  was to encrypt all of it. A lost passphrase then costs the whole backup, and now only the passwords: the
  catalogs and files lie there as they are. The pages and the README say so. Whoever lost it restores
  all but the secrets *(ticket 143, "Without the passphrase" below)*.
- **What a backup holds.** One level's folder:
  - catalogs are copied with SQLite's backup API, which is safe while they are open;
  - keyring entries are exported encrypted through `vault.export` (child); restore copies
    the catalogs back, then puts each secret back under its profile's id (see "Settled when
    it was built (Task 17b)", the restore path);
  - runtime scopes, the package store, temp scopes and `temp/` are skipped. They are
    rebuildable or throwaway, and each `runtime.toml` is kept *(call)*. In a project,
    `.venv`, `node_modules` and `__pycache__` are skipped for the same reason;
  - `tenants.sqlite` is no part of a level, but for the tenant's own settings, of which a
    backup has a copy *(ticket 94)*. A tenant that is not in the tenant list has no
    backups to list or restore until `toft tenant create NAME` adds it again. A backup goes
    back only into the level it was made of (`BACKUP_OF_ANOTHER_LEVEL`): levels are sealed.
- The old backup operations are the reference for the rest
  (`git show dc3289409f21:<path>`).

### Settled when it was built (ticket 79): what a backup is

- **A folder of its own:** `<dir>/<level>-<date>T<time>/`, e.g. `personal-2026-12-20T0805`
  (local time; a second one in the same minute ends in `-2`). It holds `catalogs/`, `files/`,
  `secrets.tftvault` (the export's bytes), `settings.json`, `files.jsonl` (each file's path,
  size, time and SHA-256) and `backup.json`, the manifest.
- **The tenant's settings** *(call, with ticket 94)* are kept in the tenant list, one file for
  every level, so that file is never copied: `tenant.copy_settings`, for the backup module only,
  gives this tenant's alone. The copy has what each setting holds, never what its last change
  replaced: that is there for an hour's undo, and is to be gone after it. A promote word can be
  read in `settings.json` as the level's files can, and in no manifest, report or run, which say
  how many there are. A word that is taken off the list later stays in the backups made before.
  The tenant's number and colour stand in the manifest *(ticket 134)*.
- **Whole or not there.** `create` works in `<dir>/.making-<name>/` and holds a lock beside
  it. The manifest is written last, and then the folder is renamed to its name. So a backup
  cut short is never listed; the next `create` or `prune` of the level removes what a dead
  one left, and the doctor names it. `delete` and `prune` rename a backup to
  `.deleting-<name>/` before they empty it, for the same reason. One that lost a part since is not
  whole any more: `list`, `prune` and the doctor see that a catalog, the list of files, their folder, the
  settings or the secrets that the manifest names are not there, by two looks at the folder and with no
  file opened *(call, ticket 142)*.
- **Others go on working meanwhile** *(call, after the review of losses)*. One pass over a level
  misses what is moved from a place it has still to see to one it has seen: a scope renamed, a file
  taken out of the trash, an Office save. So the files are **gone over again until nothing in them
  moved**, three rounds at most (`level_copy.Copying`): what came or changed is copied again, what
  went is dropped. What still moves after the third is named, and the backup is not whole.
- **What says that a file moved** *(call, after a backup held the first of two quick saves)*. Its
  size and modified time, and for a file whose time can't tell, its SHA-256. A disk's clock goes in
  steps (up to 16 ms, 2 s on FAT), so two saves within one step have the same time. The rule is
  `toft.core.paths.seen`, for whoever compares a file with what it was: a file is **at rest** when
  its modified time (on POSIX its change time too) was 3 s old or more as the reading of it began,
  and a later look that finds the same size, times and file says it was surely not written to. Any
  other is read again, and only other bytes count as moved: one just saved, one dated in the
  future, one that another file took the place of. So files at rest cost nothing more, and files
  just written cost a second read of those alone. Two writes stay unseen: one through a memory
  map, whose program has yet to let Windows know of it, and on Windows one by a program that then
  puts the old time back.
- **One moment for all catalogs** (`level_copy.one_moment`). Each catalog's write lock is taken,
  a read is begun on every one, and the locks are let go some milliseconds later; the copies are
  made from those reads. While one is busy none is held: from the
  second try on it is asked for first, so no writer waits for what the backup waits for. A catalog whose writer holds on past the busy timeout is read as it was before that
  write.
- **The order.** The secrets; a test of each catalog; the first round over the files, the long
  one; then, for each later round, the catalogs' moment **before** the round. When a round finds
  nothing moved, the files are what the catalogs of that moment know, and those are copied. Options:
  A, the catalogs' moment first and the files after it once; B, this. With A, a document saved
  during the long copy is in the files and in no list after a restore. **B.** What is saved in the
  last look itself can still be a file too many, never a row without its file. Each copied catalog
  passes `PRAGMA integrity_check`; a damaged one stops the backup (`CATALOG_CORRUPT`), because a
  backup of it would only push out the good ones. A **search index that is broken, and nothing
  else**, stops none *(with ticket 52)*: it holds nothing of its own, and the level is worked in
  without it until `toft docs doctor --repair` makes it again, before the backup or after a restore.
  SQLite's test fails for both, so each table but the index's is tested by itself then. One that
  can't be opened, as another program holds it, stops the backup too, as `CATALOG_UNAVAILABLE` and
  never as damaged: who reads that moves a sound catalog aside.
- **A lake's table is copied at one version.** First its log (`_last_checkpoint`, then the rest),
  then the files that the copied log's last version is made of, and what else lies there. When
  one of them is gone by then (the table was overwritten and vacuumed), the log is copied again,
  three times at most. A table that others go on writing to is whole all the same, without their
  later versions. A log that can't be read this way (a checkpoint of Delta's second kind whose
  commits were cleaned up, a damaged one) is copied as files like any other.
- **What is left out on purpose is said:** `create` counts what is in the trash, and names the
  folders that are made again, toft's locks in a lake (`toft.locks`) among them. Whoever writes to
  a table holds those: they would only make a backup not whole.
- **What can't be copied is named, and the backup says so.** A link or a junction (never
  followed), a file another program locks, one that moves or changes in each round: each is
  a `BACKUP_LEFT_OUT` warning, the call is `partial`, and the manifest keeps the list, so
  `list` says the backup is not whole. **Its restore is asked for in so many words**: without
  `incomplete` it is refused (`BACKUP_NOT_WHOLE`, naming what does not come back) and changes
  nothing, with it the restore is `partial`. The console shows what is missing above a box to tick.
  A dry run of `create` opens each file and tests each catalog, so it names what the copy would.
  `TOFT_HOME` and `TOFT_BACKUP_DIR` may lie behind a junction, a symbolic link, a mapped or a
  `subst` drive: real paths are compared with real paths. A file that is gone by the time the copy
  comes to it was deleted, and is no loss. **A job that has ended and waits** for a session of its
  environment is named the same way *(with ticket 94)*: what it made is in its temp scope alone,
  which no backup copies. In an archived tenant all jobs wait; there no backup is made either
  (`TENANT_ARCHIVED`), so once it is back they are finished, or named, before anything is backed up. A full disk stops the backup before it starts,
  when the sizes say so, or half way (`DISK_FULL`), and its folder is removed.
- **Nothing in a backup's files is trusted.** The folder may be a synced one or another
  machine's, and anyone may have written in it. So each name in a manifest is held to the rule of
  what it names, a scope's by `validate_scope_name`, which every other module asks: one that is a
  path is `BACKUP_DAMAGED`, before anything is touched. A file of it that another program holds is
  `BACKUP_IN_USE` and never damaged: who reads that gives a good backup up. No link in a backup is
  followed. Where a
  backup lies, not what it says, tells whether it is a level that a restore replaced. A restore
  deletes nothing by a name it was given: of the level it removes only the empty folder that its
  own copy left for the package store.
- **`prune`** deletes only this level's backups as `list` shows them: a folder whose manifest
  can't be read, another level's, and anything else that lies there stay. So do the backups of
  a level with the same name in another `TOFT_HOME` or on another machine (a synced folder):
  the manifest's `origin` is a digest of the machine's name and the level's folder, and
  `list` marks those `elsewhere`. When none of the newest `keep_last` is whole, the newest
  whole one is kept too. Three more are **spared, and named with why** (`BACKUP_SPARED`): one that a
  restore still needs, one that is being made, and one dated after now. The last is of a clock that
  was wrong: counted, ten of them would push out the one just made.
- **A backup that a restore needs is not deleted**, by `delete` or by `prune`. While a restore
  reads one, or reads a replaced level through, it holds `.using-<name>.lock` beside it; a restore
  that ended before its secrets were back needs its backup until it is run again
  (`BACKUP_NEEDED`). Options: A, `restore/lock` alone, which another `TOFT_HOME` that keeps its
  backups in the same folder never sees; B, a lock beside the backup. **B.** Where the folder can't
  be written to there is no lock, and nothing to delete.

### Settled when it was built (ticket 79): the restore

A restore replaces a level, so it must leave the level as it was or as the backup has it,
whatever ends it.

- **Options.** A: copy each catalog and file over today's, one after the other. B: stage the
  whole level beside today's, then swap two folders by renaming. A is short, but each kill
  leaves a mix that nothing can tell from a good level, and today's data is gone. B needs the
  room for both and a journal. **B**, as it alone can be undone or finished.
- **Where.** All in the level's own folder, so that each move is a rename on one volume:

  ```
  tenants/<level>/
    catalogs/  files/  temp/
    restore/lock             # held by the process that restores
    restore/journal.json     # there while the level is closed (see below)
    restore/new/             # the stage: catalogs/ and files/ as they will be
    restore/unfinished.json  # a restore that ended before its secrets and settings were back
    replaced/<name>/         # the level as it was: catalogs/, files/, secrets.tftvault, settings.json
  ```

  `temp/` is not swapped: it holds the locks of what runs, and the trash.
- **The steps.**

  | Step | What it does | A kill here leaves |
  |---|---|---|
  | 1. look | the backup's manifest; the passphrase opens its secrets; the keyring works; its settings can be read; nobody has the level open | the level untouched |
  | 2. stage | copies the backup into `restore/new/`, each file's SHA-256 checked; each catalog passes `integrity_check` and is migrated to this toft by its module's own class | the level untouched; the next restore clears the stage |
  | 3. close | `journal.json` (`closed`); then looks again who has the level open; exports today's secrets into `replaced/<name>/` under the same passphrase, and copies today's settings there; takes over into the stage what today's catalogs say of `temp/` | the old level: the next call removes the journal |
  | 4. move | `journal.json` (`moving`, with every rename to come), then the renames: today's `catalogs/` and `files/` to `replaced/<name>/`, the new ones to their places, then the level's own package store back to its place, when the backup has one | the new level: the next call makes the renames that are left |
  | 5. secrets | `journal.json` (`moved`); the settings back into the tenant list; each secret back under its profile's id | the new level: the next call says its secrets and settings are not back |
  | 6. open | removes the journal | the new level |
  | 7. read through | hashes each file of `replaced/<name>/` into its `files.jsonl`, for its next restore; the level is open meanwhile | the new level; the replaced one has no hashes yet |

  Without its secrets (`--without-secrets`, below) a restore opens none in step 1, sets the level aside
  without a copy of its own in step 3, and puts none back in step 5. After step 7 it looks which profiles
  have theirs.

- **The next call settles it.** `TenantContext.catalog_path` and `files_root`, which every
  access to a level passes, look for `journal.json` (one `stat`). While its restorer lives
  (it holds `restore/lock`) a call waits up to ten seconds, then is `LEVEL_BEING_RESTORED`.
  When the restorer is gone, the call takes the lock, undoes or finishes the restore by the
  journal, says so on stderr, and goes on. Each rename is made only when its source is there
  and its target is not, so a settle that is killed is settled again.
- **A full disk** before the renames is `DISK_FULL`, and the level is as it was. After them nothing
  needs room: the journal with the renames says as much as `moved` does, and becomes the note that
  the secrets and settings are not back, when no other can be written. So no level stays shut.
- **A journal that toft did not write** (empty or zeros after a disk failed, a later toft's)
  stops no level. The renames are also in `restore/new/journal.json`, written before the first of
  them, and which of them are made the folders say. So with that copy the restore is finished;
  without it nothing was renamed, and the level opens as it was. Only with both lost, and a folder
  moved, does the level stay shut (`LEVEL_HALF_RESTORED`): the hint says which folders to move by
  hand. Options: A, `toft backup doctor --repair`; B, the next call. **B**: each call opens the
  level, so a repair that waits to be asked for could not run either. No journal, whatever it
  says, has a folder in `replaced/` deleted that holds a level.
- **A rename that is refused** (Windows: a program has a file of the level open) is tried
  for a few seconds, then every rename made so far is undone and the call is `LEVEL_IN_USE`:
  the old level, whole. When a settle can't rename either way, the journal stays and each call
  is `LEVEL_HALF_RESTORED`, which says what to close; nothing opens a half level, or makes an
  empty catalog in one.
- **Who may have the level open:** the restoring session alone. Another session (its lock in
  `temp/sessions/` is held), a job whose worker runs, a call that runs in any process, and a
  JupyterLab server are `LEVEL_IN_USE`, each named with what ends it. So is a job that has ended
  and waits to be collected *(call, with ticket 94)*: what it made belongs to the level as it is,
  and the restored one may not have the scope it goes into. The look comes after
  the level is closed, so nothing slips in behind it. The console restores with its own
  session for the level; its other calls there wait (see "the console's Backups"). To open the
  level again after `sessions.sqlite` itself was damaged, move that file aside first, as
  `CATALOG_CORRUPT` says: no session opens on a damaged one, so none can restore.
- **What describes `temp/` stays today's.** `temp/` is left alone, so the rows about it must
  match it: the trash and the temp scopes (storage), the notes and contracts of the tables in the
  trash (dataset), the sessions and their running jobs (sessions). A table that is live in the
  backup keeps its own note, though one of its name was dropped since. Each catalog class says so itself (`Catalog.carry_over(today)`), on the staged
  copy, before the swap. `ModuleSpec.catalog` names each module's class; a catalog no installed
  module has is put back as it is, with a warning (`CATALOG_OF_NO_MODULE`). One of today's that
  can't be read hands nothing over (`CATALOG_NOT_CARRIED_OVER`): it may be why the level is
  restored.
- **A document's text from before the restore** may still be in a page or an editor. `docs`
  takes a text that its own writer sent before, or one made from the edit there is, and both
  could be true by accident after a restore: the page would put its text in place of the
  restored one unnoticed. So the docs catalog's `carry_over` counts each document's edits on
  from the higher of the two, and forgets who wrote it: such a text is `DRAFT_STALE`, and is kept
  aside as any other *(with ticket 111)*.
- **Links by name, former titles and the search index** *(with ticket 52)* come back as they
  were: all catalogs are of one moment, so what a text links to (docs) and the names that lead there
  (artifacts) agree, and a backup made before there were any is brought up as it is staged. A
  rename that the backup caught halfway stays so, with every link whole, and `docs.doctor` finds it
  at once, as no call is at it any more. Its note says which edit of a text it had looked at, so
  `carry_over` counts that on with the text's own.
- **A run the backup caught running** was cut short as far as the restored level can know, so
  `carry_over` ends it: in run history (runs), and in the pipelines' own run index (pipeline).
  Two ways were there for the index. A: the restore tells the operation that the run
  `ends_with`, as a finished session does (`runs.session_finished`). B: the pipeline catalog's
  own `carry_over`. **B** *(call)*: it is in the stage, so a kill leaves both ended or neither,
  while A is a call after the swap. Without the plugin the index goes back with the run still
  `running`, as with A.
- **No secret is lost to a restore** *(call, after the review of losses)*. The OS keyring is one for
  every `TOFT_HOME` of the person, and the vault's catalog may be what is damaged. So the keyring can
  have a secret, newer than the backup's, that no copy has. `vault.restore_secrets` gets the export of
  the level as it was beside the backup's own, and looks at each entry before it writes: none there, or
  one that is in that export, is written over; the backup's own is left; any other stays, and
  `SECRET_KEPT` names its profile. *(Ticket 143)* `SECRET_REPLACED` names each profile that had another
  one, which is written over: the backup's may be the older, and the one from before is in the level
  that the restore sets aside, by the command in the hint. When the export can't be made for another
  reason than a vault that can't be read, the restore stops before the swap. Options for taking the
  backup's after all. A: a param of `restore`, for all of them. B: `backup.take_secret(name, profile)`,
  for one, once the person has seen which. **B**: with A one more restore would be needed, and it takes
  every secret or none. The dry run says which would stay, by today's vault. A profile of today's level
  that has lost its secret is no warning of a restore: the command that sets it would write over the
  restored one's.
- **No undo reaches over a restore** *(call, with ticket 57)*. The artifacts and the work catalog
  keep what the owner's last changes replaced, for an hour. A: hand it over with the rest, since
  the catalogs are of one moment and know the same changes. B: erase it. **B**: what one replaced
  may be a secret typed by mistake, which is kept for an hour and not for as long as a backup (as
  with the settings). A change of tasks that the backup caught halfway (`begun`) stays, as its
  other half is in the artifacts catalog of the same moment: `work.doctor` ends it. Today's
  half-done ones, and the undo of today's, are in the level as it was.
- **No catalog is forgotten.** `tests/unit/test_module_catalogs.py` reads every catalog's tables
  and columns, and fails for one that has rows about the trash, temp scopes, sessions, jobs,
  processes, runs or undos and no `carry_over`.
- **A level that is missing** (`LEVEL_MISSING`) is restored from a terminal, as no session opens there.
  The restore makes the level's folder for its stage and its journal, and no `catalogs/` before the
  swap. So one that is killed leaves the level as missing as it was, and one that fails takes the folder
  away again, also with what a killed one left in it. There are no secrets to set aside. What is set aside are the settings, from the tenant
  list, and `files/` when `catalogs/` alone was gone. No history is there as it begins, so its run is
  written once it is back. Where a link to a disk that is not there stands in the place of the folder,
  of one that it is in, or of `catalogs/` or `files/`, the restore is `TENANT_FOLDER_BLOCKED`: it would
  make the level where the link leads, and the disk would hide it once it is back.
- **The restore's own run** began in the history it replaces, so `carry_over` hands over the
  running runs of this very process (by its pid and its start: a pid is used again), and the
  restore ends in the new history. When today's history can't be read, that one run is written into
  the new one as the restore ends.
- **Nothing is deleted.** The level as it was is a backup like another: `toft backup list`
  shows it (`replaced`), `toft backup restore NAME` brings it back, and only `toft backup
  delete NAME` removes it; `prune` never counts or deletes it. So what was made since the
  backup is there, not lost. It takes no more room than it did, and its runtimes go with it.
- **Its files are read through** once the level is open again *(call)*, so its restore finds a
  file that changed since, as any other does. Before the swap the level would be closed for as
  long as that takes. When it could not be done (`BACKUP_UNCHECKED`), its first restore does it,
  and says that nothing tells what changed until then. A damaged catalog, a link or a file with
  other names that its restore will not bring back is named then too, as for any backup. One that
  another program holds just then is there, so it is never named as lacking, which would be for
  good: nothing is written, and its next restore reads it through.
- **Secrets.** `vault.restore_secrets`, for the backup module only, takes the export's bytes
  as its value, and those of the level as it was. With `dry_run` it only opens them (`EXPORT_NOT_DECRYPTED` for another
  passphrase). It puts a secret back under its id when an active profile has that id and
  nothing newer would be lost by it (see "No secret is lost to a restore"), and
  reports the entries with no such profile and the profiles left without a secret. A keyring
  entry no restored profile has stays: the replaced level's profile still finds it.
- **Settings** *(call, with ticket 94)* come back as the backup has them, by
  `tenant.restore_settings`, for the backup module only. The other way was to leave today's: safer
  for the promote word list, where a word that is gone is looked for no more, but then a level is
  not what it was, and a tenant made again would have none. So a restore that takes words off the
  list warns how many (`PROMOTE_WORDS_TAKEN_OFF`), as its dry run does. It is a change as any
  other: `toft tenant undo-settings` puts today's list back for an hour, a page that edits the
  list is `CHANGED_SINCE`, and the replaced level has a copy.
- **The passphrase of a dry run** is optional: what is there can be listed without it. One that
  is given is tried, so a wrong one is found before the restore. *(Ticket 143)* The command in the hint of a
  refused restore has every word that the call had (`--incomplete`, `--dry-run`): one that drops a word leads
  to the refusal for that word.
- **Without the passphrase** *(ticket 143, asked for by the owner)*. Only the logins of a backup are
  encrypted, so a lost passphrase costs those alone: `restore --without-secrets` brings back the rest.
  - *(call)* **It is asked for,** never a fallback: whoever mistypes a passphrase is to type it again, not
    to find their logins gone. So a missing or a wrong one still changes nothing, and its hint names this
    way and what it costs. Both together are `INVALID_PARAMS`, a dry run too. The other way was to let one
    of them win, which is not what somebody who gave the other meant.
  - *(call)* **The level is set aside without a copy of its secrets** (`SECRETS_NOT_SET_ASIDE`, as for a vault
    that can't be read). What the OS keyring has of them stays there under their profiles' ids, and this restore
    writes nothing there, so going back on this computer has every login work again. Options: B, ask for a
    new passphrase to encrypt that copy with. It outlives the keyring, but it is one more passphrase, asked for
    beside the one that is lost, and every secret would be read for it. **A.**
  - *(call, after the review)* **Until a restore with a passphrase puts other secrets there.** Back up,
    set a new secret, restore without the secrets, restore with them, go back to the first level: its
    login has the backup's old secret now. Options: A, keep a hash or a time of each secret with the
    level, and compare; B, say what may be so. **B**: nothing of a secret is kept outside the keyring
    and an encrypted export, not even what only tells two apart. So the restore that writes over another
    one says so (`SECRET_REPLACED`), and going back warns when a level that was set aside later has a
    copy of its secrets, as then that restore put some into the keyring (`SECRET_MAY_BE_OLDER`). It
    names the earliest such level for each profile, which has the one from before. Its dry run and the
    console's plan say it too. It can warn of a secret that is the same.
  - **A level that was set aside so has nothing to open,** so its restore asks for no passphrase
    (`needs_passphrase` in `list`). *(call, after the review)* One that is typed is not used. It can't
    be tried, so a slip of the hand would lock a copy of today's secrets for good; and that copy is not
    needed, as a restore that brings none back writes over none.
  - *(call)* **Who has their secret** is told by the backup's ids, not by its profiles' names: today's
    `erp` may be another one. The manifest has names alone, so the dry run reads the backup's vault
    catalog, in memory (`Catalog.in_memory`): no file is made beside it, and an older schema is brought
    up to date there. The other way was to write the ids into the manifest: then no backup made before
    could say it. A keyring has no way to say that an entry is there but to give it. So
    `vault.secrets_here` reads each, marks it as a secret, and answers with names. A keyring that
    refuses is asked once, as it may ask its owner each time, and stops nothing (`secrets_untold`). The
    restore itself looks last of all, with the level open again. A Ctrl-C then stops the look and not
    the answer: the level is restored.
  - *(call, after the review)* **The vault then knows who has none.** The look at the end is
    `vault.note_secrets`, which turns `has_secret` off for a profile whose entry the keyring told to be
    missing. Else its list, its page and Start here would show such a login as ready until its first
    test. Nothing is noted when the keyring keeps no secrets or would not tell of one: they may be
    there. Nor of a profile that was changed while the keyring was asked: it may have got its secret
    just then. Options: B, read the last look from run history for the state `gone` of the page: list,
    page and Start here would each need it, and a pruned history forgets. **A.** What it costs:
    `vault.doctor` goes by `has_secret`, so such a profile is `NO_SECRET` there, a note and no finding.
    For it does not know which system asks for a login; `vault.import` keeps `has_secret` on for one
    that came without its secret.
  - *(call)* **A backup of which `secrets.tftvault` alone is gone** or damaged is restored so too: nothing else of
    it is worse for that. Without the flag it is `BACKUP_DAMAGED`, which names the way. It is not whole all the
    same: the doctor and Start here ask for a new one, as this one brings no login back with its password.
  - *(call)* **It is finished when it ends.** `journal.json` and `unfinished.json` say whether secrets are to come back
    (`secrets`; an older toft's say nothing, which is yes). So one that was cut short after step 4 waits for
    its settings alone, and what the next call, the doctor and a refusal name is the same command, with
    `--without-secrets`. That profiles lack a secret is for `toft vault doctor` to say, as of any other.
  - *(call)* **The passphrase turns up:** `take_secret` without a profile puts back the secret of every
    profile that has none, over none that is there. A secret of a profile that was archived since goes
    nowhere, and is named. It is the call of `vault.restore_secrets` that a restore makes, on the level
    as it is. A second restore was the other way: it would take back all that was done since.
- **A folder for backups that is not there** (its drive was taken out) is told by `list` and
  `prune` (`BACKUPS_NOT_THERE`), as an empty list would say that there are none. The first backup
  makes the folder, so the doctor misses it only when its drive is gone or run history has a backup
  of the level. The default folder, which nobody chose, is told by none of them.
- **Doctor asks for a backup** *(ticket 130)*: `BACKUP_OLD`, one finding a level however many backups are
  old, personal's too.
  - *(call)* What counts is a backup that would bring this level back: whole by its manifest, made by
    this level itself (`Level.made_here`: not elsewhere, not the level that a restore set aside, as that
    lies in the level's own folder, and none that a wrong clock dated in the future). The time is the one
    in the manifest, never the one in the folder's name. Its files are not read: that takes minutes, and
    `toft doctor` is to be quick. The other way was to count any backup: then one that lacks half the
    level keeps Doctor quiet.
  - *(call)* A level with none at all is named from its first day, also when it has nothing in it yet.
  - *(call)* toft backs up no archived tenant, so nothing can be asked for there that one command does.
    Its days end with its archiving: it is asked for when no whole backup was made in the `old_days`
    before that, or later, and never again after. The hint has the three commands (unarchive, back up,
    archive). To compare with the last call that changed something was the other way: run history does not
    say of each call whether it did.
- **The same disk** *(ticket 130)*: `BACKUP_SAME_DISK` asks `toft.core.paths.disks_of` for the physical
  disks under the level and under the backups' folder, or the nearest folder above that is there. A level
  on two disks shares one when either is in both. It takes no right of an administrator, starts no
  program and takes a few milliseconds: on Windows the volume that is mounted there says its disks
  (`IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS`, for BitLocker's and a volume in a folder too); on Linux
  `/sys/dev/block`, down to the disks under an encrypted or joined device, and for btrfs the device that
  `/proc/self/mountinfo` names; on a Mac the disk whose slice in `/dev` has the folder's device number.
  What none of them tells (a share, a container, a drive that a program makes up) is not spoken of. A Mac's two
  APFS containers on one drive are told as two disks, so nothing is said there either.
- **On another machine** nothing differs: the profiles come back with their ids, and the
  secrets under them. Runtimes are rebuilt from `runtime.toml` when they are next used.
- **A power cut** is not a kill: a backup's catalogs, secrets, settings, list of files and
  manifest are flushed to disk before it gets its name, a restore's staged catalogs before the
  first rename, and each state of its journal; other files only by the system. A file it cost is found by its SHA-256 when it is restored.

### Settled when it was built (ticket 79): where the code is

- **Folders are core's.** A plugin builds no path and reads none of a tenant's own folders
  (`scripts/architecture.py`), and a backup is about nothing else. *(call:)* So core has
  `level_copy` (copies files and catalogs out of a level and back), `level_swap` (the renames,
  their journal, and what every access settles) and `level_backup` (what a backup is: its
  folder, its manifest, `Level`, which lists, makes, stages and deletes them). The plugin says
  who may, in which order, with which secrets, and what is reported. A rule that lets one
  plugin at the folders was the other way: the next plugin would ask for it too.
- **An operation can need the level to itself** (`Handler.needs_level_alone`): the operation
  still looks itself, whoever calls it; this only tells the console to step aside.

### Settled when it was built (ticket 79): the console's Backups

- **The tab** lists the level's backups, and makes, restores, prunes and deletes them. Each
  button makes a dry run, shows what it says in two lists, and only then the operation's own
  form below it: the passphrase, and the two questions an S2 operation asks (ticket 101). What
  the dry run was about can't be changed in that form, but for one: a tick (`without_secrets`) restores without the
  secrets *(ticket 143)*. It puts the passphrase's field away, as a terminal does not ask for it then
  (`ask_unless`), and the dry run is made again for the plan above. While that runs the old plan stays,
  so that the form does not move under the pointer. A dry run that fails, or that finds nothing to do, has
  no form.
- **Against the mockup** *(call)*: the restore's text said that what was made since is lost; it
  is kept as a replaced level, so it says that, the table marks such a level, and it can be
  deleted there, as prune never does. The mockup's panel is a box over the page, as every
  other form of the console is.
- **A restore runs in the level's own session** *(call)*. The console keeps a session open for
  each level, and starts a form's call in another, which would find the first in its way.
  Closing the first and opening it again was the other option: any page that polls would open
  it again half way. The call is made by the level's one thread instead, sizes that are being
  counted there are dropped, and what else is asked of the level is `LEVEL_BUSY` after two
  seconds, not thirty: a browser has six connections to a site, and the other levels need them.
  How the restore goes is answered without the session: the page that started it says so on every
  page of the level, and there its own wait is no error. So does one that is started from the
  operation's form in Tools, from a preset or by making its run again (ticket 101): each is made
  in the level's own session too, and what a page could not ask meanwhile it asks again at the end.
- **An open cursor of the Queries screen** *(call, with ticket 100)* has a session of its own, so
  it would be in the way. A: the restore is refused until the owner has closed each. B: the
  restore closes them all, a batch on its way too. C: it closes those that wait for their page,
  and a batch on its way refuses it (`LEVEL_IN_USE`), as any call that runs does. **C**: a cursor
  that waits costs nothing to open again, while a query may have run for an hour. The page keeps
  the rows that came, and says that a restore closed the cursor, also when that restore then fails.
  A session of the console's is named as such, with where to end its call: the owner sees no
  session there. A dry run closes nothing.
- **What a closing page left** *(ticket 111)* is in the console's memory while the level is
  busy, and is tried again in a session of its own. In a restore that would be in the way, or
  the text would be kept in the level that is replaced a moment later. So a call that has the
  level to itself first has what was left tried at once, and waits until it is kept (10 s, else
  it is `LAST_TEXT_WAITS` and nothing was changed), and what is left while it runs is kept after it, in the restored
  level: as a version `Kept aside`, or not at all when that level has no such document, which
  the terminal and the page tell. The `docs.gc` that the console starts with is in no level
  meanwhile either. A backup holds up none of this: it only reads the catalogs.
- **How far it is** (bytes copied, of how many) shows on the page while it runs, for any call
  that has a `Progress` (`core.sizes.watched`).
- **Undo** after "Back up now" deletes that backup (`backup.delete`), as the mockup has it.

## Notebooks *(owner)*

- **Main notebooks run in main only,** in JupyterLab or VS Code, on main's Python. Project
  notebooks run in VS Code on the project's venv and can't reach toft. No notebook runs in a
  runtime.
- **JupyterLab in the console.** `notebook.start` starts JupyterLab for the tenant (the
  `notebook` extra) with the tenant's `notebooks` scope as its root, so its file browser shows
  only that folder; other scopes are reached through toft calls and browsed on the console's
  Storage screen (screen 33). Its terminal is off (`ServerApp.terminals_enabled=False`), because a
  terminal in main could install packages and break what toft fixed. The console's Notebooks
  screen embeds it, with the jobs sidebar beside it.
- **Embedding *(owner)*.** The console starts JupyterLab with a token of its own and serves it
  through the console's address, so the console's token and Host and Origin validation
  cover it; only the console may frame it (`frame-ancestors`). How *(calls, ticket 48)*:
  - **An address for each level**: the console's server listens on `127.0.0.1` at one more port for
    each level whose JupyterLab a page shows, and hands all that comes there on, web sockets too. The
    same cookie, Host and Origin validation cover it. JupyterLab keeps its own port and token, which
    the server puts on what it hands on and takes out of what comes back; the browser never has it.
  - **Not a path of the console's own address** (`/lab/LEVEL/`), which needs no port: what a cell writes
    runs as a script in JupyterLab's page. There it read the console's page and every level's
    answers, in Edge, and JupyterLab needs scripts of a kind that the console's policy refuses. On a
    port of its own the console and every other level's JupyterLab refuse it.
  - **The page around it**: `/lab/LEVEL`, of the console's own address, frames that port and nothing
    else, so the console's policy names no port (see "Security").
  - **What the two pages tell each other**: a script that the server puts into JupyterLab's page says
    which notebook is in front, what is open and what of it is not saved, and hands over the console's
    keys: `Ctrl+K`, `Ctrl+Shift+Space`, `Alt+1` to `Alt+9`, `F1`, and `Alt+E`, which leaves the frame.
    Every other key is JupyterLab's. It can come from a cell too, so the console takes nothing else from
    it. The console has it save, and open or close a notebook that a page has made *(ticket 141)*.
  - **It stays while the console's page does**: a level that is left keeps its frame, hidden and out
    of reach, with its unsaved cells. Stopping it saves first and names what can't be saved. What
    ended by itself is never started again without a word, and one that was stopped, here or in a
    terminal, not by the screen alone for as long as this console runs: only for a notebook that was
    just made to be opened there *(ticket 141)*. JupyterLab's own *Shut Down*
    is not in its menu there: it asks less, and leaves a box over the page that nothing closes.
  - **Silence is not an end.** A JupyterLab that gives no answer now (a busy computer, or one that
    wakes up) may hold a cell's result. So it answers, or it runs and gives no answer, or it is gone,
    and only its process says which: by its id and the time it began, as a runtime's is told. While
    it gives none its frame stays, the screen says so, nothing is started beside it
    (`NOTEBOOK_SILENT`), and Stop ends its process.
- **A notebook that toft writes** *(ticket 141)*. `notebook.write` takes the cells from another module
  and makes a file that JupyterLab saves again as it is, byte for byte: opening it is no change. It never
  writes over a file. `notebook.trash` puts one into the trash, and refuses one that is open in JupyterLab
  (`NOTEBOOK_OPEN`), unless its caller says that nothing in it is unsaved, or that it goes all the same.
  Both are for a module or the console to ask for, and no command.
- **VS Code.** `notebook.open --vscode` (and a console button) opens the tenant's `notebooks`
  scope in VS Code, with main's Python as the kernel and the tenant set. Both editors work on
  the same notebook files.
- **Sessions.** A notebook starts with `toft.init()` and resumes after a kernel restart (see
  "Sessions"). JupyterLab interrupts a kernel before it ends it, on a restart, a shutdown and its own
  end alike, which cancels the job its cell waits for. So a tenant's JupyterLab has a kernel
  manager of toft's: a kernel whose job runs is ended at once, as a killed one is, and the job goes on.
  An open cursor is no job, as it ends with its kernel: that one is ended as JupyterLab does.
  "Interrupt Kernel" cancels it still *(call, ticket 48)*.
- **Jobs.** A cell that calls a runtime operation starts a job. JupyterLab's sidebar in the
  console lists the session's jobs live; in VS Code the cell shows a job line that updates
  while the job runs. The Runs and jobs screen lists every job.
- **Drift.** A `!pip install` cell could still change main; Doctor reports when main's
  packages differ from what toft installed, with the command that puts them back.

## The console *(owner)*

### What it is

The web app where the owner works with everything toft holds. It is a caller like the CLI:
every action is a dispatch through a session, so it is permitted, recorded and observable. The
CLI stays for small lookups, record changes and triggers.

- **One console, a tenant switcher.** Switching level (personal, a tenant, global) changes
  which session the console's requests use. The console's own server keeps no tenant data
  between requests, except in memory: what the last calls it started found, and the cursors that
  are open *(tickets 69, 100)*. How *(call)*: one server process opens one session per level the first
  time it is used and keeps it while the console runs (a level that Global only counts gets
  none *(ticket 46)*). Each request names its session and runs in that one only; the console
  never uses the process's current session. Requests to
  one session run one at a time, and each session has its own catalog connections. A read that may
  take long goes to a session beside it that only reads (see "The Lakes screen") *(ticket 69)*. The rule
  that a kernel never changes tenant is about notebooks; the console never mixes two levels
  in one request. Long actions are jobs, and live logs follow the run log.
- **What is recorded *(call)*.** Everything that changes something or starts a job is a
  recorded run. The console's own reads (page loads, polling running jobs, `[[` suggestions,
  search as you type) dispatch with recording off, so run history holds work, not page views.
  Only an operation that says it changes nothing may (`reads_only`, off by default: an S0
  operation may repair or end something) *(ticket 46)*. The CLI and notebooks record reads as
  today.
- **Web first.** It runs in the owner's browser. An optional pywebview window that wraps the
  same app may come later.
- **Stack:** Vue 3, TypeScript and Vite for the front end, built to static files and served by
  a small server in `src/toft/console/` that dispatches through sessions of its own. The
  server is built on Tornado, and the built files are committed (`src/toft/console/web`), so
  using the console needs no Node; CI builds them again and compares *(ticket 46)*.

### Security

- It listens on `127.0.0.1` only, on a port chosen at the first start and kept in `TOFT_HOME`. Each
  later start takes the same one, so links and bookmarks go on working; another only while it is
  busy, and the console says so *(owner, ticket 119)*. The token and the one-time URL stay as they are.
  Who else could answer there, and what they would get, is under "The console's address" below.
- **A token made at each start,** kept in a cookie for the session *(call)*. Every request needs
  it. The URL the console opens carries another token, which works once: it is swapped for the
  cookie, so what the browser's history keeps is worth nothing. A fresh URL shows in the terminal
  each time one was used, so another browser, or one that was closed, can come in *(ticket 46)*.
- **Host and Origin validation** refuses any request whose `Host` is not the console's own address,
  or whose `Origin` is another site. What this does not stop (whoever opens the URL
  first, the owner's other programs) is in the console's README.
- **A strict policy for its own pages** *(ticket 46)*: scripts, styles and requests of its own origin
  alone, no page inside it, and none around it (`frame-ancestors 'none'`).
- **Its first opening is for a PDF of the library** *(owner, ticket 53)*, shown in the browser's own
  viewer inside the page: `frame-src http://127.0.0.1:PORT/pdf/`. That path serves `/pdf/LEVEL/ID` and
  nothing else, and only a file whose first bytes are a PDF's, as `application/pdf` with `nosniff`;
  any other is refused there. It may be framed by the console alone (`frame-ancestors 'self'`). It needs the cookie as every address does. No wider than that: with
  `'self'` a page could frame any answer of the console, and a file that is no PDF would run as one of
  its pages.
  - A `sandbox` on the frame or on the answer switches the browser's viewer off, so there is none.
    What a PDF may do by itself (JavaScript, a form, an address it opens, a file inside it) did
    nothing in Edge without a click.
  - A link in a PDF, clicked, replaces the console's tab. So the browser asks before the page is left,
    and only while the focus is in the PDF, where that click puts it. The other site gets no
    referrer and no hold on the console.
  - Without a viewer, or with one that is switched off, the page offers Download and a tab of its own.
- **Its second is for JupyterLab** *(ticket 48)*: `frame-src http://127.0.0.1:PORT/lab/`. That path serves
  `/lab/LEVEL`, a page with one frame in it and no script, whose own policy lets it show that level's
  JupyterLab address and nothing else. No other answer of the console may be framed. Its own address
  keeps JupyterLab apart from the console, but for one thing: a page in a frame may put another in the
  place of the whole tab, and a cell's saved output did so as its notebook was opened. So that frame has
  a `sandbox` that allows everything else a page may do, windows and downloads too, and no
  `allow-top-navigation`, not by a click either. In Edge that cost one thing: the browser shows no
  PDF inside a sandboxed frame, so JupyterLab's own PDF tab is blank there, and *Open in New Browser
  Tab* shows it. A window that is opened from there has no sandbox.
- **Files in and out** *(calls, ticket 53)*. A file that a page sends is a body of its own, up to
  `max_copy_bytes`: a line that says what it is, then its bytes. It is read as it comes, at most 4 MiB
  ahead of the disk, into the level's `temp` folder, and nothing stays when it is stopped or the page
  goes. A page never gets a file's path from the browser, so it copies; a move is for a path that the
  owner types. A file that a page gets has the type its first bytes say. A picture is shown, with a
  policy under which nothing in it runs or loads (an SVG that is opened in a tab, say); a text is read
  by toft and sent as text; everything else, HTML too, is only ever a download.
- **It never shows a secret.** Profiles show names, platforms and settings only. A secret is typed
  into a field that shows nothing, not even how long it is *(owner, ticket 93)*.
- **Production asks first.** Testing, changing or archiving a production profile asks, and a test
  runs in a session of its own opened in production: the rest of the console stays where it is
  *(owner, ticket 93)*. It is so wherever a page uses one, a saved query, a run form or a preset:
  the call runs in a session of its profile's environment, and one of `prod` asks first, each time
  *(call, ticket 101)*. The Scratch page alone, which can only read, asks once for a profile, and
  again when the page was left or 30 minutes have passed *(owner, ticket 123)*: who holds that yes is
  under "The Scratch page". A run is made again only in its own environment, as in a terminal, and asks
  in the same way. A word that stands for a name (`@last`) is looked up before the question, which
  says what it is; the call gets that name, and is asked about again when the word names another by
  the time of the yes.
  A pipeline's profiles are in its document, so the console reads it for the question, and runs the
  pipeline in the environment of the first one that has any *(call, ticket 101)*. One that mixes two
  is refused by the vault, as in a terminal.
- **Copy without showing.** The vault's copy button asks main to put the secret on the
  clipboard. Main marks it to stay out of clipboard history and cloud sync (Windows' clipboard
  exclusion formats; the closest each other OS offers), clears it after 30 seconds unless it
  changed, and logs the copy by profile name, never the value. The secret never reaches the
  browser.

### The console's address *(ticket 119)*

The port is picked at random between 20000 and 29999, where no system hands out ports by itself, and
kept with a random key in `TOFT_HOME/console.json`. So each home has an address of its own, and a
second console of one home takes another one for as long as it runs: only the first address is kept.

**Who else can answer there.** While the console runs, nobody: its socket is exclusive. While it is
stopped, any program of this computer can: one of another account, a container or a WSL system whose
ports are passed on, a development server by accident. The owner's own programs can too, but those
can read `TOFT_HOME` as it is. A page of a site can't listen at all.

**What such a program would get, and what stands before it.** With a port picked anew at each start it
could wait on the one that was just let go, for the tabs that were still open there. So the first five
rows are no worse than before, and better; the last three are what a lasting address adds.

| What | What stands before it |
|---|---|
| The cookie of the console that stopped | It opens nothing: each start makes another token. |
| The cookie of a console that runs on another port meanwhile, as this one was taken | A browser sends each cookie of `127.0.0.1` to every port. So an open tab first asks who is there, *without* cookies, and sends no request to a stranger. |
| The texts that open tabs still hold | The same: the console is asked anew before each request that holds something typed. |
| What the browser asks the address for by itself: a worker's file, a frame, a picture, a download, a part of the page. Its cookie goes along, and what a worker or a frame gets runs at the console's own address, now and once the console is back *(tried in Edge)* | None has its address before the console has proved itself. A worker and a frame need a second proof once they are there: before it a worker is given no text, and without it either goes as soon as the console is lost. A frame needs one each time it loads: one that loads anew while the console is away goes too. |
| Belief: a tab that shows its answers, or says "kept" for it | No answer counts that doesn't prove whose it is. |
| The owner's visit, by a bookmark or a reload while it answers there | Its own page shows, and the browser sends it the cookies, as it does for any page on `127.0.0.1`. *Not stopped.* The console says when another program has its address, and not to go there. |
| What its page leaves in the browser for later: a kept page or a service worker, which would show in the console's place, let in by the console's own link *(tried in Edge)* | The answer to the link has the browser drop all it holds for the address (`Clear-Site-Data`). A link that a page or a service worker opens, which the browser says (`Sec-Fetch-Site`, `Sec-Fetch-Dest`), is refused and used up, and the terminal shows another. |
| Its page itself, still open in a tab when the console is back | *Not stopped.* It is at the console's own address, so once the browser is let in it can ask what the console's page can. It takes a program that answered there and an owner who opened its page and left it open. |

**How a tab recognises its console.** With its first answer a page gets a number and a key, which the
console makes of the home's key, the home's path and the number (HMAC-SHA256), so it has to remember no
page. With every request the page sends the number and a word used once; the answer has to hold the HMAC
of the console's own address and that word, under the page's key. A console started again can say that,
and one of another home can't, also at the same address and with a level of the same name: no text goes
into another home. A program that passes the question on to a console on another port gets an answer
for *that* address. The page asks first, without cookies, before every request that holds something
typed, and before any other one when the last proof is over a tenth of a second old or a request failed;
the console refuses that as it refuses anyone who was not let in, and proves itself in the refusal. So
the proof opens nothing, and the token, the link, `Host` and `Origin` are asked for as before. A question
takes about 5 ms in Edge, and what is asked at the same moment shares one.

**What is left**, for a program that takes the port the moment the console lets go of it. Each open tab
counts by itself:

- *A request that was just let go*: the program must be there within the few milliseconds between the
  proof and the request it was asked for. Then it gets that one, with what is in it.
- *What asks for something without a word typed in it*, up to a tenth of a second after the last proof:
  the cookie, which opens nothing any more.
- *A tab that is closed.* It has no time to ask, so a proof of the last second does: what it holds that is
  typed and not kept goes out, once for each text. So does that its cursor can be closed, and that its
  yes to production is over *(ticket 123)*. While a tab has something of that kind, the console proves
  itself every 0.7 s. A tab with nothing of it sends nothing.
- *A PDF that is open.* The browser's viewer may ask for more of the file by itself: with the cookie, and
  without anything typed.
- *JupyterLab's page.* It runs at an address of its own (below), and saves a notebook there by itself. It
  asks for no proof, so a program that takes *that* port gets the notebook as it is saved. That port is
  another one at each start.
- *What the owner opens*: the console's address in a tab, or a PDF in one.

`console/tests/ways.test.ts` has every way in which the page asks for something, in its sources and as it
is built, each with what stands before it. A new one fails there first.

**A page that is older than its console.** With one address a tab outlives an update of toft, and what it
asks for may be gone. `/api/start` says which toft it is, and which page that toft has; when that is
another one than the page began with, its top says to reload, and whether something typed is on the page
only. It is asked at once when something is refused or not loaded that a page of its own toft has.

**When the address is taken**, the console takes one the system picks, keeps the first, and tries it
again at the next start. The terminal and the page say so, and by whom: another console of this home,
which proves itself in the same way; another program; or the system, which keeps ports back (Windows
does, for Hyper-V).

**A tab that was open goes on** once the fresh link was opened in that browser: then it holds the new
cookie. Until then what it can't send stays in it, and it says that the console does not answer. A tab at
an address that was not the kept one can't go on, and says that too.

**JupyterLab's addresses are not kept** *(ticket 48)*: each level's is picked as a page first shows it. After a
restart a reload finds the JupyterLab that ran on, with its kernels, at a new address, and a tab that was
open makes its frame anew. One with something that is not saved stays, to be copied from: it can't
reach its JupyterLab any more.

### A change whose answer is lost *(mend of 2026-12-27)*

The console did what a page asked, and the connection broke before the answer came: the computer slept, or
the console was stopped. A browser sends a request again by itself when the connection it took had been used
before, a POST too *(tried in Edge)*, and otherwise says that it failed. So an archive ran twice and its
second answer had no Undo, a line was added twice, an entry that was moved was "changed since you read it",
or a notice said "was not added" of what was.

- **Each change that a page asks for has a key of its own**, in the header `Toft-Once`. `post` makes it, and
  `sendFile` for a file, so no screen has to. The server does whatever arrives with one key once: a second
  one waits for the first, and gets the same answer (`toft.console.answered`), also when that one says that it
  was refused or failed. A press of the owner's own has another key, and is done.
- **When the browser gives up, the page asks once more** with the same key, after a new proof.
- **Nothing is done twice for lack of memory.** The answers are in memory alone, five minutes each and a
  bounded number and size of them, and in no history, log or file: they hold what the owner wrote. So a key
  says which start of the console it was made for, and when; both come from the console, with each answer
  (`Toft-Now`). A key that is not known, and that is of another start or older than what is still remembered,
  is refused with `ANSWER_UNKNOWN`, and nothing is done.
- **Another request with a known key is refused** (`KEY_USED`), never answered with the first one's answer:
  the server keeps a digest of what was asked (address, body; of a file, its size and the line that says what
  it is).
- **What only read, or was not begun, is not kept**: whoever asks it again has it done.
- **When nobody can tell, the page says so.** No answer came the second time either, the console was started
  again meanwhile, or it says `ANSWER_UNKNOWN`: then no screen says that nothing was changed. It says that it
  may be done or not, and shows what is there now (`Failure.unsure`).
- **"Nothing of it was kept" is said of a file only when no try had sent all of it.** One that is stopped after
  that, or can't be read any more when it would be sent again, may be there, and the page says so.

Rejected: a `once` of each operation, as captures and started calls have. It would outlive a restart. But the
operations behind some hundred routes would each need a param and a place to keep it, their second call would
be a run of its own with an answer made anew, without the Undo of the first, and the next one could forget
it. What has one keeps it: that is for an owner who presses twice, or a page that sends a text until it is kept.

### Screens

34 screens, built from shared parts: a record table, an artifact page frame, the Markdown
editor, a diagram renderer, the graph, a calendar, a board, a run form, a log viewer, a diff
viewer and a data grid.

- **Home:** 1 Today, 2 Inbox, 3 Quick capture (a dialog, anywhere), 4 Search and commands
  (Ctrl+K), 5 Weekly review.
- **Work:** 6 Tasks (board, list and task page), 7 Schedule (week and month, the entry editor,
  `.ics` import), 8 Initiatives (list and initiative page).
- **Knowledge base:** 9 Knowledge home, 10 Document page and editor, 11 Daily log, 12 Library,
  13 Knowledge graph, 14 Templates, 15 Review queue.
- **Design space:** 16 Design library, 17 New design, 18 Design page.
- **Data:** 19 Lakes and the table page, 20 Sources (later phase), 21 Queries (library, editor
  and results grid; edited SQL runs without being saved *(owner, ticket 67)*), 22 Pipelines
  (list, step diagram, runs per step), 23 Dictionaries (later phase).
- **Build:** 24 Projects (list and project page), 25 Notebooks (JupyterLab with the jobs
  sidebar), 26 Tools (every operation and kit, with run forms and presets), 27 Runtimes.
- **Operations:** 28 Runs and jobs (live and past, with log, cancel and re-run, and open
  sessions), 29 Artifacts (every artifact, with a generic page for types without their own).
- **Safety and admin:** 30 Vault, 31 Promote, 32 Tenants and settings (each tenant's promote
  word list, which can be read only in that tenant; the global schedule always shows tenants as
  busy-only), 33 Storage, Doctor and
  backups (browse scopes and their files, storage usage, Doctor's findings, backups, the trash).
- **Global:** 34 Global schedule and metrics.

The clickable mockups of each batch are linked from the PR that adds this design. They are
throwaway; the console is built in Vue. *(call:)* They are the reference for the layout and
content of the screens they cover, and this text wins where the two differ. A screen
without a mockup gets one before its build task starts, and that task's acceptance
criteria come from this text and its mockup.

### Console QoL

- **Light, dark, or as the computer** *(owner; ticket 132)*: a switch at the foot of the menu, for every level. See
  "What the screen review settled".
- **Ctrl+K** opens search and commands from anywhere: any artifact by part of its name, any
  operation, recent and pinned items. An operation whose params or answer are rows for code
  is not offered *(call, ticket 47)*: a notebook runs it. A screen that what is typed begins comes
  first, and a thing opens on the screen of its type (see "One set of keys") *(owner, ticket 115)*. It
  also finds a saved query by its SQL, a task by its description and a table by a column, begins the plain
  acts, lists what the page can do, and ends with a new note *(owner, ticket 116)*.
- **A card is moved without a mouse** *(owner, ticket 56)*: Space picks it up, the arrows move it,
  Space sets it down, Esc puts it back. Nothing changes until it is set down.
- **What is typed in a run form and not run** is there for who comes back to the form, by level and
  form, in the page's memory only *(call, ticket 101)*. A run that ended well drops it. What is typed
  hidden is never kept. On a query's page the values stay after a run too, and all but the values comes
  back with the query after a reload *(ticket 120)*. The forms of a task and of an initiative are drafts
  on the server *(ticket 119)*.
- **What is typed into a field of a page is kept** when the field is left, or the page *(call, ticket
  57)*: a due date, what a task waits for. A value that is refused stays in its field, with why.
- **Quick capture** is Ctrl+Shift+Space anywhere in the console *(owner)*.
- Every change shows a notice with **Undo** where it can be undone, and Undo works on after its notice
  went: see "One set of keys" *(owner, ticket 118)*.
- **Any width from 700 px on** *(owner, ticket 133)*: the menu becomes a drawer, the filters stand behind a button, and
  the header, the filter and the head of a table stay while a list scrolls. See "What the screen review settled".
- Tabs, two pages side by side, back and forward; keyboard hints on every button; empty
  states that say what to do next. The tabs are the page's own, by level, and in its memory
  only: a reload leaves the page the owner is on *(call, ticket 47)*. A tab is of one level: a step
  into another level is taken in the tab that was last open there, or in a new one, and the key of a
  level goes to that tab as it was left *(ticket 135)*.
- **A key that can't do its act now says why** *(ticket 99)*: its button is grey, and shows the reason beside
  it for five seconds, as it does under the mouse. A letter or Del that is meant for what is typed says nothing.
  Back and Forward go on to the browser then: it may have the page that the console was opened from.
- **A page that got no answer says why, and one press asks again** *(ticket 99)*: **Try again** (Alt+T)
  asks for all that the page has no answer to, also what a part of the page says itself where the reader
  is, and a level that Global got no count of. It is not there for what the server refused, as it would
  refuse it again. A box over the page has one of its own. The button goes with the answer, and the focus is
  then on what came in its place, as it is where the last rows of a list came by **Show more**.
- Every run form is built from the operation's typed params (`params.describe`,
  `Dispatcher.operations`), with the same defaults, prompts and validation as the CLI. A run
  again and a preset use that form too, filled in *(ticket 68)*. A
  call that deletes, stops or replaces something says so and asks first (the operation's
  `asks_first`; a terminal asks for less, "Quality of life"), and each call runs in a session of its own, so a long one holds up nothing
  *(call, ticket 47)*. An operation of tier S2 asks twice *(owner, ticket 67)*, wherever the console
  starts it: from its form, a preset or a run. The second yes is on another key than the first
  *(call, ticket 101)*.

### One set of keys *(owner, 2026-12-25, ticket 113)*

One act has one key on every screen, and the key that other programs have for it where there is one.
A key that trashes, archives or deletes does nothing else anywhere. The set is held by a test on the
place where every button registers its key. The keys it replaces are gone the same day.

| Act | Key |
|---|---|
| Find or do anything | Ctrl+K |
| Quick capture | Ctrl+Shift+Space |
| Go to a screen | G, then a letter, outside a field |
| Change the level | Alt+1 to 9, a level's own number: to the page last open in it *(owner)*, or to the screen's list when one is in it |
| All keys of this page | F1, or ? outside a field |
| To the filter of a list | Alt+Q |
| Walk a list | Down from the filter, then Up and Down |
| Open a row; in a tab; beside | Enter; Ctrl+Enter; Alt+Enter |
| Tick a row | Space (on the board it picks a card up) |
| Find inside this page | Ctrl+F: into the text of a document, a design, a day's log or a template, wherever the focus is; in rows and in a run's log it finds in all that they have; elsewhere it is the browser's own |
| Do it: run, save a form | Ctrl+Enter |
| Run or run again, from a page | Alt+R |
| Keep a version | Ctrl+S, and the cursor stays in the text |
| Rename | F2 |
| Trash, archive, delete | Del, with a question or an Undo |
| Clear the filters | Alt+X |
| Show more rows | Alt+M |
| Undo | Ctrl+Z outside a field; Alt+Z too |
| Fold or open the menu | Ctrl+\, also inside a text *(owner, ticket 112)* |

**Every list is walked the same way** *(owner, ticket 114)*. The focus itself goes from row to row, on the
link that opens each, so Enter, the menu of the mouse and a screen reader have there what they have on any
link. *(call: a list that is one stop, and says which of its rows is meant, would have lost all three.)*

- Down in the filter goes to the first row under it, and Up from there back, with its text and its cursor as
  they were. In a field that suggests something, and while a letter is composed, the arrows are the
  field's. A page without a filter has its first row on Alt+Q *(call)*. While the list is not yet what the
  filter says, Down asks for that at once and waits in the filter; a refused answer, or anything else that
  is typed, ends the wait.
- Home and End are the first and the last row that is there, and the last one says how many are not.
  Page Up and Page Down go as far as both rows still show.
- Back finds the row that was opened, by what it is and not by its place. The place is in the page's memory,
  for the step of its history; each tab and each side has its own. Where others pushed the row down, more
  rows are asked for until it is there, 500 at most *(call)*; else the filter has the focus, and a notice
  says why. It is never a row that did not stand beside it.
- A list that is read again moves neither the focus nor its row on the screen. A row that is gone gives the
  focus to the next one, else to the one before, and that one takes no Enter, no Space and no key of a
  row for half a second *(call)*: the second of two quick presses was meant for the first. The arrow that
  leads there stays there within that time, as the focus took that step already. A key that is held does
  one thing.
- Space ticks a row in the lists of tasks, the subtasks and Promote. In the Review queue it does what puts
  the row in order *(ticket 61)*. Elsewhere it scrolls.
- In the trash of Storage *(ticket 130)* the next Restore button has the focus after a Restore, and not its
  row, so that several are restored one after the other. The half second holds there too: neither a second
  press nor a key that is held restores the next entry.
- In what is late or due today Space marks a task done, Alt+O moves it to tomorrow and Alt+G asks for a day,
  each with an Undo; Alt+F goes there *(call)*. These keys show at the row that has the focus.

Alt+Z is the second key for Undo, never the one a notice shows: UniKey can use it to switch
Vietnamese typing. In a SQL box Ctrl+Enter runs the words that are picked, else the statement that
the cursor is in.

A SQL box has keys of its own, and they stand under it *(ticket 121)*: Ctrl+/ comments lines in and
out, Ctrl+] and Ctrl+[ move them in and out, and F6 goes to the rows and back. Enter keeps the indent,
brackets and quotes close themselves, and Tab leaves the box: it never indents, or the keyboard would
have no way out. When a name is marked in the list of names it takes that *(ticket 125)*. The page cuts a text into statements, and only there: the server gets one statement,
and refuses two. What ends a statement (a `;`, on Oracle also a line that holds only `/`) and the
comments behind it are no statement, on the page and on the server: a second one that Ctrl+/ comments
out does not break the first. Words that hold two statements don't run. After a refusal the word is marked, and the
cursor stands behind it without picking it, or the next Ctrl+Enter would run that word alone. A
refusal belongs to the statement that it was asked for: one that comes when another was sent since is
told with its line, and marks nothing.

The letters after G, as the owner approved them (ticket 112). The menu shows them, and so does a list
that opens a third of a second after G. Quick capture has none, as it has a key of its own.

| Group | After G |
|---|---|
| Home | Today **T**, Inbox **I**, Quick capture **none**, Search and commands **F**, Weekly review **W** |
| Work | Tasks **K**, Schedule **C**, Initiatives **V** |
| Knowledge base | Knowledge home **H**, Document page **E**, Daily log **Y**, Library **B**, Knowledge graph **G**, Templates **M**, Review queue **X** |
| Design space | Design library **D L**, New design **D N**, Design page **D P** |
| Data | Lakes **L**, Sources **D S**, Queries **Q**, Pipelines **P**, Dictionaries **D I** |
| Build | Projects **J**, Notebooks **N**, Tools **O**, Runtimes **U** |
| Operations | Runs and jobs **R**, Artifacts **A** |
| Safety and admin | Vault **S V**, Promote **S P**, Tenants and settings **S T**, Storage, Doctor and backups **S D** |
| Global | Global schedule and metrics **0** |

Sources and Dictionaries are of the later phase: their letters open a page that says it is not built yet.

**What a letter does, and what it never does** *(calls, ticket 115)*. A letter that a person types into
a field, an editor, a grid or a box is never the way to another screen, and a jump loses nothing typed.

- G is heard where no letter could be meant for anything else. In a field, a choice from a list, an
  editor, the rows of a result, an open menu, a form, a question and Ctrl+K it is a letter, and so is what
  comes after it. A choice of several (a radio button, a tick) takes no letters, so there it is heard.
- Nor is a letter heard that is typed to nobody, G or any other of a page. Three things tell. **The
  cursor is on its way:** to a document or a design that was just made, to the text that Alt+E asked for
  before it was there. **Its field is gone,** and its reader did nothing to leave it: the task was archived
  elsewhere. **It follows another letter within a second,** and that one did nothing: "gold" is dropped as
  a whole, not from its second letter on. What is typed within a second after a text was sent or saved
  (Enter, Ctrl+Enter, Ctrl+S) and its field or form closed counts too, as the next tag does; later than
  that G is heard again. All of it is over once the cursor is in a text, or with something done on
  purpose: Esc, Tab, an arrow, a click, a key with Ctrl or Alt. So G Q and then G L is as quick as one likes,
  and who presses a letter of no use waits a second, or presses Esc, before G.
- The wait after G has no end of its own: who reads the list may take their time. It ends with Esc, a
  click, another page and another window, and with any key that is no letter, which then does what it
  does. A letter of no screen ends it and does nothing. A second G is the Knowledge graph. G held down is
  one G, and what is still held after the jump writes nothing on the page that opened.
- The list comes a third of a second after G, and at once after D and S, which wait for a second letter.
  It names each screen with its letters, and the ones that are not built yet too. A letter of those opens
  the page that says so, as the menu does. With two pages side by side, the one with the focus changes.
- A letter opens what its line in the menu opens, which shows the letter: of a screen with tabs the first
  one. So G Q is the Scratch page, with the saved queries one tab on, as a click on Queries has it.
- The letter is the one typed, so it follows the keyboard's layout; on a keyboard with no Latin letters
  it is the key at that place, also where that types a sign, as Q does in Greek and Q and W in Hebrew.
- G leaves a page as a click in the menu does: what is a draft is kept as one, and what is typed in a
  line that is not sent yet (a task's step, an initiative's next task, a line of a checklist, the title
  of a new design) is there again on return, in the page's memory only. So is a line that is refused once
  its reader has gone, and the notice says which it was; one that was taken is not, nor the title of a design
  that was made. With the same page on both sides each has its own line, and neither takes the other's away.

**Ctrl+K** *(calls, ticket 115)*.

- A screen comes first, marked, as soon as what is typed begins its name, its number, one of its tabs
  (Trash, Presets, Doctor) or another word for it: sql for Queries, password for Vault, log for Runs. One or
  many is the same word, so "query" and "job" are Queries and Runs and jobs, also where a scope has that very
  name; and so is what a screen shows one of, table for Lakes. "go to" before it changes nothing. The one
  with the shortest first word is on top, so "run" is Runs and jobs and not Runtimes. A screen that is not
  built yet is found but never first, or Enter would open a page that only says so.
- With nothing typed, what is pinned and what was used last come first, as before. What was used last is what
  was opened, by whatever way: its page says so once, which is no run and asks for nothing. A runtime and a
  scope count when Ctrl+K opens them, as their pages don't know which artifact they show.
- **Each type has one place where it opens,** and one table says it for Ctrl+K, a link in a document, what
  a run touched, a graph, a list and every other link. A test goes through the types that toft knows, so a
  new one can't be left out, and another through the console's sources, so no page makes
  an address of its own for a thing of another screen.

| It is a | It opens in |
|---|---|
| query, pipeline, preset, project, runtime, profile | the page of its name in Queries, Pipelines, Presets, Projects, Runtimes, Vault |
| scope, lake | its scope's page |
| lake table | its page in Lakes |
| design; document, task, initiative, library file | Design page; its own page |
| notebook, and what a type that has no screen makes | its artifact page, as nothing in the console shows one notebook by an address |

- A name that is archived or superseded may be another thing's by now, so such a thing opens on its
  artifact page, which says what became of it. An archived profile keeps its page in Vault, by its id: its
  settings are read there, and one like it is made from them. One that is gone has a page that says so, never a blank one.
- What is personal's opens in the tenant where it can be read there, and the page says whose it is. A project, a
  runtime and a profile have no page in another level: theirs opens in Personal, and Ctrl+K says so before.

**What Ctrl+K looks into, and what it does** *(calls, ticket 116)*. One rule is over all: Enter does what the
marked line says, and who types a name gets what they got before.

- **Order.** Screens, what is called so, documents that say it, the acts and operations, other levels, what
  the page can do; under all of it the lines of SQL, tasks and columns; last the new note. An act stands
  before the operations when Enter opens a screen anyway, when the act is called what was typed and no
  operation is, or when what it makes is named, alone where that is said for it (note, to do) or with a word for
  making it, in any order and number: "back up" is the form of Back up now, "new note", "notes" and "tasks new" are
  acts, "docs.new" stays the operation. A thing's name comes before an act in any case, and so does a screen's:
  "note" begins Notebooks, and New note stands under it.
- **Late answers.** SQL, tasks and columns are asked once the names have answered and the typed text stood
  for a quarter of a second, each on its own, so the names come as fast as they did. What answers within 0.3 s
  stands in one order; what comes later goes under it. No line moves for a late one, a click on a line that
  came under the pointer less than 0.3 s ago only marks it. An Enter from before any answer waits, and opens the
  first line that comes, as the box says meanwhile; what is called nearly so, New note and what the page can do
  are never opened by it. A source that fails is named, and the rest shows.
- **The line** of the SQL is told without the secrets in it, as a run's log is, by `query.search` itself and
  before it is cut or marked: `password = '<redacted>'`. Who looks for the secret finds the query, with nothing
  marked in it. Drafts are not looked into, as an edit that nobody saved is no saved query. Tasks need no index:
  2,000 are read in 25 to 60 ms, 20,000 in about 0.7 s, or 2 s for a word with its marks that nearly all have.
- **A word is looked for as it was copied**: the quotes, brackets and commas around it are left out for tasks and
  columns, as the index of the SQL does by itself; a sign that belongs to it stays for a title (`C#`, `50%`).
- **Screen 4's filters** are asked of artifacts first, and the SQL and the tasks are looked through among those
  alone: a filter over the best thousand left out the one that was looked for. A number at a filter is what it
  shows when it is picked, with a + where it was counted in the first of more. A table that toft did not write
  has no artifact, so no tag and no day: the page says that it is left out by such a filter.
- **Columns** are read from a table's own files, not from a copy in the catalog, which a write from elsewhere
  would leave behind. The console keeps them in its memory and looks for what changed since, 2 s after the last look
  at the earliest: one costs 0.15 s for 300 tables that nobody wrote, and 0.8 s for 2,000. Where it costs more than
  a fifth of a second, ten times as long goes by before the next one, 30 s at most. The heading says as of when it
  is, and where no table was found a line says so as soon as that is a while ago, as a table that was written since
  is not found yet. The first look after a start reads every table, some 15 ms each; it begins
  as the box opens, and the box says how far it is. At most 500,000 columns are kept, some 80 MB: a level that nobody
  asked of for a minute gives its room to the one that is looked at, and of one that is larger by itself the box
  says how many tables were not looked into.
- **What stands before a dot** (`orders.customer_id`) is the table's name when a table with that column is called so:
  the others are left out. Else it is taken for an alias, as `o` is, and says nothing: every table is found with a
  column that starts so. The server says which words a table was found by, and those alone are marked.
- **A condition** copied out of a query (`o.customer_id = 1`, `region in ('north')`, `paid is null`) finds the tables
  by its names alone: its values, binds, functions and SQL's own words are left out, before anything is looked for.
  Its names may be of two tables, so it finds those that hold the most of them, of each alias apart.
- **A table that toft did not write** has no artifact, so nothing else knows it by its name: it is found among the
  tables by that alone, before those with such a column, says "no artifact" and its first columns, and opens on its
  page under Lakes, as any table does.
- **Similar names** are offered only when nothing at all matches, at most two, and never marked by itself.
- **The acts** are one table (`console/src/begins.ts`). Each goes to its page's address and presses that page's own
  button as soon as it can be pressed, so a form is the same from here as from there, and nothing is made by the
  Enter that picked it. Letters typed on the way are for the form; Esc, a click or another key gives it up. Who
  leaves the form by Esc or its Cancel is back where Ctrl+K was opened, one step back in the history, as its page
  was only the way there; what is made in it stays in sight. In a tab or beside the page it stays: its reader asked
  for that. In an archived level the group's head says once why none of them can be done; Global has New tenant and
  New note alone. New note goes to no page: it opens quick capture.
- **On this page** has what F1 lists for the side with the focus, in the same words: its buttons, but for one that
  can't be pressed now, and its keys that no button shows ("To the filter", "Show the list"). Only what answers
  something that is open is not there, nor what a row, a text or a log does with a key of its own. One that is called just what was typed (`versions`, `move to trash`)
  stands before the operations that have the word in their name; what comes to a page that still loads stands
  under the others. Before anything is typed only the arrows mark one, and
  an Enter from before they were seen does none. What ends or replaces something, and Run, gets the focus and
  is not pressed. Ctrl+Enter and Alt+Enter do nothing there, as another tab is another page.
- **A document that was found** by a line of its text opens at that line *(ticket 138)*; "Opening at what was
  found" below says how. One whose name has every word that was typed was looked for by that name: it shows no line
  of its text, and opens where its cursor last was. The Enter that picked it writes nothing in its text, however
  long it is held.
- **New note** is always there and never marked by itself, and no arrow reaches it while anything is still looked
  for: a mark on it would stay there as the hits come above. It opens quick capture over the page, with what was
  typed as if it was typed there: a draft on the server like every other, in no address and in nothing the browser
  keeps. A second quick Enter breaks no line of it. The box takes 500 letters, and the line says so when it is full.
- **The second of two quick presses** does nothing, by the key and by the mouse, as after quick capture: an act that
  only gets the focus would be pressed by it, before anybody read what it says.

No page takes Alt+I while a text of several lines has the cursor: Edge keeps it for itself there, and
the page hears no key at all after it *(tried in Edge on 2026-12-25)*.

The acts that several screens have and the table does not name *(call, ticket 113)*. They keep to the
table, then to the approved boards, then to the key that most screens had, then to a first letter. An
act that can't get a good key has none: Tab goes to its button, and Enter presses it.

In Quick capture Alt and a letter say what it is: **N** note, **T** task *(owner)*, **E** idea, **L**
link, **F** file, **G** today's log. **B** says whether it is about the page, and **K** keeps the box
open. Alt+T does not try again there: that box is over the page, and no key of the page works under it.
An idea is on E and not on I, as Edge keeps Alt+I for itself in a text *(call, ticket 59)*.

| Act | Key |
|---|---|
| The yes of a question, and of a form of one line; leave it | Enter; Esc |
| The yes that Enter must not give: archive a profile, the second yes, save over what is there | Alt+Y |
| New; use Personal's here | Alt+N |
| Edit the text of this page or the thing itself; into a document's text; in and out of JupyterLab | Alt+E |
| Focus mode, and out of it, also inside the text *(ticket 138)* | F8 |
| More actions (the menu of a page) | Alt+U |
| Copy the link; copy as a command or a call; copy a text | Alt+C; Alt+G; Alt+Y |
| Add a link; a tag; put it in an initiative; pin it | Alt+L; Alt+G; Alt+N; Alt+P |
| Make a task about what the page shows | Alt+F |
| Set what was picked beside the button: a kind, a stage, the fields of several tasks | Alt+K |
| Restore, unarchive, make an older one the latest | Alt+W |
| Compare, see what changed | Alt+W |
| Dry run, see what would change | Alt+W |
| Cancel what runs, close a cursor | Alt+C |
| Open its run; open it in VS Code | Alt+O |
| Test code; check a contract or a connection | Alt+S; Alt+K |
| Go on with mine; with the other; discard what was typed | Alt+Y; Alt+N; Alt+L |
| Save as a preset | Alt+P |
| Previous; next; the newest | Alt+P; Alt+F; Alt+N |
| Show everything, after a part of it | Alt+E |
| Columns; the other view of a list; let go of what is picked | Alt+O; Alt+B; Alt+C |
| Open the filters, where the page has no room for them beside its list | Alt+F |
| Filters: kind, type, status, stage, level, when | Alt+K, Alt+Y, Alt+U, Alt+S, Alt+L, Alt+W |

Two acts with one key never stand on one page at the same time: one of them has no key there.
What one screen has alone stands with all others in `console/src/acts.ts`, the one place that names a
key. A button says its act, not its key.

- **Del** is for what takes a thing off its list for good or for 30 days. Where a page has the trash
  and the archive, Archive has no key. It takes the thing that the page is about, and only while that
  has the focus (its title, its buttons, its open menu) or nothing has. In every list, card, panel and
  text, and on a link, a person who presses it means another thing: it does nothing there, and F1 says
  that it waits. **Closing a tab is Alt+End**, not Alt+Del: a thumb that leaves Alt too soon would trash
  what the tab shows.
- **The yes is never on the key that asked.** A key that is held asks once.
- **What ends, deletes, discards or replaces something asks, or leaves an Undo**, at the first press:
  its letter is a harmless act's on another page. `HARMS` in that file names these acts, and a test
  presses each. What does neither has no key: empty the trash, prune backups, uninstall from a runtime,
  undo a run on its own page, format or build a project, start a form over. Alt+C ends at once only what reads:
  a job that looks through a table, a cursor.
- **No box takes a yes for half a second** after what it asks can be read, by its key or by a click: the
  second of two quick presses was no answer. It counts anew when a dry run has said what it would do, and
  when a second question comes. A form that something was typed in has been read *(call)*.
- **The console's own keys** are no page's: Alt+0 to 9, Alt+← and →, Alt+PgUp and PgDn, Alt+End,
  Alt+A a new tab, Alt+J beside, Alt+V the other side, Alt+T try again, Alt+D what a notice offers,
  Alt+H hide it.
- **The browser's own** are taken by nothing: the test lists them, with Alt+I. Alt+D, Alt+E and Alt+F
  open its address or its menu only where a page leaves them alone.

### What the screen review settled *(owner, 2026-12-25)*

A review of all screens gave 67 points, and the owner took them all. They are tickets 112 to 142, and
criteria of the tickets that were still open.

- **Nothing typed is lost.** What documents do holds everywhere: a task's text and edited SQL are
  drafts on the server two seconds after a letter, until they are saved or thrown away (see "What is
  typed for a task or an initiative" and "SQL that is being typed"). The lines that hold a credential
  are not kept, and the page says which.
- **Undo reaches back** over the last ten changes of this console, for the hour that toft can undo them.
  *(call, ticket 118)* One rule holds for it all: **a press is about the newest change, and it takes back
  that very thing as it was left, or nothing, and says so.** Never an older change without a word, and
  never another thing that has the same name by now.
  - **A change** is a call that a page of a console made or started, that ended well, and whose operation
    changes something: what its own page says it does (`does`), so a query that is run is none. Left out
    are dry runs, calls that say they changed nothing, what the console did by itself (it empties the
    trash), and undos. Run history has them, so another tab, a reload and a console that was started again
    know the same ones. What is done on a page alone, and is no call, is a change of that page too: an
    edit that was thrown away, a copy changed in Promote. What another tab typed is none of this one: the
    notice that says so has an Undo, and no later press comes to it.
  - **Which count.** In a level: all of that level's, whichever tab made them, and what this tab made
    anywhere. Elsewhere only this tab's own. What was made in a terminal is undone on its run's page, by
    no key. They go by when they ended, the newest first.
  - **What can't be taken back is said first.** When something newer than the change that a press would
    take back can't be, that press changes nothing: one notice names what is newer (two by name, then how
    many more) and what the next press takes back, and that press does it.
  - **What takes one back.** A module that keeps what its changes replaced says so (`<module>.undoable`,
    hidden, beside each `<module>.undo`), by the call's run; one that went on with what another run began
    names that run in its report (`undo`). Of the others the console itself remembers, by the call's run,
    the thing as it was and as the call left it: its id, name, status and content (of a long text its
    checksum), and one table (`console/backs.py`) says which call puts back what was. So is taken back: a
    document or library file that was made, renamed, changed in kind, field or source, archived, deleted or
    restored; an earlier version of it that was made the latest again; a save of a query, new text or
    earlier revision, where the one that was the latest before is it again, and a first save archives the
    query; a query's name; a saved view; a table's note and contract; a preset, where the one it replaced comes
    back; a tenant that was archived or brought back; a backup that was just made; a copy that Use here
    took of something of personal's, which is archived; and *(ticket 130)* what was restored from the trash,
    which goes there again, and a lake table that a page dropped.
  - **What is asked before it.** The console reads the thing again right before, by its id, and refuses
    with `CHANGED_SINCE` when what the change changed is no longer as it left it. When taking it back puts
    the whole thing away, all of it must be so: a document that was written in since stays, and so does a
    new query with an edit that is not saved, as its page would go from under who types in it. Of a folder
    or a scope that was restored, everything below it is compared (`storage.contents`: name, size and
    time), and the refusal names what is new there. With more than 20,000 files and folders in it nobody
    can say that in time, so the restore says at once that it can't be undone *(ticket 130)*. Where the
    operation itself takes what it replaces (a note, a contract), it is given that too. After an undo, what
    it brought back counts as what the change before it left, so two changes of one thing go back one
    after the other.
  - **What this toft can't write is not offered** *(2026-12-27)*: a colour, a kind, a title, a view, a
    preset's call or a contract that only a later toft knows. Its operation would refuse it, or something
    else would stand there and be called undone. The read of the thing says so (`artifacts.saved` with
    `valid`, `runs.preset_show` without `asks_for`, `dataset.show` with `unreadable`), so no rule stands
    twice. A module's own `undo` puts back what its catalog had, as it was, so there nothing is left out.
  - **An undo is no change to go back through.** `<module>.undo` is told by its name, and any other call
    that takes one back by the console's memory.
  - **An end, or tried again.** Some refusals are an end: `CHANGED_SINCE` and its kin (the thing is in the
    trash, archived or gone), which the server lists and says with the refusal (`over`). The change is let
    go then, and the next press is about the one before it; the page of its run may still undo it, once
    the thing is back. After any other refusal (`CATALOG_BUSY`) the next press tries the same change again.
    When the level's changes can't be read, the press says that it can't tell, and changes nothing.
  - **An undo whose answer was lost** *(mend of 2026-12-27)*. "Maybe undone": the next press is about that
    change and no other, on whatever page, and whether its undo was asked for by a key, by its notice or on
    the page of its run. The console knows what it took back, and says so (`undone_before`, with the
    notebook that went): then the press says "Undone already", does what the page itself has to do after an
    undo, and stops there. Else it takes the change back; when that asks something first, it asks again, as
    a yes that was lost is none. What was changed since goes first, by the rule for that.
  - **One at a time.** "Undoing …" shows at once. A press waits for what is still being sent, and for the
    undo before it, and says so. One that was made before a refusal or a question could be read does
    nothing more.
  - **What does not outlive what.** A reload loses what was done on the page alone, and that several calls
    were one change (five files that were added together go back one by one). A console that is started
    again also forgets what it remembered: those changes are then named and not taken back, and a call
    that took one back counts as a change of its own.
  - In a text field Alt+Z takes back only what a notice offers, as UniKey users press it while they type.
    In Global, and in a level that is not the change's, a notice says its operation, level and time, and
    no name of a tag, document or file.
- **One rule for finding words,** in every index, filter and highlight: no marks, `đ` as `d`, any
  case, words in any order. What has the marks as they were typed comes first; the Search page and
  Ctrl+K show what is called so before what says so, and that order holds within each of the two.
  *(Built and settled with ticket 117:)*
  - **The rule is one function in each language,** `folded` in `toft.core.search` and in the
    console's `marks.ts`, held to one table of cases (`console/tests/words.json`). A Latin letter
    loses its marks, `đ` is `d` and `ß` is `ss`; every other letter is itself, as SQLite's
    tokenizer has it (`й` is no `и`, a dotless `ı` is no `i`). A Latin letter whose marks are
    characters of their own reads the same. In another alphabet a filter reads it so too, and the search
    of documents, lookups and queries' SQL does not find it: SQLite's tokenizer parts `ガ` or `한` that is
    written as two or three characters.
  - **A word without a letter or a digit asks for nothing,** so a title that is pasted, "Kế hoạch – tháng
    12", finds what is called so. When nothing else was typed, a filter looks for the sign, and a search
    finds nothing.
  - **A wrong mark still finds.** `đồi` finds `đối`, after what has `đồi`. A mark that was typed only
    orders the hits, so nobody has to know how a name was spelled. A word with no mark asks for none,
    and the order is by rank as before. A tone in its old or its new place (`hoà`, `hòa`) is the same.
    A filter of a list keeps the list's own order.
  - **The index learns `đ` as the text goes in:** the catalog replaces the letters that the
    tokenizer keeps (`index_text`), in plain SQL, so another program can still write a row. Asking for
    both letters instead needs no new index, but a word with four of them makes 16 questions.
  - **Documents have a second index,** of the words with their marks, which only says what comes
    first: to read the texts of 94,000 hits for that takes 8 s, and the index 0.25 s. It adds a
    twentieth to the catalog. The other catalogs look at the rows they found.
  - **Each catalog makes its index again once,** in one transaction, from what it is made of
    already. It says how far it is on a terminal, and a second toft says what it waits for. A step that
    is killed, or runs out of disk, leaves the catalog as it was. The new index has a name of its own, so
    the old one can stay where it is when a page of it is damaged: SQLite can't drop a table whose
    pages it can't read. A damaged page of the rows leaves the catalog without an index, and the rest
    of it goes on. The texts of saved queries are in no
    row: when the old index of them can't be read whole, there is none afterwards rather than half of
    one, and a search says how to make it from the files. A toft that had the catalog open before the
    step goes on, but can't write to the new index of documents or queries: those tables have other
    names. What it saves is kept, and the doctor says that the index lacks it.
  - **What a line of a file is looked for by** (`storage search --text`) is one text and not words, as
    a line of code is; the marks don't count there either. Names that toft compares as keys, a
    pattern for mail or a database, and a tag are no search, and stay as they were. So does the
    editor's own find, which replaces too: "Replace all" of `ban` may not change `bạn`.
- **A Scratch page for each level** (screen 21) holds SQL that has no name: several statements in one
  text, kept as it is typed, on a profile or on the level's lake tables. It only reads. A change to
  data stays an operation with a form, which asks twice. While production is open, a red band over the
  box says until when, with "Ask again from now on". A statement on the lakes can't be saved as a query
  yet: the button is grey and says why *(owner, ticket 112)*.
- **Rows leave the grid:** Ctrl+C copies the cells that are picked, a button copies them with their
  column names, and "Save all rows" opens the download's form, filled in. Where Excel would round a
  number (more than 15 digits), the notice says so. Find and sort work on the rows that came, and
  say that. A third press on a column's head brings back the order they came in *(owner, ticket 112)*.
  *(call, ticket 122)* The clipboard gets the cells as a table (HTML) that says of each what it is, and
  as text with tabs beside it: in a text alone Excel computes `=1+1` and rounds. A column that has a
  number of more than 15 digits arrives as text. One copy takes 30,000 cells at most; more is a file.
  "Save all rows" is a call of its own (`db.download`, or `dataset.download` for a lake table) with the
  text, profile and values of the run whose rows show. The page holds those with the rows, in memory only.
- **Names as you type,** in two steps: first SQL words, lake tables and the last result's columns;
  then the table and column names of a profile. Those are loaded only when the owner asks, are kept in
  the tenant with their date, and never leave it but in its backups. The later phase's Sources take
  their place. Built *(tickets 125 and 126)*, see "Names as you type" and "The names of a profile's tables"
  below.
- **Dates as words** in a variable's default or a preset's value: `@today`, `@yesterday`, `@today-7`,
  `@month` (the first of this month), `@last-month`. They are worked out once, as the call is planned,
  and shown above Run. A preset works them out anew each time; a run that is made again keeps the
  dates it had. *(built, ticket 128)* One fact gives every day of a run: its `today`, by default this
  computer's day as it is planned. `{date}` in the path of a `file` step is that day too. Above Run stands
  what the server says; the start sends that along, and nothing starts when it is another day by then.
  Only a variable or a bind that is a date takes a word: elsewhere a text with an `@` stays one.
  Rejected: a day worked out by each step, or by the runtime, which may be another one than the page said.
- **Run beside a task or in a runbook** opens the form, filled in, and never starts by itself. When the
  run succeeded, its notice offers to tick the task.
- **A job that ended says so** on any page of the console, and in the tab's title; a failure stays until
  it is seen. No desktop notification: reminders stay out of v1. *(call, ticket 118)* It is every call that
  a page of the console started and did not wait for, not only a job, and none of a terminal's. The
  console's process holds them, of all levels, until a page showed how each ended, and one question asks
  for all of them, once a second at most, from the console's memory and recorded nowhere. A page that
  waits for a call asks for its answer itself, as it began and as it ended. In another level, and in
  Global, the notice does not say why a call failed: that may name what its level alone shows.
- **A screen opens as it was left,** the next day too: picked filters, sort, list or board, open menu
  groups, by level. Words typed to find something are not kept, and open tabs are not brought back.
  *(ticket 135)*
  - **What hides something is said.** A screen that opens with a kept filter says over its page, at any
    width, that it is as it was left, by which filters, and has a button that shows all. The line stands
    until its reader has changed or taken off each of them: also in a tab, beside the page, by Back, and
    where a link of the page itself carries the filter on, as a module of Tools does. "Clear filters" is
    one rule for every screen: the filters go, an order and a view stay.
  - *(call)* **While the line stands, its button has the key of "Clear filters"** (Alt+X), on every screen
    alike, also on one that has no such button or shows none while its list is empty. The page's own button
    has the key again once the line is gone. It empties the field of typed words too, but for Search,
    whose page is of those words.
  - **An address wins, whole.** One with a filter in it opens with that alone, and so does a step back
    or forward, a reload, a tab, and a link that looks for something typed. What a link brought is not
    kept: only what is picked on the page is. A saved view that is pressed on the list is picked.
  - *(call)* **It is asked for as the screen is opened,** and the page waits for it, 0.3 s at most and
    1.5 s the first time. So its list is asked for once, with the filters. Showing what the page
    remembered and putting it right afterwards was tried: with 100,000 runs it shows the address 35 ms
    sooner and the rows no sooner, it asks twice after another tab picked, and it can't know what is gone.
    An answer that is late changes nothing on the page that is open. The menu's is taken when it comes,
    unless its reader has opened or closed a group meanwhile.
  - *(call)* **A pick is kept without a word, or later.** Another process may have the level's catalog, as a
    backup or a long write does: the page waits 0.1 s for it, says nothing, and goes by what was picked for
    as long as it is open. That goes again with the next thing that is picked, and never by the clock. What
    is picked in an archived level counts in the open page alone.
  - **A filter on what is gone is left out,** and the line says which: a tag that nothing has any more,
    an initiative that was archived, a choice, an order or a view that the screen has no more since an
    update. It is kept no longer. A tag or a kind that only Personal may have is not called gone while
    Personal can't be read. What somebody typed into the address is not looked at: the server refuses it, as
    before.
  - *(call)* **A day is not kept.** The schedule opens with today's week, or today's month when it was
    left as a month, and Global's trends without the month, week or day that was looked into: what was
    last week's would hide today. A page of one thing, and Today, the weekly review and Templates, which
    have no filter, keep nothing.
  - *(call)* **A link that speaks of all shows all:** "All tasks", "Sort now", a count of what waits, each
    level's count in Global, a file that was just added and a capture that was just saved open their list
    without what was kept. The menu, a screen's own tabs, "back to the list" and the schedule open as they
    were left. Every way to a list stands in one table of `console/tests/keeps.test.ts`, with its reason
    where it opens as left.
  - *(call)* It is in the level's own artifacts catalog, so a backup has it, and it goes with the level's
    folder. A level keeps 60 screens at most, with a refusal of its own past that. No
    promote and no copy into another level reads it. An archived level keeps nothing new. A browser's
    storage was refused, as it outlives the level and goes in no backup; so was a list in the tenants'
    settings, which each change there would write again.
  - What every level shares is Personal's: whether the menu is folded *(owner, ticket 112)*, and, as
    Global is no level, the open groups of its menu and how its trends are looked at. The menu shows the group of the screen one is on, whatever was left.
  - What a screen keeps stands in one table, `console/src/keeps.ts`, and beside it why each other screen
    keeps nothing. A test opens every screen, and fails for one that is in neither and for a filter that
    is not in the table.
- **The dark look follows the computer,** with a switch (light, dark, as the computer). JupyterLab
  inside the console follows it. A page of a document that is printed stays light. *(calls, ticket 132)*
  - **The switch** stands at the foot of the menu, and Ctrl+K has its three as plain words (`Look: dark`), which
    `dark` and `theme` find too. One pick is for every level: Personal keeps it, beside whether the menu is
    folded, so a backup has it and a browser's storage has not. It needs no operation and is no run. One that
    can't be kept counts in the page where it was picked, which says so, once.
  - **The server writes it into the page** (`<meta name="color-scheme">`), as a browser paints a page's ground
    before any script or style of it came. It reads Personal for each page it serves, for 0.3 s at most, and for
    1.5 s after its start: that first page is blank for some 0.8 s longer than it would be, and has its content
    no later. Past that a page has the look that was read last, and takes the kept one with its first question.
    Other tabs have a pick at once, another console of the same home within half a minute. Personal is read as
    it stands: after an update of toft only who opens Personal brings its catalog up to date, and a console that
    started since has the computer's look until then.
  - **Every colour has its two values at its name** (`light-dark()`), so no rule of the page speaks of a look. The
    system's own colours (`forced-colors`) go before both. Only what paints by itself is told: the graph's
    canvas is painted again where it stands, and a diagram is drawn in both looks, so that neither a change
    nor the printer waits for it. The dark drawing lies over the light one: on paper, copied and saved it is
    light, in every editor.
  - **What is somebody's own stays as it is:** a picture, an SVG with a rule for the dark in it, a PDF's page (whose
    viewer, the browser's own, shows its own pale ground for a moment as it opens), and a diagram whose
    text brings a colour of its own, by a theme, a style, a class or a coloured block: that was chosen for a light
    ground, and half of it would turn. A picture stands on white, as one that lets its ground through was drawn
    for that; the frame round it is dark.
  - **JupyterLab follows until its owner picks a theme in it**, and that pick is its own: written whole, by
    JupyterLab, at the first try, and there in a browser of its own too. As long as none is picked, the
    console's script in its page says that the look's theme is set, has JupyterLab take the other as the look
    turns, and takes that theme out again of whatever JupyterLab writes: so nothing of the look is on disk. Its own
    setting for this (`adaptive-theme`) was tried and refused: it writes each theme that it takes as if it were
    picked, and while it is on, the first pick only switches it off.
  - **The words found in a list** stand on a quieter yellow than the mockup's, as grey text on that one had 3.5 to 1.
- **A narrow window, and heads that stay** *(owner, ticket 112; calls, ticket 133)*. At 700, 860, 1,024 and
  1,440 px no page scrolls sideways. A window at 200 % zoom is half as wide to its pages, so all this is also for
  who reads large.
  - **Two widths count.** The window's, 1,000 px, says whether the menu stands beside the page or over it, as
    a drawer, and whether two pages fit beside each other. All else goes by the page's own width, as a menu and
    a page beside take from it: under 1,000 px its filters stand behind one button, **Filters** (Alt+F). With more they
    are a column beside the list, which stays as the list scrolls, and scrolls by itself where the window is lower.
  - **One button and one key turn the menu**, Ctrl+\ also inside a text: they fold it in a wide window, which
    Personal keeps, and open the drawer in a narrow one, which nothing keeps. A click in the drawer closes it and
    gives the page the focus. A keyboard that has `\` only with AltGr can't press that key in a browser: the button and
    "Fold or open the menu" in Ctrl+K stand in for it, and it gets no second key.
  - **The menu scrolls by itself**, so a click in it leaves the page at its top. A document's page and today's log open
    with the cursor in the text and are scrolled no further than the cursor needs, so their heads show first too.
  - **The header is one line at any width.** Where the row of levels has no room it is one button with a list, the
    same for the keys. What the closed menu would say is said there: what runs, and what Doctor found.
  - **A second page needs 1,000 px**; in less it opens in a tab, with a word on why. Of two that were open as the
    window got narrow, the one with the focus shows and Alt+V changes them. The other is not drawn again, so
    nothing typed in it is lost.
  - **The filter's row and the head of a table stay** under the header, by the browser's own `position: sticky`. The
    table's box cuts off what is over its height (`overflow-y: clip`) and scrolls sideways alone; a browser that can't do
    both is found by trying it once, and there the head goes up with its rows. With 5,000 rows a frame takes 6 ms
    at the median, as before, and 73 to 91 ms for the slowest twentieth (71 before). Moving the head by a script was
    tried and refused: 90 ms at the median, and a pixel behind. The line that counts the rows goes up with them,
    not as in the mockup: each line that stays takes one from the list. In a window under 480 px high only the
    header stays. The list begins anew as something is picked or typed, and not at a press only to look.
- **Colours have names** *(ticket 131)*, all in one file of the console, each with what it is for, and a
  test refuses one that is written out anywhere else. Near-equal ones became one name. A text has a
  contrast of 4.5 to 1 on its ground, and a sign 3 to 1, in both looks. The dark look gives the same names
  other colours; a test lists the few that are the same in both, and why *(ticket 132)*.
- **A round dot is a run's** *(ticket 131)*: how it went, or that it goes on. What is Personal's has a lock
  and its name in a tenant, an operation that changes things has a pen, one that asks twice says so in
  words, and what was typed is kept (a tick), changed (a pen) or refused (a warning). So nothing is said
  by a colour alone.
- **A moment has one form** *(ticket 131)*: `today 09:58`, `yesterday 17:52`, `24 Dec 06:30`, and
  `24 Dec 2025` when it is of another year and half a year away or more, with the whole of it on hover: in
  January the runs of December keep their times, and nobody takes their days for the next ones. Seconds stand
  on a run's page only. What goes on says how long beside it ("for 3h07m"). *(calls)*
  "3 h ago" is not written any more: it gets wrong while a page is open, and two of them can't be
  compared. Days before today keep their time, as the mockups' own function has it: a list of a night's
  runs needs it. A planned hour, a day that something is due and a length keep their own words. The
  terminal says the inputs of a pipeline in the same form (`toft pipeline list`).
- **Levels are told apart:** each tenant has a number and a colour (see "Tenants"). The number stands on a
  small square of the colour, before its name in the switcher; the round dot is a run's alone. Its name, a
  line under the header and the tab's icon have the colour too. The icon is the tenant's letter, white on
  its colour. Archived ones stand under "More", and Ctrl+K and their keys open them. A colour that
  another tenant has is swapped with it, with Undo *(owner, ticket 112)*. The colours are eight, each in a
  light and a dark tone, and a test holds that each can be read and that no two are near for eyes that
  see no red or no green *(ticket 134)*.
- **Capture from any program:** `toft capture --window` opens a small window that works without the
  console, on a key the owner gives its Start-menu shortcut (Ctrl+Alt+J is offered; Windows allows no
  Space there). One command makes the shortcut, and only on request. It names the level it saves to,
  large and in its colour: the one last worked in, and Alt+1 to 9 change it. After it saved, it says
  where the thing went, offers Undo and closes itself after 2.5 seconds, unless "Keep it open" is ticked
  *(owner, ticket 112)*. How it is built: "Capture, the inbox and the day".
- **Words at a line's end are read,** English ones only: a day (`fri`, `24 Dec`), `!high`, `#tag`. They
  are shown as chips, and one press puts them back into the title. A note that ends in a day or `!high`
  stays a note, with the words in its title; Alt+T makes it a task *(owner, ticket 112)*.
- **Start here** stands on Today of an empty tenant. "New tenant" opens that page, and "Three things to
  do first" on the tenant's own page goes *(owner, ticket 112)*. *(calls, ticket 142)* It has four lines: a
  profile, a lake, what you bring from Personal, the first backup.
  - **A line is ticked by what is there,** never by a press. It says what there is and leads to its screen; one
    that is missing opens its form over the day and names the whole command, which asks in a terminal for the
    names it needs, so that pasting it makes nothing that nobody named. One that can't be read is neither, and
    says why. An active profile counts, and says what it still lacks: a setting, its secret, a test that went
    through as it is now. A lake counts while its folder is there; an active copy that Use here made; and a
    backup only when it is whole, of this level, not dated later than now, and made since the tenant was. After
    a restore into a new tenant that is so too, until its next backup.
  - It is the part `start` of `day.show`, which is in no day unless it is asked for by its name
    (`toft today start`). It reads, leaves no run and makes no catalog.
  - The card shows while something is missing, until it is dismissed (Alt+W, with an Undo). What can't be told
    does not bring it, as the rest of Today and doctor say that. When the last of the four comes it says that
    the tenant is ready for work, or what one of them still lacks. The level keeps a dismissal as it keeps how
    its screens were left, so a backup has it, and it is no run. The tenant's page says in every level how much
    is there, never what, and shows the card again (Alt+S).
  - Personal, Global and an archived tenant have none. An older tenant that lacks one of the four has it too.
  - The promote word list is no line of it: the list of tenants, and the tenant's own page, say who has none.
- **A console without a level** has one page, at every address: "New tenant", which makes Personal with it, and
  the command beside it. Its Today opens then; a tenant made elsewhere opens too, but not while a name is
  typed here *(owner, ticket 112; built in ticket 142)*.
- **Copy as update** gives plain lines under Done, In progress, Waiting and Next, titles as they are
  written; lines can be unticked first. *(calls, ticket 66)* It stands on Today and in the weekly review, and
  `toft today --standup` prints Today's as a text alone. Today's Done is since the working day before this
  one, so on a Monday since Friday, and its Next is what is late or due by the next working day; a week's
  Done is that week's, and its Next is due by the end of next week. It is of the level's own tasks alone:
  Personal's never go out with a tenant's. The text is what the box showed, whatever is done meanwhile.
- **Doctor warns of old backups:** none in seven days (a config field), or a folder on the same physical
  disk as `TOFT_HOME` (see "Backup").
- **The trash of a level is a tab of screen 33** *(ticket 130)*, and Usage's card leads there. It lists the
  entries, the oldest first, with the days that each is still kept, and Restore on each row; the filters are
  words of the name or the kind, and whether its days are over.
  - A name that is taken, and a scope that is in the trash too, are answered under the entry's row: a free
    name filled in, or the scope restored first.
  - **Emptying** asks how much: what is past its days, picked first, or everything. The question says how
    many, what becomes free and the first six by name. *(call)* Nothing takes it back, so its yes is Alt+Y
    and not Enter, and it passes the ids of what it named.
  - The entries of a module (a runtime) have no Restore. Library files and documents have a trash of their
    own (30 days, see "Documents").
- **The shared pieces come first** (keys, walking a list, one rule for words, Undo, drafts), so that the
  editor's comforts, the Inbox and Today are built on them once.

### SQL that is being typed *(ticket 120)*

- **One keeper for each draft** in a page (`console/src/typed.ts`) outlives the query's page. It sends two
  seconds after the last letter, every 15 seconds while the typing goes on, and at once when the page
  is left. A page that closes sends its text too, up to about 60 KB for all of them.
  "Kept" is said once the server has the text, and never before; the browser asks before it closes a
  page only while something is not kept.
- **Two pages** *(call)*. SQL has no version `Kept aside`, as a document has: a revision is what runs. So
  the page whose text came second shows both and keeps its own, not on the server, until its writer
  picks one, with Undo. A page where nothing waits takes over the newer draft, says so and has Undo.
- **Another query has the name now** *(call)*, as the one that was here was renamed or archived. The page
  shows the one there is, and above it the text that was typed for the other: it is no edit of this one.
  It goes on under the other's new name, is saved as a new query, or is thrown away, with Undo.
- **Undo of a save** makes the revision before it the latest again and has the text as the draft; of a
  first save it archives the query, and New query has the text. *(Call, with ticket 118.)* It takes back
  the save, and never what was typed since, here or in another tab: that stays the draft, the notice
  says so, and the text that was saved is in its revision. So it is where the page that saved is gone
  (another tab, a reload): the console takes the save back by its run and touches no draft.
- **A profile that is not offered any more** is said, and no other is picked in its place: it may be of
  another database. Today and yesterday are the reader's own calendar's.

### What is typed for a task or an initiative *(calls, ticket 119)*

- **What it holds for:** a task's description, a new task's whole form, a new initiative's, an
  initiative's goal, name and days; and, as they are the same form, an artifact's description and a
  table's note. A title that is renamed in its line, a tag and a subtask are one line each, and stay as
  they were: kept when they are saved.
- **Whose it is.** A draft is of the operation that would save it and of the thing that changes
  (`work.update` of a task), or of what the operation would make (`work.create`): one each in a level,
  whatever page or tab it is typed in. `artifacts.draft` keeps it, beside the thing it is of, so no module
  needs a table for one more text. A document and a query keep their own, which a save there takes along
  in one change.
- **A lake table goes by Delta's own id** (`delta_id`), not by its name, which another lake may have
  tomorrow, nor by its artifact, which stays behind with the old alias. The id is the same with
  another alias, in the trash and back, and after an overwrite; a table that is made anew has another.
  The draft says what the table was called, so the page of that name finds it and has it copied.
- **A text whose thing is gone** (undone elsewhere, or a restore of an older backup) can't be a draft,
  so the page that has it says so on every screen, with a button to copy it and one to let it go.
- **When it goes there:** two seconds after the *first* letter that the server doesn't have, not after
  the last. Such a text is short and is sent whole, so whoever types without a pause has at most two
  seconds on the page alone. SQL waits for a pause, 15 seconds at most, as it may be long.
- **When it goes:** saved, thrown away, or typed back to what is saved; each of the first two has Undo,
  by the list of ticket 118. `Esc`, closing the form and leaving the page keep it. **The console drops
  what a save had, not the page:** a tab that was closed right after `Ctrl`+`Enter` left the draft of a
  task that was made, and the task was then made twice. So the save says which draft it is of; the
  console keeps that text with the run that is about to save it, and drops it once that ended well. A
  text that was typed since stays. A console that ends before it could drop it finds in history how the
  run ended. It goes with its
  thing, and stays while that is archived: the page shows it, to go on with once the thing is active
  again. The undo that would take away a thing that was just made is refused while something is typed
  for it.
- **Two tabs** are as with SQL: the one that comes second shows both, and its reader picks. A tab in
  which nothing waits takes over the newer text and says so. Undo has the one of before, and as no later
  press comes to that, the notice stays until it is hidden.
- **Somebody changed the text meanwhile** (another tab saved, a terminal): the form shows what it says
  now above what is typed, and saves over it on a press of its own. The save says which text it was made
  from (`was`), and the server refuses it when that is no longer there, so it holds between two looks of
  the page too.
- **A refusal is about a field** when the operation says so: `HandlerError.param`, and `about(param)`
  around what reads one. A part of a call may name a param of its own, so the Dispatcher lets out only
  those that the call has. The console's form shows it there, and never guesses it from the words. The form
  stays as it was typed, with the focus in that field.
- **Ctrl+Z after a discard** *(with ticket 118)*. Something new that is typed in that place holds the
  undo of the discard back, as it would replace it. A press then names that, and the next one goes on to
  the change before it. Once the new text is saved or thrown away, the discard has its turn again.
- **Undo of a save while something else is typed there** (a task was made, and the next one is being
  typed): there is one draft for a new task, so the text of the first would be kept nowhere. The press
  says so and changes nothing; the next one undoes the save all the same.
- **One keeper, two homes.** `keepTyped` serves queries and these. The keeper of documents stays by
  itself: it cuts versions, keeps a second text aside and takes toft's own changes into a text that is
  being typed, and the common part would be the sending alone.

### The Queries screen's cursor *(ticket 100)*

Rows come to the page from a live cursor, so something has to hold it, and nothing may stay open
once the owner has turned to something else.

- **Who holds it.** The console's server (`toft.console.cursors`), never the page and never the
  level's own session: each cursor has a session and a thread of its own, as a started call has.
  So a slow batch, or a cursor left open, holds back no other request of its level, and two pages
  with the same query open have two cursors that know nothing of each other. A page holds its
  cursor's id only. Eight are open at once at most (`TOO_MANY_CURSORS`).
- **The next batch over HTTP.** A POST asks for the batch after the last one the page has, by its
  number, and is answered at once; the page then asks how it goes until the batch is there. A
  second press, or a request sent twice, names the same number and asks for nothing more. The
  server keeps a batch until the page says that it has it, and no batch before it.
- **Who closes it.** Whichever comes first:
  - the rows run out;
  - the owner presses Close, or runs the query again (the page closes the cursor it had);
  - the page is left: another screen, query or level, a closed tab or browser, a
    reload. The page says so as it goes (`keepalive`, so that the request outlives it), at
    `beforeunload` already when nothing makes the browser ask first: Edge ends a page that goes to
    another site without a `pagehide` now and then. A page that shows another screen has the time to
    ask first who is at the console's address, and then says it;
  - its page asks nothing any more, after a browser that crashed or lost the last word. An open
    page asks how its cursor goes every 15 seconds, and once a minute at least in a tab that is
    not looked at, so 150 seconds of silence close a cursor that waits. One that has a batch on
    its way gets ten minutes, as a browser may let the hidden tab of a long query sleep. Silence
    is counted while the console runs: the time a computer slept is none *(call)*. *(Known: the
    last word of a page that goes while a batch is on its way is lost now and then, in 3 of 200
    measured exits from Edge, and that cursor stays open for those ten minutes. A shorter time
    would end the long query of a tab that only sleeps.)*
  - its query is renamed or put in the trash elsewhere. The rows that came stay on the page, which
    says what happened;
  - a restore from the console needs the level to itself, and the cursor waits for its page: the
    rows that came stay, and the page says so (see "the console's Backups");
  - eight minutes pass without a request for rows. Asking how it goes is no such
    request, so a page left open does not keep its cursor. The time is the clock's and not the
    process's, so a computer that slept through it closes the cursor as it wakes. The page says
    "closed after 8 minutes without a look; run it again". A runtime closes an idle cursor too
    (`cursor_idle_s`, ten minutes), and its words are for whoever holds a cursor in a program. So
    the console asks its session for that time and comes before it, however short it is set;
  - the console stops: it closes them with its sessions. When it is killed, the cursor's worker
    ends with it, as any cursor's does ("Cursors").
- **As its tenant is archived** an open cursor goes on to its end. Its session began while the
  tenant was active, and the cursor is no job, so nothing of it waits until the tenant is back: its
  run ends in history as any other, and the rows stay on the page. An archived tenant's queries
  also run, each to its end, as a fetch only reads *(call)*. They need a runtime with the driver of
  the profile's database, and an archived tenant makes none. So there the page asks first
  (`runtimes.explain`, which refuses with `TENANT_ARCHIVED` what such a tenant refuses), and Run
  says why it can't. It asks in the environment of the picked profile, as the run is made there
  *(call, 2026-12-26)*: the vault gives a profile with an environment to no session of another, so
  a look from the level's own session refused every such profile, and only untagged ones ran. The look
  is a session that keeps no record, so nothing of the archived tenant changes by it.
- **Cancel** stops a batch that is on its way, the first one too, as Ctrl-C in a terminal does:
  `Session.interrupt()` makes the wait for the worker end in another thread, the worker is
  killed, and the run is recorded as cancelled. A query over the lakes runs in the console's own
  process: DuckDB is told to stop, also while it opens the tables and between two batches, and what
  it spilled goes *(call, ticket 124)*. `toft.core.interrupts.stopped_by` gives a call the event of
  its Dispatcher, and whatever waits in another thread looks at it (`stop_if_told`), but for what is
  `unbroken`: what no Ctrl-C cuts in two, no Cancel does. DuckDB is told within a twentieth of a second,
  and ends when it looks: mostly within a second, and a join of four billion pairs took it 2 to 6. It is for a session that has no other use,
  as every later runtime call or query of it ends too, and its `close()` drops the cursors still open.
  *(Call.)* Rejected: `runs.cancel`, which ends jobs and a cursor is none; raising in the thread from outside (`PyThreadState_SetAsyncExc`), which may
  land in the middle of the record's own writes.
- **A close has 30 seconds.** A worker that does not answer it (a server that hangs, a process that
  was suspended) is ended then, as Cancel ends it: no cursor keeps its place for good *(call)*.
- **What the server keeps of the rows,** in its memory only: the last batch until the page has
  it, and the whole text of each cell that was cut (at most 32 MB for a cursor; a cell past that
  says that its whole text is not kept). They go when the page is left, or eight minutes after the
  last look. Rows are in no run, no log, no address and no storage of the browser. A batch does pass
  through a file: its worker hands it over in the call's temp scope, as any value ("Cursors"). The
  console reads it, removes it (`Session.close_released`), and only then tells the page of it, so
  none is on disk while a cursor waits. One that a killed console had not read goes with its temp
  scope, as the next session opens in that tenant.
- **When a query last ran** comes from run history (`runs.latest`), which may be long, so the list
  asks it as it opens, as it is shown again and after a run of the page beside it, and not each 10
  seconds with the rest *(call)*. Only the newest 3,000 fetches of each kind are looked at. A query
  with none among them says "no run since" the oldest of those, and never that it has not run. A
  fetch keeps the query's id, so a rename loses none. One that kept no id (cancelled as it opened,
  failed, or made before this screen) counts by the query's name, unless the query is younger than
  the run. A run that did not succeed says how it ended.
- **Values are text, made by the server** (`toft.console.rows`): a number to its last digit,
  whatever its size, a moment with its zone, binary as hex, a list as JSON. A null is a null,
  which the page shows apart from an empty text. A text longer than the grid shows is cut, never
  a number, and comes whole when it is asked for.
- **The page keeps at most 5,000 rows:** the oldest go as more come, and it says which it shows.
- **A production profile** *(owner, ticket 93)*: a profile of an environment is used in a session
  of that environment, which is the cursor's own, so the rest of the console stays where it is.
  One of `prod` asks first, each time; the Scratch page has a rule of its own, below.
- **A profile that is changed as a run begins** *(call)*. The console reads the vault to ask, or to
  let the run begin, and the call reads it again when its session is open: 0.15 to 0.24 s later. In
  that moment the profile may get another file, or become production's. So the cursor looks at it in its
  own session (`production.unchanged`): right before the call, and once more before the first row is
  shown. When anything of the profile is another by then, the run ends as `PROFILE_CHANGED`, and no row
  of it is shown. This is for a saved query and for the Scratch page alike.
  What is left is the moment between the first look and the call's own read of the vault, 0.02 to
  0.03 s. A query that falls into it does run, on the profile as it is now, and its rows are thrown
  away. It is let be: to close it, the mark of the profile would go with the call, as a param of the
  fetches of two plugins that each caller sees, and be compared where the planner reads the vault; and
  what could happen there reads only.
- **What history has of a run from this page** is what it has of any fetch: the SQL as typed
  *(owner, 2026-12-22)*, never a bound value or a row. The page says so where edited SQL is run.

### Names as you type *(ticket 125)*

A box that SQL is written in offers names after two letters, after a dot, and with Ctrl+Space.

- **No name is marked until the reader marks one** *(call)*. Down or Ctrl+Space marks the first, and only a
  marked one is taken, by Enter or Tab. So a text that is typed without those keys comes out as it was
  typed. Measured on eleven real statements: a list that marks its first name by itself, as many editors
  do, writes something else at 16 of 70 line ends (`from orders` becomes `from sales.orders`).
- **No list stands over a word that is done.** By itself it closes at a word of the engine that is typed
  out, unless a name begins so, as Down is most often meant for the next line there. Of 122 such line ends
  in eleven real statements, 13 still have a list, where 34 had. Ctrl+Space opens it there too. Words that
  go together (`order by`) are offered with what is left of them, and nothing twice (`left left join`).
- **The page has the names, and no letter asks for one.** The console says the lake tables with all their
  columns in one answer, and after that only whether they are the same. Rejected: a question at each dot,
  which waits for the server just where one types on. They come from what the Search has read already
  (`toft.console.columns`), 0.3 seconds at a time. While tables are still to be read, the first time in a
  level, the answer has their names alone, once, and the columns come when the last one is read:
  2,000 tables of 40 columns are 2.7 MB in 34 to 43 seconds, the time that the Search's own look takes.
  With all columns in every answer it was 107 MB and 49 seconds. Rejected: only what is new at each look,
  for which the console would have to remember what each page knows. After a restart of the console the
  page keeps the columns that it knew until all are read again.
- **What a dot offers is sure, or nothing is.** The columns of a table or alias of the same SELECT, by the
  brackets it stands in; the tables of a lake. A sub-select in a FROM and an ON see the tables before them
  alone, and the text of a `WITH` none of its statement's. A column that two tables have goes with the name
  of each (`o.customer_id`), as the bare one is refused. Behind the name of a `WITH`, of a sub-select or of a table
  that is not known nothing is offered. An older version of a table offers the columns of today and says
  so *(call)*, as those of each version would be read from its log.
- **Never offered:** a value that was given for a variable, a cell, a table of an archived lake, and
  personal's or another tenant's tables, as a statement reads the lakes of its own level.
- **The last result's columns** go when another profile is picked *(call)*, as another database has others,
  or with a new result. A run that is refused leaves them: that is when one looks for the right name.
- **While an input method composes** there is no list, and no key of the list is taken. It opens when the
  word is put in the text, with no name marked, as for letters.
- **The words of an engine** are kept in the page (`editor/sqlwords.ts`), from the documentation of each.
  Those of DuckDB are compared with DuckDB's own list by a test.

### The names of a profile's tables *(ticket 126)*

What the tenant keeps of them, and how a load works, is in "db (`toft-db`)". This is the page: under the box
of the Scratch page and of a query's page, for the profile that is picked there.

- **The line under the box says what there is:** how many names, of which profile, read when. Beside it are the
  button that loads them ("Load the names", later "Load them again") and "Forget them". While they load it says
  how many it has, and the button cancels. The names from before are offered until the new ones are whole.
- **Forget them is one press** *(call)*, with no question and no Undo: a load has them again. The approved board
  had a menu "Names…" with both, and an Undo; two buttons say the same in one press less.
- **The key is Alt+K** *(call)*. The board had Alt+L, which discards the edit on a query's page.
- **A question is of the profile it was asked about.** When another profile is picked, a question that stands
  goes, and one that is on its way is not asked: a yes to one never counts for another. What an answer does as it
  comes is always for the profile that was asked about, whichever shows then.
- **A cancel says so.** From the press on the line says "It is being cancelled…", as a worker may take 20 s to
  stop, and no second press is taken. Then a notice says that it was cancelled and what is offered now, also in
  another tab and after a reload. It is no failure. A screen reader hears that the names are read and how many
  they were, and not each number on the way.
- **The focus goes on.** When "Forget them" goes with the names, the button that loads them has it.
- **Each first dot is a run in Runs** *(accepted)*, `db.load_columns`, as it asks a server something. Runs have no
  mark for what a page asks by itself, and this adds none. One that failed is none of Today's failures nor of
  the week's, as the list in the box has said it. A load that failed is.
- **The first dot behind a table reads its columns.** The list opens at once and says "Reading the columns of
  orders…", and has them as they come. A dot tries once: after a failure the list says why, and Ctrl+Space
  there tries again. Nothing else reads columns: not a name that is typed, not a table in a FROM. So where one of
  several tables has columns that nobody has read, a bare name is offered with its table's (`o.id`), as the other
  may have it too.
- **What is offered runs as it is written.** A table of the login's own schema goes by its name alone, the others
  with their schema. Quotes stand only where the engine needs them: Oracle reads a plain name in capitals and
  PostgreSQL in small letters, so `"Orders"` and `orders` are two tables there, and a dot offers the columns of
  the one that the statement names. In SQLite they are one.
  - What stands before a dot is read in the same way: `Sales.` is `sales`, and `"Sales".` is `Sales`. When no
    schema is called so but for its case, its tables are offered with it (`"Sales".orders`), and taking one
    writes the word before the dot anew *(call)*. Rejected: to offer nothing and say why, as the reader would then
    type what the page knows.
  - The name of the login's own schema on Oracle is not kept, so a schema that is written and is not among the
    names is taken for that one: `toft_reader.orders o` has its columns behind `o.`.
- **Nothing is there yet:** Ctrl+Space behind a dot says "The names of erp are not loaded. Alt+K loads them". A
  dot alone says nothing.
- **Production is asked about first,** for a load and for columns.
  - A dot is no question *(call)*: it comes in the middle of a word. The list says "Ctrl+Space asks before it
    reads the columns", and that opens the question. Rejected: to ask at the dot, as the next letters would answer
    it; and to read without a question, as a dot is typed without a thought of the server.
  - On the Scratch page the yes is that of its runs, and the 30 minutes are shared *(owner)*. A query's page asks
    before each run, so a yes for its runs is nothing it could give: there it is for names alone, for 30 minutes
    or until the page is left, and the server lets no run pass by it *(call)*.
- **They may be of yesterday.** The line has their date. After a run that found no such table or column it says
  that the name may be gone, beside the button that loads them again.
- **Any page finds the load that runs,** also one that another tab started or that went on through a reload. One
  that a terminal made shows within 30 seconds.
- **20,000 tables** *(measured in Edge, on an SQLite file)*: a load takes 1.6 s; the page's answer is 2.2 MB and
  takes 0.25 s once, and 0.02 s each time after, when it only says that they are the same. A letter takes 10 to 17 ms
  where a table is wanted, against 3 ms with no names, and 28 to 42 ms against 10 to 13 in a text of 70,000 letters. The
  catalog is 1.0 MB, and would be 41 MB if the 40 columns of every table had been read. The page has all names, so
  no letter waits for the server; it makes the offers of a list once.
- **At Personal** the line says that Personal keeps none, and there is no button that could only refuse.

### The Scratch page *(ticket 123)*

It is the first tab of Queries, and the first page of that screen: `G` `Q` opens it, and so does the
menu. The saved queries are the second tab, at the address they had. One text for each level is the
draft `scratch` of the query plugin; what it runs on, the rows at a time and the kind of each value are
kept with it, never a value.

- **The console's server holds the yes** (`toft.console.yeses`) *(call)*, and never the page. The
  question has an id, which the server makes; the yes names it, and from then on the server knows when it
  was said, for which level and for which profile. A page that only says that it was told yes is asked.
  Rejected: a mark in the page or a token that a page keeps, as either opens production for as long as
  the page likes; and a yes for the browser, as a second tab would run with no question that its reader
  saw.
- **It ends** at whichever comes first:
  - 30 minutes after the yes, however often it was used. Two clocks count, that of the time since the
    computer was started and that of the day, and the one that says more: neither a sleep nor a change of
    the time makes it longer. A second yes does not either;
  - the page is left (the menu, a tab, another level, a reload, a closed browser tab) or its reader
    presses "Ask again from now on". The page says so to the server, as a cursor's page does. When that
    word is lost, nobody has the id any more, and the 30 minutes end it;
  - the run that it was said with could not begin (eight cursors are open, say): the next one asks;
  - anything of the profile's row in the vault is another: it was edited, archived, or is of another
    environment. A test of it changes nothing of it *(call)*;
  - the console stops, as it is in memory only.

  An answer that was on its way while its page ended the yes does not open it again on the page. The id
  of a yes is sent in a request's body and stands in no address, as an address is kept in more places.
- **It is one page's and one profile's** *(call)*. Two tabs are asked each for itself. A page that turns
  to another profile and back is not asked again: it was not left.
- **It is looked at as a run begins.** One that began goes on after the 30 minutes, and so do its next
  batches: they are of the statement that was asked about, from a cursor that is open already.
  "Save all rows" is a call of its own, and asks each time.
- **What changes data is refused before the question** *(call)*, or a yes would be asked for what can't
  run. `db.screen` reads the text alone, with no server. It refuses what a fetch refuses, and what a
  fetch leaves to the server though the text shows it: a WITH that inserts, updates, deletes or merges,
  `SELECT ... INTO`, `FOR UPDATE`, a second statement. A word that may be a name is let through.
- **What gets past the text, and what stops it then.** A function that writes is seen by no text.
  PostgreSQL and Oracle run every fetch in a transaction that is read only, SQLite opens the file for
  reading only, and DuckDB takes one SELECT over views of the level's own lakes. What is left is a
  function that opens a transaction or a connection of its own (an autonomous one of Oracle, `dblink`),
  or that works on the server's files. Only a login that may only read stops that: the db plugin's
  README says how to make one, and a superuser of PostgreSQL is refused.
- **The environment is always seen** beside the name, in words and not by colour alone, also on a narrow
  screen. A page that nobody used before begins with the first profile that is not production's, else with
  the lakes. A profile that turns production while the page is open is seen as that within 15 seconds; its
  next run asks at once, as the server looks at the vault for each. The answer to a run says what the
  profile is now, and the page goes by that: the pill, the band, the question and the line over the rows.
- **The page names what runs.** The button and the line over the rows say which statement it is, and over
  rows of the lakes the line says which version of each table they are of *(ticket 124)*. In a
  text of more than 100,000 letters the box does not read the statements at each step of the cursor. The
  button says "Run" alone then, until the cursor has stood still for 0.3 s; what runs is read as it is
  pressed, and the rows have its name.
- **The last texts that ran** come from run history (`runs.latest`): the newest six of the level, each
  once, whoever ran them, but for those that ran last as a saved query. History leaves passwords out, so
  a text that held one is another text now: it stands there, and can't be put back in the box *(call)*.
  They are walked as every list is, but Enter puts the text in the box where it opens a link elsewhere: a
  row here has no link *(call)*.
- **The lakes** ask no question: they are the level's own files, and nothing on this page changes them.
- **A statement from a table's page *(ticket 124)*.** "Query it", "Read these rows" of an older version, and
  "Query them" of the rows that break a rule open this page with a statement. It is handed over in the page's memory alone, so it stands in no address,
  no storage of the browser and no log, and only for the Scratch page of that level that opens next.
  - **Nothing that stood in the box goes.** The page waits until the console has said what was typed there,
    by this tab or another, and puts the statement at the end as one of its own. Where the text ends in a
    quote or a comment that never ends, all that follows would be a part of that, so the statement goes to
    the start. One that stands there already is gone to, and not put twice; a comment around it does
    not count. While the console can't say what was typed, the page says that the statement waits.
  - **The box is on the lakes then** *(call)*, and the notice says what it was on before: a statement over
    the lakes that runs on a profile would read another table of that name. Undo takes back both.
  - **"Query it" and "Query them" never run by themselves.** "Read these rows" does *(call)*: its rows are what was asked for,
    the lakes have no question and only read. What runs then is that statement or none: the page looks
    whether it is what the cursor stands in.
  - In an archived tenant it is on the page alone, as all that is typed there is. Personal's table has
    neither in a tenant, as a statement reads the lakes of its own level: the button says so.
- **Its own keys:** Alt+K loads the names of the profile's tables, as on a query's page. Alt+P goes to what it runs on, Alt+W asks about production again from now on, and
  Alt+G opens the form of the operation that changes a lake. The approved board had Alt+T for the second,
  which is "try again" on every page *(call)*.

### The Lakes screen *(ticket 69)*

- **What a look costs, and where it runs.** A lake may hold a thousand tables, and a table ten
  thousand versions, so no look waits on the level's one session: each is answered by a reader of its
  own (`Route.apart`, `Levels.apart`: a session that reads only and keeps no record), six at once in
  all levels. The list gives the lakes and the names of their tables first. What it says of each
  table comes after, 200 tables at a time (`dataset.facts`), and later only of those whose `mark` is
  another by then. A table's page asks with its mark too, so a log that takes seconds to read is read
  once, and again only when something that the page says of it changed. Measured with a thousand
  tables in five lakes: the list shows after 0.5 s, all that it says of them has come after 30 s,
  and 200 that did not change are asked again in 0.25 s. A table of 10,000 versions takes 0.3 s,
  or 10 s when its log has no checkpoint (toft's own writes leave one each hundred versions); the
  level's other requests take 0.03 to 0.15 s meanwhile. A restore needs the level to itself, so
  it waits for the looks that run, until their sessions are closed, 30 s at most, and until it has
  ended no other begins (`Levels.give_way`): the page keeps what it shows, and asks again.
  Of the six looks, four at most are of one level, so none has them all (`levels.Turns`). One whose
  page has gone by its turn does not begin, and one that waited 30 s is `LEVEL_BUSY`. Measured: a page of 10,000 versions without a checkpoint, left 12 times, kept
  another level's list waiting for 40 s before, and 0.1 s since.
- **A lake without its folder** says that it isn't there, with doctor's hint, and never that the lake
  has no tables yet: its tables are lost, or they are where somebody moved it.
- **Personal's table, from a tenant,** is no table of the tenant's: `mine.budget` finds none there. So
  the page copies, and shows, the call that reads it: `s.personal.dataset.fetch_all(table=…)`.
- **What is cut says so.** The list has 5,000 tables at most, 50 of a lake at first; a page 5,000
  columns, 500 of them shown at once, and a filter finds the others; the history 1,000 versions,
  then the command that lists more.
- **How far the rows can be trusted** is said in one word on the list and in a sentence on the page,
  by one rule in one place (`console/src/screens/lakes/trust.ts`; every case is in
  `console/tests/trust.test.ts`). "Contract kept" stands only where toft knows it. The first of these
  that is true *(call)*:
  1. a write goes on now;
  2. the last write that was meant ended after the newest version was made, and the contract refused
     it ("last write refused"), or it failed. A write that made that very version did not fail;
  3. the contract can't be read;
  4. there is no contract: then whether a run of toft's made the newest version, or a program outside
     it;
  5. nobody tested these rows by this contract (see "Which contract was checked"): "written outside
     toft", or "not checked yet";
  6. the last check of this contract at this version found an error-level rule broken: "check failed";
  7. a rule could not run in the last test, such as one whose column is gone: "not checked", and which;
  8. a freshness rule's time has passed since the version was made: "not checked yet", as rows that
     were there then can't be fresh now. A later check that passed says so for as long again;
  9. a warn-level rule was broken in the last test: "kept, with warnings", with which rule and how
     many rows. It needs a look, as the others from 2 on do;
  10. else "contract kept".

  A test is the write that made the version, or a later check of it. The word has the time of it
  beside it, and where a rule looks into another table or at the time, the sentence says as of when it
  is. Until run history answers, the word is "looking…", and once it has not answered for a minute,
  "can't be told now": never one that history could take back. The write that is meant is the one that
  ended last, by the table's id, so one that waited for another and was refused after it counts, and so
  does one from before the lake had another alias. One that failed before its rows were tested, or an
  older toft's, is known by the name it was given alone. A dry run is no write that was meant. Only the
  newest 3,000 runs of each operation are looked at (`runs.latest`).

  A tenant does not read personal's history. So of personal's table that has a contract it says "told
  in Personal", and the page why: what a write or a check there found isn't known here.
- **Editing.** The note and the contract are each changed only in the place of the one that the page
  showed (`was`, `replaces`). When it is another by then, nothing changes, what was typed stays, and
  the page says so. Undo is a second change, made the same way: it brings back what was there only
  while what it takes back is still in its place. So neither asks first *(call)*, except where a
  contract that can't be read is replaced or cleared: nothing can bring that one back. A contract is
  edited as the text of its rules, or given as a file of a scope, in the operation's own form. What
  is typed there is kept as a note's text is, in the page's memory: Escape and another screen leave
  it, a reload asks first, and the form says when the contract is another since.
- **Jobs.** `dataset.stats` and `dataset.check` are started as any call the page doesn't wait for, and
  are recorded jobs. A second press while one runs starts none, nor does another page's that shows
  the same version and the same contract: the server gives it the job that runs
  (`Starts.start(alike=)`). How it ended is said in a live region too, as is another trust word. Of
  personal's table a tenant starts none (`RUNS_IN_PERSONAL`): it has a runtime for one, but its jobs
  use its own things alone, so each would be refused (`PERSONAL_NOT_COPIED`). The button says so
  before a press, and the page opens in Personal, where the job runs. The table's rows are read in
  main, as a run of the tenant's. An archived tenant starts a job only where its runtime was made
  before; elsewhere the button says why it can't (`runtimes.explain`).
- **Where a table's values are.** A summary's smallest and largest values, and the rows that break a
  rule, are in the answer of the job. The console's process holds it, in its memory only, with the
  last 50 calls that ended; the page asks for it by the job's id, which it keeps in its own memory by
  table. So it is there when the owner comes back to the table, and gone after a reload, after 50 more
  calls, or when the console stops. The page says when a result is of other rows, by the
  `version_id` that the job read: a restore of the level brings numbers again. Run history, which
  goes back with the level, keeps which table and version a summary read (`history_keys`), and of a
  check and a write how many rows broke each rule (`broken`), so how each rule went the last time
  shows after a reload too. No value is in an address, in the
  browser's storage or in a log. The rows of the table come from a cursor, as a query's do, and only
  when the owner asks for them: a fetch is a run, and opening the page is none.
- **The way to the rows that break a rule *(ticket 127)*.** The error of a contract, a check or a rule
  tells a terminal and a notebook that the report's `verdicts` hold the rows. A page that has them says
  "The rows that break it are below" in its place, with a link: a table's contract, a pipeline's run, an
  operation's own page. A page that has none says how to get them, and the run's page is one, also
  after a reload: a check is made again there, a pipeline has its dry run, and a refused write is made
  again by the code that has its rows. An answer gives them apart from its report (`broken`), as the
  texts of a grid, so an id of more than 15 digits stays right, and each has its secrets hidden before
  it is cut.
- **The statement that finds the rows that break a rule *(ticket 124)*.** The report of a check has some
  of those rows, and only the page that asked for it has the report. So a rule that broke has "Query them"
  in the contract's table, which puts the SELECT that finds them all on the Scratch page, as "Query it"
  does, and does not run it. `dataset.rule_query`, a hidden read, writes it.
  - **It is the check's own query** (`toft.core.rules.statement`): one place makes both, and in the
    statement each value stands in the text where the check binds it. A number with a point is written with
    an exponent (`1.25e0`), as DuckDB would read `1.25` as a DECIMAL, which compares otherwise. A `unique`
    rule so gives each value that is there more than once, and how often, and `freshness` the newest one:
    what the check counts, and the comment above says it. A `sql` rule stands in the statement as it is,
    over a WITH for `data` and for the other tables that it reads. One that names `data` twice makes DuckDB
    hold the table for the statement, where the check's view does not (5 million rows: 590 MB for 32 MB);
    `NOT MATERIALIZED` changes nothing in DuckDB 2.0.1 (597 MB), and to write the table's name into the
    rule's own text could make another rule of it. What is over DuckDB's limit it spills. A test checks each kind of rule over
    nulls, NaN, empty texts, numbers a FLOAT or a DOUBLE rounds, the edges of a day and Vietnamese letters
    in one part and in two, writes the table again, and holds the rows of each statement against those of
    the verdict; another does so with the verdicts of an overwrite, an append and a merge. A `sql` rule
    that looks at the clock (`current_date`) finds what breaks it when the statement runs.
  - **It names the version that was checked,** so what is written meanwhile changes nothing. The page
    asks with `checked_as`, which is a contract at a version: when either is another, there is no statement
    (`CONTRACT_REPLACED`), and the page asks for the table and its contract at once. A `relationship` rule reads its other table as that is when the statement runs,
    as a check does, and the comment says so.
  - **None where it would find something else:** `row_count` and `columns` are about the table as a whole;
    a rule that could not run counted nothing; a `sql` rule that has its rows by a name only a check gives them (`main.data`, `query_table('data')`), or
    a text with a line end that the box would change, is `RULE_NOT_A_QUERY`. DuckDB reads each statement, over
    the views that a query has and no other, before the page gets it. Personal's table has none in a tenant.
  - **After a refused write the page tells two counts apart.** That write was tested as it would have left
    the table: an append or a merge with the rows that are there, which may break a contract that was set
    after them, and a write that replaces the table by its own alone. So the count of the refused write
    stands in a column of its own, beside what the last test of the newest version found, which has "Query
    them" and is there after a reload too. Where nobody tested that version, the page says that a check
    tells which of the rows are in the table, and only of the others that they were kept nowhere.
  - **It holds the rule's values,** which messages and run history leave out *(call)*. The page shows the
    rule beside it, and nothing runs by itself; a statement that its reader runs is kept in history as
    any other that they typed. A contract with what is a credential beyond doubt can't be set.
  - *A, chosen:* the statement is written when it is asked for. *B:* the check's report has one for
    each rule. A works after a reload, and for the warnings of a write, whose report the page never had;
    it costs a look at the table's log. B would be free, and gone with the report.
- **The history** says who made each version, by its run: the pipeline by its name, the operation that
  the write was a part of, the notebook, or the CLI (`runs.makers`, one read for all). Its number of
  rows is what the operation wrote: a merge's counts the rows it changed as well as those it added.
  Each older version has "Read these rows" *(ticket 124)*, which opens the Scratch page, but for one that
  can't be read any more. `dataset.history` says that (`readable`): it goes back from the newest version
  through the log's entries, and looks once whether each file that one of them let go is still there. It
  reads 64 MB of the log at most; of the versions before that it says nothing, and the button stands
  there: a read that finds a file missing refuses, and says which version. A file that the newest version
  has too is not looked at: when that is missing, the table is damaged, and every read says so.
- **"Query it"** (Alt+N; Alt+P is the Pin's since ticket 138) stands beside the table's name *(ticket 124)*, and Ctrl+K has it on that page as
  "Query it in SQL". The statement names the table
  without quotes where DuckDB takes it so (`sales.orders`), and with them for a word of SQL, a dash or a
  number at the start (`"order".orders`).
- **A table of an archived lake has no statement** *(call, ticket 124)*. A query sees the active lakes
  alone, so "Query it", "Read these rows" and "Query them" would each end in "there is no such table".
  They are not there, or can't be pressed, and each place says why; History names the command that reads
  an older version still (`toft dataset fetch-all TABLE@N`), and a check goes on working. The same holds
  for a rule that looks into an archived lake. *Rejected:* a query that reads an archived lake when it
  names it: its level would depend on what is archived, and "archived" would mean something else in SQL
  than in every list. A lake is archived while a page is open and its tables stay as they are, so each
  answer about a table says which lakes are (`archived_lakes`), and `dataset.rule_query` refuses too
  (`LAKE_ARCHIVED`).
- **A table that is gone** (dropped, renamed, its lake in the trash) shows the error with its hint in
  place of its page, with a way back to the list. The rows that had come stay, and a note that was
  typed can be copied. A table that can't be read says why in its line of the list, and the others
  show as they are.
- **What uses it** has the pipelines that read or write the table, with the steps, and the tables
  whose contract looks at it, above what is linked to it *(ticket 129)*. Until both are known it says
  "none" of neither.
- **Not on this screen:** dropping and restoring a table (`toft dataset drop`, `restore`), and
  making a lake (`toft storage create NAME --kind lake`), which the empty list names.

### The Pipelines screen *(ticket 102)*

- **What a look costs.** The list needs of each pipeline its latest revision, what its last run came
  to and the runs before that, and no operation gave that in one answer. `pipeline.overview` does: a
  hidden read of the plugin's, with recording off *(call)*. It answers from the run index, the
  documents and, of the lake tables they read, the newest version (see "Which pipelines are behind")
  *(ticket 129)*. Each look is made by a reader of its own, beside the level's session
  (`Route.apart`). Measured: 60 pipelines take 0.3 s, and 300 of 20 steps and 30 runs each 2.3 s;
  a page of one 0.13 s. No look is a run. A look at one pipeline reads the revision that shows alone.
  To list a revision its document is read whole, and 200 of 60 steps took 2 to 7 s, so only the
  Revisions tab asks for them *(call)*: 20 at first, 200 by a key, and again when one was saved.
- **What needs a look comes first** *(call)*: the level's own before Personal's, and of those the ones
  whose last run failed, then those that run now, then the others by when they ran last. The newest
  that failed also stands above the list, with its step, why, and what it had written by then.
- **Which run the page shows** *(call)*: the one that was picked; else, for a revision that was picked,
  its last run; else the last run whose steps are known. A run is drawn on the revision that it ran,
  never on another: the page says when that is not the latest. It opens at the step that failed.
- **The steps are listed as they run,** whatever order the document has them in, by `pipeline.show`
  itself. The page counts by it: "Step 2 of 3", and the one that is at work.
- **What is known of a run, and from where:**

  | Of | How it went, its error | Each step's rows, time and findings | Rows |
  | --- | --- | --- | --- |
  | a real run | the run index | the run index, also while it runs | nowhere |
  | a dry run that this page started | its answer | its answer, once it ends | its answer: the first of each step, and some that broke a rule |
  | any other dry run | run history, with the step it failed in | nowhere | nowhere |

  The answer of a dry run is in the console's memory until the page has it, and is then dropped
  there; the page keeps it in its own memory, for who comes back to it, until a reload *(call)*.
- **What is not known is said to be so.** A job that is cancelled or killed answers with its error
  alone, whatever it wrote before. The page shows such a run as going until the run index was asked
  after its end, and says "nothing was written" only when the index, the run itself or a dry run
  says so. A step that writes and was at work as the run stopped may have written: the table's own
  history says it, and the page sends there. Run history is read for the last 1,000 dry runs: of an
  older run that the index lacks, the list says that it is not known whether it was one.
- **A dry run to see the rows that broke a rule** opens the form with as many `rows` as the run read of
  a source, when that is known, as the first 1,000 may hold none of them. The form says that it may
  still miss them. No setting caps `rows`, so the page doesn't either *(call)*.
- **The diagram** is drawn by the page itself, without a library *(call)*: a row for each step that
  must wait for the one above it, a lane for steps side by side, and lines that go between the boxes
  and through none. It needs nothing of an op but its name, so a new op needs no change here: what a step
  reads, writes and is given is what `show` and `overview` say. It is one stop of the Tab key: the
  arrows go from step to step, Enter picks one. A screen reader has each as a button with its id, op
  and how it went, and what it takes on its card; the lines are hidden from it.
- **What a slice or a constant makes** is on its card and, until a run has rows of it, on its box:
  `:ids`, or `big` for a temporary table *(ticket 89)*. `show` says it as `makes`. A step that has the
  table among its inputs has a line from the slice, and leads to it; a lake table that a slice cuts
  is linked, a temporary one never. No line is drawn for a name in an expression or in SQL *(call)*.
- **Run and Dry run** open the form that any operation has, with the pipeline's variables for fields.
  It runs the latest revision, whichever run the page shows; an earlier one only when that was
  picked, and then the button names it *(call)*. **What it runs stands as it opens:** its pipeline, by
  the id, and its revision, whatever is saved, renamed or archived meanwhile. When another revision was
  saved, the form says so and offers to take that one (`Alt`+`N`) *(call)*. The form asks first where a
  profile of the document is of production, as anywhere.
- **A value has the kind that it has in the document** *(call)*. Text stays text. A number is sent as
  Python writes it, and one that is none, or that would lose a digit, is refused on its field. A
  variable without a value there is read as `--var` reads it, and its help says so. One that a slice
  cuts may stay empty, and its help says that a value given is used instead. A field is
  called `:NAME` inside, so a variable may have the name of a param (`dry_run`, `rows`).
- **What is typed there** goes with the call, in its body. It stays in the page's memory for the next
  time, a dry run's for the run after it, and is in no address, browser storage, run history or log.
- **A run that was started here** shows on the page, step by step, with its log. **Open the run** leads
  to it on Runs and jobs, which has Cancel and Re-run. Two may go at once: the form says when one does.
- **The address** has the tab, the run, the revision, the step and the two that are compared, so back,
  a reload and a copied link show the same *(call)*.
- **Personal's pipelines** are `personal:NAME` in a tenant, and so are their tables. They run and are
  changed in Personal. The page leads there, and copies the lines that save one of the tenant's own. Those
  steps then name the tenant's tables: a document holds names of its own level.
- **The screen's code is a file of its own,** loaded with its first page *(call)*: the console's main file
  is over 600 kB, and no other page needs this. One that can't be loaded, as the console was stopped,
  is among what the shell could not ask, and its **Try again** loads it: a reload would lose what is
  typed on other pages. Every screen that is loaded so uses the one `lazily` (`console/src/lazy.ts`).
- **Not on this screen:** renaming and archiving a pipeline. `toft pipeline rename` renames it, and its
  artifact page archives it. A new one begins as a notebook (below).

### A new pipeline, from a form to a notebook *(owner, ticket 141)*

`pipeline.new`, and **New pipeline** (`Alt`+`N`) on the Pipelines screen, take a name, a source and a target
table and write `notebooks/NAME.ipynb`: the session, the source, a place for steps, the rules with the
table, a dry run, and the save. The source is a saved query with a profile, or a scope with a file.

- **It saves no pipeline and starts nothing.** `Run all` ends with `p.save()`, so it keeps revision 1 and
  has read the source, but writes no row: `p.run()`, which writes, is only named in the text.
- **It runs from the first cell to the last as it is** *(call)*. So the rule is one that any rows pass or
  only warn of (`row_count`, at least 1, `warn`); a bind of the query is `None` until the person
  gives it; and what the notebook can't read by its path alone (an XML file, a pattern, a file of
  personal's) is refused, with what to write by hand.
- **Production is said before and after.** A profile of `prod` is allowed. The form says that the notebook
  opens a session of `prod` and that its dry run reads it, the notebook's first text says it, and
  `toft.init(environment="prod")` stands in its first cell. `toft pipeline new` says it on stderr before
  the notebook is made, with every flag given too, and its answer has it as a warning (`PRODUCTION`),
  `environment` and `production`; a terminal's question names each profile's environment. An environment
  is written out for every profile that has one *(call)*.
- **Nothing is written over.** The name must be free as a pipeline and as a notebook, in any case of its
  letters; the file is made in one step that fails when there is one. A table that is there is no
  mistake: the form and the notebook say so, and the notebook appends.
- **All that is wrong is told at once**, each at its param, before anything is written, with names that
  would do. `pipeline.new_look`, a hidden read that leaves no run, says the same of the answers there are
  so far, and what is known of them. The form asks it as one types.
- **The table follows the name** until it is changed: in the first lake that may hold what the source
  gives, the least strict first *(call)*. A lake that may not is refused here, as its dry run would be.
- **One press makes one notebook**, also when the connection drops meanwhile. The form sends a key with its
  answers (`once`) and follows the call that they start. When an answer is lost it sends the same request
  again, by itself and when it is pressed again, and that finds the notebook it made: its name is not
  taken by somebody else then. After the console was started again the draft says whether it was made.
- **What the command shows is what is sent**: no answer keeps the blanks around it.
- **The fields are searched, not listed** *(call)*: a level may have 500 queries, and a scope 5,000 files.
- **Then the Notebooks screen has it in front**, and starts JupyterLab when none runs. Without JupyterLab the
  screen says so, and that the notebook is made.
- **Undo** puts the notebook into the trash and has the form back as it was. One that was changed since stays
  (`CHANGED_SINCE`). One that goes is closed in JupyterLab, with the kernel that JupyterLab started for it.
- **What is typed in JupyterLab and not saved is in no file**, so only the page that has the notebook open
  knows of it. The page that asks for an undo says what is open and not saved in its own JupyterLab, and
  such a notebook stays however often Undo is pressed (`NOTEBOOK_UNSAVED`). Of every other page
  JupyterLab itself is asked: it says how many have the notebook open. When there is one that the asking
  page does not know of (another tab, another browser), or JupyterLab gives no answer, the first press is
  refused and says why (`NOTEBOOK_OPEN`), and the second takes the notebook all the same *(owner)*. Every
  way to undo it asks this: `Ctrl+Z`, the notice, and Undo on the page of its run, after a reload too.
- **What can't be known** *(owner)*: cells that are not saved in VS Code, and in a JupyterLab page where the
  notebook has no kernel. Neither tells anyone. There Undo puts the file into the trash, and what is
  typed stays in that window, which can save it as a file again.
- **Personal and each tenant have it;** an archived tenant and Global have not.

### The Projects and Runtimes screens *(ticket 50)*

- **A look at a project** is no run, writes nothing and asks nothing of the network *(call)*. So it is
  not `storage.project_status`, which asks for newer releases: `storage.project_look` says the same
  but for that, and `storage.outdated` keeps what it found, with its time (`project_outdated` in the
  storage catalog). The page shows that, and asks again only when the owner does. Measured on Windows:
  a list of 12 projects 0.5 to 0.8 s, where git stands in them 0.5 s and asked for after the list, a
  page of a project of 5,000 files 0.2 s, one folder of 10,000 files 0.3 s. A
  list of 100 projects takes 2.3 to 3 s on a computer that is busy with other work, and git in them 5
  to 8 s: after an answer that took over 2 s, the page asks four times less often.
- **What can't be read is said, and the rest shows** *(call)*: git that is missing, a folder without a
  repository, one without a commit, a merge that goes on, a file that is broken or not UTF-8 (what `>`
  writes in Windows PowerShell 5). One project's trouble stands on its own row and page, with the
  file's name and what to do. A changed file in a submodule counts; where git would run a command that
  a submodule's config names, it is not looked for, and that is said in place of "clean".
- **The files are read-only, a folder at a time** *(call)*. What git ignores, `.git`, `.venv` and caches
  are left out and counted. A link that leads out of the project says so, and leads nowhere. A file
  is opened in VS Code, not here. The README is cleaned as any document is: no script, no HTML, no
  picture of another site.
- **What a page starts stays in sight.** Each button is a call of its own, in a session of its own, with
  its log below as it is written. It is found again by who leaves and comes back, reloads, or has the
  page in two tabs, and so is what a terminal started: the last runs about that project or runtime
  are asked for. A button waits while its own operation runs. Reset waits for every call about the
  project *(call)*.
- **What it would do comes first** for `project_update`, both resets, a runtime's remove and the clean-up.
  The dry run is a run, but no line among the calls.
- **A new project over a folder that is there** takes it over: toft adds what the template has and the
  folder lacks. The form says so while the name is typed, by a read (`storage.project_place`) *(call)*.
- **Success is said of a success only.** A call that was cancelled or stopped, from a terminal too, says
  that, and none of what it would have done.
- **Cancel is there where it ends something, and leaves nothing half changed** *(call)*: a call that
  waits for a program. No change of a runtime has it, a reset nor an install: ended halfway, it would
  leave a broken runtime. The server refuses it, not the page alone. On Windows a project's program
  runs in a job object from its first moment, so that what it started ends with it.
- **A reset of a project** moves the old venv aside and deletes it once the new one is whole. When the
  new one can't be made, without a network say, the old one is put back *(call)*.
- **Approve secrets** shows a variable's name and its profile's name, and approves the table that it showed
  (`seen`). The page's data holds no value.
- **A runtime says whose it is:** made by hand, by a call, or a pipeline's own, which leads there. The sizes
  are counted beside the page and come after the rest. What Doctor finds of a level's runtimes is read
  from their files, so it stands on the list and on each runtime's page without being asked for;
  **Doctor** on a runtime starts it and looks inside.
- **A level shows its own** *(call)*. A project and a runtime are used in their own level only, so
  personal's are not beside a tenant's: a link to one opens in Personal.
- **Not on these screens:** promoting a project (Promote), git beyond its state (VS Code, `toft storage
  git`, Tools), `storage.command` (Tools, a terminal), and bringing back a runtime that was removed: storage restores none, as one
  is made again from its definition.

## Knowledge base *(owner)*

The `docs` plugin owns documents, their templates and versions, the library, and the context
package's contents.

### Documents

- **Stored centrally** (ADR 0003): each document's Markdown text lives in the `docs` catalog,
  one row per version *(owner)*, so it stays readable with any SQLite tool. Adding a file
  copies it in (it moves only when asked).
- **Kinds.** Every document has a kind: note, daily log, concept, article, idea, problem,
  research, design, decision, pattern, runbook, case study, meeting notes, reference,
  snippet or review (of a week). Each kind has a template (its usual sections) and a few fields of its own (a
  decision has a status; an idea has a stage). A new document is a note until it is given
  another kind.
- **Code is a project, not a document.** Components, libraries, prototypes, reference
  implementations, templates, scripts, experiments and benchmarks are projects with a kind;
  their write-ups are linked documents. Structured reference data goes in dictionaries *(later
  phase)*, and in `lookups` until then.
- **Versions.** Autosave every few seconds keeps a draft: one row per document, updated in
  place by `docs.draft`, which is not recorded *(call)*; cutting a version (`docs.save`) is. A
  version is kept when the owner pauses for a while (`DocsConfig.version_after_s`, 60 seconds) or
  closes the document, and the owner can save a named version. Any two versions can be diffed.
  `docs.name_version` names any of them, whatever was typed since *(ticket 119)*.
- **Two writers** *(ticket 51)*. Each text that is written says which `edit` of the document it was
  made from, and a page also which of its own texts it is (`writer`, `number`). A text that comes
  after a later one of its writer's is dropped, with a warning, and one made from an older edit than the document's
  is refused (`DRAFT_STALE`), so nothing is replaced in silence. The rule is `toft.dispatch.writing`, for
  every module that keeps what is typed *(ticket 120)*.
- **Your own editor** *(ticket 51)*. `docs.edit` gives the editor a copy in a temp scope and keeps
  each save as the draft. What it saved and no document can take (another encoding, too many bytes,
  a document deleted meanwhile) stays as a file in `library/unsaved/`, which toft never empties and
  `docs.doctor` lists.
- **Two catalogs** *(ticket 51)*. A document's title, kind, stage, tags and status are its
  artifact's; its text, versions, draft and trash date are the `docs` catalog's. An operation
  changes one, then the other, in an order whose half `docs.doctor` finds and mends, or the same
  call made again finishes (a new kind, a field).
- **Trash and archive.** Deleting moves a document to a trash it can be restored from for 30
  days; archiving hides it without deleting.
- **Full-text search.** An FTS5 index over document text, with highlighted matches and
  filters for kind, tag, level, stage and date, by the one rule for finding words. It holds the
  last version of each text, not its
  draft, so a draft stays a change of one row *(call, ticket 52)*. A damaged index stops no save:
  the save warns, and `docs.doctor` makes the index again. A text on a damaged page hides no other
  document, and `docs.doctor` names it. The console keeps what is typed to look
  for something out of every address, on every screen: it may be words of a text. A filter picked
  from a list is in the address.
- **Links.** `[[name]]` links to any artifact by name and `[[name#heading]]` to a section;
  saving a document keeps its `mentions` links in step (see "Artifacts"). Renaming a document
  puts its new title in every text of its level that links to it, each as a new version, and
  their links stay *(ticket 52)*. A page that is writing in one of them goes on: the names are
  changed in what it sends next too. A rename that is stopped halfway breaks no link: the
  document's next rename or `docs.doctor --repair` does the rest, and so does whatever gives its old
  title to another document, before it does.

### Library files

- A library file is an artifact of its own (`library_file`): a PDF, slides, an image or any
  file the owner collects, stored once in the `docs` module's `library` scope, with a title,
  a source, tags and a preview (PDF, images, text). It can be linked to anything, and a
  document can show one inside it (`![[name]]`). This replaces attachments per document.
- Pasting or dropping a file into a document adds it to the library and embeds it.
- **Files dropped on the Library, or picked, open a form first** *(owner, ticket 53)*. It is filled in
  already, and says of each file whether it is here already, is too large, or has a title that
  another one has. `Ctrl`+`Enter` adds them all.
- **To the trash without a question** *(owner, ticket 53)*, also while documents show the file: the
  notice says how many do, and has Undo. It stays 30 days in the trash, and each of those documents
  says so in its place: what it is, why it isn't there, and a link to its page.
- **The same contents a second time add nothing** *(owner, ticket 53)*. They are stored once for each
  level, known by their SHA-256. The second one's row leads to the file that is there, or
  restores it from the trash.
- **A newer edition is a file of its own** that `supersedes` the old one *(owner, ticket 53)*. A
  document goes on showing the edition it was written with.
- **The list has no small pictures** *(owner, ticket 53)*, only a sign for the type.

How it does that *(calls, ticket 53)*:

- **Where a file is.** `library/files/KEY/NAME`: a folder of its own, and the file's own name as far
  as every disk takes it. The `docs` catalog has a row for each: type, size, SHA-256, source, when it
  was added and since when it is in the trash.
- **One whole copy at every moment.** Whatever can be refused is refused before a byte is copied. The
  file is then copied beside the library, on its disk, and read there; one that is moved on one disk
  stays where it is until its own rename. Then come the artifact and the row, then the file at its
  place, by one rename. Only then is a file that was moved from another disk deleted where it was,
  and only while it is still what the library has. So a failure or a kill at any point leaves the
  file where it was, or in the library, and says which; `docs.doctor` takes off the list what never
  got its file. One that is saved again meanwhile is newer work: it stays, and the owner is told
  (`ORIGINAL_KEPT`).
- **The type is what the first bytes say,** never the name's ending, and it is read again each time
  the file is shown.
- **Titles are unique among a level's library files.** A title belongs to its file until that is in the
  trash, also while it is archived or superseded. The title defaults to the file's name, and gets
  a number when another has it (`notes (2).pdf`); a title that the owner gave is refused instead, with
  the file that has it. A document may share it, which warns (`TITLE_SHARED`). `![[name]]` looks for a
  library file first, in the trash too, and `[[name]]` for a document first. A rename puts the new
  title in the texts that mean this file, and leaves those that mean the document.
- **A document never turns to another file by itself.** What `![[name]]` shows is the last library
  file that got the name, wherever that is by now, and nothing once that one is deleted for good.
  One in the trash gives its title up, but while documents show it, also documents in the trash, no
  other file gets that title without the owner's word. A default title has a number then, and one
  that is asked for is refused with how many documents would show the other file
  (`LIBRARY_FILE_TITLE_SHOWN`), unless `take_over` says that this is meant. That holds when a file is
  added, renamed or brought back from the trash, and for the dry runs. A file may always have a title
  by which documents show it. The form for adding says it beforehand. A rename that took a title over
  has no Undo on its page: the old title would not give those documents the other file back.
  Personal's files are shown by tenants' documents too, which personal can't read, so there every
  title that another file had last counts as shown. One case is left: of two files called `C#.pdf` and
  `C#.pdf#2.pdf`, the first is what a text shows once the second is deleted for good, as the rest
  reads as a heading then.
- **A missing file is given back** with `docs.library_put_back`, or on its page. Its SHA-256 has to be
  the one that was kept; another file is refused with both sizes (`LIBRARY_FILE_OTHER`), and never
  taken.
- **A file changed in its folder** is found by `docs.doctor` (`LIBRARY_FILE_CHANGED`). Repair takes it
  as it is now, as if the owner meant it; the hint names the other way, a backup of the level.
- **`docs.gc`** empties the trash of both, documents and files.
- **What a page shows of a file:** a PDF, a picture (PNG, JPEG, GIF, WebP, AVIF, BMP, SVG) or
  the first MiB of a text, 24 lines and then 200 more at a time. Of any other: name, type and size.
- **A large copy asks** over `copy_warn_bytes`, as any copy in. A page asks `docs.library_plan` before
  it sends anything, so the question and the refusal over `max_copy_bytes` come first.

### The editor

CodeMirror 6 with live preview *(owner)*: text shows formatted as the owner types, and the
line under the cursor shows its Markdown. The stored Markdown is exactly what was typed, so
version diffs show only real changes. Every one of these is in v1 *(owner)*:
- **Writing:** a `/` menu (heading, table, checklist, code, Mermaid diagram, callout, file,
  link); `[[` suggestions over every artifact, creating a new document when nothing matches;
  paste or drop a file; table helpers (Tab between cells, add rows and columns, paste a range
  from Excel as a table); code blocks with highlighting and a copy button; Mermaid drawn live;
  the kind's fields as a small form at the top, never raw YAML; an outline beside long
  documents; focus mode; the browser's spell check.
- **Files in a text** *(calls, ticket 53)*: a picture is drawn under the line that names it, any other
  file is a card there that leads to its page, and one that can't be shown is a line that says why.
  The text itself stays as typed. A file that is pasted or dropped goes where the cursor is, or where
  it was dropped, after the words that are picked, and one Undo takes out both the file and its name.
  Files that are given one after the other in one place are shown in that order.
  Words that are copied with a picture (Word and Excel do) are pasted as words. A file that has to
  ask first goes by the Library page. Leaving the page stops what is on its way.
- **Linking:** backlinks, each with the sentence around it; unlinked mentions (where this
  document's name appears as plain text), linkable in one click; previews on hover; a list of
  broken links with suggested fixes; a local graph in the side panel. "Links as you write" below says how.
- **Finding and moving around:** Ctrl+K; recent and pinned documents; tabs, two documents
  side by side, back and forward; saved views; nested tags with suggestions; bulk tag,
  change kind and archive on lists.
- **Templates and daily use:** a template per kind with fill-ins (`{{date}}`, `{{title}}`,
  `{{initiative}}`); saving a changed built-in template makes it the level's own, and the built-in
  one can be brought back *(owner, ticket 56)*;
  "add missing sections" brings an older document up to its template; a checklist line can be
  turned into a real task, linked both ways (never automatically); print (and so save as PDF)
  and copy a link to any document. "Your own templates" below says what was settled.

**Opening at what was found** *(calls, ticket 138)*. The Search page, Ctrl+K and the Knowledge home show a line of a
text; the document opens at that very line, and never says it is there when it is somewhere else.

- **One rule for a match.** A word is lit where the search index finds it: in any case, with or without its marks,
  `đ` as `d`, from its start. The page works that out itself, by one table of cases that the server is held to as
  well (`console/tests/found.json`). It goes to the first place whose own line is, letter for letter, the line that
  the hit showed. *(A: the place where most of the words stand together, which may be another one than the reader
  saw. B, taken.)* When only what is near that line was changed, it is still there: the page takes the place whose
  own line, up to its line ends, fits what was shown the furthest. At least ten letters or digits of it, beside
  the words that were found, have to be the same: a line that is only `orders` fits any hit for that word. So a line
  that says less is found while what is near it is as it was, and is called gone after that.
- **The line that a hit shows** is of the place where the most different words stand within 120 letters; of several
  such places the one where they stand the closest, and of those the first. So `the partition of the orders table`
  shows the line that says that, and not a `the` in the paragraph before. This holds for every search that shows a
  line (`toft.core.search.snippet_of`): of texts, queries, tasks, lookups and descriptions. It looks at the first
  5,000 matches of a text, and the page counts as many.
- **A word may stand in the title and another in the text.** `kafka retention` finds the note "Kafka topics" whose text
  says "Retention is seven days". Such a one stands behind all whose text has every word, and shows the line of its
  text (`docs.search`, and so the Search page, Ctrl+K and the Knowledge home).
- **When that line is gone.** A search finds the last version, and what opens may be a draft that was typed on since.
  Then the text stands at its start, and a line over it says so, and in how many places the words stand now. It
  never goes to another place that has the word and passes for the line.
- **Lit until Esc.** All places of the words are lit, and a bar over the text says by what it was found, which place
  of how many the cursor is at, and leads on with F3 and back with Shift+F3, around the end. They are the page's
  keys only while something is lit. A letter that is typed puts nothing out: a place whose own letters are
  changed goes out by itself, and what is typed since is not lit. A step that is taken back or done again, and a text
  that came from another window, are looked through anew, as what stood there may be back. Esc closes a menu or a preview first, then
  puts the places out, and only then is it the text's own again.
- **The words are the reader's.** They go in no address, no title and nothing that the browser keeps: the step in
  the history has a number, and the page's memory has the words of it. So Back finds the text as it was left, with
  what was lit then. A tab that a middle click opens, and a page that was loaded anew, know nothing of it, and
  open the document as from anywhere else. Ctrl+Enter and Alt+Enter open it at the line, as Enter does. Once they
  are put out, the page has them no more, wherever it goes from there: beside, to the other side, or in its tab.
- **It takes nothing from somebody who went on.** The text takes the cursor as every other one does as its page opens:
  not when its reader is in another field by then, or beside. The line and the lit words come all the same.
- **Two finds, and the page says which is which.** What a search lights is found as the search finds it. Ctrl+F is
  the text's own find, as it replaces too: it finds what is typed there with its marks, also in the middle of a word,
  in any case until "match case" is ticked. As it opens it puts the other out.
- **The Knowledge home finds in texts too.** Under the documents whose title has what is typed stand those whose
  text has it, each with its line, the best match first. All filters hold for both, and none stands in both: the
  server leaves out, by the title filter's own rule, what the first list has or would have further down
  (`docs.search --beyond-titles`). It is one list for the arrows. Who presses Down waits for the titles, and for the
  texts only when no title has it. One letter is not looked for in texts, and nothing in the trash is: the page
  says that, and that a text is found by how a word begins, where a title is by any part of it. A damaged index is said
  there, and the titles stand. *(A: one list by how well each matches, as in Ctrl+K. B, taken: this page is sorted by
  date or by title, and a text's rank fits neither.)* 5,000 documents of 4.5 kB answer in 0.1 s, and of 20 kB in 0.15 to
  0.29 s.
- **Ctrl+F goes into the text** from anywhere on the page, from a side panel too: on a document, a design, the daily
  log and a template. Of two texts side by side it is the one of the side with the focus; while neither has it, the
  one that had it last. A project's README, a SQL box, rows and a run's log keep their own find for while they
  have the focus, and on a list Ctrl+F stays the browser's.

**Pins** *(calls, ticket 138)*. One button, **Pin**, with one key, Alt+P, stands in the head of every document,
design, file, query, lake table, pipeline, task, project, preset and initiative, and on the artifact page of all
else. Pressed again, as **Unpin**, it takes that back.

- **A pin is the level's that shows the thing.** Personal's note that is pinned in a tenant stands first in that
  tenant, and nothing of Personal changes. An archived tenant takes none.
- **It is a change like any other:** a run (`artifacts.views`), a notice, and Undo. *(A: a press that says nothing,
  as the button itself turns. B, taken: Alt+P was another key's on four of these pages, so a hand that is used to
  that one has to be told what it did.)*
- **The page asks nothing more for it.** The visit that every page tells of anyway answers whether the thing is pinned.
- **A thing in the trash keeps its pin,** and has it when it comes back; one that is gone for good has none. The lists of
  pins say "in the trash" of it, not that it is archived, which it is too.
- **The daily log and the weekly review have none:** a day is found by its date, and Alt+P goes to the day before there.
  The document that a log is has one on its own page, as any document.
- **It says the same everywhere at once:** on both sides of the window, and in the list of the Knowledge home beside it.
  When the level did not say whether the thing is pinned, the button says that it is not known, and does nothing.
- **What had Alt+P on such a page moved:** "Query it" is on Alt+N, a preview's "Go into it" and "Real size" on Alt+E.
  The unlinked mentions share Alt+B with the backlinks: it goes to the backlinks, and from them to the unlinked ones.
  *(A: a key of its own. A document's page has none left. B, taken: the two are a pair, and one key walks both.)*

**The Knowledge home's own places** *(calls, ticket 138)*.

- **Beside its list stand what is pinned and what was opened last,** in place of "Recently changed", which said the
  first rows of the list again. They are things of any type, as in Ctrl+K: twelve that are pinned, then the eight
  opened last that are not. What is gone for good is left out. *(A: documents alone. B, taken: what is used daily is
  a query and two tables beside a note, and this page is where the day's reading begins.)* A level that has pinned
  nothing says there how that is done.
- **A saved view of the Knowledge home is one of Artifacts,** of documents alone. There is one set of views by one
  component: what is saved here has a name, a count and a pin there too, and one of there shows here when this list
  can show all that it says. One that says more (a date, a word of the description, two kinds) shows on Artifacts
  alone. *(A: a set of views for each list, which needs another catalog version, and Ctrl+K two sorts of view.)*
  From Ctrl+K a view opens where it was saved.
- **One list and one view find the same documents,** in the same order. The page makes the one of the other, and a
  table of cases holds the server to it (`console/tests/documentviews.json`). So Personal's documents stand by their
  own titles in a list by title, and no longer all of them under "p".
- **Its number is of what its list shows.** So one view may say 4 here and 8 on Artifacts, whose list has what is in the
  trash among the archived.
- **The trash is no view, and neither is the whole list.** A name that a view of other things has already is refused
  here, as nobody could see what would be replaced.

**One change to all that is ticked** *(calls, ticket 138)*. The Knowledge home and Artifacts have a tick in each row,
with one for all that are listed: Space ticks the row with the focus. What is ticked gets tags, loses tags, or is
archived; documents get another kind. Each is one operation, one run and one Undo, for up to 200.

- **It is done to what its reader sees ticked, and to nothing else.** What is ticked and not in the list any more is not
  changed, and the bar says how many those are. It stands as long as anything is ticked: when none of that shows, it
  says so, and has nothing to press but Select none. Other filters untick all; another order, and a look at one of them
  and back, untick none. A change is of what was ticked at the press, also when toft looks or asks something first.
- **Each goes to the server as it was seen.** One that got another name, kind or tag meanwhile, went to the trash or is
  gone is left as it is and named in the notice, and the others change. It stays ticked as it is now, and what was typed
  stays too: the same press does it. A document whose text alone was changed is still the one that was ticked, once the
  list has the change (it is read every ten seconds): one that was changed elsewhere since then is left, and named.
- **The bar stands behind the list and stays at the foot of the window.** *(A: a card over the table, as in Tasks. B,
  taken: no row moves from under the pointer as the first is ticked, and the last row can be ticked with the bar in
  sight.)* A notice stands at the top while it is there, as it would lie over its buttons, and goes there when the bar
  comes after it. A row that is ticked at the foot of the window scrolls clear of the bar.
- **Del archives them,** while the focus is in a ticked row, on the box that ticks all, or on nothing. In a row that is
  not ticked it does nothing, and a view that is open has no Del then: nor for a second press, when the first took all
  that the view found, until its reader goes somewhere else. It asks nothing, as it has an Undo, but for a query that a
  pipeline runs. *(A: Archive as one more choice, with the button that does it. B, taken.)*
- **Ctrl+Enter makes the change while the focus is in the bar.** In a row it opens that one in a tab, as in every list.
- **What can't be ticked says why:** Personal's in a tenant, and all of an archived level. The trash has no ticks, as each
  thing there is brought back by itself. Queries, Library and Pipelines have none either: what is to be changed at once
  is ticked in Artifacts, with the type as a filter. *(A: the ticks on each of them. B, taken: they show other rows
  between those of the level, and the same change is one filter away.)*

**A tag is offered while it is typed** *(calls, ticket 138)*, wherever one is: on a page, for what is ticked, in the
Inbox, for files that are added.

- **By how it begins, by what is behind a `/`, or by a word of it,** in any case and without marks: `perf` offers
  `oracle/performance`. Those that begin so stand first, then those that most things have. One that the thing has, or
  that is in the field already, is not offered; neither is one that nothing has any more.
- **None is marked by itself.** The arrows go to one and Enter takes it, so Enter alone makes the new tag that was typed
  though another one begins so. *(A: the first is marked. B, taken: `ora` would become `oracle` unseen.)*
- **One tag has one spelling:** `Oracle` typed where `oracle` is there becomes that one, in sight, before it is saved.
  The server does it too, part by part (`Oracle/new` becomes `oracle/new`), and the notice says what was saved: the
  field knows the hundred tags that most things have, and none while they are asked for. That is so for the tags of a
  thing that is there. What makes a thing with tags (a document, a file, a capture that is sorted) saves them as they
  come, and so does `artifacts tag` in a terminal unless it is told `--as-known`.
- To take tags off many, only those that one of them has are offered.

**An outline stands beside a long text** *(calls, ticket 138)*, of a document, a design and a day's log: its headings by
their words, each as far in as the headings it stands under, whatever its level is.

- **It is one of the side panels,** the first, with the filter's key, Alt+Q. A document that has three headings and sixty
  lines or 3,000 letters as it opens shows it then; any other has it a key away. What is typed brings no panel. *(A: a
  column of its own, always. B, taken: the text keeps its width.)* A design opens at its checklist all the same, and the
  sections of its template stay on its other side: those say what is still to write, and this goes to any heading.
  A day's log has it under what is due.
- **It follows the reader:** the heading they are under is marked, by the cursor while that is in sight, or else by the
  first line that is. Only the list's own box scrolls for that. It is never higher than the text beside it, so nothing
  moves as headings are typed.
- **It is one stop for the keyboard.** Alt+Q goes to its field; some words of a heading and Enter go there, or the
  arrows walk from the heading the reader is under. It never takes the focus by itself, and after Enter or a press the
  cursor is in the text, behind the words of the heading, as it is after a link to a section. *(A: before its `##`, as
  that link had it. B, taken: what is typed at once would make it no heading any more.)*
- **It goes there within the text.** A heading near the end has no more text under it to come to the top: it stands
  further down then, and the page around the text doesn't move, but for as much as the line needs to show.
- **Its headings are those that a `[[name#section]]` finds** (`toft_docs.headings`): one in a block of code is none, one
  that is underlined is one, and of two with the same words each goes to its own. One is read 0.3 s after the last
  letter. Past 500, words find the others. In a narrow window or beside another page it stands under the text, as every
  side panel does. It is on no paper.

**Focus mode is a text alone on the window** *(calls, ticket 138)*, for who writes or reads a document, a design or a
day's log. F8 turns it on and off, also inside the text.

- **What goes:** the menu, the header, the tabs, the way back to the list, the properties, a design's stages, baseline
  and sections, every side panel, a log's other days and what is due, the offer to carry lines over, and the line of
  help under the text.
- **What stays says what its reader must know:** the title with the sign of its level, whether the text is saved, "Save
  version", a failure, the question about two texts, that the document is in the trash, a notice with its Undo, and
  the words that a search lit. Something that needs an answer is never behind it. Why a text can't be typed in, an
  archived tenant's say, stands beside "Version 3", as what else says so is hidden; and the word on a paragraph that is
  too long to be shown formatted stays under the text.
- **Its way out is in sight:** "Leave focus mode", or F8. Esc in the text, or in a field, is that one's own as
  everywhere; outside them Esc leaves too. *(A: a second Esc in the text leaves. B, taken: an Esc too many, as after a
  find, would take the text's look away from who types.)* Ctrl+\ asks for the menu, so it leaves as well, and the
  menu is open then. In a narrow window the menu opens over the page instead: there it comes over the text and goes
  again, and focus mode stays.
- **It is of the window,** so of both texts of two pages side by side, or of the one that shows in a narrow window. It stays from one text to the next, as by
  Ctrl+K or a link, and ends with a page that has no text. The other keys work as ever.
- **It is kept nowhere:** a reload shows the whole page. *(A: kept as the look of a list is. B, taken: a page without
  its menu is a surprise to who did not ask for it today.)*
- **The line of the cursor stays where it was** on the text's box as the box gets another size, on both sides, whichever
  key turns it; with the cursor out of sight, the first line that shows does. The text has all the height that is left, so the page itself doesn't scroll.
  The lines are as wide as a page of a book lets them be, however wide the window is.

**Two texts beside each other** *(calls, ticket 138)* are two pages side by side, as any two are: Alt+J, or Alt+Enter on
a row or in Ctrl+K. Each has its own keys, saved line, versions and find, and those of the side with the focus work. A link in
a text opens on its own side. Swapping sides takes what was typed along.

- **One document on both sides is one text.** Alt+J opens the page beside itself, so this is where most begin: to read
  one part and write another. What is typed on one side is on the other with that letter, it is saved once, and Ctrl+S
  on either makes the one version. Each side keeps its own cursor, the lines it shows and what Ctrl+Z takes back there.
  *(A: each side has a text of its own, as two windows have. It asked "which text goes on?" of who typed on both within
  a few seconds. B, taken: nobody writes against themselves.)* A day's log and that log opened as a document are one text too.
- **The second side knows what the first one does,** before the server answers it: it opens where the cursor is there,
  that line in sight with some under it, and what can't be typed in on one side can't on the other.
- **A letter is kept before the other side hears of it.** Should that one's editor break, it is given the whole text; if
  that fails too, the saved line says so until it has the text or is closed. What is typed in that side meanwhile is not
  taken: its older text would come in the place of what the other one has. It gets the text again with each letter.
- **Alt+V goes back into the text** that its reader left on that side, as it goes back to the row of a list.
- **Two tabs of the browser are still two writers:** both texts are kept as versions there, and the page asks.
- **What concerns both is said once:** that the text was changed elsewhere, or that a name in it is another one now. The
  question of which text goes on stands on both, and either answers it.
- **In a narrow window one of the two shows,** and Alt+V changes them, as with any two pages. The other keeps its text, its
  cursor and what is typed; both show again once the window is wide.
- Two documents are compared by eye. "Compare" is of two versions of one.

**What a document can do** *(calls, ticket 139)*. Nothing of this happens because a document was opened,
read or saved: each needs a press on that very thing.

- **Add missing sections** compares with today's template of the document's kind; for a design, with today's
  version of the one it was made of. *(A: the version it was made of, which never lacks anything. B, taken.)*
  A heading is the same whatever its level, case, accents, signs and the number before its words, and as a
  link. A number inside it is part of it: "Step 1" and "Step 2" are two, as are "30 days" and "60 days" of one
  template. What the template has under one of its sections, as "Context" under Diagrams, is no section where it
  stands under that. Two sections of one name are listed as "Notes" and "Notes (2)", so each can be ticked. A
  section that an earlier version of the document had was renamed, or taken out on purpose: it is listed as
  that and not picked, so what the owner renamed is not missing twice. *(A: list it as any other. B: say nothing
  of it.)*
- **A section goes where the template has it,** between the sections that are there, with its whole body and
  the level of its neighbour, and never inside another section of the template. The text that was there
  stays letter for letter. The page lists them with a tick each, from the dry run, and what is put in is one
  version with an Undo. Fill-ins are those of the document: the day it was made, its title and initiative now.
- **A line of a checklist becomes a task** (`docs.make_task`) by Ctrl+Shift+. in that line, by the More menu, or by
  its number in a terminal; by nothing else. Its words are read as `toft work add` reads a line, what stands
  under it is the description, and the task is `part_of` the document and of the document's initiatives. A line in
  a quote, a callout, HTML or code is none, and neither is one that only shows something, as a card alone does: the
  link would take the card's place. *(A: the card stays, with the link behind it, and the task is called by the
  preset. B, taken.)* The page offers the lines that the server takes, and no other: one table holds the two
  together (`console/tests/todo.json`).
- **The line links to its task in the text itself:** `[[task:TITLE|task]]` goes behind its words, and no other
  letter changes. *(A, taken: it goes where the line goes, into tomorrow's log and out of toft, and a tick in
  today's plan closes the task already. B: a link of the two artifacts alone, which finds its line by the
  words, and loses it with the first word that changes.)* A link names the task made first of a title, so a
  title that a task has already is refused, with the two ways out. *(A: a number behind the title.)* So is one that
  a task had, while a text links to it by that; and after the task is made toft looks whom the link names, and
  takes the task back when it is another one.
- **toft changes a line only while it knows that it is that one.** What somebody types while the task is made stays, and
  the link goes behind the line as it is by then: the one that both texts have once, or the only one that changed.
  Can no line be told, it goes into none, and both the page and the answer say that the task has no link, with what
  to type. *(A: the likeliest line.)*
- **A line may have both:** words that "Link it" made a link ("Links as you write", below), and its task's link. Each goes
  into a text that was typed meanwhile, and each has its own Undo, in either order. A line is the same one when its words
  are, whether or not some of them became a link. *(A: one rule for the place of both. B, taken: two.)* That of a line
  follows a tick and what was typed on in it; that of words goes by the letters, as words that moved in their line are a
  guess. So the Undo of "Link it" leaves its link, and says so, when both its line and another one were changed since. For
  both, every other link of the text has to be as it was, or nothing is put in or taken out.
- **The task first, then the link,** as the two are in two catalogs. Stopped in between, the task is there without its
  link, and the next press of that line gives it the link and makes no second. *(A: a journal of its own for it.)*
- **Nothing is ticked by itself:** the line's box is the text's, the task's status is the task's. A ticked line, and
  one that links to a task already, makes none. One Undo takes back both, while nothing was done to the task. It takes
  out the link that toft put there; one that its owner typed, or whose line isn't known any more, stays, and it says so.
- **Ctrl+Z in the text, straight after, is that Undo:** both go, and no word that was typed before. Once something is
  typed, Ctrl+Z is the text's own, as everywhere in a field. The notice names no key while the cursor is in a field,
  as Ctrl+Z isn't its own there; its button and Alt+Z take back both. After it the text's own history has no link to
  bring back. *(A: Ctrl+Z always the text's own, and only the notice says otherwise. B: both, taken.)*
- **A preset in a text is a card:** `![[preset:NAME]]` alone on its line, or behind the sign of a list or a
  quote, shows what it calls, its last run at the page's level and "Run in LEVEL…". That is a link to the
  preset's page, where the form is filled in and its own Run starts it, asking first for production. *(A:
  the form in the text. B: a Run that starts at once.)* So no text, whoever wrote it, starts anything by
  being opened. The presets are read once for all the cards in sight, and again every 15 seconds.
- **Between other words** it is a line that says it is a preset, with the link. A card stands for a step.
- **What can't run says why, in one line:** no preset of that name, archived, without its call, or of an operation
  that is no more. Personal's in a tenant is refused there already, with Use here on its page as the way to a
  copy, or with the tenant's own when it has one of that name.
- **Paper has a layout of its own,** made anew from the tree that the editor reads the text by: headings,
  lists, tables whose head comes again on each page, code with its long lines wrapped, and every word of the text. *(A,
  taken. B: print the editor's own lines, which has only what is in sight, line numbers and a scroll bar.)* What goes in
  is text and never HTML; a link leads to the web or to mail, with its address in words, and `[[Name]]` is its
  words. HTML comments are left out, as they are said to nobody. *(A: print them as typed.)*
- **What isn't on it, or isn't laid out, it says under its title:** how many comments are left out; a comment that
  nobody closed, with all that follows it as it was typed; and a text that is as it was typed as a whole, since
  a paragraph or a table of it is very long, or quotes and signs stand hundreds deep in each other.
- **It says what it is:** the title, unless the text begins with it, then the kind, its fields, the level, the version
  ("and what was typed since", for a draft) and the day. The PDF gets the title as its name.
- **More prints once the pictures and the diagrams are there,** 20 seconds at most; the page says that it
  waits. **Ctrl+P is the browser's own** and nothing takes it: the page puts the same layout on that paper, with the
  pictures that were loaded, and says after how many are there by name only, with "Print it again". *(A: take
  Ctrl+P on this page. B, taken.)* It works for all that the editor shows: a design, a day's log, a document in the
  trash, one of personal's. Of two side by side it is the one that has the focus, and one paper has one document: what
  More was asked for is printed wherever the reader went meanwhile, and a second one is told to wait for it.

**Your own templates** *(calls, ticket 61)*:

- **A template of the level's own is an artifact** of type `template`, named after its kind (or one of a
  design's five): `decision template`. Its text and its fields are in the `docs` catalog, a row for each
  save, none ever changed. So it is backed up with its level, and a copy of it has its `derived_from`.
  The built-in ones stay in the code. Of one name one artifact at most is active, and that is the one in
  use. *(A: rows in the catalog only, with nothing to link to or to copy. B, taken.)*
- **It reaches no document that is there.** A document is filled in once, as it is made, and its text is its
  own then. A design keeps which version it was made of; any other document has the template of its kind,
  and "add missing sections" compares the two when it is asked to ("What a document can do", above).
- **"Back to the built-in one" throws nothing away:** it archives the artifact with every version. Undo
  makes it active again, and any earlier version can be put into the text and saved, today or in a year.
  A template therefore has no trash: `docs.whereabouts` says "there", archived or not.
- **Fill-ins are `{{date}}`, `{{title}}` and `{{initiative}}`,** and any other is refused with the nearest
  and the list. `\{{date}}` is text. What was filled in is never looked at again, so a title with braces
  stays as it is. The document is linked to the initiative in the same change that makes it: when the link
  fails, the document is in the trash, and the refusal says so.
- **What toft reads itself** stays possible to take out, and the save says what no longer happens: Plan, Log
  and Open questions of a daily log, Context and Open questions of a design, and each section of a weekly
  review, as its list goes there. The built-in fields (a
  decision's status, an idea's stage) can't be changed, only your own, which are lists of words.
- **A design has a line for each of its five templates,** where the board has one a kind.
- **A better built-in one of a later toft** changes nothing for a level that uses its own; its page shows
  the built-in one beside it.
- **A new document takes the level's own template, else the built-in one,** never personal's by itself. In a
  tenant personal's are read-only (`PERSONAL_READ_ONLY`), and "Use here" copies one while the tenant has none
  of its own: else it is refused, where the board replaced what was there.
- **Two windows:** a save says which version it was typed over, and is refused when another came
  meanwhile. Going over that one is a yes of its own.
- **A document made from the level's own template opens at the first section with nothing in it.**

**What it shows, and what a key writes** *(calls, ticket 58)*:

- **A look, never a change.** Signs are hidden by decorations over the text; nothing is put in, taken out
  or laid out again unless a key asks for it, and each such key is one step to undo. The signs show on the lines
  the cursor or a selection touches, while the text has the focus. What Ctrl+F finds in a hidden sign
  shows, as its line is the selected one. A picture of another address is not loaded.
- **What is picked goes by the editor's own change.** A browser takes several picked lines out of the page itself, and the
  editor reads that back. Lines laid out as rows it takes apart its own way: line ends came in that nobody
  typed, and letters went that nobody picked. So before it changes more than one line, by a key, a menu, a word it offers
  or a drop, the editor does it instead (`picked.ts`). An input method's word can't be kept from the page: there what is
  picked goes as the word begins, and no line changes its look before the word is done. 2,000 random
  selections over every kind of line are exact with that; without it one in five was not.
- **Enter** goes on with a list, a checklist or a quote, and on an empty line ends it, one level at a time.
  Later numbers stay as they are: to number them anew would change lines nobody touched. Shift+Enter is a
  line end alone. **Ctrl+.** ticks a line (Ctrl+Enter opens a link already). Ctrl+B and Ctrl+I give each picked line its own signs.
  Pressed twice they leave the text and what is picked as they were. That also holds where Markdown takes the signs for
  letters, as in `**two.**Three`: they come off again, at once or later.
- **The `/` menu** opens only for a `/` that is typed at a line's start or after a space, and never in code, nor in a
  code word that has no end yet. With the `/` alone, Enter is a line end: a line that ends in `/` must be possible to
  type. With letters behind it Enter takes the first that fits, but only at the start of a line: behind blanks, the
  signs of a quote or a list, a box, or the `|` of a cell. **Behind other words nothing is marked by itself**, as `Run chkdsk /f`,
  `120 km /h` and `Score 1 /2` are sentences: Enter is a line end there, until ↓ or ↑ marks one. The menu says
  so at its foot ("↓ to choose"). A click takes one at once; a pointer that only rests on one marks nothing. A held Enter,
  or a second one within half a second of a choice, writes nothing.
- **Tab** goes from cell to cell in a table, and leaves the text everywhere else, as in every field. In a table
  Esc, then Tab leaves it. Behind the last cell comes the next one its row has not, then a new row.
- **Rows and columns** are put in as the table is written: with a `|` at its edges or without, behind a quote's
  signs and under a list's. What was put in and is taken out again leaves the text as it was. Only a table without them that
  is down to one column gets the `|` at its edges: it would be a heading.
- **A range from Excel** becomes a table only when what was copied is one table of words and nothing else. `|` in a cell is
  written `\|`, a line end in it `<br>`. One that holds code, a heading or a quote, or that only lays a page out, comes as its text:
  a Markdown table can't keep the blanks and lines of code. One cell alone is its text, without the
  quotes and the line end that Excel puts around it.
- **What is pasted or dropped into a cell stays in it**, wherever it is from: `\|` and `<br>` there too, and the last line end
  is left out. What was copied, cut or dragged out of a table in this page is Markdown already, and comes in letter for letter.
- **Code** is coloured by `@codemirror/legacy-modes`, one small part for each language, loaded when a text shows
  one; SQL by the reader that queries have. A block of SQL over 20,000 letters stays without colours.
- **Spelling** is the browser's own, off in code, addresses and links. toft can't see whether the
  browser sends the text away for it (Microsoft Editor does), so the README says how to keep it here.

A table is shown as **the text itself, laid out by CSS**, and not as a drawn table in its place. Both were
built and measured in Edge:

| | The text, laid out | A drawn table |
| --- | --- | --- |
| What is below moves as the cursor enters | 0 px | 17 px |
| Up and down | go through every row | jump over the table |
| A click | puts the cursor at that letter | puts it at the table's start |
| A letter in 40 columns, the bare trial | 3.3 ms | 2.9 ms |
| Tab, and an input method | the browser's own | to be written anew |

A drawn table also is a block in the text, for which CodeMirror 6.44.5 forgets a line break when several lines
are composed. The cost of the other: columns are 3 to 44 letters wide, by the longest cell, and a cell
that is longer wraps. As it is built, with all of the look, a letter in a table of 40 columns and 30 rows takes
16 ms, one in a text of 1 MB with 300 tables 5 to 10, and one in a single line of 60 kB 20. A paragraph, or a
table, of over 100,000 letters is shown as it is written.

**Where a document opens** *(calls, ticket 58)*: at the line and letter where its cursor last was, with the cursor in
the text. A heading that a link names comes before that, then the place this visit left (Back). Today's
log opens at the end of its Log section, a document nobody opened yet under its first heading. The place is
**two numbers in the `docs` catalog**, one row a document, written 2 seconds after the cursor rests and as the
page is left, in no run (`docs.place`). The page's memory was the other way: simpler, but it ends with
the tab, and the owner opens a document again the next day. The list of what was opened last (`artifacts`) drops old
rows, so it can't keep it either. The text takes the focus only when the reader went to the page and is still at
its start: not from a link or box that has it, not in the page beside while the first one has it, not in a text
that can't be changed. Its page says from its start that the cursor is on its way, so a letter typed meanwhile
is none of the page's ("One set of keys"). It writes nothing in the text either: that waits until nobody has typed for
half a second, or the rest of a word would be in there. A text the reader asked for, with Alt+E or by making it, comes at once.
The price: G is a letter once a document is open, and Tab comes before it.

**Ctrl+S keeps a version at once** *(ticket 119)*, in a document, a daily log and a design. The focus and
the cursor stay, and the notice says which version it is and offers "Name it" (Alt+D): that names the
version it tells of, not what was typed since, and gives the focus back to the text. With nothing new it
says so. The button asks for a name first, as before. *(Call:)* it works in the middle of a word that an
input method makes, as Vietnamese typing does for whole words: the browser would open its own "Save as"
there otherwise. The keys that the method takes itself stay its own.

**Links as you write** *(calls, ticket 137)*. Whatever this shows is asked for by reads that keep no run, as they
hold words of a text. Their answers name what the level may see: its own and personal's, in personal only
its own.

- **`[[` offers names** with the letters that are typed, of every type, in any order of the words, without
  case or marks: the name itself first, then what begins so, then what was opened last. What a list row puts
  in the text leads to that artifact and to no other (`query:`, `personal:`), or it is not offered; what is in the
  trash is not, as a link to it is broken. In a table's row the `|` of a link is written `\|`. There is
  **no index**: 20,000 names are read and ranked in 55 to 110 ms, and an index would be one more thing to be out
  of step. Its first row is marked at once, unlike in a SQL box, as nobody types `[[` without meaning a name; and
  it stays open while an input method makes a word, as whole names in Vietnamese are written so.
- **A new document** is a note in the Inbox. The page stays: who names a thing in the middle of a sentence goes on
  with the sentence. One Undo takes back the note and the brackets, not the words. The other way was to open its
  page, as "New document" does.
- **Backlinks** have the sentence of each link from the text's last kept version, as that is what the links
  themselves are of: a paragraph's sentence, a list's line, a table's row, at most 160 letters a side.
- **Unlinked mentions** are of the texts as they are now, of the title of today alone, whole words, in any case,
  outside code, links, headings, comments and HTML. One function says where that is, for the list, for "Link it"
  and for a text that was typed meanwhile, so what is offered can be pressed. At most 50 texts and 5 places of each show, and at most 8 million letters are read
  (300 ms with 5,000 documents). A name without a letter, as a day's, is not looked for. **"Link it"** is a
  change of that text by toft, as a carried line is: it is refused unless the text is the one that was shown
  and says the title in that place, who has that text open goes on with what they typed, and its Undo holds
  for an hour. There is no "Link all": each place is looked at by a person. A former title is not looked for: a
  link by it still leads there, but in plain words it is mostly said of something else by now.
- **toft changes a place only when it knows that it is that one.** The text is another one by now when "Link it"
  meets words that are typed there, and when it is undone. A place is known by its line: the line is there as it was
  and stands once in both texts; or all above it is as it was too, or all below it, and nothing says that it could
  be another one that says the same. When its line alone was changed, the words are known in the same way
  by what is before and behind them in it. Of what could be two places none is taken: nothing is changed there, and
  the Undo says that the link stays. The other way was to look for the words, or the link, anywhere if they stand
  there once: a link that its writer typed by hand elsewhere then lost its brackets. Before a text is written it is
  read once more: every link that it had is there as it was, and exactly that one is new, or gone.
- **The preview** opens when the pointer has rested on a link for 0.4 s, and with Ctrl+Shift+Enter for the link
  the cursor is in; a finger opens none. It has a document's first lines, or its section's; the SQL of a query;
  the columns of a table; how a task stands. It never has the focus, it closes with the next letter, and it
  is never over the line that is written in. Esc closes it and nothing else. A click in it opens the link.
- **Broken links** are listed in the Links panel of the text that has them, with a count on its tab: a name that
  nothing has, one in the trash, a section that is gone, a file the library doesn't have. What is archived is not
  broken. The text is read as it is now, so a name is told as wrong a moment after it was typed. `![[preset:NAME]]`
  is no artifact's, so the list says nothing of it. A list of the whole level is `toft artifacts doctor`'s.
  Whether a section is there is told **as the page finds it** that goes there, by its lines, a heading in a
  `<details>` or under a point of a list too: the server has the page's rule again (`toft_docs.headings`), and one
  file of texts, `console/tests/headings.json`, holds both to it. The other way was a rule of Markdown's on
  both sides, which would have changed where a link goes. When in doubt a link is not called broken.
- **The list is asked for again when the text is another one,** and once a minute while its panel is open. Each
  text whose sections are linked to is read once, 8 million letters at most: 0.9 s for a text with 3,000 such
  links. After an answer that took long, the page rests ten times as long (`usePoll`).
- **A fix** is the nearest name by its spelling, or the nearest section, and never one that would be broken in its
  turn. It is the **editor's own change** and not one of toft's: that place alone, only while the text is letter
  for letter the one the list was made from, and Ctrl+Z takes it back like a typed letter. The other way, an
  operation as "Link it" is, would have made a version of a text that its writer has open. Else a note is made of the
  name, or what is in the trash is restored; both change no text.

### Daily log

Today's log opens from its template. The owner can step to the previous and next day, and
the unchecked lines of the most recent earlier log are offered for carry-over *(owner)*. How it
does that *(calls, ticket 55)*:

- **One a day and level.** The `docs` catalog keeps which document is a day's log, one row a day, so
  two calls at once make one. Only today's is made, and only when the owner asks: a page that opens
  makes none. A day is this computer's.
- **The day follows its document.** Renamed, archived or of another kind, it stays that day's log.
  In the trash it is not read or carried from; restored, it is the day's again, unless another was
  started. Deleted for good, its day can have one again. Global has none, and a copy that is
  promoted is a plain document there.
- **Carry-over.** `docs.daily_carry` puts the lines the owner picked at the end of today's plan, as
  one recorded version; the earlier log is not changed. `docs.undo` takes them out within the hour.
  The offer is there until it is answered, with some lines or with none. The history keeps how many
  lines, never one.
- **A line is itself by where it stands:** its words, all that is below it, and what it stands under.
  Two are one only when all of that is equal. An undo takes out what was put in where it was put,
  never an equal line that the owner typed or ticked.
- **Whoever writes in today's log meanwhile goes on,** as with a rename: what they send next gets
  the lines too. For that the catalog keeps where the lines went, not their words, for a day; a
  backup leaves those rows out.

**To another day** *(calls, ticket 138)*. Beside the strip of eight days stands a field with a key, Alt+G.

- **It takes a day as the command line does** (`fri`, `11 Dec`, `2026-12-11`): the server reads it, and says in its own
  words what is wrong with one. It goes there also when that day has no log, and the page says so.
- **A small month opens under it,** over the page, so nothing on the page moves. *(A: always beside the log. B, taken:
  that place is the outline's and that of what is due.)* The strip stays: the last days are one press away.
- **A day that has a log is bold with a dot under it,** and is a link; today has a ring, and the day that shows is filled.
  One without a log is walked over and opens nothing, as a log is made on its own day alone; one in the trash is
  among them, and is reached by typing its day.
- **It is a date grid:** ↓ goes from the field into it, the arrows walk days and weeks, Home and End a week, PgUp and PgDn
  the months, Tab stops at it once, and Esc closes it. Weeks begin on Monday, as in the schedule. No month after
  today's is shown, as none has a log.
- It asks `docs.daily_days` with a day and a count, and no operation of its own.

### The graph

- **Knowledge graph:** every artifact of the level (and personal's, read-only, inside a
  tenant), filtered by level, kind, tag and link type, with zoom, highlighting and a view of
  one item's neighbours. Documents are circles and other artifacts are squares *(owner)*.
- **Local graph:** a small graph of each page's neighbours, on every artifact page: a document's
  (a panel of it), a task's, and the one that every other type has. A query's, a preset's and a
  scope's screen lead to that one or show no links, and have none *(call, ticket 54)*.
- Drawn with Cytoscape.js; the data comes from `artifacts.graph`.

*(Calls, ticket 54:)*

- **Filters are the operation's,** those by kind, by several types of link and by "has a link" too:
  its limit cuts, so a filter on the page alone would look among what the cut left. It counts what
  each filter's values would leave, all but "has a link", which only narrows. Near one artifact a
  type of link decides who is there: each type stays offered, with the links of that type there would
  be with it picked beside those that are, 0 for one that leads nowhere from there. `--kinds` is a
  document's kind, or the type of an artifact that has none.
- **What is drawn.** At most 500 artifacts, those that changed last, or nearest to the one whose
  neighbours they are, and the newest 4,000 links between them, so one made just now is always
  there; a link to a run takes none of that room. The operation cuts, so the CLI says the same. The
  page says how many there are and which filter shows the others. When those with no link are
  hidden, the cut takes each together with one it is linked to, so that a full graph never comes out
  empty: 601 tasks of one older project are 499 of them and the project. Never what is in the trash,
  nor a run: a link to one is counted, and listed with its artifact once that is picked. A link whose
  other end is gone is not drawn; the Artifacts screen has its broken-link filter. Two links between
  the same two are two lines, a link to itself is a loop.
- **The same picture each time.** toft places the artifacts itself, by their ids and links, with nothing
  by chance and in 200 steps, and Cytoscape.js draws them where they are: its own layout took
  10.5 s in one go for 500 artifacts and 1,300 links on a busy machine, this one 0.35 s there, in
  turns of at most 20 ms. A place
  is kept while the page is open, so a filter, a new link or Back moves nothing. An artifact that is new
  finds its place among the others, also among those that a filter hides now: whatever the order of
  the filters, no two are nearer to each other than the widest sign. The page remembers the last
  1,500 that a picture showed; one from before them finds a new place.
- **A colour is never the only sign.** The shape says document or not; an artifact of personal has a
  double edge and the word, one that is archived or superseded a dashed edge and the word; a link's
  type stands beside it, and in the list of what is picked. Its kind stands by its name where there is
  room once every name has its own, and under the mouse, with its whole name and its level. A name is
  as large at any zoom, none lies on another, and what has no room is left out until there is some; the
  picked one has the first room, and nothing on its sign.
- **Without a mouse** the graph is a list that the arrows go through along the links, and that a screen
  reader reads: kind, state, number of links. An arrow with no link that way stays and says so, on the
  page and to a screen reader: going to the nearest one instead read as a link that is not there.
  `Shift` and an arrow does that. Nothing in it moves by itself.
- **It is asked for again** every 15 seconds while it is seen, 5 after it got no answer, and drawn
  again only when it changed. The page says which answer it has (`unless_state`), and gets another
  only once an artifact or a link has changed: whether one has is read from the catalogs' indexes, in
  less than 0.05 s, where a level of 20,000 artifacts and 100,000 links takes a second to read.
  The neighbours of one artifact are read a step at a time, however many they are. A restore has the
  level to itself: the page says so and waits, asks as soon as it is over, and then shows the level
  as restored, with nothing of before.
  What is typed to light up a name asks for nothing and is in no address.
- **The content rules hold as they are:** Cytoscape.js's one `<style>` is kept out of the page, and it
  is loaded with the first graph, in a file of its own.

### Review queue

The Review queue screen lists unsorted items, documents with open questions, and items neither
changed nor said to be still right for a while, so the knowledge base stays tidy. "Still right"
starts that time again *(owner, ticket 56)*.

**What was settled when it was built** *(calls, ticket 61)*:

- **Each thing is there once,** for the first reason that it has: unsorted, then open questions, then not
  looked at. Unsorted are the rows of the Inbox. Only what is active is there, and only the level's own.
- **An open question** is an unticked line under a heading "Open questions", in a document of any kind, of
  the draft where there is one. One in a daily log that the next day's log has too is left out, as it was
  carried there. Ticking it in the list makes a version of the document, and is meant for the question
  itself: one that was changed meanwhile is refused, and no other is ticked in its place.
- **Not looked at** are documents (no daily logs and no weekly reviews, as their time is over), library files, queries and pipelines whose last change and
  last "Still right" are both older than `DocsConfig.stale_after_days`, 90, the longest first. Tables,
  runs and tasks have pages of their own that say how they are. Opening one doesn't count and leaves no run.
- **"Still right" changes nothing of the thing:** no version, no other `updated_at`, no baseline, and it moves
  no initiative. The day is kept beside it in the `docs` catalog. *(A: a field on every artifact, which all
  modules would have to keep. B, taken.)*
- **Every act has an Undo,** and none asks, but for the archiving of a query that a pipeline or a contract runs.
- **At most 50 of each reason show,** with how many there are: with 5,000 things in a level the list is read
  in about 0.2 s once the texts were read (1 s the first time after a start).
- **The arrows walk all three groups as one list.** Space does what puts the row in order: it opens the form
  of a capture, says of an old thing that it is still right, and goes to the first question, where Space ticks
  and goes on to the next, and Esc goes back to the row. Del archives, and Alt+S files a capture whose form is
  open; the board had E and Ctrl+Enter for these, which mean something else on every other screen.
- **Alt+Enter shows the row's page beside the list and leaves the focus in the list** *(owner, ticket 113's
  review)*. The arrows then show the next one there, once the row has the focus for a quarter of a second, for
  as long as that side has what the list put there. No answer of that page moves the focus or the row.
- **An archived tenant** shows all of it, and each button says why it does nothing.

## Design space *(owner)*

- **A design is a document of kind design,** made from a template: system, data pipeline,
  API, data model or decision record. Its sections: context, goals and non-goals, options
  with a trade-off table, the decision, interfaces and contracts, diagrams, risks and failure
  modes, and open questions.
- **Diagrams** are Mermaid text inside the design (context, component, sequence, data flow,
  ER, state), drawn live in the console. Because they are text, versions diff cleanly. There
  is no PlantUML and no freehand board.
  - **Settled when they were built** *(calls, ticket 62)*: Mermaid 13 draws them, in every Markdown
    document. Its other kinds (gantt, pie, ...) are not in the page: their text stays, and a line
    under it says so. It runs in a worker, which is ended after 4 seconds of one diagram, so the
    typing never waits; that one is tried again as the text changes. What shows is a picture whose address holds all of it: a link, a script or
    another host's address in a diagram does nothing, and the Content-Security-Policy stays as it is.
- **Design library:** every design, filtered by stage, initiative, project and level, showing
  each design's baseline and its checklist progress. Archived ones show when their stage is picked.
- **Versions:** every version is kept, any two can be diffed, and the owner marks the version
  agreed on as the **baseline**.
- **Review checklist:** one per template (security, failure handling, operability, ...),
  ticked on the design page.
- **Settled when they were built** *(calls, ticket 62)*:
  - **Templates** are named `system`, `data pipeline`, `api`, `data model` and `decision record`;
    every other kind's is named as the kind. All five have the eight sections, and some have more.
    A design with no template of its own (made before there were any, or from another kind) counts
    as a `system` one.
  - **The checklist stands beside the text,** in the docs catalog, not in it: a tick makes no
    version, and two pages that tick at once lose nothing. It is a copy of the template's lines. The
    owner may add lines to one design, and take those away again. A promoted design, and one that
    goes on as a new document, takes its template, its ticks and its own lines along. Its baseline
    stays behind, as the versions do.
  - **The baseline and the ticks** are each a recorded change with an Undo for an hour. Who ticked
    is not kept: a level has one owner.
  - **Moving ahead with something open** *(widened in ticket 63)*: a design that moves to any later
    stage with open questions or open checklist lines moves, and `artifacts.set_stage` warns which
    they are. The console shows them first, with a "Move anyway" button. An **open question** is an
    unticked checklist line under a heading "Open questions" of the text (the draft's, when there is
    one). Only an idea, a design and a project have a stage.
  - **An idea becomes a design** with a link `derived_from`, and with what it says first put under
    Context. The idea stays as it is. Any document can be the start, one of personal's too.
- **Start a project from this design:** creates a project of the right kind, linked to the
  design by `implements`, and writes its context package. It also *(owner)*:
  - moves the design to `building`;
  - turns the design's open questions into tasks of the project, all ticked by default so the
    owner can leave some out;
  - names the project from the design's title in kebab case (lowercase, hyphens), which the
    owner can change before it is created.
- **Settled when starting a project was built** *(calls, ticket 63)*:
  - **The steps, in this order:** everything is looked at and refused first (the name, each task);
    then the project, its link, the design's stage, the tasks, and the context package.
  - **What a start made is known by its id,** never by a name, a title or a time, which the owner
    may have given to something else. The project's id is chosen before it is made, and work says the
    tasks' by the start's run; the docs catalog keeps both.
  - **When a step fails,** or the owner stops it, the call takes back what it made, and the project
    goes to the trash. Only the package can fail alone: the project stays, with a warning that says
    how to write it.
  - **When the computer stops halfway,** the docs catalog knows what was asked for, and the Design
    page says what of it is there. The same call goes on with it, or `toft docs doctor --repair`
    does. What an earlier call made is not taken back as a later one fails: the refusal says what
    there is, how to go on, and how to take it back (`toft docs undo RUN`, at any time).
  - **What the owner did meanwhile wins.** A stage they moved stays, an archived design stays
    archived, a project they took away is not made again (what is left of the start goes too), and an
    archived initiative gets nothing. The answer says each.
  - **Undo** takes back the whole start for an hour. It looks at everything first, and refuses with
    nothing changed once a task of it, the design's stage or a file of the project is not as toft
    left it, or while a program has the project's folder open. Undo never moves a design back that
    another project implements.
  - **A design that is at `building` or further** keeps its stage.
  - **The project and its tasks join the design's initiatives.** The dialog says so.
  - **A question becomes a task** with the question as its title; what stands under it is in the
    description. One that looks like it holds a secret is refused, with its line.
  - **The page starts one project per design.** Once a project implements it, its button leads there;
    `toft docs start-project` starts another.
  - **What is personal's goes along only when it is ticked** *(owner, 2026-12-25, ticket 63)*: see
    "The context package" under "The project template".

## Work: tasks, initiatives, the schedule and the day *(owner)*

### Tasks and initiatives (`work` plugin)

- **A task** has a title, a status (`open`, `in_progress`, `waiting`, `done`, `dropped`), a due
  date, a priority, a repeat rule, one level of subtasks, links, a level and a description. A
  task for today is a task due today: there is one kind of task. One set to `waiting` is asked
  what it waits for, and keeps the answer *(owner, ticket 56)*.
- **Settled when tasks were built** *(calls, ticket 57)*:
  - **Titles may repeat.** A task is named by its id, by `@last`, or by its title where one task
    has it, or one of those still to do; else `TASK_AMBIGUOUS` lists the ids. Its title, tags and
    links are its artifact's; the rest is a row of `WorkCatalog`.
  - **Days** are the owner's: today is the day at the computer, in its time zone. Lists show what is
    to do first, by due date (none goes last) and then priority; after it what is closed, the last
    closed first.
  - **Late and to chase are one rule, in `work`** (`lateness.py`) *(call, 2026-12-27)*. A task is late
    from the day after it was due while it is its owner's to do. One that waits for somebody is never
    late, as somebody else has it: it is to chase, from its day on. A subtask with a day of its own can
    be either. Every list and count of the server takes `late` and `to_chase` from there. A page says
    them by the same rule and its own day, as midnight comes while it is open (`kindOf` in `tasks.ts`; a
    test holds the two together). `work list --due late` lists what `work counts` counts as late; `--due
    overdue` lists all whose day has passed, also those that wait.
  - **A repeating task that is set `done`** makes the next one in the same write, once however
    often it is set done. That one is due on the rule's first day after both the day this one was
    due and today, so what was left for three weeks comes back once. It takes along the title,
    tags, priority, rule (a `COUNT` one smaller), description, the links the task makes (but
    `supersedes`), and its subtasks but those dropped or archived, open again and as many days
    later. What it waited for, and the links to it, stay with the done one. A `dropped` task does
    not come back: that ends the series.
  - **A rule with no due date** makes the task due on the rule's next day from today. When the
    owner takes that date away, the next one counts from the day the task is done.
  - **Undo** (`work.undo RUN_ID`) takes back one of the last 100 changes, within an hour, as the
    artifacts' own does. A read never erases what is older, as it writes nothing: the next change
    does. The undo of a `done` takes the next one away again, and that of a `create` the task.
    Neither does once anything was done to a task that would go, or to its subtasks, by
    whichever door: a title, a date, a tag, a link either way, a pin (`CHANGED_SINCE`; the module
    asks `artifacts.marks`). The console's Undo asks the module that made the change.
  - **A change in two catalogs.** A title is the artifact's and the rest is the row's, so the
    work catalog keeps what a change is about to do in artifacts' (`begun`, in
    `toft.core.undo_store` as the schedule's is), and the transaction that writes its rows ends
    that record. One that fails, or that Ctrl-C ends, takes itself back unless its rows are
    written by then. After a kill `work.doctor --repair` does that, and ends an undo that
    stopped: the tasks are as before the change or as after it, never both. What belongs to an
    initiative is links alone, with no row: those to be made and taken away are in `begun` too,
    and the undo of them keeps its own record under the run that it takes back *(2026-12-27)*.
    The doctor can't tell a new task from one of the same title that a kill left while the new one
    is younger than a minute, so it leaves that to the next repair. A title or a link that a later
    call was asked for too is no longer the stopped one's to take back, and what a step was refused
    is someone else's.
  - **Subtasks** are tasks with a `parent`. A task with open ones may be set done: the answer says
    how many are left. One can be moved to another task or made a task of its own
    (`--parent none`); a task that has subtasks can't become one.
  - **There is no delete.** A task is dropped, or its artifact is archived, which takes it and its
    subtasks out of every list and count. An archived one takes no change (`TASK_ARCHIVED`) until
    it is active again.
  - **Several tasks** get one status, day or priority at once (500 at most): one change, one run, one
    undo, and a dry run. All of them change or none.
- **Settled when a line's end and many at once were built** *(calls, ticket 136)*:
  - **One reader** has the words at a line's end: `work.read_line`, hidden and recorded nowhere.
    `work.add`, the console's one-line adds and the capture ask it; what it says of a line is what
    counts, so a page shows its answer and works nothing out. The day is `day_at_end` of
    `toft.core.days`. `work.create` reads nothing off a title.
  - **In doubt a word stays in the title,** with all before it: after a word such as `by`, `for`,
    `last` or `-`; a weekday, `today` or `tomorrow` with a capital, which may be a name; `mon`, `sun`
    and `thu` in a line with letters that English has not got; a day that is over (one without a
    year is the nearest of its date here, before today or after it; a date field means the next);
    two days, or two priorities; a tag without a letter; the first word. `keep` names words its
    writer put back. `leave` has it say a day or a priority that stays in the title, as a note's does.
  - **What showed is what is saved.** The reading says the day it is of (`read_on`), and the add
    takes it back: `fri` that was read at 23:59 is the same Friday after midnight. A page sends it
    only with the very line that its chips are of. Its notice says each word that was taken, as
    Enter may come before a chip.
  - **What was seen.** A list says each task's `edit`, and a change to many takes it as `seen`. One
    that changed since, or was archived or undone, is left and told, and the rest goes through. A new
    title or tag does not count, as those are the artifact's and say nothing against the change.
    Without `seen`, one that takes no change refuses them all.
  - **A repeating task that gets a day with others** goes to its rule's first day from then on, and
    the days passed over use a `COUNT` up, as when it is done late. When its rule ends before, it is
    left and told. Alone (`work.update`) it takes any day, and its rule stays.
  - One that is done or dropped takes no day and no priority. **"All late to"** takes what is late.
- **An initiative** is a piece of work with a goal (a migration, a report series): a goal,
  status, dates and level. Its page gathers the tasks, documents, designs, projects, lake
  tables and runs linked to it. No milestones, timelines or risk registers in v1. "Project"
  always means the development scope. It shows when it moved last (when something linked to it
  did), in amber after 7 quiet days; setting it `done` while tasks are open only warns *(owner,
  ticket 56)*. A done one stays in the list until it is archived.
- **Settled when initiatives were built** *(calls, ticket 64)*:
  - **What belongs to one is said by a link, and by nothing else.** A thing of the level belongs
    when it is `part_of` the initiative. A run, which is no artifact, and one of personal's things,
    which a tenant can't change, belong when the initiative is `related_to` them. One module knows
    the rule (`toft_work.belonging`), and `work.initiative_link` writes the right one. No other
    type of link counts, whoever made it: the page says how many there are of those.
  - **Only what is linked itself**, but that work on a subtask is work on its task: it moves the
    initiative of the task it is part of, under its own title ("Run 11 to 20 November is done" of
    Backfill). It is not counted among the initiative's tasks and not listed as one, unless it is
    linked itself. A document that a linked document mentions does not belong: link it too. An
    initiative does not belong to another one.
  - **A thing may belong to several**, and counts in each. `--instead` takes it out of the others
    in the same change, which is what a picker on the thing's own page does.
  - **A name is one initiative's** among those of a level that are not archived, whatever their
    status, so it can be named by it; also by its id, or by `@last`.
  - **When it moved last is read, never kept:** from run history (`runs.touching`: the last run
    that changed it or a thing of it) and from when each thing was linked. So nothing is written
    when a task is done, and it can't be wrong after a restore or a repair. Upkeep moves nothing: a
    new name, tags, an archive, a `doctor`, a restore, a dry run, what changed nothing or was
    undone since. A run that failed does. One that history has no longer moved when it was made.
  - **What changed nothing says so:** the report of an operation that may be asked for what is so
    already has `changed` (a query or a pipeline saved as it is, a field set to its value, a table
    given the contract it has), a table's write has its rows, and `work.set_status` names only
    the tasks it changed. An earlier text of a query made the latest again is a change. A
    connection, a runtime and a notebook's registration are what the work is done with, so
    nothing done to one moves it.
  - **A run history that can't be read takes no list down**: personal's that is older than this
    toft, or one that is damaged, too new or busy. A warning names the level and the command that
    mends it, and what is left to tell when things moved are the days they were linked.
  - **A run counts at its end, and one that still runs at its start**, on the list and on the page:
    both read one order (the table `touched` of run history). A run names what it changed when it
    ends, so what it works on moves then. One that was stopped before its first step (its document
    has an error, a source is missing) names nothing, and moves nothing.
  - **Quiet** is seven of the owner's days, or more, since the day it moved, and of an `active` one
    alone: nothing is expected of a paused one, and one that is done or dropped is over.
  - **Status and archive are two things.** `done` and `dropped` keep the day it ended, and warn
    while tasks are open (`TASKS_OPEN`), which stay so. An archived one is in no list, takes no
    change (`INITIATIVE_ARCHIVED`) and keeps its links. One in the trash, or gone, has nothing.
  - **Undo** takes back each change of one as it does a task's, links and an inbox flag too.
  - **Two catalogs of a level get a new version**, each the first time this toft opens it where it
    can be written: `work.sqlite` the table `initiatives`, and `runs.sqlite`, in every level, the
    table `touched` (8). What is in them stays. There is no way back but a backup: an older toft
    refuses both (`CATALOG_TOO_NEW`), so its tasks and its run history can't be read, and what it
    runs is not recorded (`RUN_NOT_RECORDED`). A history of 400,000 runs takes 2 s.
  - **The list reads all that belongs to each**, so it is asked beside the console's other
    questions: 50 initiatives of 100 tasks each, with 5,000 subtasks and a history of 30,000 runs,
    take a third of a second. 200 of 300 things each take 1.7 s, and 4 s on a busy computer, so
    the page asks again after twenty times as long as the last answer took: after 20 s at the
    soonest, and 2 minutes at the latest.

### The schedule (`schedule` plugin)

- **Entries** are meetings, deadlines and time blocks, each with a time, a length, a repeat
  rule and links. Task due dates show on the schedule without being entries. An entry can last
  all day, and times are the computer's own. Changing a repeating one asks whether it is only that
  day's or every one *(owner, ticket 56)*.
- Entries are added by hand or imported from an `.ics` file. There is no sync. The schedule
  never runs anything. An import leaves the entries that are here already as they are *(owner,
  ticket 56)*, and says what it left out and why.
- **Free hours** are the gaps of an hour or more between entries, Monday to Friday from 09:00 to
  17:00; a config field changes the days and hours *(owner, ticket 56)*.
- **Settled when the schedule was built** *(calls, ticket 65)*:
  - **An entry keeps the time of day, by the clock of a time zone,** and its length in real minutes:
    `2026-12-24T14:30`, `Europe/Oslo`, 45. A moment alone would put a weekly meeting an hour off after
    each change of the clocks, and a time alone would move with the computer that travels. One of whole
    days is a date and a number of days, with no zone. It is made by this computer's zone, and shown by
    the zone the computer has when it is read. A series repeats by its own zone's clock: `clock` gives
    it another, and the answers and the page then say which.
  - **Where the clocks change,** nothing is guessed in silence. A time that the night has not got is
    refused when it is typed for that day; a series that falls on it is an hour later on that day alone,
    with a note, where iCalendar would leave the day out. Of a time that comes twice it is the first,
    with a note. A length is real time, so an entry over such a night ends an hour earlier or later by
    the clock, and the form, the week and the answer say so.
  - **A series is one row and a rule, worked out for the days that are asked for.** Its last day is
    worked out once, when the rule is kept, so no week counts from the start. A list covers at most 366
    days.
  - **One changed day is a row of its own,** by its date in the series: the time, title, kind and text
    that differ, each empty while it is as the series has it, or that the day is gone. It always shows,
    also when the rule falls on that date no more or has ended before it: an entry that somebody put
    somewhere is never lost by a change elsewhere. A day with a time of its own stays where it is. It
    keeps its kind too, and one with a kind of its own keeps its time, where the series becomes a
    deadline, which has no length, or is one no more, and where whole days get a time. The answer names
    each day that stays so, and after a new rule each one to come that was taken out (`stays`).
  - **The day that every one is changed from goes along,** also when it was changed by itself *(call,
    ticket 65)*. This week's meeting is at 15:00 in the place of 14:30; put on Friday "for every one", it
    is on Friday at 15:00, and all the others on Fridays at 14:30. What every one gets it gets too: a
    new time, a length, a kind, a title. It stayed on its Thursday, and the answer named a Friday on which
    nothing was. The answer (`when`) is always of a day that is there: that one, else the next one that
    is as they all are now, never one that was taken out.
  - **A new day for every one takes all of them as far,** and the rule and its end with them: Thursdays
    put on a Friday are Fridays. In a month the typed day is the one of each month from then on: the
    31st put on the 28th is each 28th. Where nobody typed a day and another clock makes the move, or
    that day or the first one is none of the rule's, each goes exactly as many days: two at night on the
    1st here is the evening of each month's last day in New York, and not of its 31st. When no rule of
    toft's has those days the change is refused, as some would be lost; with a new rule beside it, it is
    made. A rule on a day that not every month has (each 31st) says so, in the answer and in the form.
    Without `--on` the new day is counted from the day of the series, by its rule, that is on it or last
    before it, or from the next one when that is over, whatever became of that one day by itself: `fri`
    takes Thursdays one day on, and `thu` is no move, on a Thursday too, when it is a week ahead. The
    answer and the form say from which day it counted (`Thu 24 Dec, and every one, 1 day on`). Counted
    from the first day of the series, weeks of meetings at its beginning were lost, and nobody was told.
  - **Which one is always said** *(owner, ticket 56)*: `--on DAY` or `--every`. A call that says neither
    of a series is refused (`ENTRY_REPEATS`). `on` is a day as it is shown here, or that day's exact
    name, its date and time in the series (`2026-12-24T14:30`), for a day that two of it are on; of
    whole days its date alone.
  - **Two that change one entry:** a change says which state of it was seen (`seen`), and is refused
    when it is another by now (`ENTRY_CHANGED`). The form keeps what was typed, and shows the rest as it
    is now.
  - **Removing archives it:** its artifact, so its links and its notes stay, and `toft artifacts
    set-status ID active` brings it back, as it does a task. There is no trash. One day of a series is
    kept as gone, and `toft schedule put-back` brings that back.
  - **Undo** takes back one change whole, for an hour, by the rules of ticket 118: an entry with all its
    changed days, or a whole import. It is refused, with nothing changed, when the same thing was
    changed again since, or when anything was done to an entry that it would take away
    (`CHANGED_SINCE`). Notes that were just made are taken back by the console, as a day's log is: the
    document goes to the trash.
  - **Two catalogs.** An entry's title and its being removed are its artifact's, all else is in
    `schedule.sqlite`. What a change is about to do in the first is written down in the second before it
    does it (`begun`, in `toft.core.undo_store`), so what a kill stopped halfway is known, and
    `schedule.doctor --repair` ends it or takes it back. Links that were changed since stay as they are,
    and a warning says so (`LINKS_CHANGED`; also in work). An entry of the same title that is just being
    made looks the same for a moment, so repair leaves what is younger than a minute to the next one. A
    change is made once its rows are written: what can't be done after that, as another program holds a
    catalog, is a warning, never a failure. An import registers all its entries in one transaction
    (`artifacts.register_all`, hidden): 3,000 events took 67 s one after another, and take 2 s.
  - **What can't be read is never put at a time that may be wrong.** A damaged rule, or a zone that this
    computer has not got: the entry is left out of the lists with a warning, and the doctor names it. A
    computer that says no time zone gets `ZONE_UNKNOWN`, and no guess. The zone is read anew at each
    call, as a console stays open while its owner travels. Linux and macOS read their own once for each
    program, so toft asks for it again (`time.tzset`). When the name there is no zone of IANA's, or not
    the one the clock goes by, toft takes a zone with the clock's time: always the same one, and one
    that many people live in first.
  - **Joining a meeting.** The first web address in an entry's text is the one it is joined at, `http`
    and `https` alone. It is shown whole, its host in the letters that a browser asks for, so none looks
    like another, and the browser opens it when it is pressed: toft asks no address for anything. A
    host that Python reads as another one than browsers do (`ß` as `ss`) is no address to join at. A
    text and its addresses are held to the same test for secrets as everywhere, a token in a path too.
    Two things are let through by their form, as the address is of no use without them: a meeting's
    password (`?pwd=`, `?passcode=`, `?p=`), unless that looks like a token itself, and the name of a
    meeting in Teams' classic address (`/l/meetup-join/19:meeting_...@thread.v2/`), which looks like a
    login. Meet, Webex and Teams' new address need nothing let through. The text is in no run history.
  - **Meeting notes** are a document of the kind *meeting notes*, of one day of an entry, titled with
    both and linked to the entry. The schedule keeps which document it is, so notes with a new title are
    found, and those of a series go along when it is moved. When it is gone, the next call makes another
    and says so.
  - **Tasks that are due** show on their day, and are no entries: they are moved on their own page.
    **Time is set aside** for one by a time block that is about it and is not over. "Due with no time
    set aside" lists the tasks of this week and those that are late; not those that wait for someone,
    nor subtasks. Free hours count the meetings and time blocks of both levels; a deadline takes no
    time, and an entry of whole days takes its days. **An entry may take no time** (`free`), as a
    birthday or a holiday: the free hours and "at the same time as" pass over it. It is a tick in the
    form, `--free` in a terminal, of one day of a series too, and is drawn white. An import takes it
    from the file: Outlook's own word for it (*Free*, *Working elsewhere*) where there is one, and
    `TRANSP` else. Most whole days are marked so, and each took its day from the free hours before.
  - **Personal's entries show in a tenant's week,** to be read, with a tick on the page that hides them.
    Global asks each level only how many there are this week.
  - **The plugin's catalog is new**, and no other one gets a new version for it. With 300 entries and 50
    series without an end, over ten years, a week takes 40 ms, a month 60, and the free hours 30.
- **A calendar file** *(calls, ticket 65)*:
  - **toft reads it itself**, with no package. `icalendar` (7.3.3, with `dateutil`) was weighed: it is
    as fast (3,000 events in 0.9 s both ways), and reads what is right as toft does. But a clock that it
    does not know becomes a time with no zone, and nothing says so; an event whose repeat rule is on a
    broken line is on once, which only a list beside it says; and its errors repeat the file's text,
    which would get into run history. What has to be judged is judged after it in any case: which rules
    toft has, which zone keeps the clock that a file describes, what is left out and why. So it would
    save the reading of lines, 140 lines of code of 1,600. It was the second opinion instead: 9,300
    made-up series, read by toft and by it with `recurring-ical-events`, are on the same days at the
    same moments.
  - **A file is read whole or refused.** One that is cut short, or broken between its events, has events
    that nobody would miss. At most 50 MB (a config field) and 20,000 events. What is wrong in one event
    leaves out that one.
  - **No file takes minutes, and none makes others wait.** The clocks that a file describes are read up to
    200,000 turns in all; what goes by one beyond that is left out with that reason. A clock for each
    zone that Windows has, turned twice a year from 1601 on as Exchange writes them, takes 170,000. All
    that a file brings is worked out before the catalog is held, as every other change of the level waits
    for that: of the 9 s that 20,000 events take, 0.7. The page says that it adds them, and that its
    reader can go on meanwhile.
  - **Nothing of it is passed over in silence:** each event is added, here already, or left out with the
    reason, and the dry run says the same of each as the import does. What had to be read one way or
    another is in the event's notes.
  - **An event is known by its `UID`,** and stays as it is here *(owner, ticket 56)*, also when it was
    changed or removed here. The answer says what the file has otherwise (a time, a day, a title, a
    text, another address to join it at), and which events it calls off.
  - **One day of a series that comes by itself** (a mail about a meeting that is moved or cancelled
    once: the same `UID` with a `RECURRENCE-ID`) is no meeting of its own when that series is here. It
    is left out, with how the day is in the file and here, and the call that makes the one the other:
    `toft schedule update ... --on ... --at 13:00`, or `remove ... --on ...` for a cancelled one. A title
    of the file is in no call. Added beside the series, the meeting stood at both hours. When the
    series isn't here the day is added by itself, with a note; when the whole calendar comes later, the
    series is added without that day, and the note says so, with what the file has of it by then. A day
    is known by its moment, whatever clock a file names it by.
  - **A rule is taken only when one of toft's has the same days,** whatever it was written as. Every
    second week, or the second Tuesday, is left out with that reason, never kept as nearly right. A
    changed or cancelled day of a series is that day's own. A last day given as a time by UTC is read by
    the series' own clock; for whole days, which have no clock, the day that is taken is named.
  - **A clock** is this computer's by its name, IANA's or the one Windows gives. When only the file
    describes it, one event is a moment and is kept as that; a series is kept by a zone that has the
    same time all through its years, and left out when there is none. A time with no clock is read by
    the calendar's or this computer's, with a note.
  - **What it brings is somebody else's text.** Control and direction marks are taken out of it, as they
    hide a part of it or turn it around; its lines, its tabs and the joiners that letters need stay. A
    title or a text with a secret in it is left out with a note, no address is opened and nothing
    attached is fetched. Why something is left out is said in words, never in those of the file
    (`BYSETPOS`).
    Alarms and guests are not kept, and the answer says how many there were. The page sends the file
    itself, and toft keeps none of it.
- **The page** *(calls, ticket 65; the approved board of ticket 56)*:
  - **The week** has a column a day, by hours from 08 to 18 and as far as something is on, with whole
    days and what is due above. Entries at one time stand side by side, never over each other; a day
    with many is drawn wider and the week scrolls in its card, so no word breaks in the middle in a
    narrow window. **The month** has the first four of a day, and entries of several days as bars. The
    address says the week, the month or the entry, so each can be a link, a tab or a bookmark.
  - **Moving with the keys** *(owner, ticket 56)*: Space picks an entry up, the arrows move it a quarter
    of an hour or a day, Shift and an arrow makes it longer, Space or Enter sets it down and Esc puts it
    back. The mouse does the same. A series asks "only that day" (Enter) or "every one" (Alt+Y), and
    every change leaves its Undo.
  - **The form says what it understood.** The server reads the day, the time, the length and the rule
    while they are typed, with the operation that no run records (`schedule.read`), so the page has no
    reading of its own that could differ. It says when that is, what is on at the same time, the next
    days of a series and which days stay as they are. What is typed is a draft by the rules of ticket
    119.
  - **Beside this week and the next ones** stand the free hours, one press from a time block, and the
    tasks with no time set aside, with "Find an hour"; the next one has the focus once a task has its
    hour, and "New entry…" after the last. The line at the top says what is on now and next,
    with Join and Notes.
  - **Its own keys:** Alt+S imports a file, Alt+C joins the meeting that is next, Alt+E opens its notes;
    the week has them for the entry that has the focus. Not Alt+I, which Edge keeps.
  - **Today** has a card of the day's entries, by the hour, with what is over, on now and next, as the
    server says it, and Join on each: its key is that of the entry with the focus, as `Alt+C` cancels the
    running job that has it. `toft today` prints the same, with the address of what is on now and of what
    is next in full. The tasks that are due stand in their own part, and when they can't be read the
    schedule is whole without them. A day of which an entry could not be read says so, and never that
    nothing is on. Of a long day the card leaves out what is over first.

### Capture, the inbox and the day

- **Quick capture:** Ctrl+Shift+Space anywhere in the console, or `toft capture "text"`. It
  saves a note, task, idea, link or file to the current level's inbox, with nothing else
  required. At the global level it saves to personal's inbox, because global holds no work
  of its own *(owner)*.
- **A line for today's log** *(owner, ticket 59)* is a sixth thing to capture, or `toft log "text"`: it goes
  to the end of today's Log section with the time in front, and there is nothing to sort.
- **Inbox:** what was captured and not yet sorted. Sorting gives an item a kind, links or an
  initiative, or deletes it, one at a time or in bulk.
- **Settled when capture was built** *(calls, ticket 59)*:
  - **Where it lives.** Three ways were weighed, and A and C measured. **(A, chosen)** a plugin,
    `inbox`, asks `docs` and `work` for what a capture is. (B) one operation in `artifacts` would be
    in every install, but turns the layers round: a managing module would call plugins. (C) no
    operation of its own: each caller picks `docs.new` or `work.add`. That saves a call, but what a
    text is, the warning and the Undo would stand in the CLI, the console and a script each. The price
    of A is that call: a note takes 112 ms against 67, a task 76 against 58 (medians, one computer),
    and 160 that wait are listed in 78 ms. Nobody waits for that.
  - **It is what it is from the first write.** The module that owns the thing makes it, with
    `unsorted` in the same row of the same change. So a kill leaves all of the capture or none of it,
    or a half that `docs.doctor` or `work.doctor` finds as it always did; nothing is ever there
    without its mark. The plugin's own catalog holds its Undo and the words of `once`.
  - **No text is refused for its shape.** The first line is the title. What is too long for one is cut
    at a word with `…`, and marks that no title may begin with are left out; the text then keeps the
    whole of it. A document with a title that is taken gets a number, `(2)`; tasks may repeat. What is
    refused is a password, in a title or an address, as everywhere, and an archived level; the text
    stays in the box then.
  - **Where it goes.** To the level that one is in, said in the box's title and in the notice. The box
    keeps the level it was opened in when the page changes under it. In a terminal with neither
    `--tenant` nor one tenant to go by it is refused (`TENANT_REQUIRED`), never guessed.
  - **A link is kept as it was typed,** the address as its title, without `https://`. toft reads no
    page: the first mockup's "page title and text are kept" is not built.
  - **What it is about** is a link `related_to`. The capture comes first: when the thing is gone, or
    can't be linked, it is kept with a warning (`NOT_LINKED`).
- **The box** *(calls, ticket 59)*:
  - **What is typed outlives the box.** It is a draft of its level, by the rules of ticket 119: Esc, a
    click beside it, a refused save, a reload, another page and a console that ended keep it, and the
    box begins with it the next time and says so. "Make a task" has a draft of its own for each thing,
    so no thought is mixed into it. Files are in the page's memory alone, so the browser asks before a
    tab that has some is closed. After an Undo the text is in the box again. It is not kept as a line
    that is typed and not sent yet, in the page's memory: that is gone with a reload or a closed tab.
    The box opens before the server says what was left in it, so every letter is in it; when another
    text was left there, both show. After it closes, typing goes on where the cursor was.
  - **While it is saved** the box shows it, not to be changed, and closes once it is there; Esc closes it
    before, and it goes on. With "Keep it open" it leaves the box at once, so that the next thought can
    be typed. Until toft has said that it is captured, what was sent is a draft of its own; they go one
    after the other. One that got no answer is sent again by the same word (`once`) and is there once.
    One that is refused comes back into the box, or stands below it while something else is typed.
    After Ctrl+Enter a second one does nothing to the page under the box until the keys were let go and
    half a second has passed.
  - **The kind follows the text until one is picked:** an address alone is a link, a picture or a file
    that is pasted is a file, all else a note. The box says what it took it for, and one key takes
    that back. A picture that was pasted is named after its time (`2026-12-26 14.32.png`). One file at
    a time, up to the Library's own limit; one that the Library has already is not kept twice, and the
    notice says so.
  - **Over a run, a table, a query, a document, a design or a file** it is about that: "About: this run",
    ticked; Alt+B takes it off. What was begun over another page stays about that one, by its name.
    "Make a task" on these pages opens the same box, and says what to look at when the run failed; a
    design and a file have it under **More**, without the key.
  - An archived tenant has no box; a notice says why. At Global it is Personal's, and says so. "Keep
    it open for the next one" (Alt+K) holds while the page is open.
- **The window** *(calls, ticket 140)*, `toft capture --window`:
  - **What draws it.** Two ways were built and measured, from the start of the process to the first letter
    in the box: (A, chosen) Tk, which comes with Python, in about half a second; (B) a page of the console
    in a browser window of its own, in 5 to 8 seconds, or half a second where a console and that browser
    run already. B has one look with the console. But it needs a console, which the window must not, and
    what may start a page would be one more way into the console. The price of A is that what the box says
    of a kind, a day and a refusal is written twice; one table of cases holds both to the same words
    (`console/tests/capture.json`).
  - **It shows first.** toft's operations take a second or two to read, so they are read behind it, on a
    thread, while one types. It saves by `inbox.capture` and writes the drafts of `artifacts` as a page of
    the console does. So the console lists what a window left, and the window what an earlier one did.
  - **The level last worked in** is `TOFT_HOME/worked.json`. A level is worked in when its owner does
    something there: opens a page of it, changes something in it, or comes back to its tab or window. The
    page knows that and says so (`POST /api/worked`, with the time, so the latest wins). What a page asks by
    itself says nothing, and the server guesses nothing from silence. Of two windows side by side it is the
    one that was clicked last. A command that is typed in a terminal notes it too, `toft.init()` in a
    notebook, and a capture in the window; a script notes none, nor does a command in a console that nobody
    sees, as Task Scheduler starts one. One that a program runs in the terminal that its owner looks at can't
    be told from a typed one. A note that can't be written is tried again for a second, and by the next act.
    It is a help and no record: with none it is the only tenant, else Personal. What is typed goes to the
    level that shows, and a level that changes elsewhere never changes the one of an open window.
  - **One window for each `TOFT_HOME`.** A second press wakes the first and ends. The window that is woken
    empty begins in the level last worked in, as a new one would, or in the one that the second start names
    (`--tenant`). While something is typed its level stays: the window says which one was asked for, with
    the key that takes the text there.
  - **The draft comes first.** A text is a draft before it is captured, and again before its capture is
    undone; that draft names the run that it undoes. So a window that is ended at any moment leaves a
    capture or a draft, and the next window makes good what was begun. The window and the console capture
    one draft by the same word (`once`), so a thought that both capture is there once. Ctrl+Z while a
    capture is on its way is about that one, and waits for it; it is never about one that no longer shows.
  - **What can't be kept is said before it closes:** a picture or a file, a line that looks like a
    password, and a draft that could not be written. The window asks the rule for passwords itself, as the
    draft may not be written yet. The second Esc lets it go.
  - **A file that an undo put into the library's trash comes back** when it is captured again, here and in
    the console: it is what its owner asks for. One that can't come back (another has its title) stays there,
    and the capture says so.
  - **What goes wrong before it shows** is said in the system's box when the shortcut started it, as there is
    no terminal: also a toft that can't be read, and a `TOFT_HOME` that is not there.
  - **The shortcut** is a file in the Start menu. Windows itself listens for its key, so nothing of toft's
    runs until it is pressed. toft refuses a key that another shortcut has, in the Start menus and on the
    desktops, and takes away only the one of its own `TOFT_HOME`. A program of toft's that listens for a key was refused: it would run all day.
  - **Left out:** files dropped on the window (Tk has no way for it, and one of toft's own could crash the
    window with a thought in it), a dark look (the console's switch is about its pages, and the window is light
    whatever it says *(ticket 132)*), and a picture or a file pasted on Linux and macOS.
- **Sorting** *(calls, ticket 59)*:
  - **A suggestion** is made by rules, on this computer, from the kind and the first line; the
    plugin's README lists them. The row says what and why. An initiative that the line names whole is
    suggested with it. A row with none says "No suggestion", and nothing is filed by one that was not
    pressed for. "Sort all by their suggestions" takes the first 100.
  - **A note that is filed as a task** is a new task, with an id of its own. Its title is read as a
    task's line is, and a day in it as it was meant on the day of the capture; its text, tags and the
    links the owner made go along, and the note goes to the trash.
  - **The card fills in the title, the day and the tags** of the one that is sorted, with what the
    capture says; what its reader changes there is filed as it is said, and the rest is read as ever.
    The day is a task's, so it shows once the kind is task. A task and a file have only their tags
    there: their own pages change the rest. Of several at once none of the three can be said.
  - **Picking is all there is:** an initiative or a link that is picked in its field is filed with it.
    A name that is typed while none is picked is said, and nothing is filed before that.
  - **One change, one Undo,** also for a hundred. What can't be filed as was asked is left in the
    Inbox and told, and the others go through; a call of one alone is refused. `dry_run` says the same
    of each. Undo is there for an hour and gives links, tags
    and the mark back. It is all or nothing: every step is asked for before the first is taken back,
    and one that can't be refuses it whole (`CHANGED_SINCE`). When another program gets in between all
    the same, `UNDONE_IN_PART` says how many are back, and the same Undo takes back the rest.
  - **Deleting asks nothing:** Undo is there for an hour, and the trash for 30 days. A task has no
    trash, so it is dropped.
  - **The same mark everywhere.** A thing's own page, Tasks and Artifacts say "unsorted", and its page
    files it as it is, with one press. An initiative that it gets there files it too. A link, a kind
    or a tag does not: a capture has some from its first moment, so they say nothing about whether its
    owner is done with it.
  - **Reading records nothing,** and the menu has no count: an Inbox is no debt. Personal's captures
    don't stand in a tenant's Inbox, and Global shows how many each level has and none of their text.
- **A line for the log** *(calls, ticket 59)*, `docs.daily_line`: the day and the time are of one
  moment of this computer's clock, so a line at midnight has the day its time is of. Today's log is
  made when there is none. A log whose Log section was renamed or taken out gets a new one at its end.
  Whoever types in the log meanwhile goes on, as with carried lines, and Undo takes out that line
  alone, or says that it was changed since. Two lines of one minute stand in the order they came.
- **Today:** today's schedule, tasks due or carried over, today's daily log, running
  jobs and recent failures. Beside them stand what waits in the Inbox, the pipelines whose inputs are
  newer, and the last backup once it is over seven days old. `toft today` prints the same. Settled
  when Today was built *(calls, ticket 60)*:
  - **The day never looks clear when it isn't.** Each part is read by itself. One that is slow says that
    it is asked for, and one that can't be read says why in its place; the other parts stand. "Nothing is
    due" is said only when that was the answer, and all of it: of a part of which something could not be
    read, such as Personal's tasks, the page and the terminal say that there may be more, and the command
    ends with code 5. What a part said before a failure stays, with the time it
    was so, and is in no count. So does what is older than two of its polls, as on a page that comes back
    from the background, until the new answer is there; one that comes at once needs no such word. The
    line under the title names the tasks, failures or jobs that are not known, or not all. A list that is
    cut says how many there are and where the rest is.
  - **`day` is a plugin of its own,** as what it shows is six other modules'. It asks them by child
    dispatch and imports none. `day.show` reads and leaves no run; a terminal asks for all parts in
    one call, the console for each by itself. A part of a plugin that is not there is named as that.
  - **Today is this computer's day,** one for all parts, also when midnight falls into the call. A page
    that is open at midnight asks every part again once one of them has the new day.
  - **Looking makes nothing.** Today's log is made when its reader opens it, from its template and with
    the offer of what was left. The text of the log is edited on its own page alone, so no text has two
    editors; Today adds a line to it and ticks its plan.
  - **A task that waits** stands here and in Next from the day it was given, as "Chase: the DBA team". The
    line under the title counts those to chase beside the late.
    The card of what waits is sorted by that day.
  - **A tick in the plan** marks the task that the line links to done, in one change with one Undo: both,
    or neither. What the Undo needs is kept first: when it can't be, nothing is ticked. When the task
    can't be closed and somebody wrote in the line meanwhile, the line stays ticked and that is told. It
    closes no other task than the one that the page showed: the page sends the line as it was and the
    task's id, and a line or a link that changed meanwhile ticks nothing and says so. A line that links to
    two tasks, or to one of Personal's, is ticked alone, and says so. One whose task's state is not known
    can't be ticked here. A line that is ticked already is taken back by its Undo, or in the log. Ticks
    that are pressed one after the other are made so: none is dropped, and a row says that it is on its
    way. After one, the next line has the focus, as the next task has it.
  - **A title that several tasks have** *(decision, 2026-12-26)*. Everywhere else a link leads to the one
    made first. A line of the plan is about what is to do, on Today and in `toft today`: the one that is
    open; when several are, the line is ticked alone and says how many are called so; when none is, the
    one that was done last. But one that was done on the log's day is what the line was about once the
    line is ticked, or when what is left is for a later day. What the line shows, where its link leads
    and what a tick closes are always the same task.
  - **A task that repeats** goes to its next day, as anywhere, and its line in the plan stays ticked and
    shows as done. The line of the next day is about the next one.
  - **Failures** are those of the last three days, always: also one that was run again well since, which
    says so. After a longer time away they go back to the visit before it, and the card says of which day that
    was. Those older ones stay until "Seen", which means the ones that stood there as it was pressed. When
    there are none, the next visit ends the time away. A visit is the
    page being opened, come back to or used: never a page that was left open, a poll or `toft today`.
    When that was and what was seen is in the level's `day` catalog, in no run, and goes with a backup;
    a level that lost it shows too much, never too little. Those from a time away show beside the last 50,
    however many are newer: nobody could say "Seen" to them else. What Today itself refused, such as a tick of
    a line that changed, was told as it was pressed, so it is none.
  - **A task about a pipeline or a preset** shows how that ran last, and Run opens its form. When the run
    ended well, its notice asks whether the task is done, also after the page was left. Nothing is
    ticked by that alone. It goes by what is then: a task that was closed meanwhile is not asked about,
    the plan is read anew as the answer is yes, and when that is refused the notice says why and asks again.
  - **One part waits for no other.** Each is answered beside the level's session, by a reader of its own
    (8 ms more), so a catalog that is locked is waited for by the parts that read it alone. What could not
    be read, or not all of it, is asked for again after 15 seconds.
  - **How often it asks:** running jobs every 10 seconds, and every 5 while one runs; the schedule, tasks,
    log and failures every 30; the Inbox every minute; the pipelines every 5 and the backup every 10
    minutes, so those two may be that old. Nothing is asked while nobody looks at the page.
  - **The weekly review that waits** has a card with how many entries of it are left, until it is finished
    *(calls, ticket 66)*. From Monday that is last week's, unless the level held nothing then; this week's
    waits from Friday, or as soon as notes are typed for it. One waits at a time, the earlier one first, and
    finishing this week's ends both: all that is open was decided then. An archived level has none.
  - **The console opens on Today.** An address that is typed, a reload and Back stay as they are. Global
    has how many of each every level has, its own tasks alone, and none of their text.
- **Weekly review:** what got done, what is still open, what was written and what failed.
  It can be marked finished only once every open item is planned or dropped *(owner)*. `toft day week`
  prints the same, and `toft day week-finish` finishes it. Settled when it was built *(calls, ticket 66)*:
  - **It is in the `day` plugin,** and reads as Today does: each part by itself, one that can't be read
    says why, and looking leaves no run. A week is Monday to Sunday by this computer's days, with its ISO
    number, and a level reviews its own things alone. This week shows first, and any earlier one opens.
  - **What is still open is as things are now,** whichever week shows: to plan last week and this one is
    the same work. Every one of them has a row, with nothing cut. A tick, a day for several and a drop are
    changes of the tasks themselves, each one run with one Undo; a task that changed since its row was
    drawn is left as it is, and that is told. A task is dropped with its subtasks that are still to do.
    An archived task is put away: an open one is not to decide, and one that was done is told under Done.
    A task that only a time block plans stands under Planned with the day of the next one. When the
    schedule can't say, no task is called planned by it: those are to decide, with a warning that says
    why, and the refusal of a finish says it too. toft without the schedule has its review.
    A day for several is for those that are ticked, and a press meant for them never takes others once the
    ticks went. All of them is a button of its own, which asks first and says how many that is.
  - **The server says whether all is decided,** as the week is finished, and never the page. A part that
    can't be read refuses it, and so does one of which something was left out, such as a task of which a half is
    lost, its title or all but that: nobody knows that it is planned, and one that got done would be missing
    from the review for good. What is left and its number are of one moment, so no change in another window
    takes one away from it.
    The page says "all decided" only when that was the answer now, and all of it.
  - **Any week up to this one can be finished,** also before it is over, and once. What came after that is
    on the page and not in the document. The page says so when the week before is not finished.
  - **The notes** are a draft of the finish, by its week, kept from the first letter. They stand first in
    the document, and what the week held after them, as text: it reads the same in a year, whatever its
    tasks and documents are called by then.
  - **Its document is of kind `review`,** with a template on screen 14 as every kind has. A level's own one
    decides what a review has: its sections stay in their order with what is written under them, and each
    list goes under the section of its name (Done, Dropped, Planned, Written, Failed). A list whose section
    was taken out is left out, and the save of the template says so. Notes are never left out: without
    their section they stand last. Like a daily log it is of a time that is over: no capture is filed as
    one, and the Review queue asks about its open questions and never whether it is still right.
  - **That a week was finished is one row of its own** in the level's `day` catalog, with times and ids and
    no word of what was in it. So it stays finished when its document is in the trash, deleted for good or
    restored, and the page says which. Undo, within the hour, takes back both, and has the notes typed
    again; it does neither once somebody wrote in the document.
  - **A finish that is refused leaves nothing, and what a killed one left is known by run history,** not by
    its title and text: a review that the owner brought back for its notes, or promoted, looks the same. The
    next finish of that week moves it to the trash and says so, when all that ever changed it are finishes
    that ended without success, and when the new review has its notes. In doubt it stays.

## Catalogs *(owner)*

Each catalog answers one question.

- **Tools: what can I run?** Every operation and every kit, each with a run form built from
  its typed params, and saved presets (see "Runs"). A kit gets its form once the toolkit plugin
  gives it its interface; until then the screen shows how to run it by hand.
- **Lakes: what data do I hold?** As built (see "Dataset").
- **Queries:** saved queries with revisions (see "query").
- **Knowledge base, library and designs:** see above.
- **Runs: what actually happened?** As built, plus logs, cancel, re-run and presets (see
  "Runs").
- **Sources: what do the systems I connect to contain? *(later phase)*** Schemas, tables,
  columns and DDL are collected into stored snapshots, and the owner can see what changed
  between snapshots. The owner's notes are kept apart from the collected facts, so a refresh
  never overwrites them. Until then the names of tables and columns alone are kept, for an editor, by the db
  plugin *(ticket 126)*: Sources take their place, see "db (`toft-db`)".
- **Dictionaries: what does this value or term mean? *(later phase)*** `lookups` grows into
  named collections with typed columns (type mappings, error codes, a business glossary),
  shown on one table screen.

## Quality of life

Every operation meets the QoL baseline of `AGENTS.md`: errors say how to fix them (`hint`,
close-name suggestions), optional things have defaults, missing params are prompted for in a
terminal, `--json` everywhere, shell completion, `@last` / `@last-run`, notebook niceties
(`_repr_html_`, `to_arrow()`, real signatures), `dry_run=True` for multi-item changes, and
`toft doctor`. Reviews flag missing QoL as a finding. Where this design spells it out:
- runtimes: progress lines, completion, `@last`, `explain`, and fix lines quoted to paste
  into the usual shells ("Choosing a runtime", "Settled when it was built (Task 15a)",
  "(Task 16a)", "(Task 16b)");
- data: the cursor prompt in the CLI, the `to_name` prompt and the big-copy prompt ("The
  fetch verbs work like a DB-API cursor", "Writing files (`FileTarget`)", "Files from outside
  toft");
- projects: "Project QoL";
- sessions: `toft.init()` with no arguments in a notebook, `toft.current()`, resume after a
  restart ("Sessions");
- the console: "Console QoL" and the editor's features ("The editor"). The console's forms
  give the same defaults, prompts and hints as the CLI.

**A command that deletes for good asks first *(owner, 2026-12-28, ticket 99)*.** A person who types one at a
terminal sees what would go (its dry run's answer: each such operation has one), then what is lost (the
operation's `asks_first`), then `Delete for good? [y/N]`. Only `y` or `yes` is a yes: anything else, an empty
line and the end of the input are `NOT_CONFIRMED` (exit 4), and nothing ran but the dry run. When the dry
run is refused, that is the answer, and when it finds nothing to delete, nobody is asked. What goes is what
was shown: after the yes the dry run is made once more, and when something else would go by then (a backup was
made while the question stood there), the person is shown that and asked again. So it says which things, by the
names a person knows them by, not how many; of a long list the first 20 and how many more.
- *Which.* The operation says it (`deletes_for_good`), so the command line has no list: `storage.gc`,
  `docs.gc`, `runs.gc`, `runtimes.gc`, `runtimes.remove` (its files go to the trash, but which plugins
  and packages it had goes with its record), `backup.prune`, `backup.delete`, `lookups.remove`, `vault.archive`,
  `artifacts.views` for `delete`, and `backup.take_secret` when it is given a profile that has another secret
  now, which it replaces. Else it replaces none, and a question about nothing teaches a person to answer `y`
  unread. Not what goes to the trash or is kept, what is made again, what only stops, an edit, what
  another program does in its own words (`storage.git`), nor a value that says so itself
  (`--if-exists overwrite`, a doctor's `--repair`, `toft query draft ID --discard`). A test puts each operation that has an `asks_first` in one of these groups.
- *Who.* Whoever has the terminal: that person, and a script that they start in it (`run.bat`, `run.sh`), a
  CI step or a `tmux` with a terminal of its own. toft can't tell those from the person, so they say
  `--confirm`. Never Python, a notebook, a pipe, a job, a child call or the console, which asks
  by itself. For all of them nothing changed: no refusal, no other exit code. `runs.rerun` and a preset
  ask as they did, once.
- *A console that nobody sees* is no terminal: Task Scheduler gives a command one, and a question there
  would wait for ever. winpty's is hidden too and is somebody's: Git Bash's window (mintty) and JetBrains'
  terminals run a console program in it, and say their names. In mintty without winpty a program has pipes
  alone, so there nobody is asked. That holds for all that toft asks. `runs.rerun` and `storage.approve_secrets` refuse
  there (`CONFIRM_REQUIRED`), a missing param is refused, and a large `copy-in` goes on, each as from a
  pipe.
- *`--confirm`* says yes beforehand. It is the command line's own, no param: in the help and on Tab of these
  commands alone. What toft itself tells a person to type leaves it out, so that it asks.
- *Why not before.* The console asked and a terminal didn't, since a command is typed out where a button is
  one press. But the net for a slip is the trash, an Undo or an older version, and what these delete has
  none of the three.

**A command that toft names works as it stands *(ticket 99)*.** An operation writes its hint without
knowing which level was typed: `toft lookups doctor --repair`. After `toft --tenant personal doctor` that
mended the employer's lookups, found nothing there and exited 0; with two tenants it was `TENANT_REQUIRED`. So
where the command line prints an answer, or gives it as `--json`, each command in a hint, a doctor's `fix`, a
way back (`restore`) and a note gets the `--tenant` that was typed. toft knows a command by its own list of
operations, not by the word toft. One that names its level stays as it is, as do those that take none
(`toft tenant ...`, `--help`) and what the person wrote (`Handler.persons_words`: a table's note). Without
a `--tenant` nothing is added: the same command takes the same level again. The console and a notebook have
the hint as it was written: a page says its level beside it, and a session is of one.

**A refusal in a cell is short *(ticket 99)*.** A notebook shows the person's own lines down to the call,
the message and the hint. It showed five of toft's functions between them, forty lines in which the two
that matter stood last. The error keeps its whole traceback: `%xmode Verbose`, `%debug` and a script have
it, and a bug (`INTERNAL`) always shows it. toft sets no handler: IPython asks the error itself, so an
error of another kind looks as ever, and a handler that somebody set, earlier or later, stays theirs.

**A fetched table shows its rows in a cell *(ticket 99)*,** where pyarrow would show its schema and its
columns as text: the first 50 rows, each cell cut at 200 characters, as all of it stays in the notebook's file.
A value that Python has no type for (a moment to the nanosecond, 9999-12-31 in +07:00, a zone nobody knows, a
text that is not UTF-8) is the text that Arrow has for it, there, in the terminal, in `--json` and in the
console's grid (`toft.core.arrow.values`): one such value takes no other from sight. `to_arrow()` and a file
have it as it is.

A filter by a tag that nothing has (`--tag`) finds nothing and doesn't warn *(ticket 99)*: history keeps
no tag, so toft can't tell a mistyped one from one whose last holder is gone. For artifacts Tab offers
those there are.
A filter of `runs list` and `runs counts` by an operation, a module, an environment or a runtime does
warn when it finds nothing and no run has the name (`FILTER_FINDS_NOTHING`, with the closest one):
history keeps these, and an empty list reads as if nothing ever ran.

## Doctor

`toft doctor` runs the doctors and lists each finding with the command that fixes it. It
exits 5 when it finds anything. What a doctor only mentions, as there is nothing to do or it is no
fault, is a note in its report: it is shown with its command, here and in the console, and counts as no
finding. The console's Doctor screen shows the same findings: both gather
them with one function (`cli/doctor.examine`). *(Ticket 49:)* there it runs when the owner asks, never
at a poll, in workers beside the page. A doctor that is not done in 15 s shows as running with its
time, and the others go on without it.
- **`storage.doctor`:** temp scopes that could not be removed, each with the fix for its
  problem (see "Temp scopes"); what no row owns that the sweep could not remove
  (`TEMP_LEFTOVER`); a sweep that ran out of time (`TEMP_BACKLOG`); a folder of `temp/`
  that is a link leading elsewhere
  (`TEMP_LINKED`: remove the link, which it names); lakes whose `lake.toml` is missing or out
  of step with the scope (`LAKE_TOML_DRIFT`; `storage mark SCOPE --alias ALIAS` rewrites it),
  or leads out of the lake through a link (`LAKE_TOML_LINKED`: remove the link, then
  rewrite it).
- **`backup.doctor`:** a folder for backups that is no place for them or is not there, a restore whose
  secrets are not all back, what a cut-short backup left, a level that no whole backup of the last seven
  days would bring back (`BACKUP_OLD`), and backups on the disk that the level itself is on
  (`BACKUP_SAME_DISK`) (see "Backup").
- **`runs.doctor`** *(ticket 99)*: what is out of step in a level's run history. It takes 0.3 to 1 s
  over 100,000 runs, by how many artifacts they changed.
  - `RUNS_INTERRUPTED`: runs whose process is gone and that nobody will end: a command that was killed
    has no session that is finished later. `--repair` ends them as `sessions.finish` would, and what keeps
    how its runs end is told. A run ends when the last one that it made did, or else as it began, not
    now: Today would show it as new, and `runs.gc` would keep it for another 90 days. A run of an open
    session is no finding, nor one of a job whose end is still to be told: a session ends those.
  - `RUNS_LOG_ORPHANED`: logs without a run. The other way round is no finding *(call)*: a run whose log is
    gone was pruned, by a shorter `keep_log_days` maybe, `runs.log` says so, and nothing could mend it.
  - `RUNS_INDEX_STALE`: `touched`, which stands for an index of which run changed what, is not what the
    runs say. Run history has no search index, so `SEARCH_INDEX_STALE` is not among its codes. `runs.gc`
    looks first and refuses, as this index says which runs are the last ones.
  - `RUNS_HISTORY_LARGE`: more than 256 MB, with the clean-up that would take something.
  - A run that goes on for more than a day is a note *(call)*: debox counted it, and a doctor that ends
    with exit code 5 for each long job is not looked at any more.
- **`pipeline.doctor`** *(ticket 99)*: the active pipelines of the level whose latest revision can't run
  any more (`PIPELINE_CANT_RUN`), one finding for each, with the run's own words and hint for the first
  thing in its way, and how many more there are. It plans each run as `pipeline.run` would and runs
  none, through the hidden `runtimes.refusals`, which tells what would refuse a call.
  *(call)* The other way was a list of its own of what a step names. It would have to learn each new
  kind of step, and could say something else than the run does.

  | what is gone | seen when it is opened | seen by the doctor |
  |---|---|---|
  | an op, a function, a param of a step; a revision of a later toft | yes | yes |
  | a field that only a later toft knows (`PIPELINE_FIELDS_IGNORED`) | yes | yes |
  | a table, a lake, a scope, a saved query, a lookup, a vault profile | no | yes |
  | the runtime that its document names, or a plugin that a step needs | no | yes |
  | rows that are too strict for the lake they go to | no | yes |
  | a file that is not there | no | no: it may come each day |
  | a table or a column in a database, a server, a wrong password, rows that a check refuses | no | no: only a run asks |

  A pipeline refers to no preset, so none can be gone. It takes 130 ms for each pipeline of five steps
  (50 of them: 6.5 s, the middle of 5 looks, at worst 6.9), and its questions are child runs in
  history, some seven for each pipeline, as those of a run are.
- **`runtimes.doctor`:** each runtime's first problem (half-removed, expired, unused, broken,
  stale, unpinned packages) and the store's size (see "Settled when it was built (Task 16b)").
- **Projects** whose template is missing parts, with the `project_update` command.
- **Main:** packages that differ from what toft installed, and a missing VS Code `code`
  command (only a note: every project operation but `storage.open` works without it).
- **Sessions:** expired sessions, which Doctor finishes (see "Sessions").

Modules that keep records also have their own doctor operation: `artifacts.doctor` (broken
links, and missing registrations, which it re-registers), `dataset.doctor` (what is in a
lake's folder besides tables, catalog and artifact drift, `CONTRACT_ORPHAN`), `docs.doctor` (a
document without its text or its artifact, `mentions` links out of step with the text, a rename
stopped halfway, a damaged search index, library files without their file and files that no library
file has), `work.doctor` (what a
kill left of a new or repeated task, a task without its artifact, a value no task can have) and
`toolkit.doctor`.
`toft doctor` finds a module's doctor by its name, `<module>.doctor`, and runs each with no
params, so every doctor it runs stays in main and offline. Registering refuses a doctor it
could not run so: not S0, not in main, hidden or child-only, or a param with no default
(`DOCTOR_INVALID`). A doctor only reads unless a param asks it to fix (`--repair`, with
`dry_run`), and `toft doctor` passes none; `sessions.doctor` alone writes without being
asked: it finishes each expired session whose process is gone (`--dry-run` only lists them). So `dataset.doctor` opens a Delta table only with
`deep=True`, in a runtime (see "Settled when it
was built (Task 21b)").

## Tests

- **Layout.** `tests/unit/<module>/` mirrors `src/toft/<module>/`, and `tests/unit/core/`
  covers the core packages. Integration tests live in `tests/integration/`, marked
  `integration` plus the engine marker. A plugin's tests live in `plugins/<name>/tests/`. The
  end-to-end tests live in `tests/e2e/`, marked `e2e`.
- **The db plugin's integration tests** run on a real Oracle and PostgreSQL in a workflow of their
  own (`.github/workflows/databases.yml`), when the plugin or what it stands on changes, or by hand.
  A test that finds no server skips itself, and the workflow fails on one that did. It is no required
  check: its path filter would leave the check pending on every other change.
- **The tests of projects and runtimes with the real uv** and the package index
  (`tests/integration/`, marked `uv`) run the same way in `.github/workflows/uv.yml`, when `storage`,
  `runtimes` or what they stand on changes. It is no required check either: an index that is away for
  a minute would hold up every merge.
- **Unit tests need no network, no database and no driver:** they inject fake adapters or fake
  drivers and use a temporary `TOFT_HOME` (the root `conftest.py` gives every test one).
- **Plugins.** A plugin's unit tests run in-process through an **inline executor**: the same
  planner, ticket, stand-ins and effects, with no process and no uv *(call)*. Tests exercise
  the ticket path, and still use fake drivers, no network and a temporary `TOFT_HOME`. The
  inline executor names no runtime in a report (see "Settled when it was built (Task 15b)").
- **One end-to-end test** builds a real runtime with uv, offline, from a test plugin with no
  outside dependencies. It runs a call, and checks the result, the run history, the effects
  and that no `TOFT_*` variable reached the worker. It runs in CI (see "Settled when it was
  built (Task 16b)").
- **Failure paths:**
  - a child call not in the ticket gives `NOT_GRANTED`;
  - a second envelope for a ticket is refused;
  - a crashed worker gives `RUNTIME_CRASHED`;
  - a conflict creates an `auto-*` runtime;
  - offline gives `PACKAGES_UNAVAILABLE`;
  - a project refuses environment operations, and a runtime refuses project operations;
  - a cursor's next-batch request can't reach anything the ticket didn't grant;
  - an idle cursor closes, and its effects are applied;
  - a session's sweep discards a gone session's temp scopes, and leaves an open session's
    alone;
  - no secret appears in output, errors, run history, the envelope or any file in the temp
    scope.
- **Projects.**
  - A new project's `lint`, `format --check` and `test` pass straight away (an integration
    test that needs uv and the index, marked as such). Unit tests check the generated files.
  - `project_update` adds what is missing, keeps everything that is there, and writes nothing
    with `--dry-run`.
  - `storage.git` refuses an option as the first argument, and runs with hooks off.
  - Every Makefile operation refuses a scope that is not a project (`NOT_A_PROJECT`), a
    runtime included.
- **Sessions.** A notebook session resumes after a restart with the same tenant and
  environment, applies a running job's result once, and clears the old temp scopes only
  after its jobs end; a tenant switch after the first call is refused; an expired session
  is finished by the next `toft.init()`.
- **Scoped paths.** Every path param refuses `..`, a drive, a root, a link that leads out
  and another tenant's folder; the architecture checker fails on a raw path in a handler.
- **The project template.** A new project's package imports in its tests, its VS Code
  settings point at its venv, `storage.uv` refuses the commands that reach beyond the
  project, and no secret is written into a project's files.
- **The console.** Every request needs the start token and passes the Host and Origin
  validation; every action is a dispatch (tests drive the server with a fake session); no
  response holds a secret; copy without showing never returns the value.
- **Promote.** The scan finds each kind of finding; nothing is copied while one is open;
  the copy holds no tenant name, id or link: a test looks for them in personal's catalogs, files
  and run history. A planted credential is in no result, run or log.
- **`scripts/affected_tests.py`** reads the change from the branch's base (the same reading
  as CI's `.github/scripts/ci_changes.py`, untracked files included):
  - a file in `src/toft/<module>/` or `tests/unit/<module>/` selects that module's test
    folder;
  - `plugins/<name>/...` selects `plugins/<name>/tests`, and the tests that import every
    plugin (`tests/unit/test_modules.py`, `test_light_main.py`, `test_plugin_readmes.py`);
  - a file in `core`, `dispatch` or `contracts` (the core packages) selects every unit test
    and every plugin's tests;
  - a `runtimes` or `storage` change also selects the end-to-end test;
  - docs only (Markdown) selects none.
- **`scripts/architecture.py`** also walks `plugins/<name>/src/toft_<name>/` and finds the
  plugin rules' violations (see "Import boundary").
- **CI runs the full suite on every PR**, the end-to-end job included; a change to the
  toolkit alone skips the main CI's steps (the toolkit's workflow tests it). What CI runs
  is not run again locally *(owner, 2026-12-25)*: there, the tests of the code being changed, and
  what CI can't do (a real browser, races, large data). `pytest -m e2e` runs on its own.

## Settled while writing the tickets *(owner, 2026-12-17)*

Writing the tickets raised these questions; the owner accepted each answer.

- **Trash and artifacts.** Trashing a document (or any artifact's item) archives its artifact, as a
  trashed scope's is (`because` it is `gone`): it is hidden, its title is free, its links stay, and
  restoring brings it back. The date it was trashed is in the `docs` catalog. When the 30 days end,
  `docs.gc` deletes the document, its words in the search index and its artifact; its outgoing links
  go with it. An incoming `mentions` link that `docs` wrote goes too, as its text names nothing any
  more, and any other becomes a broken link *(ticket 52)*. `docs.doctor` only says how many wait for
  it, as a doctor changes nothing unasked; the console runs `docs.gc` when it starts, in personal
  and each tenant that is not archived *(ticket 111)*. It looks first, so only a level where
  something is deleted has a run of it, and one that fails is told and stops neither the console nor
  the other levels.
- **`[[name]]` resolution.** A name is looked up among documents first, then among every other
  type. When two artifacts of different types share it, the editor offers both and writes the
  chosen one as `[[type:name]]`. A mention stores the target's id, so renaming the target
  never breaks it. Of several artifacts with the name, an active one comes before one put away,
  and then the one made first, so a link to a task that repeats stays with the one it led to; the
  longest start of the target that is a name is the name, wherever its artifact is, so one with a
  `#`, `|` or `:` in it needs nothing special *(call, ticket 52)*. A name that nothing has writes no
  link, until a document of that name is made. Renaming a document puts its new title in the texts
  (see "Links" in "Knowledge base"); renaming any other artifact changes no text, as its former
  name goes on naming it.
- **Repeat rules** use the iCalendar `RRULE` subset: daily, weekly on given days, monthly on a
  day of the month, yearly, each with an optional end. *(ticket 57)* The parts are `FREQ`,
  `BYDAY`, `BYMONTHDAY` (one day; -1 is the last), `BYMONTH`, `UNTIL` (a day) and `COUNT`; any
  other is refused, `INTERVAL` with why. As iCalendar has it, a day the month has not got is
  passed over (the 31st falls seven times a year, 29 February on leap years), and the first date
  always counts. What a rule leaves open (`FREQ=MONTHLY`) is taken from its first date when it is
  kept, so moving one date by hand never moves those after it. Completing a repeating task creates the
  next one; the done one stays done.
- **Statuses.** An initiative is `active`, `paused`, `done` or `dropped`. A decision record is
  `proposed`, `accepted`, `superseded` or `rejected`.
- **The review queue.** "Open questions" means a document whose "Open questions" section has
  an unticked item. "Not looked at for a while" means neither changed nor said to be still right
  for `DocsConfig.stale_after_days` (90). Opening one records nothing, so it does not count.
- **The weekly review.** An open item is a task not `done` or `dropped`, or an unsorted inbox
  item. It is planned when it has a due date or a schedule entry, or is waiting on a date the
  owner sets; it is dropped by `dropped` (a task) or by deleting it (an inbox item). A day that has
  gone by plans nothing, and one that waits with no day is not planned: nothing would ask for it again
  *(ticket 66)*. The schedule entry is a time block that is about the task and is not over, by the rule of
  "time is set aside" (`schedule.set_aside`): a meeting about it plans nothing. Each finished review is kept
  as a document of kind `review`.
- **Starting a project from a design** is `docs.start_project`, which child-dispatches
  `storage.create`, `artifacts.relink`, `artifacts.set_stage`, `work.create_for` (all the tasks, or
  none) and `storage.context` under one run. Going on and Undo ask `storage.since_made` what the
  owner did in the project since, and `work.undo_for` takes the tasks back, and the project out of
  the initiatives. A project that was
  killed as it was made has files and no scope: they are known by what storage wrote down before
  the first of them, and going on makes them anew, or `storage.clear_begun` takes them away.
  The kind defaults from the template (system, data pipeline, API: `component`; data model:
  `library`; decision record: the owner picks), and the owner can change it.
- **`.ics` import** is read by the `schedule` plugin itself, with no package *(ticket 65; it was to be
  `icalendar`)*: "A calendar file" under "The schedule" says why.
- **Runs** keep debox's `runs.gc` and `runs.doctor`; `gc` also prunes run logs older than
  `keep_log_days`.
- **Use here** is its own ticket (98): copying a personal query, pipeline, preset, template or kit
  into a tenant, linked `derived_from` the original. It is settled under "Copy to use".

## Build order *(owner)*

The plan in `docs/superpowers/plans/` holds the tickets. toft starts with no code, so the
first phase rebuilds what debox built, already in this design's shape: scoped paths, sessions,
the personal level, no scope inside another scope and the new names come with each part, not
as later changes.

**No migrations *(owner)*.** Nothing from a debox home carries over: toft starts with a fresh
`TOFT_HOME`.

1. **Foundation:** the repository and its checks, the core packages, the Dispatcher and
   contracts, tenants with the personal level, sessions, storage with scoped paths, runs with
   their logs, artifacts, the vault, runtimes with tickets and the worker, jobs that outlive
   their kernel, dataset (lake reads and writes in main, ADR 0004), files, the connected
   project template with the storage project operations and `storage.uv`, and the toolkit.
2. **The daily hub:** the console shell (server, security, tenant switcher, Ctrl+K, quick
   capture), the knowledge base (`docs`: documents, kinds, templates, versions, search, links,
   the library, the graph, the editor), the inbox, tasks (`work`) and Today.
3. **Planning:** the design space, initiatives, the schedule (`schedule`, `.ics` import) and
   the weekly review.
4. **The remaining plugins:** db, query, lookups, httpapi, transfer, mail, the toolkit plugin
   with run forms, pipeline and backup, each with its console screen as it lands. Runs get
   re-run and presets.
5. **Safety and global:** promote, the global view and the vault screen with copy without
   showing.
6. **Later phase:** Sources and Dictionaries.

From here on, every module beyond the managing ones is built as a plugin, and each kit's
interface is built, to the shape of "Plugins and processors" and "Toolkit and kits".

## Decided by the owner

The owner's decisions are marked *(owner)* where they apply; the hard-to-reverse ones are ADRs
0001–0005. These were recorded as standalone decisions:
- **Pins: A, the repository's `uv.lock`** (see "Pins"). The alternative, a fresh resolution
  from the index for each runtime, was turned down: its combinations are untested, and clashes
  would show up only at install time.
- **Direct pipeline functions run in the main notebook.** For example `pipeline.trim(table)` or
  `pipeline.map(table, {...})`. They only shape data the notebook already holds, and they need
  only DuckDB, pyarrow and defusedxml, so main adds defusedxml (pure Python). No process start
  per call, and no dispatch.
- **Outside files: copy by default, move only when asked, no links** (see "Files from outside
  toft").
- **The redesign interview (2026-12-13 and 2026-12-14):** levels and promote; sessions with
  tokens; projects in VS Code with a connected template and storage as their Makefile; the
  console and its 34 screens; the knowledge base, design space and work tracking; the
  catalogs; what is not in v1; and the build order. Each is marked *(owner)* in its section.

## How long a start takes *(measured in ticket 99)*

Each program was started seven times after a first one that does not count, on a home with a tenant and
a SQLite table and a CSV file of 1,000 rows each. The middle of the seven, and the worst in brackets,
in milliseconds. The old code is main at 3807b5d0d.

The owner's computer (Windows 11, Ryzen 7 6800H, 16 threads, Defender on), with nothing else running:

| | before | after |
|---|---|---|
| `toft --version` | 3,622 (3,827) | 327 (387) |
| `toft runs list`, which starts no worker | 3,627 (3,803) | not measured again |
| `toft db fetch_all SQL` | 5,763 (5,944) | 4,180 (4,238) |
| `toft files fetch_all SMALL.csv` | 5,812 (5,922) | 4,606 (4,654) |
| in an open session: `db.fetch_all` | 1,975 (2,021) | 1,073 (1,156) |
| in an open session: `files.fetch_all` | 2,059 (2,231) | 1,392 (1,443) |
| in an open session: `runs.list` | 48 (49) | 45 (54) |
| import toft and open a session | 2,941 | 2,566 |
| `toft console` until its first page is read | 3,185 (3,336) | not measured again |

CI's runners, both codes in turns on the same runner, each twice; the second turn is shown:

| | Ubuntu, before | after | Windows, before | after | macOS, before | after |
|---|---|---|---|---|---|---|
| `toft --version` | 1,211 | 55 | 1,991 | 117 | 1,722 | 87 |
| `toft runs list` | 1,227 | 1,236 | 2,023 | 1,912 | 1,476 | 1,372 |
| `toft db fetch_all SQL` | 1,935 | 1,595 | 3,100 | 2,437 | 2,252 | 1,779 |
| `toft files fetch_all SMALL.csv` | 1,964 | 1,759 | 3,304 | 2,786 | 2,235 | 1,969 |
| in an open session: `db.fetch_all` | 650 | 327 | 1,105 | 525 | 700 | 463 |
| in an open session: `files.fetch_all` | 678 | 477 | 1,197 | 827 | 806 | 603 |
| `toft console` until its first page is read | 1,184 | 1,187 | 1,910 | 1,890 | 1,276 | 1,052 |

**What made the difference.** A worker imported all of toft's own modules, which took more than half of
a short call. It now imports those that its ticket names, and `toft --version` imports none. What is
left of a call in an open session on the owner's computer (992 ms with a clock at each step): the worker
from its ticket to its result 737, of which about 100 are Python's own start; choosing and holding the
runtime 41; writing the job down 35; starting the process 31; the call's temp scope 44; the plan 20; the
job's end 14. Of the start of the CLI, 1,235 ms go into importing the plugins, 784 into toft's own modules
and 431 into its core.

**No warm worker pool** *(call)*. A worker that waits with everything imported would save 0.6 to 0.7 s of a
call on the owner's computer, by the steps above; no pool was built to see. That is about two minutes on
a day with 200 such calls. Against that:
- each waiting worker holds 32 MB of memory, and 42 to 47 MB with pyarrow and a driver's plugin in it,
  and there would be one or more for each runtime;
- a worker runs one ticket and ends. That is why no call finds what another one left: a changed
  setting of a library, an open connection, a password in memory. A pool would have to give that up, or
  start as many processes as now, only earlier;
- a runtime that is changed, reset or removed while a worker waits in it is a new case for each lock
  that keeps a runtime from changing under a call;
- a waiting worker is left over when its kernel is killed, and somebody has to end it.

What could still be had without one: importing the CLI's plugins only when a command names them, which
would save up to 1.2 s of each command in a terminal and nothing of a session's calls. It needs each
plugin's list of operations without its import, and was left.

## How long many small files take *(measured in ticket 99)*

A download of files of 500 bytes over SFTP, from a server on the same computer (the owner's, Windows 11),
into a scope. In milliseconds for each file, the middle of three with the worst in brackets, old and new
in turns:

| 1,000 files | before | after |
|---|---|---|
| the whole call | 57.3 (57.4) | 22.7 (23.7) |
| of it, main writes them into the scope | 39.6 (40.2) | 7.2 (7.5) |

5,000 files took 154 s after, once, with other work on the computer (31 ms a file); at the speed from
before they would take 285 s.

- Before, each file was a run of `storage.write_file` (some 30 ms: its rows in history, the catalog
  opened, the scope and the paths looked for), and what it gave was kept in the sessions catalog (some
  14). Both are now done once for a part of 100 files.
- What is left in main is opening each staged file once for its SHA-256 (some 3 ms on Windows, with
  Defender) and moving it. What is left in the job is the transfer: opening, reading and closing a file
  over SFTP, one after another.
- Parts of 100 *(call)*: a part costs some 40 ms of toft's own, which a hundred files don't feel, and a
  larger one would only make what a killed session has to find again larger. And of 128 MiB together, as
  Ctrl-C waits for a part: reading so much once more for the digests takes some 0.1 s. A file that is
  larger goes alone.
- What could still be had: reading several files from the server at once. It needs several connections,
  which some servers of banks refuse, and was left.

## Left to the builder

All of it is settled but one, the order of the kits.

- Exact `Params` field names beyond those named here. For ported operations, follow the old
  code. **Settled:** as each operation has them. `toft MODULE OPERATION --help` lists them, and tests
  hold each document's examples to them (`tests/unit/test_every_command.py`).
- Error codes beyond those named here, and which old error codes are kept. New ones follow the
  `AGENTS.md` rules. **Settled:** as built. Each has a hint that says what to do, and the
  READMEs explain many of them, not all.
- The CLI help layout, and the pipeline's CLI flag spelling. **Settled:** both are made from the
  params, as for every operation (`src/toft/cli/README.md`).
- Whether facades are generated or thin hand-written wrappers, checked against `Params` by a
  test. **Settled:** they are generated, and a module may put its own around that
  (`src/toft/api/README.md`): dataset, files, pipeline and runs do.
- How much of each module's earlier code and tests is reused as a starting point. **Settled:**
  toft is built.
- Which operations of each plugin run in main, following the rule under "What runs where".
  **Settled:** the table in each plugin's README has a column for it.
- How `dataset.fetch_*(sql=...)` builds its views over many lakes: as on main. **Settled:** so, see
  "SQL" under "Dataset".
- File formats and format options beyond those named. **Settled:** those in
  `plugins/files/README.md`. A file with decimal commas is under "Later".
- The order in which kits get the interface (the most used first). **Still open:** 9 of the 183 have
  it, and the others run on their own only. Each needs its script split into `Config`, `Params` and
  `process`, so the owner says which are worth it (see "Later").
- The pipeline's exact allow-list spelling, as long as it covers the groups in "Expressions";
  the report layout; how DuckDB stretches are fused; and whether `Pipeline` steps and direct
  functions share one implementation (they should). **Settled:** `plugins/pipeline/README.md`
  has the list of functions and the report. Stretches are not fused: each step has a DuckDB of its
  own. Steps and direct functions run the same code.
- The project template's exact sample test and its file name, and the version bounds of its
  dev tools at build time (lower bound and a cap on the next major, as every dependency).
  **Settled:** `src/toft/storage/README.md`, "Projects".
- The `sessions` catalog's layout, how a kernel names its notebook in JupyterLab and VS Code,
  and how a worker runs apart from its kernel's process group on each OS. **Settled:** the READMEs of
  sessions ("The record and its token") and runtimes ("Jobs outlive their kernel").
- How the architecture checker recognises a path that is not a scoped path. **Settled:** by where a
  name got its value, as `scripts/architecture.py` says at its top.
- The `docs` catalog's layout (versions, the FTS5 index), and the idle time that cuts a version.
  **Settled:** `plugins/docs/src/toft_docs/catalog.py`, and 60 seconds (`DocsConfig.version_after_s`).

Decided during the build (these were left to the builder, and are now settled):
- **Whether a warm worker pool is worth it:** no. The numbers and the reasons are under "How long a
  start takes".
- **The names of the hidden count operations behind the global view:** `<module>.tally` (see "The
  global view").
- **Whether to rename `StorageConfig.max_unpack_bytes`:** it is `max_copy_bytes` (see
  "Settled when it was built (Task 22)").
- **The framing on stdin and stdout:** see "The worker: running one ticket", "The channel".
- **How wheels are named and grouped in the store:** see "Runtime scopes and the package
  store" (the wheels keep their own file names; `store.toml` records each one).
- **The lock that keeps a runtime from changing during a call:** see "Settled when it was
  built (Task 15a)": a gate and one use file per holder, built from exclusive OS locks.

## Later

What toft does not do and might, in one list. Nothing here is begun. What was turned down for good
stands under "Non-goals" and "Anti-goals", with the reason.

**The later phase *(owner)*:**
- **Sources**, the catalog of what the systems hold that the owner connects to (see "Catalogs"). Its
  screen, 20, is grey. Until then db keeps the names of a profile's tables and columns.
- **Dictionaries**, which `lookups` grows into (see "Catalogs"). Its screen, 23, is grey.

**Not in v1 *(owner)*,** each as "Non-goals" has it: an automation scheduler, reminders and desktop
notifications; calendar sync; interactive simulators, a freehand drawing board, sets of open tabs;
semantic search and code-server; milestones, timelines and risk registers; sub-workspaces inside a
tenant; a mapping editor and more lineage.

**Found in the sweep of ticket 99, for the owner to say yes or no** (PR 250 has what a person does
today and what each would cost):
- a failed pipeline goes on from the step that failed (2 to 3 days);
- a query over lake tables is saved, and its rows go into a lake table from the console (2 days);
- a CSV file with decimal commas is read as numbers (1 day);
- a plugin that does not load stops its own commands alone (1 day);
- `toft doctor` is faster on a large home (1 day);
- a pipeline's page opens the notebook it was made in (half a day);
- Today leaves out a failure that a later run mended (half a day);
- Tab offers the tags of lookups and of kits (2 hours).

**Kits.** The interface for the 174 that have none yet, so that toft can run them: see "Left to the
builder".

**Smaller wishes:**
- Oracle's synonyms and PostgreSQL's foreign tables among the names as you type ("The names of a
  profile's tables", and "db").
- What a search found in a query's SQL, a task's description or a library file is lit where it opens;
  two documents are compared by toft; and more lists have ticks than the Knowledge home and Artifacts
  *(ticket 138)*.
- A folder that a plugin's job hands to `storage.write_files` has a row for each file in the report, as
  a download has *(ticket 104)*.
- SFTP: a pinned RSA key where the server offers another kind first, and a login of two steps, which is
  `LOGIN_NEEDS_MORE` today *(ticket 75)*.
- A window of its own for the console, with pywebview ("What it is", under "The console").
- Network settings for each tenant ("Runtimes").

**Faster, if it is ever needed:** the CLI imports a plugin only when a command names it ("How long a
start takes"); a download reads several files at once ("How long many small files take"); and each
screen of the console is loaded with its address, as the main file of its page has all of them.

**Further off:** plugins from outside this repository (entry points), and runtimes in Docker (ADR 0001).
