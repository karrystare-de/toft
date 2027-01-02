# toft

toft is a personal, local-first data-engineering workbench: the one place where the owner
develops, runs and keeps track of their work, under managed control instead of in scattered
folders, Python installs and notes.

## Language

### Foundations

**Storage**:
The managed set of folders where everything toft holds lives, and the one way commands are
run in them. Each kind of folder brings the commands it needs most, ready to use.
_Avoid_: filesystem, disk

**Scope**:
One managed folder in storage, of a kind fixed when it is made. It belongs to one module, the
only one that may change what is inside it, and it never sits inside another scope.
_Avoid_: directory, folder (when the managed thing is meant)

**Scoped path**:
A path that names something inside one scope and can never point outside it. Every path toft
works with is one.
_Avoid_: path, file path (when a checked one is meant)

**Catalog**:
A module's own record store: what that module knows about its things.
_Avoid_: database, registry, index

**Search index**:
The full-text index a catalog's search reads: of the artifacts' names, descriptions and tags
in the artifacts catalog, of the lookups' names, descriptions, tags and values in the lookups
catalog, of each saved query's latest SQL in the query catalog, and of each document's last version
in the docs catalog. Each lives inside its
catalog, changes in the same step as each row, and is rebuilt from the rows (the SQL's from its
files) by the module's doctor whenever it is out of step or damaged; it is never a catalog of
its own.
_Avoid_: index (alone), FTS table

**Artifact**:
Anything the owner names and comes back to, such as a lake table, a query, a pipeline, a
runtime, a notebook, a document or a task. It has one identity and one name, kept in one
place, and links to other artifacts.
_Avoid_: asset, item, object, resource

**Link**:
A typed relationship from one artifact to another, such as implements, derived from or
mentions. Types come from one fixed list. Writing `[[name]]` in text makes a mentions link,
which stays when what it names is renamed, and toft adds the links it knows about itself.
_Avoid_: relation, edge, reference (references is one link type)

**Broken link**:
A link in a text that leads nowhere: nothing has its name, what it names is in the trash, or the
section it names is gone. One to something archived is not broken.
_Avoid_: dead link, dangling link

**Unlinked mention**:
A place where a text says a document's title in plain words, without `[[` and `]]`. It is no link
until the owner makes it one.
_Avoid_: implicit link, potential link

**Dispatcher**:
The one gate every action passes through, so that every action has the same interface and is
permitted, recorded and observable.
_Avoid_: router, bus

**Run**:
The record of one call through the Dispatcher: what ran, when, for whom, at which level, with
its params sanitized, how it ended and the artifacts it touched. A child call is a run of its
own under its parent. Runs are link targets, not artifacts. "Call", as a verb, means to
dispatch an operation, and a call is one dispatch; the work a runtime does is still a job.
_Avoid_: execution, invocation, history entry

**Re-run**:
A call made again from its run: the same operation with the params run history kept, and what
history left out given again. It is a new run, which names the first.
_Avoid_: retry, replay, repeat

