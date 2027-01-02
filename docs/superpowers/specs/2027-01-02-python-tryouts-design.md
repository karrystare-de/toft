# Tryouts: a quick place for Python

Status: approved by the owner on 2 January 2027, as it was proposed, and its mockup with it. Nothing of it is built yet. It
comes on top of `2026-12-13-toft-design.md` and `2027-01-01-after-the-rebuild-design.md`. What the owner decided is marked *(owner)*;
the rest are calls of its writer.

## What the owner decided

Each was answered as proposed.

1. **May the console have an editor for one small Python file?** The first design says no: among its non-goals stands "a code
   editor in the console", and ADR 0005 has project code edited in VS Code. This draft asks for one exception, for a tryout
   alone. *Yes (owner).* Without it, option B below would be what is left.
2. **May a tryout have a login?** Many things one wants to try are an API or a database. *Yes (owner), by the rule that projects
   have: the owner approves each login, and it is there only in a run that toft starts.*
3. **Is what was typed ever deleted by itself?** *No (owner), as in the Notepad.* Only what a run wrote goes, after 30 days.

## Intent

For SQL there is the Scratch page: it opens at once, keeps what is typed, runs it, and saves it as a query when it was worth it.
Python has nothing like that. Who wants to see how an API answers, or what a package does, makes a project, gives it a name, waits
for its environment and opens VS Code. So they do it outside toft, and what they found is lost.

A **tryout** is a small Python file that is typed and run on one page, and then kept as something real or thrown away.

What it takes today, on the owner's computer, without a network and with the packages there already (2 January 2027):

| | the first time | again |
|---|---|---|
| a new project of kind `experiment`, until its first run can start | 3.9 s to make it, 20.3 s for its environment | |
| to throw that project away | 7.7 s | |
| one file with no package, by `uv run --script` | 0.2 s | 0.2 s |
| one file with duckdb and pyarrow, the same way | 1.4 s | 0.4 to 0.6 s |

Not measured: what toft's own part of a run adds, a package that has to be downloaded first, and how long JupyterLab takes to start.

## Goals

- From any page to a line of Python that ran: one shortcut, no name, no form.
- What is typed is there again tomorrow, also after a crash.
- A package is there by naming it, and it changes nothing of toft's own Python, of a runtime or of a project.
- Keeping is one step: the file, its packages and what it printed become a project or a document.

## Non-goals

- **A place to develop in.** No file tree, no second file, no debugger, no completion. What needs one of them is a project, and
  one press makes it.
- **A way to toft's own data by `import toft`.** That is what a notebook of the level is for. The page says so, with a link.
- **A kit out of a tryout.** A kit is source in toft's repository, with tests and a settings file. That may come later, from a project.
- **A schedule, or a tryout as a step of a pipeline.**

## Anti-goals

What would make it a failure even if it works:

- a second Scratch page that one has to choose between: SQL stays where it is;
- typed text that is lost, or a list of a hundred files called `test2`;
- a package that ends up in main's environment;
- a page that grows into an IDE, one wish after the other.

## Approaches

**A. A page in the console, one file, run by `uv run --script`.** The packages stand in the file itself, in the block that Python has
for this (`# /// script`), so the file runs anywhere that has uv. The console has the editor already: the one for SQL and documents
(CodeMirror), which can colour Python. *For:* the fastest, and everything in one place. *Against:* it needs the exception of decision 1.

**B. The same file, edited in VS Code.** toft makes the file and opens VS Code on it. The page lists the tryouts, runs them, shows what
they print, and keeps or deletes them. *For:* no exception. *Against:* two windows for three lines of code, and nothing at all where
VS Code is missing.

**C. A notebook without a name, in JupyterLab, one press.** *For:* it is all there, it reaches toft's data, and it breaks no rule. *Against:*
it runs on main's Python, where no package may be added, and that is half of what one wants to try.

**D. An `experiment` project that is made ahead of time**, so that it is there at once. *For:* no new thing at all. *Against:* each is a
whole project with Git, tests and 80 MB of environment, made for three lines and thrown away in 8 seconds. It needs VS Code as well.

**Chosen: A** *(owner)*, **with B's way in as a button ("Open in VS Code").** The file is a real one in a folder, so both can work on it. C stays what
it is and is linked. B alone was the way to go if decision 1 had been a no.

## Design

### What a tryout is

- A file `try.py` in a folder of its own, in a scope that toft owns for this, with `inputs/` and `outputs/` beside it. It has no name: it
  is called by its first comment, or by its first line of code, as an unsaved note is by its first line.
- It belongs to a level. Personal and each tenant have their own; a tenant reads Personal's and runs none of them.
  In an archived tenant they can be read, not run.
- It is no artifact until it is kept: no search of Knowledge, no graph and no inbox has it. The page has a search of its own.

### The page

