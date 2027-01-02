# After the rebuild: quick access, parcels, diagrams

Status: approved by the owner on 1 January 2027, with its mockups. The first design, `2026-12-13-toft-design.md`,
stays what toft is; this one says what comes on top, and each ticket puts right the sentences there
that it makes false. Sharing between computers has a design of its own,
`2027-01-01-sharing-between-computers-design.md`. What the owner decided is marked *(owner)*; the
rest are calls, each with what it was chosen over.

## Intent

toft is built, and the owner begins to live in it. What is asked for now is that it is **quick to
reach** (what I used last, what I use always, a query or a login without leaving the page), **easy to take
along** (a tenant in one file, a thing to a colleague), and that **nothing runs without being seen**.

## What is added, in four parts *(owner)*

| Part | What |
|---|---|
| 1 | The inside made ready (clock, modules, outside programs, the Dispatcher in parts); a tool as a zip; the menus and the Global dashboard; pinned and recent; three small things |
| 2 | Parcels: export, import, detach, attach; the Queries catalog; the quick panel |
| 3 | Running; the Notepad; diagrams |
| 4 | Sharing between computers |

Each part is whole without the next one.

**The mockups** are eleven boards on one private page (https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush), all approved by the owner
on 1 January 2027. The Notepad's was drawn again and approved on 2 January; see there. A screen is built as its board shows it. Where a board and this text differ, this text holds; it says so
where that is known.

**Turned down by the owner, 1 January 2027:** hiding a tenant, encrypting one while it is attached, a visual
editor for pipelines, a form that fetches rows into a lake. **Still on the list "Later"** of the
first design: the nine of its twelve wishes that are not named here.

**What would make it a failure even if it works:** one more place to look for a thing; a menu that is
longer than before; a page that is slower because something watches it; a tenant that is lost
between detach and attach.

## The menus and the Global dashboard *(owner)*

**In a level** the menu has no Global. The name **toft** at the top left leads there, and so do Alt+0 and
G 0, as before; its tip says "All levels". What is open stays as it is now: eight groups, and above them
Pinned and Recent.

**At Global** the menu has five entries and no groups: **Overview**, **Schedule**, **Tenants**,
**Running**, **Doctor and backups**. With part 4 come **Known computers** and **Arrivals**. Under them
stand the levels themselves, each with its dot, name and number, as what one does at Global is mostly to
go into one. Global has no Pinned and no Recent: its pages are all in its menu, and would only be there twice.

- The pages "pick a level" that the other screens have at Global stay for an address that is typed or
  kept, and for G and a letter. They are in no menu.
- *Options.* A: hide the groups at Global but keep them under "More". B: five entries and the levels. **B**:
  "More" would be the old menu again.

**Overview** is the page for the start of a day when more than one level has work:

1. **What needs a look**, over all levels, worst first: runs that failed and were not seen, what is late,
   what Doctor found, a level whose last backup is older than its rule says, parcels that wait. Each line
   is a count, a level and a link to the page there that shows it. A failed run **was seen** once the list of failed runs
   of its level was open after it failed. A quiet morning still says when Doctor looked last and how old the oldest backup
   is, so that "nothing" can be believed.
2. **A card for each level:** dot, name, number; due today and late; runs going on; captures waiting; last
   active; the size. The whole card leads to that level's Today. Archived ones fold into one line.
3. **The week**, as now on screen 34: when which level is busy. A tenant's entry is its name and a length ("northwind, 1.5 h"),
   personal's has its title. When a level can't be read, the week says that hours which look free may not be.

The comparisons of today's screen 34 (trends, growth, the table side by side) are its second tab,
**Numbers**. Nothing of them goes.

What may leave a tenant stays as it is: counts, sizes, dates and durations. So a line says "3 runs
failed" and never which. Two counts are new and go through the same gate (`toft.tenants.gate`): captures
waiting, and the age of the last backup.

## Pinned and recent *(owner)*

Two short lists at the top of a level's menu, each level's own, as Windows Explorer's Quick access.

- **They hold pages as well as things:** a screen ("Queries", "Runs, failed ones"), a document, a table, a
  query, a profile, a project, a run, a day.