**Preset**:
A call kept under a name, an operation and its params, to run again as it is or with other
params. It keeps what run history keeps, so no secret and no bound value; of a date word it keeps
the word, and not the day it was.
_Avoid_: template, shortcut, favourite, saved query (a query's own text, with revisions)

**Scratch page**:
The one page of a level for SQL that has no name: it is kept as it is typed, it only reads, and any
of it can be saved as a query.
_Avoid_: scratchpad, console (the console is the web app), worksheet, unsaved query

**Notepad**:
The notes of a level, for what has no place yet or needs none: unsaved ones, and those that were saved
from it. A part of one becomes a document, a task, a query or a capture when the owner says so.
_Avoid_: scratch (that is SQL), inbox

**Unsaved note**:
Words in the Notepad that were given no name: toft keeps them until the owner deletes them, calls them by
their first line, and shows them nowhere in Knowledge. Saved, it is a document and stays in the Notepad.
_Avoid_: draft (what is typed and not saved of a thing that has a place), temporary note

**Quick panel**:
The narrow panel over any page that finds a saved query, a login, a table, a preset or a tool, and lets one copy or
run it without leaving the page.
_Avoid_: search (Ctrl+K, which goes somewhere), sidebar, launcher

**Pinned**, **Recent**:
The pages and things of a level that the owner keeps at the top of its menu, and those opened last.
_Avoid_: favourites, bookmarks, history (of runs)

**Log**:
What a call wrote to stderr, kept with its run: redacted before anything else, then its end
only, and pruned after a month while the run stays.
_Avoid_: output, transcript, trace, daily log (a kind of document)

### Levels

**Personal**:
The owner's own level, above every tenant: what they keep from job to job. Every tenant can
read it; only work at the personal level changes it.
_Avoid_: library, home, profile, workspace

**Tenant**:
One employer's sealed level: its work, data, credentials, documents and tasks. Nothing of one
tenant reaches another tenant.
_Avoid_: workspace, client, org

**Global**:
The view across personal and every tenant, for what is useful to see together, such as
schedules and each tenant's metrics. It shows metadata only, never a tenant's content: of an
entry, when it is and how long.
_Avoid_: dashboard, overview, workspace

**Promote**:
Copying something the owner wrote (code, a query, a pipeline, a document) from a tenant to
personal, after a scan for the employer's details and the owner's confirmation. Data is never
promoted, and the personal copy keeps no trace of the tenant.
_Avoid_: export, share, publish

**Use here**:
Taking a tenant's own copy of something the owner keeps in personal (a query, a pipeline, a preset,
a document), to run or to change it there. The copy says what it was made of, and neither changes the
other after that.
_Avoid_: import, clone, sync, install