A tab of Projects, as Scratch is a tab of Queries, since a project is what a tryout most often becomes. Every letter after G is taken, so its
key is **G**, then **D T** *(call)*. Its mockup has seven boards (https://claude.ai/artifact/SjZcnG6VfwBKUHa5vCd58t, private), approved *(owner, 2 January 2027)*.

- **On the left** the tryouts, the last used first. **On the right** the file, and under it what it printed.
- **Ctrl+Enter** runs it, as it does a statement: the text as it stands at that moment. What it prints comes as it is printed. **Stop** ends it.
  One runs at a time in each level; a second is refused, with the name of the one that runs.
- **Packages** stand in a line over the file: a name typed there goes into the block in the file, and what the block has shows there. They are
  one thing, seen twice.
- **When a package is missing**, the page says which import failed and offers to add it. It adds nothing by itself: a name that is guessed
  wrongly may be somebody else's package, which runs code as it is installed. So the offer shows the package's name before the press.
- **Files** that it wrote to `outputs/` stand under what it printed.
- **New** is one press, and an empty tryout that is left is not kept.

**What the boards settled** *(owner)*:

- **The keys:** Alt+N a new tryout, Alt+Q find, Ctrl+Enter run, Alt+C stop, Alt+O open in VS Code, Alt+Y add the missing package and run again,
  Alt+K make it a project, Alt+E write it up, Del throw away.
- **The list** stands in groups by day (Today, Yesterday, Older). Under each name are its packages and what it became: "now a project".
- **Over the file** stand three lines: Packages, Login, Rows to work on. The block in the file is folded to one line that counts its packages.
- **The offer of a missing package** has the package's name in a field and says that it may run code of its own as it is installed.
- **The first one:** the empty page has the cursor in the file, says that toft can't be used in it, and names the notebook and Scratch for what it is not.
- **A login of production** has a line of warning over the file for as long as it is picked.
- **The ways out** stand under what was printed, after a failed run too, with *Throw away* at the other end.

### A run

- It has the clean environment of a project's task: none of toft's variables, no toft on its path, only approved logins. This prevents
  mistakes. It is no sandbox: the code runs as the owner, as a project's does.
- It is a run like any other: in the history, with its log, and with logins hidden in it. The history has no word of the code, as it may
  hold anything.
- It ends by itself after 10 minutes *(call)*. What takes longer is no tryout.

### Kept, or thrown away

- **Make it a project:** a project of kind `experiment` with the file, its packages as dependencies, and its `inputs/`. It asks for the name,
  and lists what goes into it and that a login does not.
- **Write it up:** a document with the code, its packages, and what the last run printed, to say what was learned. It asks for the
  title and for what was learned, and the code and the output can each be left out. What looks like a login is
  hidden first, as everywhere.
- **Throw away:** into the trash, for 30 days as a note of the Notepad *(call: storage's own trash keeps 7)*. With Undo.
- A tryout that was kept stays in the list, with a link to what it became.

### What else holds

- **With a login** *(decision 2)*: a profile is picked on the page and approved as for a project, for this tryout alone. One of production asks at
  each run: the 30 minutes of the Scratch page are for what only reads. When the file changes after the yes, toft does not ask again, and the page says that *(call: as with a project)*.
- **Rows to work on:** the rows of a saved query or of a lake table can be put into `inputs/` as a Parquet file. They are a copy.
- **A tenant's tryouts** go with it into a backup and, in a whole tenant's parcel, only when it stays the owner's own.

## How it is built

- **A plugin, `toft-tryout`,** with a catalog of its own. The file holds what was typed; the catalog holds the rest:
  when it was used last, its runs, what it became. Its light part imports nothing but toft.
- **Storage runs uv in a level's folders** (ticket 150). So storage gets one new operation, which runs one file of a scope with the environment of a
  project's task. The plugin reaches it through child dispatch.
- **Left to the builder:** the operations' names and params; how a file that VS Code changed meanwhile comes back on the page (the document
  editor has this problem solved); how toft's own variables for the package index reach uv here.
- **What becomes false elsewhere** and is put right with it: the non-goal "a code editor in the console", ADR 0005 (a new ADR says what the exception
  is and where it ends), the glossary (**Tryout**), the table of keys.

### Tests worth naming

- Typed text survives a console that is killed.
- No run of a tryout sees a `TOFT_` variable, and none can import toft.
- A package that was added changes nothing in main's environment.
- A login stands in no log, no history and no document that was made of a tryout.
- Another tenant's tryouts can't be listed, read or run.

## Tickets

199 to 204 in `docs/superpowers/plans/2027-01-01-after-the-rebuild.md`, after part 3: the mockup, storage runs one file, tryouts in the terminal, the page,
what it is kept as, logins and rows. With the page it is of use; the last two can wait until it was used for a while.