- **Pinned:** what the owner pinned, in their order, 12 at most. The act `pin` does it on every page that
  has a title, with **Alt+.** *(call: Alt+P, which it has now, is another act's on Runs, Scratch and a profile)*; the
  same key takes it off. A pin of a filtered list keeps the filter, takes the filter's words as its name, and can be given
  another; every other pin has the name of its thing. A thirteenth is refused, with the reason. After G, **1 to 9** open the
  first nine pins.
- **Recent:** the last eight pages, each once, newest first, without those that are pinned. "All of them"
  shows the last 100, by day, with a filter, and with what is pinned. There a page is once for each day it was open, by the
  owner's own time, so "what did I have open on Monday?" has an answer though it was open today too. A page counts once it was open for two seconds: walking
  through a list leaves no trail. One that is come back to counts again, so a tab that stays open overnight is in the next day too. What is open now isn't in it either, as the list would jump under the mouse.
- **Where it is kept:** artifacts' catalog has this for artifacts already (`views`: 20 kept, pins 12). It
  grows a row for a page: its address in the console without the level, its title, its kind, when. *Chosen
  over* the browser's storage, which another browser doesn't have and a backup doesn't hold.
- **What goes is not left behind.** A thing in the trash leaves both lists and comes back with a Restore. A
  renamed one shows its new name. What can't be found any more is taken out at the next look; a pin of it is struck through, says so
  once when it is opened, and offers the search.
- The Knowledge home and Ctrl+K show the same two lists, not ones of their own.
- "Forget recent" empties the list of this level. It asks nothing and has an Undo, for an hour, as every change that can be
  taken back; what was opened since stays in front. In a terminal nothing takes it back, so there it asks.
- The two lists make the menu longer than the screen. So the groups below are closed, but for the one of the page that is open; a
  group that one opens stays open.

## The quick panel *(owner)*

One key, **Ctrl+`** *(owner)*, and a button at the right end of the header, as a key that nobody sees is not found. Over any page of a level: a narrow panel at the right edge. It finds a saved query, a login, a table, a preset or
a tool, shows it, and lets one copy or run it, while the page beside it stays as it is, with the cursor
where it was.

- **It is not Ctrl+K.** Ctrl+K goes somewhere and is gone. The panel stays until Esc, also from page to page
  in the same level, and nothing in it leads away unless one says so (Enter shows, Ctrl+Enter opens the page).
  *Options:* a preview inside Ctrl+K would be one thing less to learn, but it lies over the page one wants to
  work in, and closes with the first click beside it. **A panel.**
- **The page beside it gets narrower and is not covered** *(owner)*, so the line one writes stays in sight. At 1,024 px the menu folds
  while the panel is open, and comes back after. Under 1,000 px the panel covers the page, and closes after an insert.
- **It opens with the last things used in it**, by kind: Queries, Logins, Tables, Presets, Tools. That is a list of its own beside Recent, as
  copying a login's password opens no page. Typing finds over
  all of them; a letter and a colon narrows (`q:`, `l:`, `t:`).
- **A query:** its SQL, its parameters as fields, the last run. *Copy SQL*, *Insert* (into the SQL box or text that
  the cursor was in), *Run*: the first 100 rows, with *Copy* and *Open in Queries*. Inserted into a document it is a block with its language, into
  Scratch a statement with its `;`.
- **A login:** platform, environment, host and user as the Vault page shows them. *Copy user*, *Copy password*, *Copy
  address*, *Test*. The password is never shown *(owner)*: it goes the way that "Copy without showing" goes now,
  and leaves the clipboard after the same time.
- **A table** of a lake or of a profile whose names are loaded: columns and types, when it was written, the
  first 20 rows of a lake's. *Copy name*, *Copy column names*, *Query it*.
- **A preset or a tool:** what it is, its command and its page. Their forms do not fit into 420 px.
- **Esc goes back one step** (from a query to the list), then closes. The panel's key goes into it from the text, and from it closes
  it, with the cursor back where it was; a thin mark shows that place meanwhile.
- **Production asks** before each run: a yes holds for that run, and one that was given on a page doesn't hold in the panel. It
  can't be pressed in its first half second, so an Enter that was meant for the run doesn't say it.
- It is for one level, and closes with a change of level. At Global it does not open, and its button says why.
- It is 420 px wide and runs one thing at a time.
- A window of its own, which would also stand over other programs, is for later *(owner)*.

## Queries, as a catalog *(owner)*

G Q opens the saved queries. Scratch is the second tab; the menu's entry, and the two addresses, stay.

- **Left, the list:** a filter over name, tags, description and SQL; tags as chips; which profile or lake; sorted by
  last run, name, or most used. Each row: name, what it runs on, last run and how it went. Pinned ones
  first. Tags, and no folders *(owner)*.
- **Right, the query that has the focus,** read alone: description, SQL in colours, parameters with what they stood at
  last, what it runs on, who uses it (presets, pipelines, notebooks, documents, tasks), the last five runs with rows and
  time. Walking the list with the arrows changes it; nothing runs by that.
- **One result is open at a time.** Walking on leaves it as it is; it closes when another query is run or the page is left. Else the arrows
  over 120 queries could leave many connections open.
- The order is made anew when the filter or the sort changes, and not by a run: the line would jump away under the hand.
- **Its rows** show once it is run from here (Alt+R). toft keeps no rows of a run *(owner, 22 December 2026)*, so
  before that the place says when it ran last and offers Run.
- **Acts:** Run, Edit, Copy SQL, Copy as Python, Make a pipeline from it, Share, Pin, Rename, Trash. With several ticked:
  tag, share, trash. *Edit* opens the query's own page, which has the box, the drafts and the revisions; after a refused SQL at the line that
  was wrong. At 1,024 px *Copy SQL* and *Share* are in the menu.
- **Keys here:** Alt+K *Save rows as a table…*, Alt+L the sort, Alt+P what it runs on.
- **Parameters keep what was typed last** for this query, beside it in the query plugin's catalog, unless they are
  marked secret. Run history has no values, as now.

### A query over lake tables *(owner, one of the three)*

- `query.save` takes `engine="lakes"`. It runs by `dataset.fetch_*(sql=…)` through child dispatch, with no profile; all
  that a saved query has (revisions, parameters, tags, presets) it has too.
- Its parameters are bound by DuckDB, never put into the text. *Left to the builder:* `dataset.fetch_*` takes
  `binds` for that.

### Its rows into a lake table *(owner, one of the three)*

- **"Save rows as a table…"** on a statement over the lakes, saved or in Scratch: table, and replace, append or new. For a table that is there one of the first two
  has to be picked; neither stands there at first. One
  operation, `dataset.write_query(sql=…, table=…, mode=…)`, in the runtime's or main's DuckDB as `dataset.fetch`
  has it now, batch by batch, committed as one version. *Chosen over* a fetch and a write one after the other,
  which would hold all rows at once and would know nothing of where they came from.
- The table's contract is tested as for every write. The classification is the strictest of what was read. The
  run keeps the tables and versions it read, so lineage shows them.
- A table may be read and replaced in one: the read is of the version from before.
- What should happen again every day is a pipeline; the form says so and offers "Make a pipeline from it".

### Today leaves out a mended failure *(owner, one of the three)*

A run that failed, and after which the same call went well, is not among Today's failures. The line under the title
still says how many there were ("2 failed and ran well since"), and opens them. What "the same call" is stays as
`runs.failures` has it.

## Running *(owner)*

One page that shows everything toft has going on this computer, and lets one end it. It stands in Operations, and at
Global for all levels; after G it is **S R**.

**It is one table in three parts, by how a thing ends** *(owner)*: by itself, when you end it, where it was started. So memory and age compare
down one column, and each part says what happens when one does nothing. *Chosen over* a box for each kind, where the largest eater of memory is
found by reading seven of them. Above it stands what toft holds of this computer's memory.

| What | Shown | Stop does |
|---|---|---|
| A job in a worker | operation, since when, memory, its log's last line | Cancel, as on its run's page |
| An open result | the query's name or its first words, the profile, rows read, unused since, when it closes | closes the cursor and its connection |
| A lake query in main | its first words, memory | stops it |
| A notebook | its name, its kernel's state, memory, unused since | ends the kernel, and says that its variables are lost |
| JupyterLab | since when, memory | stops it with its kernels, asks first |
| A session | who opened it (terminal, notebook, script), since when | *Finish now*, as on the Sessions page |
| The console itself | memory, since when | nothing |

- **At Global** there are no names, only kind, level, memory, times, and Stop: a query's text is a tenant's content.
- **Stop has four words:** *Cancel* a job, *Stop* a query, *Close* a result, *End* a notebook. A job, a notebook and JupyterLab ask first; a query
  and a result don't, as they can be run again, and the notice offers that.
- **What could not be ended says so:** after 5 seconds the line has the process's number and what it waits for, and *Try again*. A result that
  another process holds can close only when that process looks, and not while its main thread reads: it says "is being stopped…" so long, and after
  15 seconds that it could not be stopped.
- **A session's line** leads to where it is closed, and has *Finish now* as the Sessions page has it.
- The header's number still counts jobs alone: one that is never 0 says nothing.
- **Keys here:** Alt+C stops the line one stands on, Alt+K keeps a result open, Alt+T tries again.
- **It is looked at, not watched.** While the page is open it asks every 3 seconds. Nobody looks: nothing is counted.
- **How toft knows:** see "The inside", 5. Memory, and whether a process still lives, come from the system by its pid and start
  time. What a dead process left is not shown, and goes.
- **Notebooks are never stopped by toft** *(owner)*. One unused for more than a day has a mark, no more.

**Limits that come with it:**

- **A lake query in main** has the limit that pipelines have: 2 GiB and 4 threads, settings of the dataset plugin. Past
  it DuckDB writes to the call's temp scope *(owner)*. Today it takes what it wants of the computer's memory.
- **An open result closes after 10 minutes unused** *(owner)*, by a clock, in main as in a worker. Today it is 8 minutes in
  the console and "at the next call" elsewhere. The page that holds it says so a minute before, and "Keep it open" gives
  another 10.
- **A session that was dropped without `close()`** is closed when Python throws it away; the first design promised that
  (`close_dropped`), and nothing did it.

## The Notepad *(owner)*

Many notes in each level, to write down what has no place yet, or never needs one. It stands in Home; after G it is **Z** *(call: Z is
free)*. It works as Notepad++ does *(owner, 2 January 2027)*: one writes at once, nothing asks for a name, and what was never saved is still
there tomorrow. It looks as the notes of a phone do: a list, or cards. Before that day it was to be one page for each level.

**Its mockup** is a file of its own, "toft mockup the Notepad with many notes", approved by the owner on 2 January 2027. It takes the place of the
board Notepad on the page of the eleven.

### Unsaved and saved

| | An unsaved note | A saved note |
|---|---|---|
| What it is | words in the Notepad, and nowhere else | a document, with a name, a kind and tags |
| What it is called | its first line | its name |
| Kept | as one types | as one types |
| Versions | none: Ctrl+Z takes back what was typed | as every document has |
| In Knowledge, its lists, its reviews, the graph | no | yes, as it is a document |
| Found by Ctrl+K and by the Notepad's own search | yes | yes |
| A `[[link]]` can lead to it | no: its first line changes as one types | yes |
| In the backup | yes | yes |

- **Not every note goes to Knowledge** *(owner)*. An unsaved one may stay so for good. toft never saves one by itself and never deletes one, however old.
- **Saving** (Ctrl+S) asks for a name, a kind and tags, filled in: the first line, *Note*, none. Then it is a document **and stays in this
  list**: one text, opened here or on its own page. A first line that became the name goes out of the text, so it doesn't stand there twice.
- **From Personal a note can be saved in a tenant** instead. It is kept there alone and leaves Personal's list. From a tenant there is no such choice: that
  way is Promote's, with its scan.
- **The saved ones in the list are those that began here.** A document that was made elsewhere isn't there *(call)*: with every document in it, the list
  would be a second Knowledge.
- **An empty note** goes by itself when one leaves it.

**How it is kept** *(call)*: the docs plugin's catalog gets a table of notes, one row for each, saved or not. An unsaved one has its text, tags and the place
of the cursor there. A saved one has the id of its document, which has the text from then on. The note's own id stays, so its address and its pin
do too.

- *Options.* A: each note is a document from its first letter, of a hidden kind, and saving gives it another kind. B: a row that becomes a document when it is
  saved. C: drafts, as a query's. **B**: under A every list, count, review, filter, link and parcel would have to leave the hidden kind out, and the one
  that forgets shows in Knowledge what the owner kept out of it; it would also have a title that changes with each letter. C has no list, no trash and no search.
- What B costs, and its tickets do: an unsaved note's pictures count as used in the Library, a thing that is renamed has its new name in the links of unsaved notes too,
  and both are searched in one answer.
- Two tabs that write in one note follow the rule that documents have ("Two writers", in the first design).

### The list, the cards and the note

- **The list** stands on the left, the note on the right. Three groups: **Pinned**, **Unsaved**, **Saved**, each with the one touched last on top. A row has the
  name, the day, the first words, and what is in it: a picture, a checklist with how much is done ("2 of 5"), its tags. A note that one writes in
  moves up only when one leaves it, so that the list doesn't jump.
- **Cards** (Alt+B) show more of each note, as on a phone, without the note beside them. Above them are filters with their numbers: All, Unsaved, Saved, With a
  checklist, With SQL, With a picture, Older than 30 days. One that would show nothing isn't there. Enter opens a note; Esc there goes back to the cards.
- **Search** (Alt+Q) is over the words and tags of all notes of the level, and marks what it found in the list and the text.
- **A note stays where one left it:** the Notepad opens with the note that was open last, each with the cursor where it was.
- **Under 700 px** for the page the list and the note take turns; Esc goes from the note to the list.
- **Pinned** is the level's own list of pins (Alt+.), so a pinned note is on top here and in the menu, and counts as one of the 12.
- **Notes not touched for 30 days and never saved** have a mark, with the day in its tip, and the foot of the list says how many there are and shows only
  them. *It was a mark at each old line; with many notes the note is what gets old.*
- **Several at once:** Space ticks, Shift with an arrow ticks on. Then *Put together* (Alt+O), *Save* (each as a Note, by its first line), *Tag…* and
  *Move to the trash*. Put together makes one new unsaved note in the order of the list, a line between them. The unsaved ones it was made of go to the trash;
  saved ones stay as they are.
- **The trash** keeps a note for 30 days, saved or not. The foot of the list says how many are in it. Nothing asks first: each of these has an Undo, for an hour.
- In a level without notes the page is an empty note, which says in a few lines what it is for.

### From words to a place

As in the board of January: pick a part (or stand in a paragraph), press **Alt+K** (*Give it a place…*) and one letter: **Document**, **Task**, **Query**,
**Capture** or **Line of today's log**. It works in an unsaved note and in a saved one.

- A capture and a log line are kept at once *(owner)*, as there is nothing to fill in; a document, a task and a query first show their form, filled in. When the
  thing is kept, the part becomes a link to it. Undo takes back both. With "Leave a link here" off, nothing stays.
- **What one key takes without picking:** a block of SQL or a table whole; a heading with what follows to the first empty line; a paragraph, with
  the heading right above it; a list's line alone. The foot says it before one presses. The first choice is the likely one: SQL a query, one line a
  task, the rest a document. A task's day is read from the words ("by Tuesday"), and the form says so.
- This gives a *part* its place. Ctrl+S gives the *whole note* a name. The two have two keys, and the page says both.

### Keys here

| | |
|---|---|
| The notes | Alt+N *New note*, Alt+B list or cards, Alt+Q search, Alt+X show all again, Alt+P and Alt+F the note before and after, Alt+. pin |
| In the list and the cards | arrows, Enter into the note, Ctrl+Enter in a tab, Alt+Enter beside, Space tick, Ctrl+A all, Del to the trash; with some ticked Alt+O, Ctrl+S, Alt+G *Tag…*, Alt+C none |
| In the note | Esc to the list, Ctrl+S save, and a version of a saved one, F2 rename, Alt+G kind and tags, Alt+S versions, Alt+U *More*, F8 the note alone, Alt+V to the page beside |
| A part | Alt+K, then D, T, Q, C or G, or S to try it in Scratch; L there, and Alt+L in the form: a link stays, or nothing |

Alt+N named the page beside in January. Now it is *New note*; the page that stands beside comes first after `[[`.

### What else holds

- The editor is the one that documents have, with all it can do (headings, lists, tables, pictures, links).
- Quick capture stays what it is: a capture waits in the Inbox to be sorted. A note waits for nothing.
- Global has no Notepad: it would be the only page there with content of its own.
- Scratch stays what it is: SQL. The two link to each other.

### Operations

All in the docs plugin, in main. The text of a note is in no run, as a document's isn't.

| Operation | Tier | What it does |
|---|---|---|
| `docs.notes` | S0 | The notes of a level, in their groups, with what a row and a card show; words and a filter narrow it. `trash` shows those in the trash. |
| `docs.note_show` | S0 | One note, with its text and where the cursor was. |
| `docs.note_new` | S1 | A new unsaved note, with a text. |
| `docs.note_draft` | S1 | Keep what was typed (hidden, not in run history, as `docs.draft`). For a saved note the page asks `docs.draft` itself. |
| `docs.note_save` | S1 | Notes become documents: one with a name, kind, tags and level, or several by their first lines. |
| `docs.note_tag` | S1 | Give tags to notes. |
| `docs.note_join` | S1 | Put notes together into a new one; `dry_run`. |
| `docs.note_delete`, `docs.note_restore` | S1 | Into the trash and back. A saved one takes its document along. |
| `docs.note_to` | S1 | A part of a note becomes a document, task, query, capture or line of the log. |

## A tool as a zip *(owner)*

On a kit's page and in its row's menu on Tools: **Get as zip**.

- **Three sizes:** *the tool alone* (needs uv there), *with uv* (the rest is downloaded there), *with everything* (for a
  computer with no internet). For the last two: Windows or Linux. They are `toolkit.bundle`'s `slim`, `box` and `package`.
  What was picked last stands there the next time, so it is one click.
- The sizes and what has to be downloaded stand there before one asks. The first time *with uv* for Windows is picked. *The tool alone* is the same
  file for both systems.
- The browser saves the zip. Until it is made the page shows what is being downloaded, and Stop, which leaves the parts that are whole for the next
  time. It goes on when one leaves the page. Then the page says what to type on the other computer. Only the tab that asked saves it by
  itself; after a reload, and in another tab, a notice says that it is there, and one click saves it *(ticket 154)*.
  While one with a download is made, another one waits, and the tool alone goes beside it.
- **Keys:** Alt+B *Get as zip*, Alt+Y copies what to type there.
- **The zip stays in toft for 7 days** and can be had again from the kit's page, or deleted earlier under the list of tools; then it is deleted, with its
  `.sha256`: by the cleaning up that runs are cleaned up by (`runs gc`), and, as that runs only when somebody types it, by the next zip and by the
  console as it starts *(ticket 153)*. Made again from the same kit at the same version, the same
  file is given. Zips that were bundled into a scope of the owner's are theirs and stay.
- Its settings file holds names and no values, as every bundle's. Its comments go into the zip too: `# KEY=value` and a value after a value's own
  `#` are refused as the line without its `#` would be *(ticket 153)*.

What the page calls *(ticket 153)*: `toolkit.zip_sizes(name)` before one asks; `toolkit.zip(name, size, system)`, and `runs.cancel` of its run for
Stop, which works in the process that makes it alone; `toolkit.zips(kit=None)` for those that are there, with `making`, what comes just now and how much
of it; `toolkit.zip_open(zip)`, hidden, for the file itself, to read; `toolkit.zip_delete(zip)`. Each zip has a folder of its own in the
toolkit's scope (`zips/<id>/`), named by an id and not by what is in it: one that a program still has open, or one that is damaged, is so in
nobody's way. Only what toft put there is deleted. A folder in which something else lies stays, and is named.

## Diagrams *(owner)*

A diagram is drawn in toft's own page, in the editor of draw.io, which runs from this computer's disk. It was tried on
1 January 2027 with draw.io 33.0.9: no internet, and nothing asked for outside toft's own address ([ADR 0008](../../adr/0008-diagrams-in-draw-io-that-toft-fetches.md)).

### What a diagram is

- **A kind of thing of its own** in the docs plugin (artifact type `diagram`), with title, tags, links, versions, draft, trash and a place in the
  search and the backup, all of them those of a document. It is listed on Knowledge, and **New diagram** stands beside New document.
- **What is kept is the drawing's text** (`.drawio`, XML, not packed), with the window's size (`dx`, `dy`) taken out: it changes with
  each window and is nothing of the drawing. Every picture is made from it and can be made again.
- **It keeps itself as one draws**, as a document does. Ctrl+S makes a version. An earlier version is looked at as a picture, beside the
  latest one if wanted, and can be made the latest.
- **It has one page.** draw.io's pages are hidden, as a picture can show one only. A file with several that is brought in
  becomes one diagram for each.
- **Search finds the words in its shapes.**

### Where it shows

- **In a document or a design:** `![[its title]]` shows its picture, which follows light and dark; a click opens the
  diagram. The `/` menu has *Diagram, drawn*: an existing one, or a new one, which then is part of the design or linked to the document. The block of
  Mermaid, which was *Diagram* there, is *Diagram, written* *(owner)*.
- **From a diagram:** *Save in…* has four places: Knowledge, a design (under a heading that one picks), a new design that starts with it, and a document.
  *Start a design* from it; *Show in…* a document; who shows it, as for every document.
- **Out of toft:** copied or saved as a picture, as its `.drawio` file, or in a parcel through Share. The picture is an SVG or a PNG (white behind it, twice the
  size) and **has the drawing inside**, so that it can be opened in any draw.io again *(owner)*. So it gives away what lies under another shape too, and
  the box says so.
- **Into toft:** a `.drawio` file, or a picture with the drawing inside, dropped on Knowledge or brought in, becomes a diagram.

The picture is made when the drawing was quiet for two seconds, and is kept with the sum of the text it was made from. One that is behind, as
after a crash, is made again when the diagram is opened, and the document says so until then.

### The editor

| | |
|---|---|
| Start | about 2 s the first time in a browser, then 1.3 s; 300 shapes load in half a second (measured) |
| Shapes | general, flowchart, UML and ER at once; C4, data flow, Kubernetes, AWS, Google and Azure can be switched on |
| Look | light or dark with toft; from 1,024 px up. Below 1,280 px toft's menu folds by itself on this page, else 320 px are left for the drawing. F8 shows the drawing alone. draw.io's menus for its clouds, plug-ins, printing and its own files are gone |
| Keys | toft's own (the menu, search, quick panel, capture, help) work with the focus in the drawing, and so do this page's: Alt+S *Versions*, Alt+K *Save in…*, Alt+P *Picture…* *(owner; the mockup still wants F6 first)*. All others are draw.io's there; F6 leaves it |
| Failure | no answer in 15 s: toft says so, shows the last picture, and offers to fetch draw.io again |

### draw.io is fetched, not shipped

The first **New diagram** says what is to come: "draw.io, 58 MB, from GitHub; 25 MB stay on this computer". On the owner's yes
toft downloads the source archive of one fixed version, takes 750 files out of it without unpacking it, and compares each with a list
of sums that comes with toft. One that is missing or different: nothing is kept. They lie in `TOFT_HOME/drawio/33.0.9/`, for all levels, with
draw.io's licence. The archive can also be given as a file, for a computer with no internet. `toft docs get-drawio` does the same in a
terminal. No backup holds them, and a parcel doesn't either.

- **Not shipped**, because its licence allows it, but one library in it is LGPL and some icon sets have rules of their own.
- **Its name and logo are somebody's mark:** the screen is called Diagram, and toft's licences say "drawn with draw.io 33.0.9".
- **Another version** is a ticket: a new list, and the checks below again. The makers support this way of using it on their own site only.

### Kept apart from toft

The editor is a stranger's code, 5 MB of it, and a drawing can come from a stranger too. So it runs in a frame that has **no origin**
(`sandbox="allow-scripts"`, never `allow-same-origin`, and the same said by every answer below `/draw/`). From inside, toft's
page, its cookie and its operations were tried and can't be reached. It gets the drawing, a title, light or dark, and toft's keys by messages,
and gives back text and pictures; toft takes a message only from that frame's window.

- **The policy of `/draw/`** lets in its own scripts, styles and pictures and nothing else: no inline script, no address outside. A drawing that names
  a font or picture on the internet does not get it, and the page says so. Only this policy stops that: none of draw.io's settings does.
- **toft's own policy** gains one address in `frame-src`, and nothing else.
- **The guard has one exception:** a frame without an origin sends no cookie, so toft answers GET for exactly the 750 files of the list without one,
  after it looked at the address (`Host`) as always. They are public. What a stranger's page can learn by it: that toft runs here, and with which
  draw.io. The editor's page itself wants the cookie.
- **A picture is always shown as a picture** (`<img>`), never put into the page as markup. A hostile one was tried: nothing in it ran or was asked for.

### Tests

The messages are tested with a stand-in for the editor. One job in CI fetches the real one (Linux, as `uv` and the databases have theirs) and
goes through: open, draw, type Vietnamese, copy and paste, export both pictures, open each again with the same text, dark, 300 shapes; with
every way out closed and written down.

## Parcels *(owner)*

One file that takes things, or a whole tenant, out of a toft and into another. Everything else that leaves
toft as a whole is built on it: export, detach, attach, and sharing between computers.

### What is in one

| | For me *(owner)* | For someone else *(owner)* |
|---|---|---|
| Logins (the secrets of the profiles) | yes, when the parcel has a password | never: the profile arrives as "needs a login" |
| Run history | with a whole tenant | never |
| Unsaved notes | with a whole tenant; one alone is saved first | never: they were kept out of Knowledge, and nobody looked through them |
| What is restricted | yes | stays out, and is named on the page here. The parcel says nothing of it: its name would be the leak |
| The promote word list | with a whole tenant | never: it *is* the list of what should not get out |
| Where a library file came from | yes | no: it can hold a user's name |
| What was typed in a document and not saved | yes | no, nor a picture that it alone shows. The plan names the document *(ticket 161)* |
| A notebook's outputs | yes | no, as they hold rows; ticking them in is possible |
| A project's history (`.git`) | yes | no: it holds names, mail addresses and every secret that was ever committed. Ticked in, it goes as a `git bundle`, which has no config and no hooks |
| The tenant's name | yes | only with a whole tenant |

- **Only scopes, lakes and profiles have a classification.** A table has its lake's; a document, a query, a
  pipeline and a notebook have none. So for someone else the scan that Promote has looks into each text, for
  credentials and for the tenant's own words, and what it finds is shown line by line before Send. That it
  found nothing is no proof, and the page says that too.
- **What a thing needs comes along** *(owner)*, and what those need, until nothing new comes. **What it is only linked
  to is offered**, one step, ticked by hand *(owner)*.

| Thing | Needs | Is linked to |
|---|---|---|
| Query | its SQL with all revisions | the profile it ran on last |
| Pipeline | the queries, lookups, profiles (settings alone) and the `runtime.toml` it names; the lake tables it reads; the scope of a step that reads a file | the tables it writes |
| Preset | what its params name | |
| Document, design | the pictures and files it shows, the level's own template fields | every `[[link]]`, tasks, its idea, the project made from it |
| Diagram | nothing | the documents that show it |
| Lake table | its lake, its contract, the tables that its rules look into | |
| Task | its subtasks | its initiative, its documents |
| Initiative | nothing | everything that is part of it: this is how a whole piece of work is sent |
| Project | its folder with `.git`, without environments; its profiles (settings alone) | its design |
| Notebook | nothing that toft can tell: no reader of cells exists. The sheet says so | |
| Profile, lookup, template, library file | nothing | |

- **A need that is large is a question.** A pipeline that reads a table of 20 GB needs it. Above 100 MB the sheet
  names it, and offers "the name only"; the pipeline then arrives and says what it lacks.
- **What is personal's** and is named by a tenant's thing comes along as a thing of its own, and is named as that.
- **Left out always:** environments, package stores, temp scopes, the trash, ports, and approvals of secrets for a
  project: an approval is a person's, so it is asked again.

### The file

- **Without a password** it is a zip, `NAME-DATE.toft.zip`: anyone can look into it. It holds no logins, whoever it is for
  *(owner)*.
- **With one** it is `NAME-DATE.toft`: the same zip inside an envelope. AES-256-GCM in frames of 1 MiB, the key by scrypt with
  a salt of its own, each frame bound to its place and the last one marked, so nothing can be moved, left out or cut off
  unseen. It is the format of the kit `filecrypt`, in the plugin, with the vault's limits for what a file may ask scrypt
  for. *Chosen over* a zip with a password *(the owner left the way open)*: Python writes none, those of other
  programs leave every name readable, and their key is quick to guess. What each part is for, and the test that tries it
  (`plugins/parcel/tests/test_sealed.py`):

  | Someone | Is stopped by | Tried by |
  |---|---|---|
  | changes one bit, anywhere | the tag of its frame; the header is bound into each | `test_one_bit_changed_anywhere_is_refused` |
  | moves, doubles or leaves out a frame | its number, in its nonce | `test_frames_out_of_their_place_are_refused` |
  | cuts the file off, between two frames too | the mark of the last one, in its nonce | `test_one_that_is_cut_off_is_refused_as_it_is_opened` |
  | puts in a frame of another parcel with the same password | the salt, which is each file's own, so the key is too | `test_a_frame_of_another_parcel_is_refused` |
  | asks scrypt for all the memory there is | the vault's limits, before the key is made | `test_what_a_file_may_ask_of_scrypt_is_bounded` |
  | guesses passwords | scrypt, and 12 characters at least | `test_what_is_wrong_is_refused_before_anything_is_written` (`test_export.py`) |
- **The head comes first:** what it holds, for whom, sizes, which toft made it, the version of each part. So a
  parcel of 20 GB says in a second what it is, and one that is too new is refused before anything is copied
  (`PARCEL_TOO_NEW`, "update toft here").
- **A password that is lost opens nothing**, and toft keeps none *(owner)*. It is asked for twice, and has at least 12 characters, as the file may lie
  anywhere. Before it is typed only the version and the size can be read, so "too new" comes before the password and all else after it.
  A file with a password is called `parcel-DATE.toft` unless it is given a name: anyone can read a file's name.
- **Things are written as documents, not as rows**: for each one JSON with a version of its own, which a reader takes
  with fields it doesn't know. Rows of a catalog would tie a colleague's toft to this one's tables for good. **A whole tenant for
  me** is the catalogs and files that a backup has, as those are complete and toft can bring old ones up to date. **A whole tenant for
  someone else** is all its things as documents, and becomes a new tenant made by toft's own operations: raw catalogs hold more than
  is meant to leave (run history, what was deleted), and taken in they would be another toft's state, with its jobs and approvals, that
  no operation ever looked at.
- Sizes: written in pieces, ZIP64, hashes and frames on the way, progress in bytes, Cancel between two pieces, room
  looked at before. It is made beside its place, as `.RUN.toft-part`, and renamed when it is whole.
- **A reader trusts nothing.** It takes at most 100,000 files, a list of 32 MiB, a JSON of 16 MiB with two million values, and what
  unpacks to no more than a hundred times its size. It refuses a path that leaves its folder, a name that Windows reserves, two names
  that differ in case alone, a link, and files that lie over each other (`PARCEL_UNSAFE`). Every file is in a list with its SHA-256, and
  what is not as the list says is `PARCEL_DAMAGED`. The files that somebody could make to do harm are in `plugins/parcel/tests/hostile.py`.

### Who knows how a thing is carried

No module may import another, so each says it itself. `ModuleSpec` gets `carried`, by artifact type: the version of its
document and four hidden operations, `needs` (which things, how large), `out` (documents, and how to read each file, so that none is
copied twice), `take` (with a dry run, and with the names that are to be other) and `back` (into the trash; of a take that never
came to its end, for good what nobody had yet). The new plugin **`toft-parcel`** asks them, orders
them, and reads and writes the file. *Chosen over* one table of all kinds in the tenants module, as Promote has it: a thing would
lose its id and its history, and a plugin could never bring its own kind. Promote can move to these later; it doesn't
have to.

### Taking in

- **Ids stay.** So toft can tell what it has before it:

  | Is its id here? | And its content | Then |
  |---|---|---|
  | no | | it is taken in; a name that is taken becomes another one |
  | yes | the same | "already here": nothing is done, so twice does no harm |
  | yes | newer there, from me | its new versions come on top: it came home changed |
  | yes | changed on both sides, from me | both are kept: theirs as the newest version, ours in the history; kinds without versions ask |
  | yes, or its name | other, **from someone else** | it comes in beside mine, with an id and a name of its own. "As a new version of mine" is a choice for one thing at a time, with the difference on the screen and a list of what uses it |

  **Who it is from, toft takes from how it came, never from what it says of itself:** from a computer that is marked as mine, or as a
  file "for me" that opened with the password I typed. Any other is someone else's, a file without a password too, until I say at the
  look that it is mine.
- **A profile is never a new version of one that is here, and never gets a login that is here**, from whomever it comes, but in a tenant that
  is attached: it arrives as "needs a login". A login is found by its profile's id, so a "newer" profile with another host would
  make toft send a stored password there. A query, preset or pipeline from someone else names no profile of mine until I pick one.

- **Another name goes through everything that came along.** toft reads the names in presets, pipelines, rules and links
  today, and can change only those in links; it learns the rest. In a notebook or a project's code it can't, and says so.
- **A day's log** of a day that has one here comes as a note. From someone else it always does *(call)*, as a day here is the owner's:
  that comes with ticket 165, which tells someone else's from mine. **A profile** whose name is here is mapped to it or gets another
  name; the sheet asks.
- It is shown first, as one list (new, already here, new version, another name, left out), and it is done in one step: a
  failure half way takes back what was done. One run, with an Undo into the trash.
  *(ticket 161)* What a take brings is written down before the first thing of it comes, each with a digest of it as it comes. So a take
  that was killed is taken back by the next one, or by `parcel.doctor`: what is still as it came goes for good, and what the owner
  changed since goes into the trash. Undo has no hour after which it is too late, as the trash keeps everything. Nothing that was
  here before is changed by a take, as no undo would know how it was: a parcel in which its thing took the place of one that is here
  (`supersedes`) leaves mine as it is, without that link.
- **Until ticket 165** a thing that is here and is not the same stays as it is here (`other`), from whomever the other one is, and a name
  that is taken refuses the whole take until `names` gives another one. What is in the trash here comes back out of it, when it is the same and
  can come back; else it stays there, as what is in personal's trash does, and the report says so (`trash`) with what helps.
- **Nothing that came runs** *(owner)*: no environment is made, no VS Code opened, and no secret of a project is approved. What came
  from someone else asks once before its first run here ("What can run is marked", in the sharing design).
- **A take never looks into another tenant** *(owner, 2 January 2027)*, whatever session it runs in: a tenant sees no other one, and a
  personal session reads none. So toft can't tell that a thing of the parcel is in another of the owner's tenants, and takes it in as
  new: where a parcel goes is the owner's to choose. What personal has a tenant sees, as it always does: that stays personal's
  (`personal`), and is not taken in a second time. A whole tenant is attached as a tenant.
- **A parcel that the owner made in one tenant warns in another** *(owner, 2 January 2027)*, when it is looked at, in a dry run and when it
  is taken in: `PARCEL_FROM_ANOTHER_TENANT`. It is no refusal. It is made of the tenant that the parcel names and of the name of the level one is in, and
  nothing else is read. Personal is another level too, as every tenant reads what is there; what was made in personal warns nowhere, and a
  parcel for someone else names no tenant. The warning says the tenant's name only when the file opened with its password, as
  anybody can write one into a file without.

### Export, detach, attach

- **Export** is a copy: of things, of a tenant, or of personal. The tenant stays.
- **Detach** *(owner)*, in this order, and at each step until the last the tenant is whole and here:
  1. Who has it open? Sessions, jobs, notebooks. It names them, and offers to stop the notebooks. VS Code isn't seen, so it
     asks to close it.
  2. What would be lost is named: logins when there is no password *(owner)*, worktrees outside, commits that are in no branch.
  3. The parcel is written, and **read again from its first byte to its last**. That takes as long again, and is the point of it.
  4. Nobody changed anything since; the tenant is closed.
  5. Its folder and its row go to **Detached** (`TOFT_HOME/detached/`), for 30 days *(owner)*, with its secrets. Its name is free.
  6. The parcel is where the owner wanted it. "Bring it back" works for 30 days without the file.
- **Attach:** a look at what it is, the name (its own, or another *(owner)*), the password. The tenant is made beside the
  others and appears when it is whole. What is bound to a name or a computer is put right: run history's tenant, the buttons
  of VS Code, the notebooks' settings, its number and colour when they are free. What is bound to the *old* computer goes:
  ports, sessions, approvals, trash. Then one list of what is left to do: "2 logins are missing", "3 projects need their
  environment", "`C:/data/crm.db` is not here".
- An archived tenant can be detached and exported too.
- **personal** can be exported and never detached *(owner)*. Its parcel is attached as personal only in a toft where personal is empty;
  else its things are taken in one by one.
- **A backup stays what it is** *(owner)*: a level's copy for the day that something breaks, made often, kept beside. A parcel
  is for taking along. The two share their code: a parcel of a tenant is a backup's copy, in one file, that may be taken in
  under another name.

### Operations

In main. `parcel.detach`, `attach`, `bring_back` and `detached` run at no level, as `tenant.create` does.

| Operation | Tier | What it does |
|---|---|---|
| `parcel.plan` | S0 | What a parcel of these things would hold: needs, links, sizes, what stays out and why. |
| `parcel.export` | S1 | Write it: `things` or the whole level, `for_whom`, `password`, `to`. |
| `parcel.look` | S0 | What a file holds. |
| `parcel.take` | S1 | Its things into this level, with the names that were picked; `dry_run`. |
| `parcel.undo` | S1 | What one `take` brought goes into the trash; `dry_run`. |
| `parcel.detach` | S2 | As above. |
| `parcel.attach` | S1 | As above; `dry_run`. |
| `parcel.detached`, `parcel.bring_back` | S0, S1 | What was detached in the last 30 days; one of them back. |
| `parcel.doctor` | S0 | What a dead process left, a detached one past its 30 days; `repair`. |

In the console: **Export…** and **Detach…** on a tenant, **Attach…** on the Tenants page at Global, which could only read until
now and gets *New tenant*, *Archive* and *Bring back* with them. A file that is dropped goes through the browser and is copied first, one whose path is typed is
not: for a large one the page offers the path first. What is left to do after an attach is a list that stays until it is empty. For things, "As a file" of the Share sheet *(owner: two words, as one is for a tenant and one for things)*, which is in part 2 already with that one tile.

## The browser's spell help *(owner)*

Edge, as it comes, sent something to Microsoft's addresses while one typed in any text field of a page (seen in the trial of draw.io on
1 January 2027, with every way out closed; what it would have sent wasn't seen). So spell help is **off in every field of toft but where a document is
written**: documents, designs, the daily log and the Notepad. There it stays as it is, as a long text is where it helps, and the
console's README says what the browser may send and how to switch that off.

## The inside *(owner)*

The owner asked for code in smaller parts with what they need handed in. It changes nothing that can be seen, so it starts before any
mockup is approved. Each step leaves toft whole, and none is there only to prepare another. No new module in `toft.core`, no new
operation, param, error code or config field.

**The principle:** what a process has only one of, its clock and its programs, is set for the process. What differs from one session to
the next, its modules, configs and run store, goes through the constructor.

1. **One clock.** `toft.core.ages` gets `now()` and `use_clock(clock)`; every module's own `now` and the 67 places that read
   `datetime.now` ask it, and ruff refuses a new one. A test sets one clock for all of toft (`toft.testing.clock_at`). On 1 January 2027 eight
   tests broke for want of it. *Chosen over* a clock handed down as a param: about 190 places have no context to get it from. A call's day
   stays the call's own (`HandlerContext.called_at`). Waits, file times, new ids and other processes stay on the real clock.
   A clock that stands still showed that an undo did not see a change of the same moment: each change of an artifact has an id beside
   its time since, and both are compared (ticket 191; "Undo" under the artifacts, in the first design).
2. **The list of modules is handed in** to the CLI, the tenant commands and the console, as `Session(specs=...)` lets one today; with none
   given it is `modules.MODULES`, read as late as now. `toft.init()` gets no new keyword.
3. **uv and git behind one seam**, `outside_programs` in `toft.dispatch`: `Programs` with `find`, `run` and `ask`, the computer's and a test's
   (`toft.testing.FakePrograms`). Secrets are taken out above it, so toft's own code for that runs in the tests too.
   It was built in storage, as nobody outside it ran them. Since ticket 153 the toolkit does too: uv and toft's own download for a
   zip, which Ctrl-C and Cancel end as they end a project's. A plugin imports no module, so the seam moved to where both can reach it.
   *Chosen over* a seam in `toft.core`, which would take the Windows job objects into core.
4. **The Dispatcher in parts**, private files of `toft.dispatch`, each with what it hides: `Registry` (the rules a module's spec is checked
   by), `History` (how a run is written, and a store that fails), `Frames` (which thread and context belongs to which call), `Cursors` (open
   results, and that a run ends once). One lock, the Dispatcher's, for all but `Cursors`, which has its own: the Dispatcher's is held while
   a handler starts, and a session asks both of its Dispatchers for a cursor, so a slow start at personal would hold up the tenant's batches
   *(ticket 151)*. It goes from 97 methods to 77, as its 41 public ones stay, and from 2,984 lines to about 1,750. *Left out:* `_dispatch` itself in three steps, the most risk for the least gain. It
   can follow when the four have stood for a while.
5. **Who is running** is built with the page Running, as an interface without a caller would be a guess. In a process, `Frames` and
   `Cursors` know what it holds. Across processes the **sessions** module does, which has the catalog, each process's identity and the
   end of a job already: a result that stays open has a row there for as long as it is open. Stop of something in another
   process is a wish in that row, which the clock there that closes unused results reads every few seconds. That clock only says *what*
   is to close; the close itself never runs while the main thread reads.

**What to watch:** two tests of Ctrl-C choose their steps by file name, so code that moves would be tried no more while they stay green. Each
step says how many were tried before and after.