**Parcel**:
One file that holds a thing, several things with what they need, or a whole tenant, to be taken in
by another toft or by this one later. It is made *for me* (logins and run history too) or *for
someone else* (without them, and without what is restricted), and can have a password.
_Avoid_: package (Python's), bundle (a kit's), backup (a level's copy that stays here), archive

**Take in**:
To bring what a parcel holds into the level one is in: each thing under the id it has, and all of
them or none. What is there already stays as it is. A whole tenant is attached.
_Avoid_: import, install, restore (a backup, into the level it was made of)

**Detach**:
To write a tenant into a parcel and take it out of this toft, once the parcel was opened again and
found whole.
_Avoid_: remove, archive (an archived tenant stays, read-only), export (leaves the tenant here)

**Attach**:
To take a tenant in from a parcel, under its own name or another.
_Avoid_: import, restore (a backup, into the level it was made of)

**Share**:
To send a parcel to another computer, or to save it as a file for it.
_Avoid_: promote (from a tenant to personal), publish, sync

**Known computer**:
Another computer with toft that the owner added once, as their own or as someone else's.
_Avoid_: peer, device, friend, connection

**PIN**:
Six digits, new every 30 seconds, that let one parcel go to a computer that is not known.
_Avoid_: password (a file's), code, token

**Arrivals**:
Where received parcels wait until the owner has looked at them and accepts or refuses them.
_Avoid_: inbox (for captures), downloads

**Promote word list**:
The words that give one tenant away: the employer's companies, systems, hosts and codes, which
promote looks for. It is a setting of the tenant, and can be read only there; anywhere else toft
says how many words it has.
_Avoid_: blocklist, dictionary, keywords

### Where work runs

**Main**:
The owner's interactive side of toft: the command line, the console and the main notebook,
where tables are explored and processed and from which every job starts. toft fixes what it
has installed; it is not a runtime.
_Avoid_: host, core, main runtime

**Console**:
The web app where the owner works with everything toft holds: documents, tasks, the
schedule, artifacts with their links and metadata, notebooks, and the global view.
_Avoid_: dashboard, UI, portal, frontend

**Runtime**:
A managed place to run work, built from the features and kits picked for it rather than from
libraries installed one by one. It only runs jobs: no notebook runs in it. It holds nothing
worth keeping and can be reset at any time.
_Avoid_: env, environment, venv, container, workspace

**Job**:
One run of work in a runtime. Only toft starts it, with everything it needs given at the
start; once running it cannot ask for more. The temporary space it is given is cleared when it
ends.
_Avoid_: task, ticket, call

**Project**:
A fully isolated development scope, as bare as a fresh machine, for work that no runtime and
plugin cover yet, or for a different kind of development. Nothing in it can reach toft.
Each has a kind, such as library, component, prototype, experiment, benchmark or script. The
owner works on it in VS Code; toft sets it up and records the runs it starts.
_Avoid_: repo, sandbox, workspace, asset

**Notebook**:
Cells the owner runs, in main or in a project, never in a runtime. A main notebook may start
jobs; a project's notebook cannot start jobs or reach toft at all.
_Avoid_: worksheet, script

**Session**:
One notebook's or script's time working with toft: one tenant, an environment, and the jobs
it started. It has a token, so that it can be resumed after a restart, and it expires when
left unused. Ending one finishes what it left: its connections close, its running jobs pass
to the session that resumes it, and its temporary space is cleared. A session never changes
tenant.
_Avoid_: connection, login, kernel

**Context package**:
The read-only copy of a project's linked designs, documents, decisions and open tasks that
toft writes into the project for coding agents, refreshed when the owner asks. Nothing in it
is ever read back.
_Avoid_: docs folder

### Building blocks

**Plugin**:
An installable part of toft that adds operations, such as db, dataset or files.
_Avoid_: extension, add-on

**Feature**:
An optional part of a plugin together with the libraries it needs, such as `db[oracle]`.
Runtimes are built from features and kits.
_Avoid_: extra, package, tool

**Kit**:
A standalone script from the toolkit. toft runs only the kits that fit a flow (a file in and
a file out, or a validation that returns a report); the rest are run by hand.
_Avoid_: tool, utility (when toft's managed kits are meant)

**Pipeline**:
A saved chain of steps (read a source, transform, write) that runs as one recorded action.
It keeps only its definition; what a run needs while it lasts lives in the run's temporary
space.
_Avoid_: DAG, flow, workflow, job

**Variable**:
A value, or a list of values, that a pipeline's expressions and SQL read by its name: `:since`,
`id in :ids`. It is written in the pipeline, given to a run, or cut by a slice, and is never read as SQL.
_Avoid_: parameter, placeholder

**Date word**:
A word that stands for a day in a pipeline, or as the value of a query's bind: `@today`, `@yesterday`,
`@today-7`, `@month`, `@last-month`. All those of a run count from one day, the day of the run, which run history keeps.
With one `@` more (`@@today`) it is that text.
`@last` and `@last-run` are other words: they stand for a name.
_Avoid_: macro, date placeholder, relative date, dynamic date

**Slice**:
A step that cuts a part of the rows and keeps it under a name, beside the chain: a variable when it
cuts one column, or a temporary table. The step after it takes the rows the slice was given.
_Avoid_: subset, extract, selection

**Temporary table**:
What a slice of several columns makes: rows that later steps of the same run read by its name, and
that are gone when the run ends. It is in no lake.
_Avoid_: view, staging table, scratch table

**Handle**:
A step of a pipeline that is being built in Python, held in a Python variable so that later steps
can take its rows.
_Avoid_: node, reference

**Direct function**:
A pipeline step called on an Arrow table the notebook holds, such as
`toft.pipeline.filter(table, "amount > 1")`. It is no operation and leaves no run.
_Avoid_: helper, standalone step

**Check**:
Testing data against rules. Nothing else is called a check.
_Avoid_: validation, test (when data rules are meant)

**Doctor**:
Testing that the owner's setup is healthy: installs, runtimes, catalogs. It never looks at
data.
_Avoid_: check, self-test

### Around the work

**Document**:
A piece of writing kept in toft's central document store and linked to the work it is about,
never left in a project's folder. Each has a kind, such as note, daily log, concept, idea,
design, decision, runbook or meeting notes, which gives it a template and a few fields of its
own. A new document is a note until it is given another kind.
_Avoid_: page, doc file, note (a note is one kind of document)

**Template**:
What a new document of a kind starts from: its sections, its fields and the fill-ins that are written in
when it is made. toft brings one for each kind, and a level can have its own in its place. No document
that is there changes with it.
_Avoid_: layout, boilerplate, form

**Design**:
A document of kind design: the context, goals, options and their trade-offs, the decision,
interfaces and diagrams for something to be built. Its versions are kept, one of them can be
marked as the agreed baseline, and a project can be started from it.
_Avoid_: blueprint, architecture document

**Stage**:
How far an idea, a design or a project has come: captured, researching, designed, building,
validated, reusable, in use or archived. Stages can be skipped or revisited.
_Avoid_: status (a task has a status), maturity, phase

**Library file**:
A file the owner collects, such as a PDF, slides or an image, kept once in the library and
linked to anything it is about. A document can show one inside it.
_Avoid_: attachment, upload, asset

**Diagram**:
A drawing made in toft, kept with its versions and linked like a document, which shows as a picture where
it is mentioned and opens in its editor.
_Avoid_: drawing, chart, image (a library file), whiteboard

**Initiative**:
A piece of work with a goal, such as a migration or a report series. It has a status, dates
and a level, and its tasks, documents, designs, projects, tables and runs link to it.
_Avoid_: project (the development scope), epic, programme

**Task**:
A piece of work to do, with a status and an optional due date, linked to what it is about.
_Avoid_: todo, issue, ticket, job (a job is a run in a runtime)

**Capture**:
What was kept in one step without saying where it belongs: a note, a task, an idea, a link or a file,
unsorted until it is given its place in the Inbox.
_Avoid_: draft (what is typed and not saved), quick note, clip

**Inbox**:
Where captures land, at the level the owner is working in, until they are sorted: given
a kind, links or an initiative, or deleted.
_Avoid_: draft (what is typed and not saved), queue

**Review queue**:
What of a level waits to be put in order: what is unsorted, documents with open questions, and what was
neither changed nor said to be *still right* for 90 days.
_Avoid_: backlog, stale list, weekly review (the look back at a whole week)

**Carried over**:
A task that was due before today and is still to do, or a line of an earlier log that was taken into
today's plan.
_Avoid_: overdue (say late), rolled over, backlog

**Late**:
Said of a task whose day has passed and that is its owner's to do. One that waits for somebody is never
late: it is to *chase*.
_Avoid_: overdue, behind, missed

**Chase**:
To ask somebody again for what a task waits for, on the day that the task was given for it or after
that day.
_Avoid_: follow-up, reminder, nudge

**Seen**:
What the owner says of a failure, so that Today stops showing and counting it. Run history keeps it.
_Avoid_: acknowledged, dismissed, resolved (the failure may still be there)

**Mended** (of a failure):
The same call went well after it. Today leaves it out and says how many such there are ("2 failed and
ran well since"); a week's review lists it and says so.
_Avoid_: resolved, healed

**Draft**:
What was typed and not saved yet, kept by toft so that no crash loses it: of a document, a query, a
description, a note, or the form of a task or an initiative. It is no version, and it goes when it is
saved or thrown away.
_Avoid_: autosave, temporary copy, unsaved changes

**Schedule**:
The calendar of meetings, deadlines, time blocks and task due dates. It never runs anything.
_Avoid_: scheduler, cron, job

**Entry**:
A meeting, a deadline or a time block in the schedule. A task's due date shows there and is no entry.
_Avoid_: event (what a calendar file holds), appointment

**Series**:
An entry that repeats. One day of it can be changed or removed by itself, and stays so when the
others change.
_Avoid_: recurring event, instance

### Safety

**Backup**:
A copy of one level at one moment, in a folder outside TOFT_HOME: its catalogs, its scopes' files,
its settings and its vault's secrets. Only the secrets are encrypted, with a passphrase. It is *whole*
when it lacks nothing that could not be made again.
_Avoid_: snapshot, archive, dump, export

**Replaced level**:
A level as it was just before a restore, kept in the level's own folder and restored like any backup.
_Avoid_: old level, previous version, rollback

**Vault**:
The one place credentials are kept. Work gets them from the vault, never from `.env` files
or notes.
_Avoid_: secrets file, keychain

**Profile**:
A saved way to reach one source: its platform, settings, credential references and
environment.
_Avoid_: connection (the live link made from it), DSN, data profile

**Environment**:
A name such as `dev` or `prod` that decides which profiles apply. Nothing else is called an
environment.
_Avoid_: env (for a runtime), venv, stage
