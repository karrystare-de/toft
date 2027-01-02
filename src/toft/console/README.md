# console: `toft console`, toft's web app

The console is where the owner works with what toft holds, in the browser. It is a caller like
the command line: whatever its page does is an operation, run through a session, so it is
permitted, recorded and shown in run history as any other call.

This folder is its server. The page it serves is written in [`console/`](../../../console/README.md)
at the top of the checkout and built into `web/`, which is committed: using the console needs no
Node.

## Start it

```sh
toft console                    # opens the browser; Ctrl-C stops it
toft --tenant acme console      # opens at a tenant
toft console --no-browser       # prints a link instead
```

Or with a folder of yours as toft's home, from the checkout's own `.venv` (`run.bat` on Windows;
in Git Bash, `run.sh`):

```sh
cd ~/work
/path/to/toft/run.sh -- tenant create acme    # any toft command, with this folder as TOFT_HOME
/path/to/toft/run.sh acme                     # the console, opened at acme
```

A plain `toft` works in its own home, not in this folder: where a hint names a `toft` command,
type `/path/to/toft/run.sh --` in place of `toft`. The page does it in what it tells a new owner.

A double click on `run.bat` runs it in the checkout itself, where it is refused; its window then waits
for a key, so that you can read why. Type it in a terminal, in your work folder.

**Without a tenant yet**, every address shows the same page: **New tenant** (`Alt`+`N`) makes the first one,
and your own level, Personal, with it. Its Today opens then. The command for a terminal stands beside the
button; a tenant that is made there opens by itself, within half a minute. While `TOFT_TENANT` names one
that is not there, the page says so.

Run the scripts from your work folder: inside the checkout they are refused
(`HOME_IN_CHECKOUT`). They set no `TOFT_TENANT`: with one set in your shell, a
session of any other tenant is refused, in the console too.

Ctrl-C, or `SIGTERM`, stops the console and closes its sessions. A job that runs goes on, as when
a kernel ends. A project's tests or debug run don't: the console ran them, so what has not ended 10 s
later is ended, and its run says `cancelled`. Closing the window it runs in on Windows gives it no
time to close them: they show as open until they expire, or until **Finish now**.

**Its address stays the same.** The port is chosen at the first start and kept in
`TOFT_HOME/console.json`, so each home has its own, and a bookmark or a link to a page goes on working. A
tab that was open goes on too: open the link of the new start in the same browser. Until then what you
typed stays in the tab, and it says that the console does not answer.

**A page that got no answer** says why, and **Try again** (`Alt`+`T`) at its top asks for all of it
again. Most of a page is also asked again by itself, some seconds later.

While the port is taken, the console answers on another one, says why in the terminal and on the page,
and tries the first one again at its next start. A second console of the same home does that. For another
address for good, stop the console and delete `console.json`.

## The page

- **Levels.** The switcher has personal, every tenant, and Global. The page's address names the
  level (`/l/acme/runs`), and everything a page asks is asked of that level's session. A personal
  artifact seen from a tenant says **Personal**, with a lock. Global shows counts, never a tenant's
  runs.
  - *Which one you are in* shows in its colour: on the square with its number, on its name, on the line
    under the header, and on the browser tab's icon, which is the tenant's first letter. The name
    stands beside the colour everywhere. A square is a level; a round dot says how a run went, or that it
    goes on, and nothing else has one. What is Personal's has a lock and its name in a tenant, as it can
    only be read there.
  - *Its number is its key*: `Alt`+`1` is personal, `Alt`+`2` the first tenant, `Alt`+`0` Global. A
    tenant keeps its number for good, so a tenant that comes or is archived moves no key. From 10 on
    there is none, and Ctrl+K finds the level by part of its name.
  - *It leads to where you were in that level*: the page you had open there, as far down as it was, for
    as long as this tab of the browser is open. A level that you have not opened yet starts at the
    screen you are on. The key of the level you are in goes to the screen's list.
  - *Archived tenants* stand under **More**, with the day they were archived. Their keys and Ctrl+K
    open them too, and the one you are in stands in the row.
  - *Where the header has no room for all of them* they are one button, with the name of the one you are in.
    It opens a list of them all, archived ones too, with their keys, which work all the same.
- **Times.** A moment is written one way on every page: `today 09:58`, `yesterday 17:52`, `24 Dec 06:30`,
  and `24 Dec 2025` when it is of another year and half a year away or more. Rest the mouse on it for the
  whole of it, with its seconds. They stand on the page of a run alone. What goes on says how long
  (`began today 15:29, for 3h07m`), and an open session what it has left. The clock is your computer's.
- **Light or dark.** The page looks as your computer does, and changes with it. At the foot of the menu you
  pick **Light**, **Dark** or **As the computer**; Ctrl+K has the three as well (`dark`, `theme`). One pick is
  for every level, and the next start, another browser and a backup have it, as it is kept with Personal.
  - *All of it is dark then*, the editor, diagrams, the graph and JupyterLab too. **A picture and the pages of a
    PDF stay as they are**: one that lets its ground through stands on white, as it was drawn for. So does a diagram
    whose text has a colour of its own (`theme`, `style`, `classDef`, `linkStyle`, `rect`, `box`). **What you print
    is light**, and what you save as a PDF, whatever the page looks like; so is a diagram that you copy out of it.
  - *JupyterLab goes with the console* only here, and only until you pick a theme in it yourself (Settings, Theme):
    then it has that one, here and in a browser of its own. toft writes nothing into its settings. To have it follow
    again, pick **Synchronize with System Settings** there.
  - *When it can't be kept*, as another program has Personal's catalog, say, or there is no Personal yet, the page
    turns all the same and says so once: another page, or this one loaded again, has the look from before.
  - *After an update of toft* the look is your computer's until you open Personal once.
  - *The colours that your system gives* (Windows' contrast themes) go before both.
  - While `TOFT_TENANT` holds the console to a tenant, it has the look that is kept, and a pick counts in the open
    page alone. The page that says that a link was used is as your computer is, and the window of
    `toft capture --window` is light.
- **Ctrl+K**, on every page, opens any artifact, screen or other level by part of its name, any
  document by the words of its text, and any operation. What a name matches comes first; of the
  eight it shows, at least four are for texts that match, each with the words around them. When one
  of the two searches fails, the other's matches show, and a line says which part is missing and how
  to mend it.
  Before you type it has the menu's **Pinned** and **Recent**, the way to all that was opened lately, and the saved
  views that you keep there. As you type, those of them that match come first, and a pin that you named is found by the name
  of its list too. The arrows move, `Enter` opens, `Ctrl`+`Enter` opens in a
  tab, `Alt`+`Enter` beside the page, `Esc` closes.
  Start with `>` for operations only. In Global it says how many match in each level, never which.
  - *It looks deeper than names*, a moment after you stop typing (from two letters on): into the SQL of
    saved queries, into tasks (title and description, those left to do first) and into the columns of lake tables,
    with a table's name or its alias before a column too (`orders.customer_id`, `o.customer_id`), and as you copy it
    out of SQL (`"customer_id",`). A whole condition finds the tables by its names, without its values
    (`o.customer_id = 1`).
    Each match shows where it was found: the
    line of the SQL with its number, the words of the task, the column with its type. These stand under all the
    rest, up to four of each, and one that comes late goes under what is there, so no line moves
    under your hand. A place that can't be looked into, as when its search index was damaged, is named with how
    to mend it, and the others show. An edit of a query that you did not save is not looked into. At most 500,000
    columns are kept: past that it says how many tables were not looked into. A table that was just written is
    found within 2 seconds; with thousands of tables, or on a slow disk, it can take up to 30, and as long as it
    isn't found a line says as of when the tables are known. One that toft did not write is found by its name as
    well: it says "no artifact", and opens on its page under Lakes.
  - *When nothing matches*, what is called nearly so is offered, for three letters or more. Only the arrows
    pick one, never `Enter` by itself.
  - *It begins things in plain words*: New task, New note, New document, New design, New query, New initiative,
    New pipeline, New project, New scope, New runtime, Add a profile, Add files, Today's log, Back up now and New tenant. `new`
    shows all that are new, and other words find them too (`upload`, `journal`). What you would say for one marks
    it, in any order and number: `new tasks`, `tasks new`, `add a document`, `to do`, `notes`; an operation's own
    name, such as `docs.new`, stays the operation. Each opens the page and the form that its button opens (a note:
    quick capture), and nothing is made or run before you say so there. `Esc` in that form brings you back to
    where you pressed `Ctrl`+`K`. What you typed for a new task, entry, query, pipeline or initiative stays as its
    draft: a notice says so there, and which page has it. In an archived level it says once, over them, why they can't be.
  - *On this page* has what the page you are on can do, or the side that has the focus: its buttons, and its keys
    that no button shows, as F1 lists them, by their words (`versions`, `copy link`, `to the filter`). One that is called just what you type comes before the
    operations of that word. `Enter` presses one. What ends or replaces something,
    and Run, only gets the focus on its button, so that you see it before you press it.
  - *The last line is a new note* with what you typed. Once everything was looked into, the arrow up gets
    there at once, and `Enter` opens quick capture over the page with your words in it: it is captured when
    you say so. What you had left in that box stands below it. In Global the note is Personal's.
  - *A screen comes first* when what you type begins its name, its number, one of its tabs or another
    word for it: `que` and `Enter` opens Queries, on its Scratch page, and so do `query`, `21` and `sql`;
    `saved` is the list of saved queries, `password` is Vault, `log` is Runs and jobs, `trash` the trash.
    One that is not built yet is found, but not first.
  - *Everything opens on the screen it belongs to*, here, from a link in a document and from what a run
    touched: a query in Queries, a preset in Presets, a scope with its files, a project, a runtime, a
    profile. One that is archived opens on its artifact page, which says so, as another may have its
    name by now. Personal's opens in the tenant, read-only; its projects, runtimes and profiles open in
    Personal, and the line says so before you press `Enter`.
- **Words are found with or without their marks**, here, in every filter of a list and in the rows of a
  result: `doi soat don hang` finds "Đối soát đơn hàng", in any case and any order. What lights up is
  the text's own word. In a search, what has the marks as you typed them comes first (`đối` finds "Đối
  tác" before "Đồi chè"); here, what is called so is before the documents that say it, each in that order.
  A filter keeps the order of its list. A sign between the words, such as the dash of a title you pasted,
  asks for nothing.
- **A field of one line** takes several lines that you paste as one: a space stands where a line ended,
  and a comma in a list of tags. The page says how many lines it was, and `Ctrl`+`Z` in the field takes it
  back. A param of a call and a secret keep their lines.
- **Search and commands** (screen 4) is the same on a page of its own, with filters. It shows the
  best 200 matches, then as many each of the SQL, the tasks and the columns with the line that matched, and
  its filters say how many each leaves (`35+`: that many or more, when there are more than were counted). A table
  that toft did not write is found by its name and by its columns, and says that it has no artifact: so it
  has no tags and no day, a filter by one of these leaves it out, and the page says so. A query, a task and
  a table have no kind and no stage, so none of them stands there while one of those is picked; the page
  says so. What you type to look for something is in
  no address, here and on every other screen, as it may be words of a text that is yours alone. It
  is kept with the page's step in the browser's history, so back, forward and a reload find it
  again, and a bookmark opens the page without it. The filters you pick are in the address.
- **Tools** (screen 26) lists every operation by module, and every kit, with a pen on what changes
  things and the words on what asks twice; one that changes something only when a param asks it to says which ("reads;
  --repair changes"). `Alt`+`Q` finds one by its name, a kit's subject, what its module is about, or
  its help; `Enter` opens the first. Above it are the level's presets, the one that ran last first,
  with what each asks for and how it went, and the operations that were used lately. Each line of a
  list has a menu (`⋯`, or `Alt`+`U` while the line has the focus): open it, copy how to call it
  (`Alt`+`G`), pin its page (`Alt`+`.`), and for a kit get it as a zip.
- **An operation's page** is a form of its params, with the command line's defaults, rules and
  names, each beside the flag or the word it is there (`--kind`, `SCOPE`). It opens at its first
  field. A wrong or missing
  value is said on its field with its fix, and nothing starts until every value is valid. A field
  left empty is not given; two quote marks (`''`) are an empty text, which clears what an operation
  lets you clear. JSON may be pasted with a shell's quotes around it, as the help shows it. What
  deletes or replaces something says so and asks first, naming what it is about; a change of the
  form takes the question back. One of tier S2 (`runtimes remove`, `storage command`) asks twice, and
  the second yes has a key of its own (`Alt`+`Y`), so that `Enter` pressed twice is one yes. A call
  with a profile of an environment runs in that environment, and one of `prod` asks first, each time.
  So does a pipeline with such a profile in one of its steps, a dry run too. Whether a pipeline is a
  job its document says: its form says "runs in main, or as a job in a runtime". While such a job
  runs, the page shows the steps it has done so far, and its run's page cancels it.
  A question also says what `@last` is, and the call gets just that, whatever was touched since.
  **Dry run** (`Alt`+`W`) says what it would do. The call goes on when you leave the page: its run, or its job, is in Runs and jobs. What an operation itself refuses is said in
  its own words, which may name a flag: the flag is beside its field. An answer shows up to 200
  rows of each table, and none over 512 KiB. It shows under the form, with the way to its run; beside
  it are the operation's presets and its last runs, asked for as the page opens or is shown again and
  after a run of it. When rows broke a rule, **The rows that break it are below** goes to them: they
  are in this page only.
- **What a form holds** is a `toft` command with `Alt`+`G`, and a preset with `Alt`+`P`; neither runs
  anything. What you typed and did not run is there when you come to the form again; the browser asks
  before a reload loses it, and **Empty the form** or **Start over** clears it. **Options** are open when something is filled in under them; closed,
  they say what they hold. What is typed hidden goes to the call and nowhere else: a preset
  or a command asks for it each time. So does what run history does not keep, and a form that you come back to
  says which of the two to type again.
- **An operation without a form** says where it starts instead: one that takes rows or bytes, or gives rows
  (`dataset.fetch_all`), in a notebook, one that opens your editor in a terminal. So does a kit that
  toft can't call yet: its page has the command that runs it by itself, and the kits on the same
  subject that have a form.
- **A kit for another computer**: **Get as zip** (`Alt`+`B`), on the kit's page and in the menu of its
  line, for every kit and utility. There are three sizes. **The tool alone** needs uv there, and is one file for
  Windows and Linux; **with uv** downloads the rest there; **with everything** needs no internet there.
  Each says how large it gets, and beside the button stands what has to be downloaded first. What you
  picked last stands there the next time, for every kit and in every level; the first time it is *with
  uv* for Windows. The browser saves the zip. Until it is made the page shows what comes and how much
  of it, and **Stop it** (`Alt`+`C`) ends that; what came whole stays for the next time. Elsewhere in
  the console it goes on, and a notice says when the file is saved. It goes on too when you reload or
  close the tab: then a notice names the kit, and **Save it** in it saves the zip, as no page saves a
  file by itself that it was not asked for. On the kit's own page **Save it again** does that. While one is
  made, another one that needs a download waits, and the tool alone does not. The kit's page then has the
  lines to type on the other computer: **Copy these lines** (`Alt`+`Y`). When
  the download fails, it says why, and offers the size that needs none. Behind a proxy, `HTTPS_PROXY` has to be
  set where the console was started: `toft toolkit doctor --network` looks at its own terminal's.
  toft keeps each zip for 7 days. The kit's page gives it again, and under the list of tools stand all
  that the level has, each with its last day, **Save again** and **Delete** (`Del`), which asks first.
  The settings file in a zip holds names and no values (see [toolkit](../../../plugins/toolkit/README.md)).
- **Artifacts** (screen 29) lists what the level keeps, and personal's beside it, read-only in a
  tenant. Filter by type, kind, stage, level, status, tag, date, text or a broken link, pick the
  columns, sort by one, and **save the view** by a name; its own button keeps it in Ctrl+K too. Five views
  are there from the start: all, building, lake tables, changed this week, and broken links. A view is
  `toft artifacts views`, so the command line has it as well. A date is an age (7 days), so that a
  saved view means the same tomorrow. A list stops at 1,000.
  **Tick** several (`Space` in a row, or the box over the list for all that show) and change them at once in the
  bar at the foot: **Add tags** (`Alt`+`G`), **Remove tags**, **Kind** for documents, or **Archive** (`Del`).
  **See what would change** changes nothing. `Ctrl`+`Enter` in the bar makes the change, up to 200 at once, with one
  **Undo** for all. What another window changed or removed since you ticked it stays as it is, and the notice names it;
  what is ticked and no longer in the list is not changed, and the bar says how many those are. **Select none** is
  `Alt`+`C`, and other filters untick all.
- **Tags** are offered while you type one, wherever that is: `perf` offers `oracle/performance`. The arrows go
  through them and `Enter` takes the one that is marked; with none marked, `Enter` makes the tag that you typed. A
  tag that is there already in other letters keeps its own: `Oracle` becomes `oracle`. Beside a list stand
  the twelve that are used most, and **28 more** has the others by name. In a filter `#lake` finds what `lake` does.
- **An artifact's page** has what it is, its links both ways, and the runs that touched it. Tag it,
  describe it, move its stage, archive or supersede it, link or unlink it: each is a run, and
  **Undo** takes back that one change, or says that it was changed again since. `Ctrl`+`Z` and the run's
  page have it for an hour (see **Undo** below), as `toft artifacts undo RUN_ID` does. Until then what the change
  replaced, such as a description, is in the level's catalog; after it, in no file of toft's (see
  "Undo" in [artifacts](../artifacts/README.md)). Of one whose scope, table, document or library file
  is in the trash the page says so, and until when it is kept, and leads to where it is restored: the
  level's Trash, with its name looked for, or the document's own page. **Unarchive** and the stage wait
  until it is back, as they would bring nothing back.
- **Today** (screen 1) is where the console opens: today's schedule, the tasks that are due or carried
  over, today's log, what runs and what failed, and beside them the Inbox, the pipelines to run again and
  the last backup. `toft today` prints the same.
  - **Start here** stands over all of it in a tenant that is not set up yet: a profile (`Alt`+`P`), a lake
    (`Alt`+`L`), what you bring from Personal (`Alt`+`G`) and the first backup. Each opens its form over the
    day. A line is ticked when the thing is there, whoever made it, and not because you pressed something; it
    says then what there is and what that still lacks (a profile that was never tested), and leads to its
    screen. A lake whose folder is gone is not ticked, nor a backup that is not whole: the line says why. One
    that can't be read says **not known**. What is missing has its command, whole, to copy: a terminal asks for
    the names it needs. *From Personal* lists your queries, pipelines, presets and templates, and its search
    finds those that are not listed too. Each has **Use here**: one copy, with one **Undo**. The card shows
    while something is missing. When the last of the four comes, it says that the tenant is ready for work, or
    what is still to do. **Dismiss** (`Alt`+`W`) puts it away, which **Undo** takes back. Later the tenant's page, under Tenants and settings,
    has **Show it again** (`Alt`+`S`). Personal and an archived tenant have no such card.
  - *A part that is not known says so* in its own place, and the line under the title names the tasks,
    failures or jobs that are not known. "Nothing" is said only when that was the answer. What stood there
    before stays, with the time it was so. A part of which only some could be read says that there may be
    more. One that comes back from the background, or whose answers stopped coming, says **As it was at**
    until the new answer is there.
  - *The schedule* has the day's entries by the hour, with what is over, **on now** and **next**, and a line
    at the time it is. **Join** opens the address of one, which its tip shows whole; `Alt`+`C` does it for
    the entry with the focus. Of a long day what is over is left out first, behind **Show more**.
  - `Alt`+`F` goes to the first task. On one, `Space` marks it done, `Alt`+`O` moves it to tomorrow and
    `Enter` opens it. **Chase** in front of a task: it waits for somebody, and the day to ask them has
    come. It is never counted as late, on any page. Each change has an **Undo**.
  - *A task about a pipeline or a preset* shows how that ran last; `Alt`+`R` opens the form to run it.
    Once that run ended well, its notice asks whether the task is done, if it is still to do: `Alt`+`D`
    says yes.
  - *A tick in the plan* marks the task that the line links to done as well, and one Undo takes both back.
    The focus goes on to the next line. Ticks are made one after the other, in the order they were
    pressed; until then a row says that it is being ticked. A line that links to two tasks is ticked by
    itself, and says so. So is one with a title that two open tasks have: their marks lead to each. One
    whose task's state is not known can't be ticked until it is.
  - `Alt`+`N` adds a line to the log, with its time. When there is no log yet, it starts today's and opens
    it. The log is edited on its own page.
  - *A running job* shows the end of its log as it is written; `Alt`+`C` cancels it, after a question.
  - *Failures* are those of the last three days. When you were away for longer, they go back to your last
    visit. **Seen** takes one away, from the counts too, and **All seen** the older ones that stand there,
    and no other. One after which the same call went well is not in the list: the line under the title says
    how many such there are ("2 failed and ran well since"), and a press on that shows them below the
    others, or puts them away. What you typed and toft refused at once, such as a wrong name, is none: a line
    says how many such calls there were, and opens the failed runs, which they are among.
    `Alt`+`R` runs one again, and **Note in log** begins a line about it.
  - *What it shows may be a little old:* a task or an entry 30 seconds, the pipelines 5 minutes, the backup 10. A part
    that could not be read, or not all of it, is asked for again after 15 seconds. What
    you change yourself shows at once. Global shows how many of each every level has.
- **Quick capture** (screen 3): `Ctrl`+`Shift`+`Space`, on any page and also over a form or from a text,
  or **Capture** in the header. Type the thought and press `Ctrl`+`Enter`: nothing else is asked. It
  goes to the level you are in, which the box names; from Global to Personal.
  - *What it is* follows what you type: an address alone is a link, a pasted picture or a file is a
    file, anything else a note. `Alt` and a letter say otherwise: `N` note, `T` task, `E` idea, `L`
    link, `F` file, `G` a line in today's log, with its time. When the box chose, it says so, and one
    press takes that back.
  - *The next thought* need not wait: press the key again, or type on, while the last one is being saved.
  - *A day, `!high` and `#tags`* at the end of the first line are read, and show as chips; a press on
    one puts its words back into the title. In a note a day stays in the title: `Alt`+`T` makes it a
    task.
  - *What you typed stays* when you close the box, when saving is refused, after a reload and when the
    console stopped: the box begins with it the next time and says so. A file is on that page alone
    until it is captured, and the browser asks before you lose it.
  - *Over a run, a table, a query, a document, a design or a file* it is about that, and is linked to it:
    "About: this run" (`Alt`+`B` takes it off). **Make a task…** (`Alt`+`F`) on those pages opens the
    box for a task about it; on a run that failed the task says what to look at. A design and a file
    have it under **More**, without the key.
  - *Keep it open for the next one* (`Alt`+`K`) is for several thoughts in a row: each leaves the box
    at once, and what could not be captured stands below it with the reason.
  - *From another program* a small window does the same, whether or not the console runs: `toft capture
    --shortcut` gives it a key ([how](../capture/README.md)). It begins in the level that you opened last in
    the console, or whose page you came back to.
- **Inbox** (screen 2) lists what you captured in this level and have not sorted, the last one first.
  Beside the list is what the capture could be, with the reason: a suggestion is made by rules on this
  computer ([how](../../../plugins/inbox/README.md)), and nothing is filed by one until you press.
  - `Alt`+`Q` or `↓` goes to the rows. On one, `Alt`+`S` files it as the card beside says and goes to
    the next, `Alt`+`F` skips it, `Del` deletes it, `Alt`+`K` picks another kind, `Alt`+`N` an
    initiative and `Alt`+`L` a link: `Enter` takes the one that is marked. The card has its title, its
    tags and, for a task, its day, filled in with what the capture says; change what is wrong before
    you file it. `Enter` on the row opens its page.
  - `Space` ticks rows, and the card is then for all of them: `Alt`+`W` says what would change. **Sort
    all by their suggestions** (`Alt`+`G`) files up to 100 that have one.
  - Nothing asks first: each change, of one or of a hundred, has one **Undo**. A deleted note or file is
    in the trash for 30 days, a task is dropped. What can't be filed as you asked stays, and the notice
    says why.
  - What waits says **unsorted** in Tasks, in Artifacts and on its own page, where **File it as it is**
    takes it out of the Inbox. **Unsorted** is a filter of Artifacts and of the search. Personal's
    captures are sorted at Personal. Global shows how many wait in each level.
- **Tasks** (screen 6) starts with what is late or due today, beside what waits on others, sorted by the
  day to ask for it again. Once that day has come, the task stands in Next too, as **Chase: WHO**, and once
  it has passed the task says since when it is **to chase**, wherever another says how late it is. The
  filter **Today** leaves such a task out, as others have it to do. Under it is every task, on a board with a column for each status, or in a list (`Alt`+`B`). Drag a card to
  change its status; by keyboard `Space` picks it up, the arrows move it, `Space` sets it down and
  `Esc` puts it back. A card set down on Waiting asks what it waits for. In the list, tick several
  tasks and give them one status, day or priority, and see what would change first. One that somebody
  changed since you ticked it is left as it is: the notice names it, and it stays ticked. **All late
  to**, under Next, moves what is late to one day. A task that repeats goes to its rule's first day
  from then on. What is closed shows for 7 days, and longer when you ask. A page shows 2,000 tasks at most, what is to do first; then find one by
  its title in the terminal, as the page says.
  By keyboard, `Alt`+`F` goes to the first of what is late or due today. There `Space` marks a task done,
  **Tomorrow** (`Alt`+`O`) moves it and **Day…** (`Alt`+`G`) asks for another day. Each leaves an
  **Undo**, and the next task has the focus. For half a second that one takes none of these keys, so
  pressing twice changes one task, and `↓` stays on it: the step was taken already. `Space`, `↓`, `Space`
  marks two done, however quick. A key that is held
  changes one task too. A task that is still due after you gave it a day keeps the focus: there an `Enter`
  too many opens its page.
- **A task's page** has its status, day, priority, repeat rule, description, subtasks, tags, links
  and runs. Search, Ctrl+K and links open it for a task. Each is changed where it stands: a day is
  typed as on the command line (`fri`, `24 Dec`). A day, a rule and what it waits for are kept when
  you leave their line. A description is a draft until you save it, and a title, a tag or a
  subtask that you have not saved is there when you come back (see **What you type in any form** below). Every
  change is a run, and its notice has **Undo**, as `toft work undo RUN_ID` does it. A task is archived
  on its artifact's page.
- **What you type in any form is there when you open it again,** for the same thing: after `Esc`, Back,
  another page and another level. A notice says that it is kept and not saved, with **Discard**; **Start over**
  in the form empties it. It is in this tab alone, so the browser asks before a reload or a closed tab
  loses it. A password, a key or a passphrase is never kept: the form says so, and has the rest.
  - *Quickly one after another:* while a form is being saved, its key or the first thing that you change in it, by
    a letter, `Backspace`, a paste or `Ctrl+Z`, begins the next one, empty, in the same box. When the first is
    refused, it is there as you sent it, beside the next one. In a title, a name or another edit of one thing there
    is no next one: you type on in it, and `Enter` saves the rest.
  - *Somebody else changed the same meanwhile:* the form shows what it says now beside yours. A title, a day, a
    source and a profile are saved over it, and the notice says what was there.
  - *Files that toft refused* are given again: **Add files** then has the titles, the source and the tags that you
    typed for them. You can give them one by one: the source and the tags
    stay for those that are still to come. And you can pick a file that you named by its path before: toft knows it by
    its name and size. They never go to other files by themselves. When the form has another file in it, they
    wait beside it as "Not done, and still here", until you press **Put it in the form** or **Discard**.
- **What you type is kept as a draft too,** where it is a task's description, a new task or initiative,
  an initiative's goal and days, an artifact's description or a table's note: as a draft, two seconds
  after a letter. `Esc`, another page, a reload and a stopped console keep it, and nothing of it is
  saved. The page says what is typed there and which button has it. **Discard** throws it away, with
  **Undo**; a save drops it, and the save's **Undo** brings it back. You may close the tab as soon as
  you pressed `Ctrl`+`Enter`: the console ends the save, and no draft of it stays.
  - *A day that toft can't read* is said at its field, and the rest of the form stays as it was typed.
  - *Somebody else changed the text meanwhile:* the form says what it is now, and saves over it only
    when you press **Save mine over it** (`Alt`+`Y`), or **Go on with mine** for a goal.
  - *Typed in two tabs at once:* the one that comes second shows both, as for a query.
  - *Undo of a save while something else is typed there,* as the next new task: the first text would be
    kept nowhere, so the first press says that and does nothing, and the next one undoes it.
  - *Another text takes the place of yours,* typed in another tab or brought back by a restore: the
    notice says so and stays until you hide it. Its **Undo** has yours again, for as long as it shows.
  - *A line with a password or a token* is not kept: the form says which one.
  - *What it was typed for is gone,* as after the restore of a backup that is older: its page has **Copy
    what you typed** (`Alt`+`Y`), and any other page says that the text is on this page only, with
    **Copy it** and **Let it go**. A table's note stays a draft without its table, and belongs to that
    table alone: it moves along when the lake gets another alias. A page of the table's name of then,
    gone or another table by now, shows it with **Copy it** and never puts it in its own form.
  - *toft was updated while the page was open:* its top says so within half a minute, or as soon as
    the new one does not know what the page asks for: reload it (`F5`). Every draft is kept. When
    something you typed is not, it says to copy that first, and the box beside the text has **Copy it**.
  - *The browser is killed:* what you typed in the last two seconds is lost. A tab that is closed
    sends them as it goes.
- **A line that adds a task,** on a task's page and an initiative's, reads a day (`fri`, `24 Dec`),
  `!high` and `#tags` at its end. What it read shows as chips while you type, and one press puts one
  back into the title. What the chips show is what is saved, also when midnight comes between; and the
  notice says each word that was taken, as you may press Enter before a chip shows. Where a word may
  belong to the title it stays there (see [work](../../../plugins/work/README.md)).
- **Initiatives** (screen 8) lists a level's, and personal's beside them, read-only in a tenant, by
  status: when each moved last and what that was, in amber after 7 quiet days, and what comes next
  in it. An initiative moves when something that belongs to it does. A done one stays until you
  archive it; **Archived ones** shows those.
- **An initiative's page** has its goal, its next tasks with a line that adds one, what moved it, and
  all that belongs to it by type. **Link something** (`Alt`+`L`) finds it by part of its name, `×`
  takes it out, and neither changes the thing itself. **Edit** (`Alt`+`E`) sends only what you changed;
  a day that you empty is none. `Del` archives it, and `Alt`+`W` brings it back. On a task's page and an
  artifact's, **Put it in an initiative…** (`Alt`+`N`) puts the thing in one, in place of the one it was in.
- **Schedule** (screen 7, `G` then `C`) shows a week or a month (`Alt`+`B`): meetings, deadlines and time
  blocks, the tasks that are due, and personal's entries, which can only be read in a tenant.
  - *The line at the top* says what is on now and what comes next, with **Join** (`Alt`+`C`) and
    **Meeting notes** (`Alt`+`E`): that day's, which are made when there are none. In the week
    these two are of the entry that has the focus. Join shows the address before you open it, and only
    your press opens it.
  - *Press an empty hour,* or **New entry…** (`Alt`+`N`), for a new one; press an entry to change it. The form
    says below the fields what it read (`Fri 25 Dec 14:30-15:30`), what else is on then, and the next
    days of one that repeats. What you type is kept, as everywhere.
  - *To move an entry,* drag it, or press `Space` on it, then the arrows: a quarter of an hour, or a day.
    `Shift` with them makes it longer or shorter, `Space` or `Enter` sets it down, `Esc` puts it back.
  - *One that repeats* asks whether you mean that day alone (`Enter`) or **Every one** (`Alt`+`Y`). A day that
    was changed by itself stays when the others change, and the answer names it. The form lists them
    under *Days of their own*, each with **Make it like the others**.
  - *Times are this computer's.* An entry of another time zone says which, and one that lasts through a
    change of the clocks says so in its box.
  - *Beside this week and the next ones* stand your **free hours**, each one press from a time block, and what is
    **due with no time set aside**, with **Find an hour**.
  - **Import .ics…** (`Alt`+`S`) takes an `.ics` file, picked, dropped or by its path. It shows first
    what it would add, what is here already and what it leaves out, and why. Nothing here is changed by it, and
    toft keeps no tie to the calendar.
- **Tabs, and two pages side by side.** `Alt`+`A` opens the page in a new tab, `Alt`+`J` beside
  itself, and `Alt`+`V` goes to the other side, into the text if that is where you left it. Each side has its own back,
  and the keys work on the side you are in. A document that is open on both sides is one text: the second side opens at
  the line you are at, what you type on one side is on the other at once, and it is saved once. The tabs of a level show in that level only. They are in the page's memory:
  a reload leaves the page you are on. Two pages need a window of 1,000 px: in a narrower one, `Alt`+`J`
  and `Alt`+`Enter` open a tab and say so. When you make a window with two pages narrower, the one you are in
  shows, `Alt`+`V` shows the other, and nothing you typed in either is lost.
- **A screen opens as you left it**, the next day too, in each level by itself: the filters you picked,
  its order, its columns, board or list. When a filter hides something, a line over the page says so
  ("Opened as you left it: Status failed"), and **Show all of them** (`Alt`+`X`) takes the filters off,
  as **Clear filters** does. An order and a view stay.
  - *A link, a bookmark, back and a reload* show what they say, and nothing that was kept. What they
    brought is not kept either: only what you pick on the page is.
  - *What you type to find something* is never kept, and open tabs do not come back.
  - *A filter on something that is gone*, such as a tag that nothing has any more, is left out, and the
    line says which.
  - *A day is not kept.* The schedule opens with this week, or with this month when you left it as a
    month.
  - *What speaks of all of something shows all of it*: "All tasks" or "Sort now" on Today opens the list
    without the filters you left there, as a level's count in Global does.
  - *When something else is writing in the level*, as a backup is, a pick may not be kept at once. Your page
    goes by it all the same, and it is kept with the next thing you pick.
- **The menu** has what you come back to at its top, **Pinned** and **Recent**, and under them the screens of the level in
  eight groups. Those are closed, but for the one of the page you are on; one that you open stays open, in that level. A closed
  one shows how many runs there are now and what Doctor found, as its screens do.
  The name **toft** over it leads to all levels, as `Alt`+`0` does. There the menu has the pages of Global and then each level.
  - *Pin a page* with the pin beside its title, or with `Alt`+`.` wherever you are on it, also in a text. The same again takes the
    pin off. Any page that has a title can be pinned: a screen, a list with the filters you picked, a document, a table, a run,
    a day. One of Personal's can be pinned in a tenant. Twelve can be pinned in each level, and an archived one takes none.
  - *`G` and a number* from 1 to 9 opens the pin with that number.
  - *Move a pin* with the mouse. With the keys `Space` picks it up, `↑` and `↓` move it, `Space` sets it down, and `Esc` puts it
    back. `F2` on the pin of a list with filters gives it a name of your own; every other pin has the name of its thing. The list
    then says **pinned as** and that name beside its title. A pin that you let go beside the menu is set down where it shows.
  - *Recent* has the last eight pages that were open for two seconds, so a walk through a list leaves no trail. What is
    open now is not in it, nor what is pinned. It stays as it is while the mouse or the focus is in the menu. One that you come back to counts
    again, so a tab that is open for days was opened on each of them. `Alt`+`.` on a line pins it.
  - *All of them* is the last 100 by day, to look one up in by a part of its name or by its kind. **Forget recent** there empties the
    list of this level. It asks nothing and has an Undo, for an hour.
  - *What is in the trash* is in neither list, and is back with its **Restore**. A pin of what is gone for good is struck through: open it, and
    the pin is taken off, and you are offered the search.
  - *What you change* shows in both lists at once: a name, a restore, an Undo. What another tab or a terminal changes shows within
    half a minute, or as soon as you come back to the tab, also when the menu is folded.
  - *When you go to another level* before a pin is kept, it is kept in the level where you pinned it, and the notice says which.
- **Fold the menu** with its own button, or `Ctrl`+`\`, for every level, until you open it again; the key works inside a
  text too. The button to open it stands before **Back** then. It scrolls by itself, so the head of a page is what you see first after a
  click in it.
  - *In a window under 1,000 px* it is a drawer over the page, closed at first. The same button and key open
    it. It closes as a page opens, and the page has the focus; `Esc`, the key or a click beside it closes it too.
    When you close it, the focus is back where it was, also in the middle of a text. How you left the menu holds
    again once the window is wide.
  - *While it is not there*, the header still says what runs, the number on **Menu** is what Doctor found, and
    `G` shows the letters of the screens. **Light or dark** is in Ctrl+K, too.
  - *On a keyboard that has `\` only with `AltGr`*, as a German one, the browser never hears `Ctrl`+`\`. Press the
    button, or type `menu` in Ctrl+K: **Fold or open the menu**.
- **A narrow window**, and a large zoom, which is the same to a page. No page scrolls sideways from 700 px on; a
  wide table does, in its own box.
  - *Filters* stand beside their list where the page has 1,000 px, and stay there as it scrolls. In less room they
    are behind the button **Filters**, which says how many are picked. `Alt`+`F` opens them, `Esc` closes them,
    and the key of each filter opens them at that one.
  - *Runs* say the environment beside **Runs in** where the page itself has 800 px or less: in a window of 700 px,
    or in one of 1,024 px with the menu beside the page. At 860 px it has its column, as in a wide window.
- **What stays while you scroll**: the header, the field with the filter and what stands in its row, and under
  them the head of the table, also in a table that scrolls sideways. When you pick a filter or type in its
  field, you see the first rows of what it leaves; opening **Filters** or **Columns** moves nothing. In a window less than 480 px high only the header stays. In a browser
  other than Edge and Chrome the head of a table that scrolls sideways may go up with its rows; all else stays.
- **Projects** (screen 24) lists the level's own projects: kind, stage, purpose, how the last lint
  and test ended, where git stands and the Python. Filter by kind or stage, or type part of a name.
  What git says comes a moment after the rest. **New project** (`Alt`+`N`) is a form of a project's
  config: only the name is needed, and what the template lays down is said below it. When a folder of
  that name is there already, the form says that the project takes it over, and what is kept.
- **A project's page** has its status, read from its own files as `toft storage project_status` reads
  it, its README, its files to look through, what it is linked to, and the secrets it asks for. Looking
  records no run and asks nothing of the network: which packages have newer releases is what you last
  asked for, with when that was (**More**, **Show outdated packages**). A project is worked on in
  VS Code: **Open in VS Code** (`Alt`+`O`), and without its `code` command it says how to have it.
- **What a project's buttons do** is one operation of storage each: lint, format, the tests, a task you
  pick, a debug run, a build, a sync, a lock, packages, the Python, the
  context package for coding agents (**More**). **Update from template…** and **Reset…** (`Alt`+`W`) show first what they would add or delete. Each is a run, and
  shows below the buttons with its log as it is written, until you put it away; two may go on at
  once. Leave the page, or load it again, and what still runs is there when you come back, also what
  a terminal or a notebook started. **Cancel…** (`Alt`+`C`) ends what waits for a program, and toft
  puts the project's `pyproject.toml`, `uv.lock` and `.python-version` back. It is not there while an
  end would leave files half changed, as in a build or a format. A reset keeps the venv it has until
  the new one is whole. What fails, or was stopped, says so with how to fix it. A git command or any
  other command is on Tools, or in a terminal.
- **Approve secrets…** (`Alt`+`K`) shows each variable's name beside its vault profile's name, and
  approves those once you say so: no value is ever in the page. When the project's file asks for
  others by then, nothing is approved, and the page shows what it asks for now.
- **Runtimes** (screen 27) lists the level's runtimes: whose each is (made by hand, by a call, or for
  a pipeline, which it links to), its features, status, last use and expiry, and its size, which is
  counted beside the page. Below them is what Doctor finds wrong with each, with the command that
  fixes it, and beside them the package store. **Doctor** (`Alt`+`R`) runs it as `toft runtimes doctor`
  does, **What would go…** (`Alt`+`W`) shows what a clean-up would remove, with why, and **Download
  ahead…** (`Alt`+`L`) fills the store before you go offline.
- **A runtime's page** has its `runtime.toml`, the packages in it with whether a lock pins each, and its
  last runs. **Doctor** starts the runtime and looks inside it. **Reset…** (`Alt`+`W`) shows what it
  would rebuild first, then waits a minute at most for the runs in it (`RUNTIME_BUSY`: nothing was
  changed). No change of a runtime can be cancelled: ended halfway, it would be broken. **Remove…** asks twice; the default runtime can only be reset.
- **Runs and jobs** (screen 28) lists a level's runs, live and past, 50 at a time. Filter by
  status, where a run ran, module, environment, what started it and when; or type words, in any
  order: of an operation, of what it was about, of its error, or the start of a run id. A run that
  failed says the code and the first sentence of its error in its row, and is found by both:
  `ora-01555 orders`. Text with `=` is a param that run history
  keeps, as `toft runs list --where` takes it: `table=sales.orders`. Back, forward and a reload
  keep the filters; back and forward keep the older runs you loaded and your place in them too.
- **A run's page** has its params (sanitized before they were kept), its result or why it failed
  and how to fix it, its child runs, the artifacts it touched, and its log. A running job's log
  follows it; **Earlier** goes back through a long one. **Find** (`Ctrl`+`F` in the log; elsewhere on
  the page that is the browser's own) looks through the whole log, also what does not show here: type
  words of a line, in any order. `Enter` goes to the next one and `Shift`+`Enter` back, round the
  ends, and it says which line it is and how many there are. The code of a colour shows as `^[[31m`,
  and its `^[` is not found: type the words beside it. A log that is followed is paused at the
  line; a long search says how far it is, and `Esc` stops it. **Cancel job** is `toft runs cancel`,
  whichever session started the job. A call that this console started and that waits for a program,
  such as a project's tests, has its log and **Cancel run** there too. The notice says how the run
  ended, which may be before the cancel came. A run that goes on says how long it usually takes,
  once its operation ran three times on the same thing and those took about as long. **Undo**
  is there for as long as what it changed can be taken back, also when a terminal or a
  notebook made it. **Where rows broke a rule**, run history has how many and never which. The page
  says so, and how to see them: **Check again to see them** checks the table once more and shows them
  there; a pipeline's run leads to a dry run on its pipeline's page; a write is made again where it was
  made, as only that has its rows.
- **Re-run** (`Alt`+`R`) is `toft runs rerun`: the same call, as a new run, which the notice opens.
  It starts at once when run history kept all of it, and otherwise shows the operation's form with
  what was kept filled in and what was dropped to give again: a secret, bind values. What deletes or
  replaces something asks first, each time. When the answer to it is lost, pressing it again asks for
  the same call, and starts no second one. A pipeline's run, made again, is of its latest revision, unless
  another one was picked for it. A date word (`@yesterday`) is the day it was in that run: such
  a run opens the form, which says the day, and asks for it when history has none. The run's page says
  under its params which day each was.
  **Re-run last failed** does it for the newest run of the
  level that failed. An operation the console never runs says so, with the command to type.
- **Change and run again**, beside it, always opens that form, with what the run was given filled in,
  and starts nothing before you run it: change a date and run it. What run history did not keep is
  empty there, and says why. What you typed there before and did not run is there again, and it says so;
  **Start over** has what the run had. A **Re-run** that opens a form keeps what you type in that form the same
  way, and neither has what you typed in the other. The last runs on an operation's page, on Tools, have it too. No form
  shows the rows of a cursor, so neither button can be pressed for the run of a text on the Scratch
  page. It says to put the text in the box there again, where production is asked about. That of a
  saved query, or of a lake's table, names the page to run it on.
- **Copy as command** (`Alt`+`G`) puts the `toft` command that makes the run's call on the clipboard,
  for bash and PowerShell alike. What history dropped stands there as `<password>`: type it in its
  place. Copied from a console that `run.sh` or `run.bat` started, it works in that folder only.
- **Presets**, the third tab, are calls kept under a name: the level's own, and personal's to read.
  **Save as preset** (`Alt`+`P`) on a run's page keeps that run's call, and **Save as preset…** on an
  operation's page the one its form holds, with a description if you give one. A name that is taken
  is refused; **Replace it** gives it the new call, and toft keeps no copy of the old one. A preset's
  page is its
  operation's form, filled in; a run of it is a run like any other. Of a call that was a dry run the
  form says so, with `dry_run` as a field to take away for a real one. One of personal's runs once a
  copy of it is taken (**Use here**). To take one away, archive it on its artifact's page (**Undo** does
  it right after
  a save). See [runs](../runs/README.md).
- **Open sessions** is `toft sessions list`. **Finish now** is `toft sessions finish`: it ends
  what a dead kernel left. A session that is still open somewhere is left as it is
  (`SESSION_LIVE`): close it there.
- **Tenants and settings** (screen 32) has every tenant, active and archived, and personal. Make one,
  archive one that is finished, or bring it back: each is a run in that tenant's own history, and
  **Undo** takes back an archive. It asks before it archives, and says how many runs still go and how
  many jobs have ended and wait to be collected: they wait until the tenant is back. A new tenant gets
  the lowest free number and the first free colour, which its form says beforehand, and its Today opens with
  what to do first (**Start here**). **Colour** gives a
  tenant another one, archived or not: the arrows and `Enter` pick it. One that another tenant has is
  swapped with it in one step, and **Undo** swaps them back, unless either colour
  changed hands again since. The
  tabs that are open follow at once; a change made in a terminal reaches them within half a minute.
  The list says when each was **last active**: when something was last done in it, whoever did it. A
  tenant's page says it too, and what the tenant **holds**, which comes a moment later, as counting the
  files reads every folder of it. Both are the numbers of `toft tenant overview` ([tenants](../tenants/README.md)).
  A tenant's page says whether **Start here** stands on its Today and how much of it is there, never what,
  and shows it again when you put it away.
  It has the tenant's **promote word list**, in the tenant's own level only: any other level has
  how many words there are. When another page or a terminal changed the list while you typed, nothing
  is saved until you say whether to bring that into yours. Global shows the same and changes nothing.
- **Global schedule and metrics** (screen 34, `Alt`+`0`) has personal and every tenant side by side, the
  archived ones too, in counts, sizes, days and lengths of time: no name, title or text of what a tenant
  has is on it, and nothing on it changes a level. It shows
  - what the files of each take now, what of it is lakes, and how much those grew this month or the last
    one (`Alt`+`W`). The sizes come one level after the other, as counting reads every folder;
  - the **hours** of that month in meetings and in time blocks, up to now;
  - what each holds: when it was made and last active, its documents, tasks, projects, lake tables and
    runtimes. A level's name leads to it;
  - the **week** over all levels but the archived ones: personal's entries with their titles, a tenant's as
    its name and a length, each in its level's colour. Over it stands what overlaps: one of personal's
    that takes no time, as a birthday, says so and overlaps with nothing. `Alt`+`P` and
    `Alt`+`F` go a week back and on, `Alt`+`O` to this one. A day's name opens that day as a list, with what
    each entry overlaps and which half hours are free, and `Alt`+`B` goes back to the week. A tenant's entry
    leads to that tenant's schedule: which one it is, only the tenant knows. When a level's entries can't
    all be read the page says so, and says no hour to be free;
  - **trends** of the last nine weeks or fifteen days (`Alt`+`Y`): runs, tasks, documents, lakes or hours
    (`Alt`+`K`), as bars on one scale for all levels, over the numbers that they are drawn from. `–` is
    before a level was made or after it was archived, `?` is what can't be read now, and `≥` a job time
    without the jobs that were killed or still run: nobody knows how long they worked. A failed run
    counts also when it ran well later, which Today leaves out.

  What you picked is in the address. The numbers are those of `toft tenant overview`, and the tenants' part
  of the week that of `toft tenant week` ([tenants](../tenants/README.md)): each level counts its own,
  nothing of it is kept, and opening the page records no run. What can't be read is said at the top with
  what helps, and what only another program holds up is asked for again after 15 seconds. While `TOFT_TENANT`
  is set to a tenant, that one and Personal's numbers are all there is, and Personal's entries are not in
  the week: the page says so.
- **Promote** (screen 31) takes what you wrote in a tenant to personal, as copies. Tick documents,
  queries, pipelines, presets and projects, and **Scan them** (`Alt`+`S`): that is a dry run, and each
  thing shows what gives the tenant away, beside its text. Put something else in its place, edit the
  copy (`Alt`+`E`), or leave the thing out (`Alt`+`L`); the original never changes. Scan again after a
  change. **Confirm** (`Ctrl`+`Enter`) works once nothing is open. A credential that was found is covered: its
  text never reaches the page. What you change is kept while you look at other pages, and in this tab
  alone: a reload asks first, and then it is gone. Personal and Global say which tenant to start in. See
  [tenants](../tenants/README.md#promote-take-what-you-wrote-to-personal).
- **Use here** (`Alt`+`N`) stands on the page of each query, pipeline, preset, document and design of
  personal's in a tenant, on its artifact's page, and on its card in Tools: a tenant reads what
  personal has, and runs and changes only its own. It opens a box that looks first: the name the copy
  gets here (a free one when that is taken), what the thing names that the tenant doesn't have, with
  the way to get each, which revision of personal's the copy does not keep to, and the copies there
  are. **Copy it** (`Enter`) makes the copy and opens it;
  **Undo** archives it. The copy's page says what it was made of and at which revision, and **see the
  change** shows what became of that one since, or the line says why that can't be read now. The copy
  stays as it is. See
  [tenants](../tenants/README.md#use-here-take-a-copy-of-what-personal-has).
- **Knowledge home** (screen 9) lists the level's documents, and personal's beside them, read-only
  in a tenant. Filter by kind, stage, level, status, tag or part of the title, and sort by either
  heading. **Without daily logs**, under the kinds, leaves those out, and the page opens so again until you
  press it once more. Two letters or more are looked for in the texts too: under the documents whose title has them stand
  those whose text has them, each with its line, and none stands in both. `↓` walks through both, and `Enter`
  opens a text at that line. A text is found by how a word begins, a title by any part of it; one that has some of
  the words in its title and the others in its text is the last of those. A draft is found once
  it is a version, and what is in the trash by its title alone.
  - **Save current view** (`Alt`+`E`) keeps the filters and the order by a name, over the list from then on; the
    one that shows can be kept in Ctrl+K, or deleted. It is a view of Artifacts too, of documents alone.
  - Tick several documents to tag, archive or give them a kind at once, as in Artifacts. A design keeps its kind,
    and so do a log and a week's review.
  - Beside the list stand **Pinned** and **Recent**, as in the menu.
  - **New document** (`Alt`+`N`) makes one from its kind's template and opens it, for an initiative of the level
    if you pick one.
  - **In the trash** shows until when each can be restored. The console deletes for good what is over its 30
    days (`toft docs gc`) each time it starts, in personal and every tenant that is not archived. A level where
    that fails stops nothing: the terminal says so, and so does its trash.
- **Templates** (screen 14, `G` then `M`) lists what a new document of each kind starts with, and whether that
  is toft's built-in one or the level's own. Open one to change its text, its sections and its fields.
  What you type is kept as a draft and is no template before **Save** (`Ctrl`+`S`). A document that is
  there never changes with its template. In the text, `{{date}}`, `{{title}}` and `{{initiative}}` are
  filled in when a document is made: the buttons above it put one at the cursor, and **A new one, made now**
  shows what comes of it. A save with another word in double braces is refused, with its line and the
  nearest word that there is. `Alt`+`↑` and `Alt`+`↓` on a heading move its whole section, `Alt`+`S` adds one
  and `Alt`+`F` adds a field, whose word each document of the kind then has beside its text. **Back to the
  built-in one** (`Alt`+`W`) has an Undo, and every version that was saved stays under **Versions**:
  **Put it in** has its text back in the editor, for you to save. When another window saved the template
  meanwhile, yours goes over it only after you say so. In a tenant, personal's own templates show
  under the tenant's, read-only: **Use here** copies one, which works as long as the tenant has none of its
  own of that name. Global says how many each level has of its own, and never which.
- **Review queue** (screen 15, `G` then `X`) lists what of this level waits to be put in order: what you captured
  and did not sort, documents with a question open, and what nobody changed for 90 days, the
  longest first. Each is there once. In a tenant a line says how many Personal has of its own.
  - `↑` and `↓` walk all of it. `Space` does what puts the row in order: it opens the form that files a
    capture (`Alt`+`S` files it), or says that an old one is **Still right**, which is asked again in 90 days,
    or goes to the first question. There `Space` ticks it and goes to the next one, and `Esc` goes back to
    the row. `Del` archives the row, whatever it is.
  - `Alt`+`Enter` shows the row's page beside the list, and you stay in the list: `↑` and `↓` then show the next
    one there, and every key is for the row that you are at.
  - What is in order leaves the list, and the next row has the focus. Each act has an **Undo**, which brings the
    row back and you to it. Nothing asks first, but the archiving of a query that something still runs.
  - It shows 50 of each sort, with how many there are. In an archived tenant all of it shows and nothing can
    be changed. Global says how many wait in each level, and never which.
- **Knowledge graph** (screen 13) draws every artifact of the level and the links between them:
  documents as circles, the others as squares, and in a tenant personal's too, with a double edge and
  the word `personal`. Tick kinds, tags and types of link to narrow it, or hide what has no link; the
  number beside each is what picking it would leave. Press an artifact to light it up with its links,
  and twice to open its page. **Only its neighbours** (`Alt`+`N`) draws what is linked to it, 1 to 5
  steps away. `Alt`+`Q` goes to **Light up by name**, which finds one in the picture. The wheel zooms.
  Under the mouse one says its whole name, its kind and its level.
  Without a mouse, `Alt`+`G` goes to the graph: the arrows follow the links, and one with no link
  that way stays and says so; `Shift` and an arrow goes to the nearest one, linked or not. `PgUp` and
  `PgDn` go through all of it by name, `Enter` opens the page, `Esc` lets go, and a screen reader hears
  each one's kind, state and number of links. An artifact is always in the same place, also after a filter,
  until you reload the page (or have seen 1,500 others there since), and none lies on another. It draws the 500 artifacts that changed last and the newest
  4,000 links between them, and says what it left out and how to see it. While a backup is restored, it waits as every page of the level
  does, and then draws the level as restored. A name that has no room is left out until you zoom in.
  What is in the trash is in no graph, nor is a run: a link to one shows when you pick its artifact.
- **The graph on an artifact's page** has what is linked to it, up to 60, and leads to the same on
  screen 13. It is asked for once the page is there; on a document's page, when you open its panel
  (**Graph**, `Alt`+`O`).
- **A document's page** (screen 10) is its text in an editor, with its kind, that kind's own fields,
  its tags, backlinks, unlinked mentions, versions, links and graph beside it. The Markdown is kept exactly as it is typed or
  loaded: line ends, tabs, blanks at the end of a line, control characters. What you paste gets the
  line ends the document has. A paragraph of over 100,000 letters is not coloured, so that typing
  stays quick. `Tab` leaves the text (in a table press `Esc` first), and `Alt`+`E` goes back to it. Tick two versions to compare
  only the lines that changed, or to bring the older one back. **More** (`Alt`+`U`) renames
  (`F2`), archives and moves to the trash (`Del`); each has an **Undo**. A rename also puts the new title in the text of each
  document that links to this one, and says how many.
- **Writing in a document,** a daily log or a design. The text shows formatted as you type it: headings
  are large, words between `**` bold, a list has its dots, a checklist its boxes. The line the cursor is
  in, and each line you picked, shows its Markdown signs, as long as the text has the focus. That is how
  it looks and no more: what is stored, what you copy and what a search finds is the Markdown, letter for
  letter as you typed it. Two versions that are compared show as plain Markdown. So do, in
  the text, a `[word]` with no address, a heading that has a line of `===` under it, HTML and front
  matter. A picture of another computer is not loaded, and its line says so.
- **Finding in a document.** One that a search found by a line of its text opens at that line: from
  **Search and commands**, from `Ctrl`+`K` and from the Knowledge home. Every place of the words is lit, in any case
  and with or without their marks, and the bar over the text says how many there are. **Next match** (`F3`) and
  **Previous match** (`Shift`+`F3`) go around them, from anywhere on the page; `Esc` puts them out, and typing does
  not. A search finds the last version: when the line was changed since, the text stands at its start and the bar
  says so. The words are in no address, so another tab or a reload opens the document as always. `Ctrl`+`F` is the
  text's own find, from wherever the focus is. It finds what you type there with its marks, also in the middle of a
  word, in any case until you tick "match case"; and it replaces.
- **What toft puts in a text** is only what one of these keys asks for, and one `Ctrl`+`Z` takes it out:
  - `Enter` in a line of a list, a checklist or a quote starts the next one with the same signs: the next
    number, an open box. On an empty line of it, it ends the list, one level at a time. The numbers below
    stay as they are. `Shift`+`Enter` is a line end and nothing more.
  - `Ctrl`+`.` ticks the line, or takes the tick off; so does a click on its box. With several lines
    picked, all are ticked when one is open.
  - `Ctrl`+`B` and `Ctrl`+`I` put `**` and `*` around the words you picked, in each line of them, or
    around the word the cursor is in; pressed again, they take them off. Markdown does not take every such sign:
    right between a full stop or a bracket and a letter (`**two.**Three`) the stars stay in sight.
  - `/` at the start of a line, or after a space, opens a menu. Type on to narrow it, and `Enter` takes what
    is marked. With the `/` alone nothing is, and behind other words neither, as `Run chkdsk /f` is a sentence: `Enter`
    is a line end then, until you mark one with `↓`. A click takes one at once. `Esc` leaves what you typed. It
    stays shut in code, in a path, a date or an address. What each writes (`⏎` is a line end, `¦` the
    cursor, and what stands between `«` and `»` is picked):

    | Type | Writes |
    | --- | --- |
    | `/heading 1` | `# ¦` |
    | `/heading 2` | `## ¦` |
    | `/heading 3` | `### ¦` |
    | `/table` | `\| ¦ \|  \|⏎\| --- \| --- \|⏎\|  \|  \|` |
    | `/checklist` | `- [ ] ¦`; in a line of a list only its box |
    | `/code` | ` ```⏎¦⏎``` ` |
    | `/sql`, `/python` | ` ```sql⏎¦⏎``` `, ` ```python⏎¦⏎``` ` |
    | `/diagram` | ` ```mermaid⏎flowchart LR⏎  «A[One] --> B[Two]»⏎``` ` |
    | `/callout`, or `/tip`, `/important`, `/warning`, `/caution` | `> [!NOTE]⏎> ¦`, or `TIP` and so on in its place |
    | `/file` | nothing: it asks which file, adds it to the library and names it there |
    | `/link` | `[[¦` |

    Beside words, a block goes under their line, with an empty line between; a table and a callout have one
    above and below them as well. In a quote each line gets its `>`.
- **Tables.** A table shows as one while you write in it; the line the cursor is in shows its `|`. `Tab` goes to
  the next cell and `Shift`+`Tab` back; behind the last cell, `Tab` makes a new row. In a table, `/` offers a row
  below or above, a column after or before, and to take out the row or the column. Cells you copied in
  Excel come in as a table, the first row as its head; inside a table they are rows below the cursor's.
  One cell alone comes in as its text. So does a table from a web page that holds code, a heading or a quote. What you
  paste or drop into a cell stays in that cell: a `|` comes in as `\|` and a line end as `<br>`, unless you copied it out of a
  table in this page, which comes in as it is.
  Only what was typed or pasted changes: toft never lays a table out again. `Ctrl`+`Shift`+`V` pastes
  cells as text.
- **Code** between two lines of ` ``` ` has colours when the first names its language: `sql`, `python`,
  `json`, `javascript`, `typescript`, `yaml`, `toml`, `shell`, `powershell`. **Copy** in its corner, or `Ctrl`+`Shift`+`H`
  with the cursor in it, copies what is between the lines, letter for letter.
- **Spelling** is the browser's own, in documents, designs and the daily log alone: red lines under words it does not
  know, never in code, an address or a link, and a right click has what it suggests. It knows the languages that are
  ticked in the browser's settings, under Languages, so a Vietnamese text has red lines everywhere until Vietnamese is
  among them; it is turned off there too. toft sends no text anywhere, but the browser can: Edge, as it comes, asks
  Microsoft while you type ("Microsoft Editor"), and "Enhanced spell check" in Chrome sends what you type to Google.
  For what must not leave the computer, pick **Basic** in Edge: `edge://settings/languages`, "Use grammar and spell-check
  assistance". Tried in Edge 159: it then asks nobody while you type in a document.
  **Every other field has it off**, and Edge asks nobody for what you type there: a capture, a task, a query and its SQL, a
  template, the search. toft does not decide that for JupyterLab's own fields ("JupyterLab in the page").
- **A document opens where your cursor last was,** with the cursor in the text, also the next day and in another
  browser. Today's log opens at the end of its Log section, and a document that nobody opened yet under its
  first heading. A link to a section goes to that section, and **Back** to where you were. toft keeps
  the line and the letter with the document, in no run. The cursor stays out of the text when you
  are already elsewhere, on this page or in the one beside it, and in a text you can't change. What you
  type before the text is there is not written, and is no key of the page: `Tab` leaves the text, and then
  `G` and the page's other letters work.
- **Links between documents.** `[[Name]]` in a text links to what has that name, once a version of
  it is kept. `Ctrl`+`Enter` opens the link the cursor is in, and `Ctrl`+click any: a document opens
  in its page, at the section a `[[Name#section]]` names, and anything else on its own. When something
  a text links to is renamed while its page is open, the page shows the new title in it, and says why;
  what you type meanwhile stays.
  - **`[[` offers names** as you type: every artifact of the level, and personal's with `personal:` before
    them. A few letters are enough, of any word of the name, without capitals or marks. `Enter` or a
    click puts the link in, `↓` and `↑` go to another, and `Esc` leaves what you typed. Type on with `#` for a
    heading of it, or `|` for other words to show. `![[` offers the files of
    the library. When nothing has the name, the last row makes a note of it in the Inbox and links it. You
    stay where you are, and **Undo** takes back both.
  - **What a link leads to** shows when the pointer rests on it, or with `Ctrl`+`Shift`+`Enter` for the
    link the cursor is in: the first lines of a document or of its section, the SQL of a query, the columns of
    a table, how a task stands. `Esc` closes it, and a click in it opens the link.
  - **Outline** (`Alt`+`Q`) lists the headings of the text beside it, and marks the one you are under as you
    read and write. A long document opens with it. Type some words of a heading and press `Enter`, or walk
    the list with `↓` and `↑`; a click goes there too. The cursor is then at the end of the heading. A design has it beside its checklist, and a day's log
    under what is due.
  - **Focus mode** (`F8`, also inside the text) leaves the text alone on the window, of a document, a design or a
    day's log: the menu, the tabs, the properties and the side panels go. The title, whether it is saved or why it
    can't be changed, **Save version**, notices and errors stay. **Leave focus mode** (`F8`) brings the rest back, as `Esc` does
    outside the text. It stays as you go to another text, and a reload ends it. `Ctrl`+`\` brings the menu back and
    ends it; in a narrow window the menu opens over the text and goes again, and focus mode stays.
  - **Backlinks** (`Alt`+`B`) lists what links here, each once, with the sentence around each link, and those
    put away last. In a tenant, what links to one of personal's is the tenant's own and personal's, and in
    personal only personal's. A sentence is the one of the version that was last kept.
  - **Unlinked** (`Alt`+`B`, once the backlinks show) lists where other texts say this title in plain words. **Link it** makes a link of
    that place alone, and its **Undo** has the words back. When that text was changed since the list was made,
    nothing is linked, and the list shows it as it is now. **Undo** leaves the link where it can't tell which one it
    made, as when you wrote the same link beside it, and says so.
  - **Links** (`Alt`+`L`) begins with the links of this text that lead nowhere, and its tab says how many: a
    name that nothing has, one in the trash, a section that is gone, a file that the library doesn't have.
    Press the name or section that you meant, and it stands in that place, with the words that were shown;
    `Ctrl`+`Z` or **Undo** takes it back. **New note** makes what is missing, **Restore** has it back from the
    trash, and **line 12** goes to the place. A text that can't be changed shows the list alone.
- **What a document can do** comes only when you press for it: to open, read or save one makes and
  runs nothing.
  - *Add missing sections…* (**More**) lists the sections that the template of its kind has and the document
    has not. Those you leave ticked go in where the template has them, and your text stays as it is.
  - *A task of a checklist's line:* `Ctrl`+`Shift`+`.` with the cursor in it, or **More**, then **Make a task
    of the line**. Its words are read as in the Tasks list (`Ask the DBA fri !high`), and a link to the
    task goes behind them. A line in a quote, a callout or code makes none, nor one that only shows a card or a
    picture. `Ctrl`+`Z` straight after takes back both; once you typed on, **Undo** in the notice does. On a
    keyboard that has `.` only with `Shift`, as a French one, the key ticks the line instead: use the menu there.
  - *A preset on a line of its own,* `![[preset:nightly]]`, is a card: what it calls, its last run at this
    level, and **Run in acme…**. That opens its form, filled in; only **Run** there starts it.
  - *Print or save as PDF* (**More**) opens the browser's print dialog with the document alone on the paper:
    its title, kind, level and version, and all of its text, laid out to be read. Its pictures and diagrams are loaded
    first. "Save as PDF" is one of the dialog's printers. The browser's own `Ctrl`+`P` prints it so too, also a day's
    log and a document in the trash, but does not wait: a picture that was not loaded is there by its name
    then, and the page says how many, and offers to print it again with them. HTML comments, such as a
    template's hints, are not on the paper, which says how many it leaves out; a picture at another address is
    there as that address. A text that can't be laid out is there as it was typed, and the paper says why.
  - *Copy link* (`Alt`+`C`) copies the address of its page.
- **Library** (screen 12) lists the files you collect, and personal's beside them, with the documents
  that show each. Drop files anywhere on the page, paste one, or pick some (`Alt`+`N`): a form opens,
  filled in, which says what is here already, what is too large and which title is taken.
  `Ctrl`+`Enter` adds all. A file dropped or picked is copied, as a browser tells no page where it was;
  one whose path you type can be moved. A card shows how far a large one is, and stops it. You can open
  another page of the console meanwhile. Closing the browser's page stops those that it still sends;
  one from a path goes on.
- **A file's page** shows a PDF in the browser's own viewer, a picture, or the first lines of a text,
  with its source, tags, links, and the sentence around it in every document. Of any other file it
  shows name, type and size. `Alt`+`S` downloads it. **Move to the trash** (`Del`), under **More** (`Alt`+`U`), asks no
  question: the notice says how many documents show it, and has **Undo**. It goes for good with the
  documents that are deleted: 30 days later, as the console starts. A file that is missing can be given
  back there, from a copy.
  - *A link in a PDF leaves the console,* so the browser asks first; `Ctrl`+click opens it in a tab of
    its own. The keys belong to the viewer while you are in it: `Tab` goes through its buttons and
    back to the page, and a click outside does so at once.
  - *A browser without a viewer,* or one that is set to download PDFs, gets **Download** and **Open in a
    tab** instead.
- **Files in a text.** `![[Name]]` shows a library file under the line that says it: a picture as it is,
  any other as a card that opens its page, and one in the trash or missing as a line that says so. Paste
  or drop a file in a text, and it is added to the library and named there; the notice's **Undo** takes
  out both.
- **Daily log** (screen 11) opens at today's, with the days before it: `Alt`+`P` and `Alt`+`F` step
  to the days that have a log, `Alt`+`O` comes back to today. `Alt`+`G` goes to a field that takes any
  other day (`fri`, `11 Dec`), and opens a small month under it, in which the days that have a log are bold
  with a dot: `↓` goes into it, the arrows, `PgUp` and `PgDn` walk it, and `Enter` opens a day.
  Looking makes nothing: **Start today's log** (`Alt`+`N`) makes it from its template, and its **Undo**
  moves it to the trash, as long as nothing was typed in it. The unticked lines of your last log stand
  above it, each to be ticked or not; of two that say the same it gives the numbers. `Alt`+`C` carries
  those that are ticked over into today's plan, with an **Undo**, which says which lines stay and why
  (later than its notice: `toft docs undo RUN_ID`, for an hour); `Alt`+`L` leaves them all, and again
  (**Look again**) shows them once more. The text is written and kept as on its document's page, which a
  link opens. Beside today's are the tasks that are late or due and what runs now; beside every log,
  what it links to. When a new day begins while the page is open, it stays at its day and says so.
  Global has no log: it says which levels have started today's.
- **Diagrams.** A code block marked `mermaid` in a document is drawn under its text as you type:
  `flowchart LR`, `sequenceDiagram`, `erDiagram` and `stateDiagram-v2`. Another kind stays text, and
  a line under it says so. What is wrong with one is said under it, with its line, and the last
  drawing stays until it is right again. A drawing is a picture: a link or a script in it does
  nothing, and nothing in it is asked of another computer. One that takes over 4 seconds is given
  up, and tried again as you type on. Of one text the first 50 are drawn. A click on a drawing puts
  the cursor behind its text.
- **Design library** (screen 16) lists every design of the level, and personal's beside them,
  read-only in a tenant: its stage, the initiatives it belongs to, the projects that implement it, its
  baseline and how far its checklist is. Filter by stage, initiative (or none), project, level or part
  of the title, and sort by a heading; `Alt`+`B` shows them by stage. Archived ones show when you pick that stage. Global says how many each level
  has at each stage, and never which.
- **New design** (screen 17) shows what each of the five templates brings, its sections, diagrams
  and review checklist, before you pick one (`Alt`+`K`). **Start from** makes it out of an idea or
  research: it is linked to that one (`derived_from`), with what it says first under Context. Any
  other document can be the start too: **Make a design of it…** in its **More**. `Ctrl`+`Enter`
  makes it and opens it. **Initiative** puts it in one of the level that goes on.
- **A design's page** (screen 18) is a document's page with more around the text. Its stages stand
  above it; moving it ahead asks first while questions or checklist lines are open, and **Move
  anyway** moves it all the same. **Start a project** (`Alt`+`Y`) makes a project of it: change the
  name and the kind, and untick the open questions that are not to be tasks of it. It links the
  project to the design, moves the design to `building` and writes the project's context package
  (`.toft/docs`). Documents and tasks of your own, from personal, that the design is linked to are
  listed with a box each: one is copied into the tenant's project folder only if you tick it
  (`Alt`+`P` goes there). **Undo** takes all of it back, for an hour, while you changed none of it. When a start
  stopped halfway, the button says **Go on with the project**, and the box what there is of it, with
  **Take it back**. Once a project implements the design, the button leads there. The **baseline** is the version agreed on: mark the text as it is now
  (`Alt`+`W`; what is in no version yet is made one first), or any version under **Versions**
  (`Alt`+`S`). Marking another moves it, and `Alt`+`W` then shows what changed since. On the left
  are its template's sections, and which have nothing written in them yet; press one to go there.
  The **Checklist** (`Alt`+`F`) is ticked beside the text and is no part of it; you may add lines
  for this design alone. A tick, a line and the baseline each have an **Undo**, for an hour.
  **Initiative** says what it belongs to, and `Alt`+`N` puts it in one.
- **What you type is kept as you go,** and the line beside the title says so: as a draft within 2
  seconds (up to 15 for a text of several MB), and as a version after 60 seconds without a letter,
  when you leave the page or close the browser, and at once with `Ctrl`+`S`. The cursor stays where it
  is then, also in the middle of a word that an input method makes; the notice says which version it
  is, or that nothing is new, and **Name it** (`Alt`+`D`) gives that version a name, whatever you typed
  since. Pressed while a version is on its way, it keeps what you typed since once that one is there.
  The button **Save version** (`Ctrl`+`S`) asks for the name first. When the document was changed
  elsewhere meanwhile (another tab, `toft docs edit`, a notebook), neither text is lost or replaced:
  yours is a version named `Kept aside`, and the page asks which one goes on. When the document can't
  take your text, it stays in the editor, with the reason, and is sent again: so it is when its tenant
  is archived meanwhile, until the tenant is back. The browser asks before it closes a page whose text
  is not kept yet.

  An error in the page can keep a letter out of the text, though you see it. The line then says "The
  editor did not take what you typed last: copy it, and reload the page", and never "Saved". The
  same is said under the SQL of a query.

  **What can't be kept:**
  - what you typed in the last 2 seconds (up to 15 in a text of several MB, or while two texts wait
    for your choice), when the browser or the machine is killed, or when you close the page just
    after the browser's cookies were deleted: the console takes nothing from a page it does not know;
  - what the console never got, when you close the page although the browser asks. While the console is
    stopped, leave the page open: once you opened the link of the next start in the same browser, it
    goes on and sends what it has. When that one says it is at another address, **Copy the text** first,
    and paste it in the new page;
  - a change of more than about 60 KB made in the last seconds, when you leave although the browser
    asks: it lets a closing page send no more. Of a longer text only what changed is sent then. If
    someone else changed the document in those same seconds, that alone is what is kept, as the
    version `Kept aside: only what was typed last`;
  - what a page sent as it closed, when the console stops before the document can take it. While
    another program holds the level's documents, or another call the level, or while the tenant is
    archived, the console tries again by itself, and once more for up to 10 seconds as it stops.
    What is lost then, or was refused for good (the document was deleted meanwhile, say), the
    terminal tells with the document's id, and so does the document's page, until something is
    typed there again;
  - what was typed in a document that a restore took away, as it was made after the backup. All but
    the last seconds of it is in the level as it was, which the restore keeps.
- **The Scratch page** is what Queries (screen 21) opens with: SQL that has no name yet, "how many orders
  today?" for one. Each level has one, on its first tab. Pick what it runs on (`Alt`+`P`): a profile, or
  **The lakes**, whose tables are named `LAKE.TABLE`. Type, and press `Ctrl`+`Enter`: the statement at
  the cursor runs, and its rows stand below. The box has every key of a query's (below), and offers names
  as you type (below, too). On the lakes
  an older version is a table of its own, in quotes: `select * from sales."orders@3"`
  ([dataset](../../../plugins/dataset/README.md)).
  - **It only reads.** Anything else is `READ_ONLY_SQL`, which says what changes data instead. On the
    lakes that is `dataset.write`, and a button opens its form. A statement that shows that it changes
    something is refused before anything is asked. What a function does its text does not show: there
    the database refuses the write. A few get past that too, so give the profile a login that
    [may only read](../../../plugins/db/README.md).
  - **Production asks once.** After your yes the page runs on that profile without a question, until 30
    minutes have passed or you leave the page. A red band over the box says until when, and **Ask again
    from now on** (`Alt`+`W`) ends it. The time counts from the yes, not from the last run. Another tab,
    another profile, a profile that was changed since and a console that was started again ask anew.
    A profile that is changed at the very moment a run begins ends that run with no row
    (`PROFILE_CHANGED`): look at the profile, then run it again.
    **Save all rows…** asks each time, as every other page does. The environment of the profile always
    stands beside its name.
  - **What you type is kept,** as a query's is (below): it is there the next day. A value for a bind is
    not: it is on the page until you leave it.
  - **Save as query…** (`Ctrl`+`S`) asks for a name, and takes the statement at the cursor along. It
    stays in the box too. One on the lakes becomes a query over the lakes, which runs with no profile.
  - **The last texts that ran** stand below, the newest six. `Alt`+`Q` goes to the first, the arrows walk
    them, and `Enter` puts one at the end of the box and leaves the profile as it is; a button offers
    the one it ran on. **Undo** takes it out again.
    History keeps a text without the passwords in it, so one that held any stands there but can't be
    put back: it is another text now.
  - **A table's page puts a statement here too:** **Query it** and **Read these rows** (see Lakes). It
    goes to the end of the box, and what stood there stays; one that is there already is gone to. The
    page is on the lakes then, and says what it was on before. **Undo** takes both back.
  - **When you leave** by the menu, a tab or another level, the cursor closes, and the page says so and
    that production asks again. The text is there when you come back, the rows are not.
- **Saved queries** are the second tab: the level's queries, and personal's beside them, read-only in a
  tenant: what each answers, its engine, tags, what its last save changed, and when it last ran,
  from where, and how that went if it did not succeed ("no run since 4 March" when only the newest
  part of a long history was looked at). The search (`Alt`+`Q`) finds words in names, tags and the SQL itself.
  **New query** (`Alt`+`N`) keeps a first text: its form has what you typed there last, until you save
  it or press **Discard it** (`Alt`+`L`). A query that is archived or superseded is among the artifacts
  only; the list names one that still has an edit.
- **A query's page** has its SQL in an editor, with colours, kept to the letter as a document's is.
  Where another has its profile, a query over the lakes says **The lakes**: it runs with none, and its
  values are written `$region` in the SQL.
  It names the pipelines that run it, with the steps. So does the question before you rename, archive
  or supersede it: a pipeline finds a query by its name. The editor's keys stand under it:
  `Ctrl`+`/` comments lines in and out, `Ctrl`+`]` and `Ctrl`+`[` move lines in and out, `Enter`
  keeps the indent, brackets and quotes close themselves, and `Tab` leaves the box, or takes the name
  that is marked (see "Names as you type").
  **Save** (`Ctrl`+`S`) makes a new revision, and **Revisions** lists them with what each changed
  and shows what differs between any two, or in your edit (`Alt`+`W`). An earlier one can be made
  the latest again, with **Undo**. When another revision is the latest since your edit began, a new
  one or an earlier one again, the page says so, shows what changed, and saves over it only when you
  say so.
- **Names as you type,** in every box you write SQL in: a query's, the form of a new one and the Scratch
  page. Type two letters, or a dot behind a table or its alias (`o.`), and a list stands under the cursor.
  `↓` marks a name, and `Enter` or `Tab` writes it. `Ctrl`+`Space` opens the list wherever the cursor is,
  with the first name marked.
  - **What you type stays what you typed.** Until you press `↓` or `Ctrl`+`Space` no name is marked, so
    `Enter` starts a line and `Tab` leaves the box, as without a list. `Esc` closes the list, and nothing
    else with it: a second `Esc` closes the form.
  - **What is offered,** with what it is beside it: the SQL words and functions of the engine that is picked,
    the tables and aliases of your text, the values it names (`:region`, `$region` on the lakes, never
    what you gave for one), and the columns of the last result. On the lakes also every lake table of this level that is not in an
    archived lake, and its columns with their types: first the tables that the text names already. A column
    that two tables of the statement have goes with its table's name or alias (`o.customer_id`). On a
    profile its tables and views too, once you loaded their names.
  - **Load the names** (`Alt`+`K`), under the box, reads the names of the tables and views that the profile's
    login sees, once. The line then says how many there are and when they were read. Press it again after
    something new was made: until the new names are all there, the old ones are offered, and **Cancel**
    (`Alt`+`C`) leaves them as they were; it may take a few seconds. The columns of a table are read at your first dot behind it (`o.`), once: the list says
    "Reading the columns of orders…" and has them a moment later. Nothing is read that you did not ask for.
    Synonyms of Oracle and foreign tables of PostgreSQL are not among the names.
  - **The login's own tables** are offered by their name (`ORDERS`), the others with their schema
    (`SALES.ORDERS`), and in quotes only where the database needs them. Behind `sales.` you are offered
    `"Sales".orders` when that is the only schema called so, and taking it writes both words.
  - **Production asks first,** before its names are loaded and before the columns of a table are read. A dot
    alone never reads production: the list says so, and `Ctrl`+`Space` there asks. On the Scratch page your
    yes is the one for its runs, for 30 minutes. On a query's page it is for names alone: each run still asks.
  - **The tenant keeps the names,** in a file of its own that its backups have: names and types, never a row
    or a comment. Personal keeps none, and nothing you copy or promote takes them along. **Forget them** drops
    those of the profile at once. When the profile points to another database, the line says so and the old
    names are not offered. The same in a terminal: `toft db load-names erp`, `toft db forget-names erp`
    ([db](../../../plugins/db/README.md)).
  - **A few letters are enough.** `khach` finds `Tên khách`, also in capitals. A name that SQL would not read
    as it stands is written in quotes. Nothing is offered inside a text or a comment, nor behind the dot of
    something that the box doesn't know, such as a `WITH`. The list closes by itself at a word of SQL that
    is typed out (`or`, `from`), unless one of your names begins so.
  - **An older version** (`sales."orders@3"`) offers the columns that the table has now, and the list says so.
  - **The line under the box** says what is known: "Names of 214 lake tables", or, on the lakes, how far it is while the
    console reads them, the first time in a level. The tables are offered at once then, and their columns
    when all are read. A new table is offered within a minute, or when you come back to the page. No
    database is asked for a name of a lake, and nothing of it is recorded in run history.
  - **The columns of the last result** are offered as long as the box is on what the rows came from, also
    after a run that was refused. Pick another profile and they are gone, as its tables have others; pick
    the first again and they are back.
  - **With an input method** that composes a word (Chinese, Japanese, the Vietnamese keyboard of Windows) the
    list opens when the word is put in the text, with no name marked, and never while you compose it. One
    that sends letters, as UniKey does, is like any keyboard. On some computers `Ctrl`+`Space` switches
    the input method, and the page never hears it: two letters and `↓` do the same.
  - A text of over 100,000 letters is offered nothing, and the line under the box says so.
- **SQL you type is kept as you go,** two seconds after the last letter, as the query's draft: the line
  above the text says when, and `edited, not saved` stands beside the name, in the list too. It is
  there after a reload, a crash of the browser and a restart of the console. A save or **Discard the
  edit** (`Alt`+`L`) drops it, each with an **Undo** that brings it back.
  - **Undo of a save** makes the revision before it the latest again; of a first save it archives the
    query, and **New query** has your text. What you typed after the save, here or in another tab, stays
    as it is: the text that was saved is still in its revision.
  - **Typed in two places at once** (two tabs, say), neither text is lost: the page that comes second
    shows both, and **Go on with mine** (`Alt`+`Y`) or **Go on with the other** (`Alt`+`N`) says which
    one stays, with an **Undo**. Yours is on that page only until then. A page where you typed nothing
    new shows the newer text, says so, and has an **Undo** too.
  - **When another query takes the name** (this one was renamed or archived, and one was saved under
    its name), nothing you typed goes into that one. The page says so and shows your text above it:
    go on with it under the query's new name, save it as a new query (`Alt`+`N`) or discard it
    (`Alt`+`L`).
  - **A line with a password or a token** is not kept: the page says which one, and has it only until
    you reload. The rest of the text is kept. Use a profile and a bind instead.
  - **When it can't be kept** (the console was stopped, the tenant is archived), the page says why and
    tries again by itself, or at once with **Send it now**. The browser asks before it closes such a page. Once
    a console was started again and its link opened, the page goes on. When the browser itself is killed, what you typed in the last two seconds is lost (up to 15
    while you type on without a pause).
- **Run a query,** saved or edited, with `Ctrl`+`Enter`. When a text holds several statements, the one at
  the cursor runs: a blue bar stands beside its lines, and the button names it, **Run statement 2**.
  Pick words, and they alone run; two statements never run at once. A `;` in a text or a comment parts
  nothing, and a block (`BEGIN … END`, a function) is one statement. The `;` that ends a statement and
  the comments behind it are not sent, nor on Oracle a line that holds only `/`. `F6` goes to the rows
  and back.

  A query that is refused says the line and the word: "line 14: REGIN: there is no such column
  (ORA-00904)". The word is marked in the box, and the cursor stands behind it. The line is the box's
  own, also when only a part of the text ran; in the run's history it is the line of what was sent.
  What each code means is in the [db plugin's README](../../../plugins/db/README.md).

  It runs with a profile and a value for each bind: a
  text, a number, a date, true or false, an empty text, or null. Only what reads runs: `db` refuses
  the rest (`READ_ONLY_SQL`). A profile of the environment `prod` asks first, each time. The rows
  come 200 at a time (or 50, or 500), the next ones with `Alt`+`M`, and the page keeps the last
  5,000. A value shows as it is, a number to its last digit, and a null apart from an empty text. An
  interval is in words, as DuckDB writes it: `1 month 2 days`, `-1 day -03:00:00`.
  The arrows go through the cells, and `Enter` shows a long one whole. What else they can do is under
  **Rows on a page**, below.

  The profile, the rows at a time and how each value is typed (a date, say) come back with the query,
  the next day too. When that profile was archived or renamed the page says so, and picks no other.
  The values are in the page's memory only: there when you come back from another screen, and gone
  with a reload. A date offers **Today** and **Yesterday**. A value may be a date word (`@yesterday`,
  `@last-month`): a line over the rows says which day it is, also when no row came.

  The rows come from a cursor, which stays open at the database while there may be more. It closes
  when they run out, when you press **Close the cursor** (`Alt`+`C`) or leave the page, and after 8
  minutes without a request for rows: the rows stay on the page, and running it again starts over.
  `Alt`+`C` also cancels a query that takes too long. To keep every row, press **Save all rows…**
  for a file, or write them to a lake table: `toft query fetch_all NAME PROFILE --to TABLE`.
- **Rows on a page,** a query's and a lake table's alike, can be picked, copied, saved, looked through
  and sorted. `F1` in the rows shows all of their keys. Only a save is a run. Nothing of the rest is
  kept: not in a log, an address or the browser's storage.

  *Pick* with `Shift` and the arrows, or `Shift` and a click. `Shift`+`Space` picks the row,
  `Ctrl`+`Space` the column, `Ctrl`+`A` all that came; a click on a row's number or `Shift` and a
  click on a column's name does the same. `Esc` goes back to one cell.

  *Copy* with `Ctrl`+`C`, or with the columns' names with `Alt`+`B`, and paste into Excel with
  `Ctrl`+`V`. A text arrives as it is, with its tabs, line breaks and quotes, and one such as `=1+1` or
  `007` stays that text. A day and a moment are Excel's own, unless they have a zone, are finer than a
  thousandth of a second or are before 1900: then they are text. Good to know:
  - A null and an empty text are both an empty cell. Only the page tells them apart.
  - Excel keeps 15 digits of a number. A column that has a longer one arrives as text, all of it, and
    the notice names it. A floating number (`double`) stays a number, and the notice says that Excel
    rounds it.
  - Other programs get the same cells as text with tabs. So does Excel when you paste "text only", and
    then it does compute `=1+1`: the notice says when a column has such texts.
  - A long text that the page shows cut is copied whole. When the console no longer holds one of
    them, nothing is copied, and the notice says so. A dry run's first rows and the rows that break a
    rule are samples: a long text in them is a part, and the notice says how much of it was copied.
  - A form feed or a zero character in a text arrives as a blank or not at all.
  - This is made for Edge and Chrome. Firefox leaves out the mark that says "this is a number", so
    where Windows has a comma for decimals Excel may read its `1.5` as a day. No number format prevents
    that: Excel changes the value first. Save the rows to a file there.
  - One copy takes 30,000 cells and 5,000,000 characters at most. For more, save the rows to a file.

  *Save all rows* (`Alt`+`S`) opens the form of `db.download`, or of `dataset.download` for a lake
  table, with what was run filled in: the SQL, the profile and the values as they were then, whatever
  you typed since. Say which scope. It runs anew, so the file has every row, and they may differ from
  those on the page; on a profile of `prod` it asks first. The file is as strict as its data: a scope
  that holds less refuses it. The values are in the page's memory with the rows, and in no run's
  history. A date word goes along as the word: on another day it is another day's rows. After a reload both are gone: run it again, which asks for them. Excel runs a text such as
  `=1+1` when it opens a CSV file, and the form says so when you pick CSV: use Parquet, or copy the
  cells, for rows from people you don't trust.

  *Find* with `Ctrl`+`F` in the rows; elsewhere on the page that is the browser's own. It says how many
  cells hold what you type, "in the 400 rows that came". `Enter` goes to the next, `Shift`+`Enter` to
  the one before, `Ctrl`+`C` copies the cell, and `Esc` leaves. Capitals and marks make no
  difference, and of several words a cell must hold each. `@name` goes to the column whose name begins
  so. A long text is looked through only as far as the page shows it, and the line says so.

  *Sort* with a click on a column's name, or go up to it and press `Enter`: smallest first, then
  largest first, then back to the order they came in. Only the rows that came are sorted, and a line
  over them says that. Numbers go by all of their digits, moments by the moment whatever their zone,
  texts as in English; a null is last both ways.
- **Lakes** (screen 19) lists the level's lakes, and personal's beside them, read-only in a tenant,
  with each table: the first sentence of its note, when it was last written and from where, its rows,
  and whether you can trust them. **Need a look** shows those you can't yet: the last write was
  refused or failed, a check found rows that break a rule, a program outside toft wrote the table, or
  its contract is newer than its rows. The search (`Alt`+`Q`) finds part of a table's name, of its
  note or of a column's name. What the lakes hold shows a moment after their names. A lake shows 50
  tables at first, and more with **More tables**.
- **A table's page** has its note, its columns, its contract, its history and its rows, and what it is
  linked to. **What uses it** names the pipelines that read or write it, with the steps, the saved
  queries over the lakes that read it, and the tables whose contract looks at it: a write to one of
  those is refused once this table is gone. The question before a drop in **Commands** says the same, and the one before a lake goes to the trash or
  gets another alias names the pipelines and the saved queries that use a table of it. Nothing on the
  page shows a file's own smallest and largest values, or what an operation was given. **Edit the note** (`Alt`+`E`) and
  **Set other rules** (`Alt`+`S`) change only the note or the contract that you saw: when it was
  changed meanwhile, what you typed stays and the page says so. Each has an **Undo**, which is a run
  of its own. A contract that is refused says why in its form, and nothing changes.
- **Jobs of a table.** **Summarize columns** (`Alt`+`S`) finds the nulls, the distinct values (about),
  the smallest and the largest of each column, and **Check now** (`Alt`+`K`) tests the rows by the
  contract and shows some that break it, with a link to them above the rules. Each reads the whole table in a job, whose log shows while it
  runs; it goes on when you leave the page, and `Alt`+`C` cancels it. A tenant has no job of
  personal's table: open it in Personal for that. **What they find is in the console's memory
  only**: it is there when you come back to the table, and gone when you reload the page, when 50
  other started calls have ended since, or when the console stops. Run history keeps the table, the
  version and how many rows broke each rule, and never a value.
- **A table's rows** come 50 at a time, when you press **Read the first 50 rows** (`Ctrl`+`Enter`): that
  is a run, as every fetch is. They come from a cursor, as a query's do.
- **A table in SQL.** **Query it** (`Alt`+`N`) opens the Scratch page with `select * from sales.orders`
  at the end of what you have there. It does not run: change it first, or press `Ctrl`+`Enter`. In
  **History**, **Read these rows** beside an older version does the same with that version, and shows
  its rows, as that is what you asked for: the statement above them says which version they are of. A
  version whose files a vacuum took says so in place of the button. In **Contract**, **Query them**
  beside a rule that rows broke puts the statement there that finds all of them, in the version that was
  checked, whatever is written meanwhile; it does not run it. An `sql` rule that looks at the clock
  (`current_date`) finds what breaks it at the moment you run it. The statement has the rule's values in it,
  and once you run it run history keeps it, as any SQL you type. A rule about the table as a whole
  (`row_count`, `columns`) has none. **The refused write** has a column of its own there: it counts the
  rows as that write would have left them, for an append the table's own too. The column beside it says
  how many of those are in the table, once a write or a check tested it, and has the button. A table of
  personal's has none of these in a tenant, where a statement reads the tenant's own lakes: open it in
  Personal. Nor has a table of an archived lake, or a rule that looks into one, as SQL reads the active
  lakes alone: **History** names the command that reads an older version there.
- **Pipelines** (screen 22) lists the level's pipelines, and personal's beside them, read-only in a
  tenant: the latest revision, how the last run went and the ones before it, and the tables each writes.
  What failed is first, and the newest of those stands above the list with why. The filter
  (`Alt`+`Q`) finds part of a name, a description, a table or a saved query. **Inputs** says what is
  newer than the last good run read, as `Inputs newer: sales.orders, today 09:02`, and **Inputs newer**
  shows those alone. toft can't tell it of a database, an address or a file: the list says so, and the
  filter says how many it leaves out ([pipeline](../../../plugins/pipeline/README.md) has every case).
  Nothing is started.
- **New pipeline** (`Alt`+`N`) asks for a name, what it reads and the table it writes, and makes a notebook with
  those steps in it. It saves no pipeline and runs nothing. What it reads is **A saved query** (`Alt`+`S`)
  with a profile, or **A file** (`Alt`+`F`) of a scope: each field finds what there is as you type. It
  says what is known of an answer, and what is wrong at its field, with a name that would do. The table
  follows the name until you change it, and one that is there gets more rows. For a profile of
  production it says that the notebook opens a session there. **Make the notebook** (`Ctrl`+`Enter`)
  then opens it on Notebooks, and **Undo** puts it into the trash. It stays when it was changed since, or
  has cells in JupyterLab here that are not saved. When another tab or browser has it open, toft can't
  tell whether something there is not saved: the first press says so, and the second takes it all the
  same. toft doesn't see what is not saved in VS Code, or in a notebook that is open without a kernel.
  When the connection drops while it is made, the form asks again and goes on to the notebook.
  `Esc` keeps what you typed. **Copy as command** (`Alt`+`G`) has `toft pipeline new` with the same.
- **A pipeline's page** draws the steps of a revision as a diagram, as the last run left them: the rows
  of each step, how long it took, and the rules that rows broke. Pick another run above it, or a step in
  it for all there is to say of that step; the arrows go through the diagram. A run that failed opens
  at the step that did, with why and what was already written. One that was stopped shows the step it
  was in, and the page says when it is not known whether that one wrote. **Runs** has every run, dry
  ones too, and **Revisions** what changed between any two.
- **Run** (`Alt`+`R`) and **Dry run** (`Alt`+`W`) open a form of the pipeline's variables; one left
  empty has the document's own value, and a number stays one. They run the latest revision, or the one
  that you picked. When another is saved while the form is open, it still runs the one it says, and
  offers the new one (`Alt`+`N`). The page follows the run, and **Open the run** (`Alt`+`O`) shows it on
  Runs and jobs, where you can cancel it.
  A dry run shows the first rows of each step and the rows that broke a rule; **The rows that break it
  are below**, beside why it failed, goes to the step that has them. **Those rows are in this
  page only**: they are gone when you reload or close it, and run history has none. Nor has it a value
  that you gave a variable. **Dry run to see them**, beside a run whose rows broke a rule, reads
  as many rows as that run did: a dry run reads the first 1,000 unless `rows` says more. It has the
  day of that run too, which its date words count from.
- **Notebooks** (screen 25) is the level's JupyterLab, in the page. Opening it starts one when none
  runs (`notebook.start`, a run), and shows the one that runs otherwise. Its files are the level's
  `notebooks` scope, it has no terminal, and its kernels are locked to the level: `toft.init()` needs
  no argument. **Browse other scopes** opens screen 33. Every key in it is JupyterLab's own, but
  `Ctrl`+`K`, `Ctrl`+`Shift`+`Space`, `Alt`+`1`…`9`, `F1`, and `Alt`+`E`, which goes out of it to its jobs
  and in again, to the cell you were in. Its *Shut Down* is not in its File menu here: **Stop** saves
  first. **A PDF opens blank in there**, as the browser shows none inside this frame: right-click it,
  *Open in New Browser Tab*.
- **Beside it are the jobs** of the notebook in front: of its session, as they run, each with
  **Cancel** (`Alt`+`C`) and a link to its run and log, then the level's other open sessions. Start
  the kernel again and a job goes on: it stays there, and the notebook's next `toft.init()` has it
  with its result. Of a notebook that is open here and in VS Code it is the newest session.
- **JupyterLab stays as you leave it** while you look at other screens and levels: a cell runs on, and
  what you typed is there. **Stop** (`Alt`+`P`) asks, has it save your notebooks, names what it could
  not save, and ends every kernel; none starts again until you say so (`Alt`+`S`), until a
  notebook that was just made is to open in it, or until the next console opens the screen. When it ended by itself, the page keeps what was not saved, and goes on
  with the next one. **When it does not answer** (a busy computer, or one that was asleep) the page
  says so and stays, and goes on once it does. The browser asks before a reload or a closed tab loses
  something that is not saved. Ctrl-C at the console leaves JupyterLab and its kernels running, for the
  next console; the page then can't save any more, so save first. It names what is not saved, which
  stays in that tab until you close it: copy it from there. **Open in VS Code** (`Alt`+`O`) opens the
  same folder there.
- **Vault** (screen 30) lists the level's profiles, those of production first: where each system is
  and who logs in, how its last test went, and whether it has a secret. **A secret is a word here**
  (`set`, `not set`, `set, but gone from the keyring`), never a value: the page is not given it.
  **Need a look** has those that failed their last test, were changed since it, or lack a secret;
  **Archived** has the ones that no call can use any more. `Alt`+`Q` finds part of a name, a platform,
  a host or a user.
- **A profile's page** has its settings, the pipelines, presets and projects that name it and would
  fail without it, and its latest runs. **Test it** (`Alt`+`K`) logs in and runs one trivial call: one
  of a production profile asks first, and runs in a session of its own that is opened in production,
  while the console stays where it is. **Copy without showing** (`Alt`+`P`) puts the secret on the
  clipboard of this computer for 30 seconds and says when it is off again, or that nobody can tell
  (see [toft.vault](../vault/README.md), "Copy without showing"). What could not be read, and so may
  name the profile too, is counted and named, also before it is archived.
- **Add a profile** (`Alt`+`N`), **Edit** (`Alt`+`E`) and **Give a new one** (`Alt`+`S`, for the secret) ask
  for what its platform takes. The secret goes in and never comes back. A change says what it
  replaces before it is made: toft keeps no copy of that, so there is no Undo. Nor is there one of
  **Archive** (`Del`, then `Alt`+`Y`), which deletes the secret from the OS keyring: **Add it again**
  opens the form with the settings it had. An added profile's page opens, to test it from; after an
  archive the list does.
- **Storage, Doctor and backups** (screen 33) lists the level's scopes, each with its kind, status,
  classification, owner and size; filter by those, or by part of a name or a purpose. A module's
  scope, a lake and a temp scope are read-only here, and in a tenant so are personal's, which show
  after its own. A temp scope that toft could not remove says why, with the fix.
- **A scope's page** browses its folders and files with their size and time, and how many entries a
  folder has (it stops at 1,000): 50 of a folder at first, and up to 1,000 with **More of this
  folder**. To find one among more, type part of its name. **Mark**, **Copy in**, **New folder** and
  **Trash** open the operation's form, filled in: a copy goes into the folder that shows. What went
  to the trash comes back with **Undo**; a whole scope takes you back to the list. What is in a temp
  scope does not show: it is its call's own.
- **Usage** says what the level takes: by kind, the biggest scopes, and the trash, whose card opens
  its own tab. Sizes are counted beside the page, one scope after another, and show as they
  come. A size is kept until you press **Count again**, or change the scope from here, and the page
  says how old it is. One that is not all of it says so: a folder could not be read. On Windows a
  file that a program still writes counts as large as it was when it was last closed.
- **Trash** lists what is in the level's trash, as `toft storage trash` does: each entry's name, kind,
  size, when it went there, and the days it is still kept, the oldest first and 50 at a time.
  Filter by part of a name or a kind, or by whether its 7 days are over. toft empties nothing by
  itself. **Restore**, on its row, puts an entry back where it was, and **Undo** takes it to the trash
  again, unless anything in it was changed or came to it since: then it says what. (Of more than 20,000
  files and folders toft can't tell, and says at once that the restore can't be undone.) When its name is
  taken meanwhile, the row says by what, with a free name to bring it back under; when its scope is in
  the trash too, it offers to restore that first, and when its scope has another name by now, it says
  which. The next **Restore** has the focus then, and takes no press for half a second. A lake table
  comes back with its note and contract, under its own name only. A lake whose alias
  is taken comes back under another, which the message says.
  **Empty the trash…** asks first how much goes, and names it: what is past its 7 days, or
  everything. Nothing takes that back, so its yes is `Alt`+`Y`. It deletes what the question counted,
  and nothing that came to the trash since.
- **Doctor** runs every module's doctor when you press **Run Doctor** (`Alt`+`R`), as `toft doctor`
  does and with the same code, and shows each finding with its code, what is wrong and the commands
  that fix it. **Copy** gives the command as it shows, for bash and PowerShell alike; **Run…** opens
  its form, and Doctor looks again when it has ended: also when a look runs already, once that one
  is over. The cards stay meanwhile, each until its doctor has looked again, and the one whose fix
  you ran says how it goes. A fix that can be taken back has **Undo**. A command that does nothing
  but answer (`toft storage show erp`, a dry run) has no Run: a terminal shows the answer. A word in
  capitals (`NAME`) is yours to put in. A finding whose command can't be made out still shows, with
  its fix in words. What a doctor only mentions stands below them, with its commands, and counts as no
  finding: a lake in the trash, say, with the command that brings it back. A doctor that takes over 15 s shows as running, and the others go on. It never
  runs by itself. What the last look found stands beside the screen in the navigation.
- **Backups** lists the level's backups with their size and what they hold, and says where they
  go and how many are kept. Only the passwords and other secrets in one are encrypted: whoever can
  read the folder can read the rest. One whose folder lost a part says **not whole any more**; when that part is the
  logins' passwords and keys alone, **Restore…** brings back the rest. **Back up now** (`Alt`+`B`), **Restore…** and **Prune…**
  each show first what they would do; the form below has the passphrase, which goes to that call
  and is kept nowhere. When a backup's passphrase is lost, tick `without_secrets` in the restore's form: the
  passphrase goes away, and the plan above names the profiles that go on with the secret this
  computer has, and those that need theirs set again. The page Vault then shows these as **not set**,
  with **Give it a secret**. To go back to a level that was set aside like this needs no passphrase; the
  plan says which of its logins may have an older secret by then. A restore, a prune and a delete ask twice. After a backup, **Undo** deletes
  it. The operations have their own forms in Tools too, and those say the same. A restore keeps the level as it was: it
  shows as *replaced by a restore*, and **Delete…** is there when you don't need it any more. How
  far a copy is shows while it runs, also when you left the page and came back. A restore needs the
  level to itself: close its notebooks and wait for its jobs first. The console steps aside by
  itself, so the level's pages wait until it is done, and each says how far it is. A query's
  cursor that waits for you closes and keeps its rows; one that is still reading stops the
  restore, so wait for it or cancel it (`Alt`+`C` on its page). See
  [toft-backup](../../../plugins/backup/README.md).
- **In an archived tenant** nothing can be changed. The pages say so with the command that ends it
  (`toft tenant unarchive NAME`), and offer no command that it would refuse. A query still runs
  there, as that only reads, if a runtime with the database's driver was made before the tenant was
  archived. Where none was, **Run** says so and does nothing. Rows that a page shows as its tenant
  is archived stay, and the next ones come.
- **Undo** (`Ctrl`+`Z`) takes back the last change, also when its notice has gone, and says which.
  Again takes back the one before, up to ten and for an hour. In a field `Ctrl`+`Z` is the field's own, as
  in any program. `Alt`+`Z` does the same outside a field, and in one only while a notice offers it.
  On a Mac toft's keys are the same, with the control key. A field's own is `Cmd`+`Z` there, and the
  editors of a text and of SQL take both.
  - *Which changes:* in a level all of that level's that were made in the console, by any tab and before
    a reload too, and what this tab changed anywhere. In another level, and in Global, only what this tab
    changed; the notice then says which operation, in which level and when, and no name. What a terminal
    or a notebook changed is not among them: its run's page has **Undo**.
  - *Two rows pressed quickly*, two **Restore** in the trash say, are two changes: the second waits for the
    first, and each has its Undo. The same row pressed twice is one.
  - *One that can't be undone* (a secret, a finished load, a new version of a document) is said first: the
    press changes nothing, names it, and says what the next press takes back. So is a change that replaced
    something which only another version of toft knows: a tenant's colour, a document's kind or title, a
    view's filter, a preset's call, a contract. This toft can't write that again.
  - *It takes back that very thing as it was left.* When a terminal has renamed or changed it since, the
    press says so and changes nothing, and the next one goes on to the change before. A document that was
    written in since it was made or restored is never moved to the trash, nor is a new query archived
    while an edit of it is not saved.
  - *When toft is busy* the change stays the next one: press again. While one is being undone the notice says
    **Undoing…**; a press meanwhile waits its turn. It also waits for what a page is still saving, but
    not for a file that is being sent nor for a call that a form started and that still runs.
  - *After the console was started again* it still undoes what toft itself keeps: changes of artifacts,
    tasks, initiatives, designs and the schedule, a project started from a design, a daily log's carried lines, promote
    words, and what went to the trash.
    The others (a document's title or place, a query's name or text, a saved view, a note, a contract, a preset,
    a tenant that was archived or got another colour, a backup) it names, and says that they can't be undone.
- **What you started tells how it ended,** on whichever page you are by then, in any level, and after a
  reload. A notice says so, with the way to its run. One that failed stays until you hide it (`Alt`+`H`);
  several that end at once are one notice with how many. In another level it says that it failed, and
  the run's page says why. The tab's title counts them: `2 running`, `1 failed` until you saw it. The
  page that shows how a call goes says it itself, and no notice does. What a terminal or a notebook
  started is in Runs and jobs, and is not told here. When the console stops it forgets what it
  has not told yet: run history has it.
- **Notices** go after 6 seconds, but not while the mouse or the focus is on one, nor while the page is
  not in sight. They keep out of the way of the line you type in.
- **Keys.** Every button shows its key, in it or in its tip, and one act has one key on every page.
  - `F1` opens a sheet of the keys that work where you are now, and so does `?` outside a field.
    `F1`, `Esc` or a click beside it closes it. It has the keys that no button shows too: those of the
    rows, the graph, the board, a text and a SQL box, while you are in one. In a form or a question it
    has that one's alone. **Keys of this page** in Ctrl+K is the same sheet.
  - The ones to know: `F2` renames, `Del` moves to the trash, archives or deletes, `Alt`+`R` runs,
    `Ctrl`+`Enter` does what the form is for, `Ctrl`+`S` keeps a version or a revision, `Alt`+`Q` goes to
    the filter (beside a text, to its outline), `Alt`+`X` clears the filters, `Alt`+`M` shows more, `Alt`+`N` makes a new one, `Alt`+`E`
    edits and `Alt`+`U` is **More**. `Alt`+`.` pins the page or takes its pin off, `Alt`+`1`…`9` picks a level by its number, `Alt`+`0` Global, and
    `Alt`+`←` and `Alt`+`→` go back and forward.
  - `G`, then a letter, goes to a screen: `G` `Q` is Queries, `G` `D` `L` the design library. With a number from 1 to 9 it opens
    that pin. The menu shows the letters and the numbers, and a list of them opens when you wait a third of a second. `Esc`, a click or a letter of
    no screen ends it. In a field, a text, the rows of a result or an open box `G` is a letter like any
    other. What you typed and did not send stays for when you come back.
  - **Every list is walked by its rows.** `↓` in the filter goes to the first row, `↓` and `↑` go on from
    row to row, and `↑` from the first one is the filter again, with what you typed. Right after typing,
    `↓` waits in the field until the list is the one of your text, so it never goes to a row that your text
    leaves out. A page without a
    filter has its first row on `Alt`+`Q`. `Home` and `End` are the first and the last one that is there,
    `PgUp` and `PgDn` go a screen. `Enter` opens the row, `Ctrl`+`Enter` in a tab, `Alt`+`Enter` beside,
    and back brings you to that row, as `Alt`+`V` does to the one that you left on that side. `Space` ticks
    it where rows can be ticked (tasks, subtasks, Promote); elsewhere it scrolls. A list that is read again
    leaves the focus on the same row, at the same place on the screen; when that row is gone, the next one
    has it. When so much is new that your row is no longer among the first 500, the filter has the focus,
    and a notice says so.
  - `Del` asks first or leaves an **Undo**. It takes what the page is about, and only while nothing or that
    thing's own title and buttons have the focus: in a list, a card, a panel or a text it does nothing, so
    it never takes the whole for a part. F1 says there that it waits. The yes to a question is
    `Enter`, and `Alt`+`Y` to one that is asked a second time, that deletes a secret or that empties the
    trash: never the key that asked.
  - A question, and a form that opens filled in, take no yes for their first half a second, by a key or a
    click: a second press meant for what was there before agrees to nothing. What you have typed in takes
    it at once.
  - What deletes for good (**Empty the trash…**, **Prune…**), and what is one of many alike, has no key: `Tab`
    goes to it and `Enter` presses it.
- **Two screens in grey are not built yet:** Sources and Dictionaries, of a later phase. They say what
  they will be for.

## What is recorded

What changes something is a recorded run, with **the console** as what started it. So is every call
you start from a form, also one that only reads, as the same command would be. Search as you type is
not, nor is following a link, the Tools screen, a form that is only filled in, or its command.
Doctor is: each doctor is a run, as `toft doctor` makes it. What the page only reads (a list, a run, a log that is
followed, how the calls go that you started, a lake's tables) is read with recording off (`Session.read`),
so looking around adds nothing to `toft runs list`, and what shows beside JupyterLab is asked for
every few seconds that way; nor does a draft that is kept as you type, of a document, a query or a
form, while each version is a run (`docs.save`). Reading does count as use: a level's session does not expire
while its page is open.

A level's session opens when you first open a page of that level. As `toft.init()` does, that
finishes the level's expired sessions. Global opens none: it counts each level's runs through a
session that keeps no record of itself (`levels.reader`) and leaves the level as it was.

## Who can use it

It listens on `127.0.0.1` only, on the port that its home keeps. Each start makes a token of 256 random
bits, which a browser holds in a cookie (`HttpOnly`, `SameSite=Strict`).

A browser gets that cookie from the link it is opened with. The link has a token of its own, and
**works once**: then it is worth nothing, also in the browser's history, and another takes its
place. The terminal shows each fresh link, for another browser, or for the same one when it was
closed and dropped its cookie. A browser that has the cookie is let in by a used link too. With the
answer to a link the browser drops all that it keeps of the address but its cookies, and a link that a page
or a service worker opens lets nobody in: both are for what another program may have left there.

```text
The console runs at http://127.0.0.1:23124/. It is open in your browser. Ctrl-C stops it.
For another browser, or for this one once you closed it, open this link. It works once:
  http://127.0.0.1:23124/?token=...
That link was used. A fresh one, for another browser or this one once closed:
  http://127.0.0.1:23124/?token=...
```

Before anything reads a request further, a file's too, it is refused unless:

- its `Host` is `127.0.0.1:PORT`, given once. `localhost`, or a site's name that was made to lead
  here (DNS rebinding), is another host;
- its `Origin`, if it has one, and its `Sec-Fetch-Site` are the console's own. A change must have
  an `Origin`;
- it carries the cookie, or opens a link that was not used. A token anywhere else is refused.

**A page knows its console again.** While the console is stopped, any program of this computer can listen on
its port, and a tab that is still open would send it what you typed. So a page is given a number and a
key by its first answer, and asks for a proof with every request (`Toft-Page`), which the answer has to
hold (`Toft-Here`). Only a console of the same home at the same address can give it. The page asks for one
first, without the cookie, before every request with something typed in it, and before any other one when
the last proof is over a tenth of a second old or a request failed. That takes about 5 ms. A picture, a
frame, the worker that draws diagrams and a part of the page are asked for in the same way. It believes no
answer without a proof, and says `NOT_THE_CONSOLE`. A proof lets nobody in.

Not stopped: a tab that is **closed** within a second of the console's end sends what was typed in it and
not kept, once for each text, as it has no time to ask; and JupyterLab saves its notebooks at a port of its
own, without a proof. The design has the whole list ("The console's address").

**A change is done once, also when its answer is lost.** When the connection breaks after the console did
what a page asked, and before the page heard so, the browser or the page asks again. Each change has a key of
its own (`Toft-Once`), so the console does nothing twice and says what it said the first time. It keeps an
answer for five minutes, in memory alone. When it was started again meanwhile, or no answer comes the second
time either, the page says that the change may be done or not, and shows what is there now: look before you do
it again. After "Maybe undone" the next `Ctrl`+`Z` is about that same change: it takes it back, or says
"Undone already" and leaves the change before it to the press after that. A file you stop, or that is changed
on the disk, once all of it had gone may be in the library: the page says so, and says that nothing was kept
only when it knows. A script that asks the console itself needs no key; without one each request is done.

The page itself may run only the console's own files (`Content-Security-Policy`), and no other page
may frame it. All a run stored is shown as text: HTML stays as it was typed, a terminal code shows
as `^[[31m`, and a mark that would turn text around shows as its number, `⟨202E⟩`.

Of two things the page shows another address inside itself: JupyterLab (the next section), and a PDF
of the library, in the browser's viewer, from `/pdf/LEVEL/ID`. That address gives PDFs only, by their
first bytes, and may be framed by the console alone. A PDF's JavaScript, forms and files did nothing in
Edge that the owner did not click; a link in one that is clicked leaves the console, which the
browser asks about first, and the other site is not told where you came from. Any other library file
is never a page here: a picture is drawn, a text is read and shown as text, and the rest, HTML too, is
a download. A file's name and title are in no address.

A secret typed in a form is typed hidden: its field shows nothing, not even how long it is, and
beside it stands `typed, hidden`. It is in the page's memory until the call starts, and in
the request's body: never in an address, the browser's storage, a tab, an answer or run history.
Nothing typed in a field, a bind value or a search too, is for the browser to remember: each says so
in the two ways that Edge heeds, as it writes what is typed in any other to its profile, to offer it
again and to restore a closed tab. What it kept of an earlier toft goes with Edge's own **Clear
browsing data**: **Autofill form data** and **Browsing history**. A copied command is on the clipboard, where the system
may keep a history of it: it holds what run history shows, and never what history dropped.

A query's rows and the values of its binds are in the page's memory and the console's, and stay
nowhere else: in no run, address, log or error, nor in the browser's storage. Only a date word
(`@yesterday`) is kept with its run, and the day it was. A batch of rows passes
through a file in the level's temp folder, on its way from the process that reads the database: the
console removes it as it reads it, before the page shows the batch, and one that a killed console had
not read goes as a session next opens in that level. The SQL that ran is in
the run (**Runs and jobs**), an edited one that you did not save too, as when a notebook runs it. So
a value that must not be kept goes in a bind, not in the SQL.

A document's text is in its editor's memory and in requests' bodies: never in an address, the
browser's storage, a log or an error. The page shows it as text and runs nothing of it: no HTML, no
script. A `[[link]]` in it opens an artifact of toft and nothing else, by its id, and the name and
the section it says are in a request's body, never in an address; a web address in it is not one to
click. The snippets a search shows are pieces of texts too, and stay on the page. What is searched
for is in no address either; a browser that opens its tabs again after a restart keeps it with the
tab, as it does what is typed in any page. A text that holds a link that lets a browser in here is
refused, so that none is kept.

**What this does not stop:**

- *A browser that offers to save a password.* The form asks it not to (`autocomplete`), and some
  offer all the same: say no.
- *Whoever opens the link before you do*, in any browser of this machine. Yours then says
  `NO_TOKEN`: if a link you never opened was used, stop the console. A link is printed only to a
  terminal, or when the browser was not opened.
- *The browser's own history.* toft puts nothing in the browser's storage, but the history has the title
  and the address of each page you opened, and those have names in them: of a document, a query, a table,
  a profile, a tenant. It has them of all your tenants together, and a browser that syncs its history with
  an account sends them off this computer. Use a browser profile without sync for toft.
- *Another program of yours.* It can read the browser's cookies, or toft's catalogs themselves.
  The command line the browser was started with has the link, until the browser has used it.
- *Another program that listens on `127.0.0.1`.* Cookies ignore ports, so the browser sends it the
  console's cookie if you open its page. Its page cannot ask the console anything, but the program
  has seen the token. Two consoles do not mix: the cookie's name has the port.
- *Another program at the console's own address*, while the console is stopped or had to take another. An
  open tab sends it nothing, but a bookmark, a reload or a download goes to it: you see its page. Don't leave
  that open: once the console is back at the address, a page of that program that is still open in a browser you let
  in can ask what the console's page can. Close it before you open the console's link. When the console says that
  another program has its address, look which one it is.
- *Another user of this machine* who can reach your `127.0.0.1` still needs the token.
- *A program that keeps the console busy.* Any program of this machine can connect without a
  token. The console holds 100 connections at once and closes each that says nothing for 15 s, so
  2,000 that say nothing kept your browser out for about 11 s. Nothing is lost: it answers again
  once they are gone.

## JupyterLab in the page

A cell's output may be a script, and it runs as JupyterLab's page. So that page is on an address of its
own, never on the console's: `http://127.0.0.1:PORT`, another port for each level, on which the
console's server listens from the first time a page shows that level's JupyterLab until the console
stops. What comes there it hands on to the level's JupyterLab, which runs beside it on a port of
its own with a token of its own (see [notebook](../notebook/README.md)).

**These ports are not kept.** After the console was started again, JupyterLab is where it was with its
kernels, and at a new address in the page: a reload finds it, and a tab that was open shows it anew within
seconds. What was not saved in it then can't be saved from there: the tab keeps that page, and says to
copy it.

- **Its token stays with the server.** It reads it as `toft notebook open` does (`notebook.reach`, which
  is no run) and puts it on what it hands on. JupyterLab writes it in its page: it is taken out there, and covered in every
  other answer. So it is in no page, address, header, result, run or log. The browser's cookie of the
  console goes no further than the server.
- **Who is let in**: the browser that the console let in, by the same cookie, `Host`, `Origin` and
  `Sec-Fetch-Site` as above. A web socket must have its own address as `Origin`. The one thing another
  address may do is show it in a frame, and then only the console's: `frame-ancestors` names it.
- **The console's page may frame one thing more**: its own `/lab/LEVEL`, a page that holds nothing but the
  frame of that level's address, and may show nothing else. The port is in no other policy.
- **What a script in a notebook can do**: what the notebook's kernel can, in that level. The console's
  page and API, and the JupyterLab of any other level, refuse it, as they do any other site. It can't
  put another page in the console's place (the frame's `sandbox`), but it can open a window. It can
  tell the page around it what is open, what is not saved, and that one of the keys above
  was pressed: the page takes nothing else from it, and shows names as text.
- **Another program of yours** can start JupyterLab itself, and read its token in the level's `temp/`, as
  it can read toft's catalogs. One that takes the port of a JupyterLab that was killed is taken for
  it while it answers as one: it gets a token that opens nothing any more, and what the page sends.
- **A cell that sets hundreds of cookies** can log you out of the console, or keep the page from loading,
  as cookies are the same for every port: delete the cookies of `127.0.0.1` in the browser's settings, and
  use the link that the console shows in the terminal.
- JupyterLab asks no other computer: the extension that looks for news is off here. What a cell asks for,
  it gets.
- **Its own fields are JupyterLab's**: whether the browser's spell help is on in a cell, a file's name or its find is
  not for toft to decide, and the browser may send what you type there. The browser's setting counts there
  ("Spelling", above).

Uploads and downloads go through it, up to 512 MiB in one request, and hold up no level's requests.
A page that isn't the one this toft knows (another JupyterLab, say) isn't shown, and says so.

## Limits

One request at a time in each level: the next waits its turn, and after 30 s is `LEVEL_BUSY`;
after 2 s while a restore has the level to itself (`Limits.alone_s`), as a browser has six
connections to the console, and the other levels need them.
Levels do not wait for each other. A call started from a form has a session of its own and holds
up nothing (but an operation with `needs_level_alone`, a restore, runs in the level's own): 20 may
run at once, and the answers of the last 50 that ended are kept (`starts.py`). A promote's answer
holds the texts of the copies, so it is given once and then kept no more, from Tools too
(`GIVEN_ONCE`). No answer is kept once the browser's page that would ask for it is gone.
Sizes and Doctor hold up nothing either: each has a session of its own for each level, and four
levels' sizes are counted at once. An answer has 100 findings of each doctor at most, and says how
many more there are. Sizes and what Doctor found are in the console's memory only: they go when it
stops. What may take long to read, a lake table or its history, is asked in a session of its own that only
reads, six at once in all levels: a table with thousands of versions holds up nothing else. A restore waits
for those that run in its level, and none begins until it has ended. A list of
lakes has 5,000 tables at most and a table's page 5,000 columns, and both say how many more there are.
Eight cursors are open at once at most (`TOO_MANY_CURSORS`), each in a session of its own, and
the console keeps up to 32 MB of the long cells of each (`cursors.py`).
A request's body is at most 1 MiB and its headers 32 KiB; only one that carries a document's text
or a query's SQL may be larger, up to what 10,000,000 bytes and 1,000,000 take as JSON (a control
character takes six), and all of those together are 128 MiB at most: the next waits, and is `CONSOLE_BUSY` after 30 s, before it is
read. That counts what is sent: the text read from it takes as much again for a moment, and more (a
request of 60 MB took the console from 66 MB of memory to 242). While Python reads the JSON of one,
the other requests wait, 0.4 s for 60 MB. A client has 15 s to send a request and as long to read the answer; 100 connections at once
(`Limits` in `server.py`). A log comes in parts of 128 KiB, and the page holds about a million
characters of it.
A file for the library may be as large as a copy into toft, 10 GiB unless you set another limit. It is never held whole: it goes to
the level's temp folder as it comes, at most 4 MiB ahead of the disk, one file after the other. When
it is stopped, or the page goes, nothing of it stays. A picture or a PDF is read from the disk as it is
sent, or only the part that the viewer asks for (`transfers.py`).

## Add a screen

A screen has two parts, and one line in a table ties it to the navigation.

**1. What it asks.** Add `screens/<name>.py` here, with a function for each thing the page asks and
their `ROUTES`, and add those to `ROUTES` in `screens/__init__.py`:

```python
"""Screen 25, Notebooks: list the notebooks, tag one."""

from toft.console.screens.base import Action, Asked, Report, Route


def find(asked: Asked) -> Report:
    found = asked.read("artifacts.find", type="notebook", **asked.given)
    return {"notebooks": found["artifacts"]}


def tag(asked: Action) -> Report:
    return asked.do("artifacts.tag", id=asked.path["id"], **asked.given)


ROUTES = (
    Route("GET", "notebooks", find, takes=("tags",)),
    Route("POST", "notebooks/{id}/tag", tag, takes=("tags",)),
)
```

Which modules there are, a screen asks `asked.modules`, and the operations of them all are
`operations(asked.modules)`: never `toft.modules.MODULES`, and never `operations()` alone. The
console is given one list as it is made (`Console(specs=...)`), and its sessions are opened with the
same one. A screen with another list would offer a form that no session knows.

The first route that fits an address answers it: `notebooks/counts` goes before `notebooks/{id}`, or
it is the notebook named `counts`.

### A change that can be undone

A route that changes something needs no other that takes it back. Every answer of a `POST`, and every
call that a form started, says what it changed:

```json
"runs_made": [{"run_id": "01K…", "level": "acme", "operation": "work.done", "at": "…", "undoable": true}]
```

The page gives that `run_id`, and nothing else, to `POST …/changes/RUN_ID/undo` (`screens/undoing.py`).
A change is a call that ended well, was no dry run, and whose operation changes something
(`changing.py`): a report with `changed`, `new`, `made`, `added` or `moved` says itself when nothing was.
There are two ways to have one undone:

- **The module keeps what its changes replace.** It has an operation `<module>.undo` that takes a
  `run_id`, puts that id in the report of each change as `undo`, and beside it has the hidden read
  `<module>.undoable`, which lists the runs that can still be taken back. This one also works in a terminal
  and after the console was started again.
- **The console remembers it.** A row in `BACKS` (`backs.py`) says how the thing is read (by its id), and
  which call puts back what was. An operation that does several things has a row for each (`row_of`), as `artifacts.views` has. The console reads it before and after the change, and once more
  right before the undo. When what the change changed is not as it left it, that is `CHANGED_SINCE`; a
  time among the facts of a thing has to be an `ages.own_stamp`, or two changes of one moment look alike;
  with `whole=True` nothing at all of it may have changed, as for what then goes to the trash; with `whatever=True` anything may, as Recent
  grows all the time. It is kept
  in memory, for an hour and never on disk: the next request of any page after that hour drops it. Where the call would refuse what was, as a later toft wrote it,
  `calls` gives None, and no Undo is offered: what the thing's own read says of that is in `Thing.more`.

`tests/unit/console/test_backs.py` has one table of the rows, and each is tried with the thing changed
since, and with another of its name in its place (what comes back from the trash and goes there
again is in `test_trash_screen.py`). A refusal that no further try gets past goes in
`ENDS` (`changing.py`): it is answered with `over`, and the page then goes on to the change before. After any
other, such as `CATALOG_BUSY`, the next press tries the same change again.

A route with `of="tenants"` is of no level: it is asked at `/api/<path>`, and the tenant commands
answer it (`screens/tenants.py`). What it `do`es is in the history of the tenant that it names. One
that is `apart=True` too reads every level, or the `{level}` of its path (`screens/everywhere.py`): it
gets tenant commands of its own (`Levels.across`), as each request of any page asks the others which
levels there are.

A route whose requests carry a long text says how long, `body=` in bytes; any other is refused past
1 MiB before it is read. A `GET` whose answer the page sends back, as an editor does, is
`exact=True`: it is the text as it is kept, or an error, never one with something taken out.
A route that takes a file is `brings=True`: the body is a line of JSON and then the file's bytes, and
`asked.file` reads them as they come. One that gives a file is `gives=True`, and answers with a
`Going`, which says how the browser is to take it (`transfers.py`). Each file of the owner's that a page
gets goes that way, so that it can't run as a page of the console.
A `POST` that a page sends as it closes, and hears no answer to, has `insists=` with the names of
what only that request holds: the console does it again until it succeeds (`leaving.py`).

A screen that shows rows opens a cursor with `Action.open` and gives the page its id; the page then
asks `cursors/ID` (`screens/cursors.py`), whichever screen it is of. Such a route is `beside=True`: it
asks only what the console itself holds, so it is answered while the level is busy. Who closes the
cursor, and when, is in the design ("The Queries screen's cursor").

A route that only reads and may take long, such as a lake table with thousands of versions, is
`apart=True`: a reader of its own answers it, beside the level's session (`Levels.apart`). It
records no run and changes nothing, also where it is a `POST` because its question is too long for an
address.

A `GET` that Global also asks, of every level, has `opens=False` in its route: it opens no session
of a level that has none.

A `GET` can only `read`, recorded as no run: an operation whose handler says `reads_only = True`,
that it changes nothing ([dispatch](../dispatch/README.md) says when it may). Any other is
`NOT_A_READ`. A `POST` can `do` (a recorded run), or `start` one that the page does not wait for.
The Scratch page alone has a yes that holds for a while, in `yeses.py`: no other route asks that.
One that opens a cursor on a profile gives it `still=unchanged([ROW])`, so no row shows of a profile
that was changed as the run began (`PROFILE_CHANGED`).
One that uses a profile asks `screens/production.py` first (`weighed`): its params with what each
`@last` stands for, in which environment, and what to ask. An operation whose profiles are in what it
is given, as a pipeline's are in its document, has a line in `NAMED_IN` there. One that takes away
what a pipeline finds by its name, as `dataset.drop` and `storage.trash` do, has a line in `_BEFORE` of
`screens/uses.py`: its question then names those pipelines.
`start(..., alone=True)` makes it in the level's own session, for an operation that needs the
level to itself; what a page must still be told meanwhile is its route's `beside`, answered
without that session.
A screen needs no form of its own for an operation: link to its page
(`pageIn(level, 'commands', 'storage.create')`).

It imports no module's code (`scripts/architecture.py` says so): the values a field may have are
those `describe` gives for the operation's params, as `words` in `screens/artifacts.py` reads them.
Both only call operations: a screen that needs something no operation gives needs an operation, in
the module that owns the data. An unknown name in a request is refused before the function runs;
what the names hold is the operation's to parse, as the command line's words are. An operation's
error reaches the page with its hint. An operation whose answer may hold a secret does not belong
here: no answer may.

**2. Its page.** Write its view in `console/src/screens/<name>/` and give the screen's line in
`console/src/screens.ts` its `pages`. The addresses, the navigation, the level switcher and the
browser's title follow from that line. How, and the parts to build it from:
[console/README.md](../../../console/README.md).

Test the first part with the fake session of `tests/unit/console/conftest.py` (`start(answers)`):
which operations are asked, with recording on or off. It answers what the test says, but only a
call that a real session would run: a name that is no operation, a param it has not, or a read by
one that is not `reads_only` is refused as there. Test the second in `console/tests/`.

## What the page asks

Under `/api/`, all JSON. An answer has the operation's `warnings`; a failure is
`{"error": {"code", "message", "hint"}}`.

| Request | Operation |
| --- | --- |
| `GET /api/start` | `tenant.list`: the levels with their numbers and colours, the one to open at, and the tenant that `TOFT_TENANT` holds the console to (`held_to`); which toft it is (`version`, and `built` of its page), what a page knows this console again by, and why it is not at its usual address; and the `look` that is kept with Personal (`light`, `dark`, or empty: as the computer), null when that can't be told now |
| `GET /api/tenants` | `tenant.list`: every tenant and personal, with how many promote words each has; and the number and colour that the `next` one gets, by the rule that `tenant.create` has |
| `POST /api/tenants`, `GET /api/tenants/command` | `tenant.create`; none: the same as a command |
| `POST /api/tenants/NAME/archive`, `…/unarchive` | `tenant.archive`, `tenant.unarchive` |
| `POST /api/tenants/NAME/colour` | `tenant.set_colour`: the colour it had (`was`), and the tenant that has it now (`swapped_with`) |
| `GET /api/global`, `GET /api/global/levels/LEVEL` | `tenant.overview`, by week, day and month: the numbers of every level; one level's again, with what its files take and how much its lakes grew |
| `GET /api/global/week` | `tenant.week`: when each tenant's entries are in the week of `day`, without personal's |
| `GET /api/levels/personal/week`, `…/week/free` | `schedule.list` and `schedule.free` of personal, for the same page: its entries in full, and its free half hours. Any other level is refused (`ONLY_PERSONAL`) |
| `GET /api/levels/LEVEL/goes-on` | `runs.counts`, `sessions.waiting_jobs`: what archiving it leaves to go on |
| `GET /api/levels/LEVEL/settings` | `tenant.settings`, of that level alone: the only answer with the promote word list |
| `POST …/settings/words` | `tenant.set_promote_words`, for the list as the page showed it (`base`). It names the words it took away |
| `GET /api/levels/LEVEL/promote`, `…/promote/count` | `tenant.promote_kinds`, and `artifacts.find` and `artifacts.counts` of those: what the owner wrote; `tenant.settings` for how many words the scan has |
| `GET …/promote/before` | `runs.list`, `runs.show` and `artifacts.named`: the last 20 copies that were made |
| `POST …/promote/scan`, `…/promote/copy` | `tenant.promote`, started beside the page: a dry run with the copies' texts; confirmed |
| `GET …/use/theirs` | `artifacts.find` of personal's queries, pipelines, presets and templates, 200 of each at most (`more`; with `words`, of those that have them in their name or type), each with the copy of it that is here (`artifacts.copies`). No run |
| `POST …/use/look`, `…/use` | `tenant.use_here` of something of personal's (`of`: `personal:ID`), under the name `to`: a dry run; the copy. A name that is taken is refused with a free one |
| `GET …/made-from/ID` | `tenant.made_from`: what of personal's an artifact was copied from, and whether that changed since |
| `GET …/promote/calls/ID`, `POST …/promote/calls/ID/left` | How that call goes, and what it found or made: its answer once; the page goes before it came |
| `GET /api/levels/LEVEL/runs` | `runs.list`, 50 runs; `before=RUN_ID` for older ones |
| `GET …/runs/counts` | `runs.counts` |
| `GET …/runs/RUN_ID` | `runs.show`, `artifacts.named`; whether it can be undone (`undo`), by what `…/changes` asks; which day each date word was (`dates`) |
| `GET …/runs/RUN_ID/log` | `runs.log`, its end; `after=` or `before=` a byte |
| `POST …/runs/RUN_ID/log/find` | `runs.log_find` of the words in `text`; `after` or `before` a byte. A POST, so that they are in no address; it records no run |
| `POST …/runs/RUN_ID/cancel` | `runs.cancel` |
| `GET …/sessions` | `sessions.list` |
| `POST …/sessions/TOKEN/finish` | `sessions.finish` |
| `GET …/search`, `…/search/matches` | `artifacts.search` and `docs.search`: the matches of both, each once; how many, up to 100, with those of SQL and tasks |
| `GET …/search/sql`, `…/search/tasks`, `…/search/columns` | `query.search`, `work.search` and `dataset.columns`: each match with its line. The filters are asked of `artifacts.find` first. The console keeps the tables' columns in its memory only, 500,000 at most (`COLUMNS_NOT_KEPT` says what is not looked into), and looks for what changed 2 s after the last look, or later where a look costs more (30 s at most). Each is asked on its own, so a slow one holds nobody up. They record no run |
| `GET …/search/closest` | `artifacts.names`: up to two that are called nearly so |
| `GET …/artifacts`, `…/artifacts/counts` | `artifacts.find`, `artifacts.counts` |
| `GET …/artifacts/words` | `artifacts.types`, and the stages and link types there are |
| `GET …/today/PART` | `day.show` of one part: `tasks`, `log`, `running`, `failures`, `inbox`, `pipelines` or `backup`. The failures go as far back as `?back_to=` says, which a page that stays open gives as it had it first. Each is answered beside the level's session, so that one which waits holds up no other. No run |
| `GET …/today/start`, `…/today/start/counts` | `day.show` of the part `start`, a tenant's first things, with whether the card was dismissed (`put_away`, which the level keeps as it keeps how its screens were left: `artifacts.screen`); how many of them are there, lack something or can't be told, and never what, for the tenant's page. Both are `apart`, as they look into folders. No run |
| `POST …/today/start` | `artifacts.keep_screen`: the card is `put_away`, or shows again. No run |
| `GET …/today/counts` | How many of each, for Global; null for what is not known. No run |
| `POST …/today/visit` | `day.visit`: when the failures that the reader saw were read (`at`). No run |
| `POST …/today/tick`, `…/today/seen` | `day.tick`, with the `line`, its `day`, its `key` and the task that it `closes`; `day.seen`, with the `runs` that stood there, and the `back_to` of the page that had them |
| `POST …/today/line` | `docs.daily_line` |
| `GET …/inbox`, `…/inbox/counts` | `inbox.list`, 500 at most, and `docs.kinds`; how many wait, for Global. No run |
| `POST …/inbox/line` | `inbox.read`: what a text says while it is typed. No run |
| `POST …/inbox/capture`, `…/inbox/file` | `inbox.capture`, with the `draft` it saves; `inbox.capture_file`, with the file as the body. `once`: the word of its page for it, so that it is there once when it is sent again |
| `GET …/inbox/left` | `artifacts.drafts`: what was sent from a page that is gone, and is not captured. No run |
| `POST …/inbox/sort`, `…/inbox/delete` | `inbox.sort`, `inbox.delete`: of one or several, and their dry run |
| `GET …/artifacts/ID`, `…/artifacts/ID/runs` | `artifacts.get`, `artifacts.related` and `artifacts.whereabouts`; `runs.list`, the last 10 |
| `POST …/artifacts/ID/WHAT` | `tag`, `untag`, `describe`, `stage`, `status`, `link`: the operation of `artifacts` |
| `POST …/links/LINK_ID/unlink` | `artifacts.unlink` |
| `GET …/drafts/SAVE:OF/typed` | `artifacts.typed`: what is typed and not saved for the operation SAVE (`work.update`) on the artifact or table OF (a table by its `delta_id`; by its name of then, the last one typed for such a table); without `:OF`, for what SAVE would make. `is_saved`: the run that was to save it did, so there is none |
| `POST …/drafts/SAVE:OF/draft`, `…/drafts/SAVE:OF/left` | `artifacts.draft`: the `texts` by param, and what they said before (`was`), or without them a discard; what a closing page had. No run |
| `GET …/changes` | `runs.ended`: what the console changed in the last hour, the newest first. Whether each can still be undone (`undoable`): `undoable` of each module that has an `undo`, `tenant.settings`, `storage.trash_list` with `runs.latest`, and what the console remembers; `runs.named` and `artifacts.named` for what each was |
| `POST …/changes/RUN_ID/undo` | the `undo` of the module that made the change (`artifacts.undo`, `work.undo`, `docs.undo`), `tenant.undo_settings` for promote words, `storage.restore` for what went to the trash, and else the calls that its row in `BACKS` names. `with`: other runs that go back with it, or none of them does |
| `POST /api/tenants/changes/RUN_ID/undo` | the same for a tenant that was archived, brought back or given another colour |
| `POST /api/worked` | none: the owner did something in this `level`, at that time (`at`); so the capture window begins there |
| `GET /api/calls`, `POST /api/calls/seen` | none: the calls that the pages started, in every level, that run or that ended and no page has shown (`ids`: those that one has shown now). Of an error it says the code alone: the page may be of another level |
| `GET …/graph` | `artifacts.graph` with its counts: at most 500 artifacts and the newest 4,000 links between them (`more_links` says that they have more); with `id`, its neighbours to a `depth` |
| `GET …/screens/SCREEN`, `POST` the same | `artifacts.screen`: what the screen was `kept` with, but for what is `gone` since, which it says (`artifacts.find`, `artifacts.named`, `docs.kinds` or `docs.design_list` tell), and the `names` of ids. `artifacts.keep_screen` for what `changed`. The menu's groups are the screen `menu`, whose answer has what every level shares too; that is Personal's `everywhere`, which Global asks for alone, as its menu has no groups. No run |
| `POST …/many/WHAT` | One change to all that a list ticks, each as the page saw it: `tag`, `untag` and `archive` are `artifacts.tag_many`, `artifacts.untag_many` and `artifacts.archive_many`, `kind` is `docs.set_kind_many`. With `dry_run`, what it would do |
| `GET …/views`, `POST …/views/WHAT` | `artifacts.saved`; `artifacts.views` to `save`, `delete`, `pin`, `unpin` a saved view by its `name` |
| `GET …/pages` | `artifacts.pages`: what is pinned and Recent, things and pages alike, in one answer (`limit`, `text`; `by_day` for each day that one was open, and with what is pinned). No run |
| `POST …/pages/visit` | `artifacts.visit`: the `page`, its address after the level, was open for two seconds, and calls itself `title`. No run |
| `POST …/pages/WHAT` | `artifacts.views` to `pin`, `unpin`, `move` (to a `place`), `rename` (a `name`), each of an artifact (`id`) or a `page`, and to `forget` Recent. Each has its Undo, and none asks first |
| `GET …/runs/RUN_ID/rerun`, `POST` the same | `runs.kept` for the form; `runs.rerun`, once it is valid and, where it asks, confirmed |
| `GET …/runs/RUN_ID` (its `asks_for`), `…/command` | `runs.kept`: the call as a command |
| `GET …/presets`, `…/presets/NAME` | `runs.presets`, `runs.preset_show` |
| `GET …/tools` | `toolkit.list`: every operation and kit, with its tier, whether it asks first, and why it has no form |
| `GET …/zips`, `GET …/kits/KIT/sizes` | `toolkit.zips`: those that the level has, and the one that is `making`; `toolkit.zip_sizes`. No run |
| `POST …/zips` | `toolkit.zip` of a `kit`, in a `size` and for a `system`, started: its call is followed as each is, and Stop is `…/runs/RUN_ID/cancel`. `once`: the word of its page for it |
| `GET …/zips/ID`, `…/zips/ID/file` | `toolkit.zip_open`: whether it is there and whole, asked before the browser saves it; the file, as a download with its own name |
| `POST …/zips/ID/delete` | `toolkit.zip_delete` |
| `POST …/presets` | `runs.preset_save`, of a run (`run_id`) or of a form (`operation`, `params`): then `problems` when one is wrong, and nothing is saved. `replace` takes a name that is there |
| `GET …/presets/NAME/run`, `POST` the same | `runs.kept` for the form; `runs.preset_run`, for the preset as the form showed it (`saved_at`) |
| `GET …/commands`, `…/commands/OPERATION` | none: the operations a page may run, and one's form |
| `GET …/commands/OPERATION/names` | what the command line completes a field with |
| `POST …/commands/OPERATION/command` | `runs.kept`: the call a form holds as a command, or its `problems`. No run |
| `POST …/commands/OPERATION/start` | the operation, once its params are valid and, where it asks, confirmed. `draft`: which draft it saves (`of`, `base`, `writer`, `number`, `texts`, `was`), which is dropped once the call ended well; the routes that save one text (a task's `update`, an artifact's `describe`, a table's `note`) take it too |
| `POST …/commands/OPERATION/start/days`, `…/runs/RUN_ID/rerun/days`, `…/presets/NAME/run/days` | the operation's `days_by` (`pipeline.dates`): which day each date word of the form is now. No run. The start gets back what the page showed (`days`): when that is no longer so, or it showed none, it starts nothing, and answers with the `days` as they are. Nor does it when they can't be read: it answers why. A value that can't be read is a problem at its param, with the variable it is of (`key`) |
| `GET …/started/ID` | how a started call goes, how much it has copied (`progress`), whether it waits for a program (`can_cancel`), what a job says it did so far (`report`), and its answer; `broken`: the rules that rows broke, with some of those rows |
| `POST …/started/ID/left` | nobody will ask for that answer: the browser's page goes while the call runs |
| `GET …/tasks` | `work.list`: what is to do, and what was closed in the last 7 days (`closed=all`: ever), up to 2,000; `work.counts` of the level, and of personal; `artifacts.find`: which of the level's own are `unsorted` |
| `GET …/tasks/counts` | `work.counts`, for Global |
| `GET …/tasks/ID` | `work.show`, and `artifacts.get` for whether it is `unsorted`. Personal's is `personal:ID` |
| `POST …/tasks/line` | `work.read_line`: what is read off the end of a line while it is typed. No run |
| `POST …/tasks/create`, `…/tasks/add`, `…/tasks/ID/update` | `work.create`; `work.add`, from one line; `work.update` |
| `POST …/tasks/status`, `…/tasks/due`, `…/tasks/priority` | `work.set_status`, `work.set_due`, `work.set_priority`, each of many tasks as the page has `seen` them, and its dry run |
| `GET …/initiatives` | `work.initiatives` (`archived=true`: those too), up to 500, beside the level's session |
| `GET …/initiatives/counts` | `work.initiative_counts`, for Global |
| `GET …/initiatives/names` | `work.initiative_names`: the level's, and personal's beside them, to pick one |
| `GET …/initiatives/ID`, `…/initiatives/of/ID` | `work.initiative_show`; `work.initiatives_of` a task, an artifact or a run |
| `POST …/initiatives/ID/status`, `…/link`, `…/unlink` | `work.initiative_set_status`, `work.initiative_link` (`instead`: out of the others), `work.initiative_unlink` |
| `GET …/schedule` | `schedule.list`: the entries of the days `when` names, personal's beside them, the tasks due then and the clock changes |
| `GET …/schedule/counts` | `schedule.list` of this week, for Global: only how many |
| `GET …/schedule/plan`, `…/schedule/free` | `schedule.free` and `schedule.unplanned`; `schedule.free` alone |
| `GET …/schedule/ID` | `schedule.show`; `on`: one day of it. Personal's is `personal:ID` |
| `POST …/schedule/read` | `schedule.read`: when it is, by what is typed in the form so far. No run |
| `POST …/schedule/create`, `…/schedule/ID/WHAT` | `schedule.create`; `update` and `remove` (`on` or `every`, and `seen`), `put-back`, `notes`: the operation of `schedule` |
| `POST …/schedule/import`, `…/schedule/sent` | `schedule.import`, of a path that was typed; `schedule.import_sent`, of the file the request brings, which toft doesn't keep; each with its dry run |
| `GET …/documents`, `…/documents/words` | `docs.list`; `docs.kinds` and `docs.settings` |
| `GET …/documents/texts` | `docs.search` with `beyond_titles`: those that the list of the same filters does not have by their title. Asked beside the level's session |
| `GET …/documents/ID` | `docs.show`; with `unless_edit=N`, no text while it is still that one |
| `GET …/documents/ID/versions`, `…/diff` | `docs.versions`, `docs.diff` |
| `POST …/documents/new`, `…/documents/ID/WHAT` | `docs.new`; `draft`, `save`, `name_version`, `rename`, `kind`, `fields`, `delete`, `restore`, `archive`, `unarchive`: the operation of `docs` |
| `POST …/documents/ID/aside` | `docs.save` with `aside`: a text that another one came before, as a version before the document's own |
| `POST …/documents/ID/follow` | `artifacts.mentioned`, with recording off: what a `[[link]]` names, by its `target`, as it is written |
| `GET …/templates`, `…/templates/counts` | `docs.templates`, with what is typed and not saved (`draft`), and in a tenant personal's own beside them; for Global only how many of its own each level has |
| `GET …/templates/NAME`, `…/versions` | `docs.template_show` (`from_version=N`; `builtin=true`: toft's own), `docs.template_versions` |
| `POST …/templates/NAME/save`, `…/reset` | `docs.template_save`, `docs.template_reset`: `after=N`, the version that it was typed over, is refused with 409 when another came meanwhile |
| `GET …/review-queue`, `…/review-queue/counts` | `inbox.list` and `docs.review`, 50 of each reason with how many there are; how many wait, for a level's own line and for Global. No run |
| `POST …/review-queue/still-right`, `…/review-queue/tick` | `docs.still_right` of a `thing`; `docs.tick_question` of a `doc`, by the question's `key`: refused with 409 when it was changed since |
| `GET …/designs`, `…/designs/counts` | `docs.design_list`: the designs, with their projects, baseline and checklist, and `work.initiatives_of` those it shows (`initiative=ID`, or `none`: only its designs, by `work.initiative_things`); for Global only how many at each stage |
| `GET …/designs/templates`, `…/designs/ID` | `docs.templates`; `docs.design_show`: what a design has beside its text |
| `POST …/designs/ID/start` | `docs.start_project` |
| `POST …/designs/ID/baseline`, `…/tick`, `…/lines/add`, `…/lines/remove` | `docs.design_baseline`, `docs.design_tick`, `docs.design_add_line`, `docs.design_remove_line` |
| `POST …/documents/ID/shown` | `docs.library_shown`: what the `![[links]]` in sight show, or why not. No run |
| `GET …/library`, `…/library/ID` | `docs.library_list` and `docs.library_uses`: every file and which documents show it; `docs.library_show`, with the sentences around it |
| `GET …/library/ID/file`, `…/text` | `docs.library_open`: a picture, or with `save` any file as a download; `docs.library_text`: the first MiB of a text |
| `GET /pdf/LEVEL/ID` | `docs.library_open`: a PDF for the browser's viewer, and nothing else |
| `POST …/library/plan`, `…/library/look` | `docs.library_plan`, `docs.library_look`: what adding these files, or the one at a path, would do. No run |
| `POST …/library/send` | `docs.library_put`: a file that comes in this request, a new one or the missing one of `file` |
| `POST …/library/add`, `…/library/ID/put-back` | `docs.library_add`, `docs.library_put_back` from a path, each a started call |
| `POST …/library/ID/WHAT` | `rename`, `source`, `delete`, `restore`: the operation of `docs` |
| `GET …/daily`, `…/daily/DAY` | `docs.daily_days`: the log of a day (today's), the days around it, and the lines that can be carried over |
| `GET …/daily/due` | `work.list` of what is late or due today |
| `POST …/daily/start`, `…/daily/carry` | `docs.daily`; `docs.daily_carry`, with `lines` and the `of` they were numbered in, or `leave` |
| `POST …/documents/ID/place` | `docs.place`: where its cursor is, a `line` and a `letter`. No run |
| `POST …/documents/ID/left` | `docs.draft`, `docs.save`: what a closing page had, whole (`text`) or only what changed (`pieces`) |
| `GET …/storage/scopes` | `storage.list`, `storage.trash_list`, and the sizes known so far |
| `GET …/storage/scopes/SCOPE`, `…/files` | `storage.show`; `storage.browse`. Personal's scope is `personal:NAME` |
| `GET …/storage/used` | `storage.list` and `storage.trash_list`: how many scopes and bytes, for Global |
| `POST …/storage/sizes` | `storage.show --size` of each scope, or of one (`scope`), beside the page |
| `GET …/storage/trash`, `…/trash/emptying` | `storage.trash_list`: the entries by `text` and `which` (`past` its days, `kept`), `limit` of them; what emptying would take, by its ids and first names |
| `GET …/storage/trash/ID/place` | `storage.trash_place`: a free name, and the entry of its scope when that is to come back first |
| `GET …/storage/backups` | `backup.list` |
| `GET …/storage/doctor`, `POST` the same | none: what the last look found; every `<module>.doctor`, once |
| `GET …/queries`, `…/queries/count` | `query.list` and `query.search`, with `query.drafts`; how many, for Global |
| `GET …/queries/last` | `runs.latest`: when each query last ran, asked as its page opens or is shown again |
| `GET …/queries/ready` | `runtimes.explain`: whether an archived tenant has the runtime that a run with this profile needs, asked in the profile's own environment, as the run is made there |
| `GET …/notebooks` | `notebook.reach`: the JupyterLab that runs, without its token, and whether it answers; when none runs `runs.list`, for whether it was stopped since the console began |
| `GET …/notebooks/beside` | `sessions.list`, `sessions.jobs` and `runs.named`: the session of the open `notebook`, its newest 20 jobs, and the level's other open sessions |
| `GET /lab/LEVEL` | `notebook.reach`: the page around that JupyterLab's own address |
| `GET …/lakes`, `…/lakes/count` | `storage.list`, `dataset.tables`: the lakes with their tables' names, and personal's; how many, for Global |
| `POST …/lakes/facts` | `dataset.facts`: what the list says of up to 500 tables, only of those that changed since their `marks`. It reads, and is no run |
| `GET …/lakes/last` | `runs.latest`: the last write of each table by the table's id (`writes`), or by the name it was given when it kept no id (`named`), and the last check of each contract at a version (`checks`), each with how the rules went |
| `GET …/lakes/table/TABLE` | `dataset.show`; with its `mark`, nothing while the table is as it was. Either way `archived_lakes`, which no statement reads (`storage.list`). Personal's is `personal:TABLE` |
| `GET …/lakes/table/TABLE/rule` | `dataset.rule_query`: the statement that finds the rows that break the rule at `place` of the contract at a version (`checked_as`). It reads no row, and is no run |
| `GET …/lakes/table/TABLE/history`, `…/links` | `dataset.history`, with who made each version (`runs.makers`); `artifacts.graph` |
| `POST …/lakes/table/TABLE/note`, `…/contract` | `dataset.annotate`, in the place of the note that was read (`was`); `dataset.contract`, of the contract that was (`replaces`): to clear it, or to put rules back as they were (`put_back`) |
| `POST …/lakes/table/TABLE/job/summary`, `…/job/check` | `dataset.stats`, `dataset.check`, each a started job; `of` is what the page shows, and one that runs for a page that shows the same is that one; a `GET` says why an archived tenant can't start it (`runtimes.explain`) |
| `GET …/lakes/answer/ID` | how that job goes, and what it found |
| `POST …/lakes/table/TABLE/rows` | `dataset.fetch_many`, in a session and a thread of its own |
| `GET …/projects`, `…/projects/git` | `storage.projects`, with each one's stage (`artifacts.find`); `storage.projects_git`: where git stands in each, asked after it |
| `GET …/projects/count`, `…/projects/form` | how many projects, and how many whose last tests failed, for Global; none: the fields of a new project, from `ProjectConfig` |
| `GET …/projects/place` | `storage.project_place`: what is at the place of a new project called `scope` |
| `GET …/projects/project/SCOPE`, `…/files` | `storage.project_look`, `artifacts.related`; `storage.project_files`: one folder (`dir`), `limit` of what is in it |
| `GET …/runtimes`, `…/runtimes/sizes`, `…/runtimes/count` | `runtimes.overview`; the sizes known so far, and how many are `left` to count; how many, with how many something is wrong and what they take, for Global |
| `GET …/runtimes/runtime/NAME` | `runtimes.show`, with what Doctor finds wrong with it (`runtimes.overview`) |
| `GET …/runs/about` | `runs.list`: the last 20 of a `module` about the thing called `name`, or without one about none: what a project's or a runtime's page finds again |
| `GET …/pipelines`, `…/pipelines/count` | `pipeline.overview`: each pipeline with its last runs, personal's too; `pipeline.list`: how many, and how many failed, for Global |
| `GET …/pipelines/new` | `pipeline.new_look`: what is known of the answers so far, what is wrong with each, and the `command` that does the same. `reads=file` when the form asks for a file; with `whole`, what is missing is wrong too |
| `POST …/pipelines/new` | `pipeline.new`, a started call: makes the notebook, and drops the form's draft. The same `once` finds what an earlier request started |
| `GET …/pipelines/uses` | `pipeline.uses`: the pipelines that use the `table` or the `query`, those that may, the saved `queries` that read the table, and the same in sentences (`said`) |
| `GET …/pipelines/pipeline/NAME` | `pipeline.show`, at the revision `rev`: `REVISION_NOT_FOUND` when the pipeline has no such one. Personal's is `personal:NAME` |
| `GET …/pipelines/pipeline/NAME/revisions` | its newest revisions, `limit` of them |
| `GET …/pipelines/pipeline/NAME/runs` | `pipeline.runs`, and `runs.list` for the dry ones, the newest first: `limit` of them |
| `GET …/pipelines/pipeline/NAME/diff`, `…/sql` | `pipeline.diff` of `a` and `b`; `pipeline.load`: the SQL of one step |
| `GET …/pipelines/answer/ID` | how a run that was started from the page goes, and what it found |
| `GET …/vault`, `…/vault/count` | `vault.overview`: every profile with its last test, and its secret as a word; `vault.list`: how many, for Global |
| `GET …/vault/profile/NAME` | the same of one, with `vault.named_by`, `runs.list` and why its last test failed. An archived one is found by its id, or by its artifact's, as links have it |
| `GET …/vault/forms` | `vault.forms`: what a form asks for on each platform |
| `GET …/vault/copied` | `vault.copied`: what became of the last secret that was copied, never the secret |
| `POST …/vault`, `…/vault/profile/NAME/edit`, `…/archive`, `…/copy` | `vault.add`, `vault.edit`, `vault.archive`, `vault.copy`. A secret is in the body of the first two and in no answer |
| `POST …/vault/command` | the command that does what a form holds. It says that there is a secret (`--secret=-`), and is not given it |
| `GET …/query/NAME`, `…/query/NAME/diff` | `query.show`, `query.typed`, `artifacts.related` and `vault.list`; `query.diff` |
| `GET …/queries/ID/typed` | `query.typed`: the draft of the query with this id, of the new one (`new`) or of the Scratch page (`scratch`), and what its runs were given |
| `POST …/queries/ID/draft`, `…/queries/ID/left` | `query.draft`: what was typed, or `discard`; what a closing page had. No run |
| `POST …/queries/ID/remember` | `query.remember`: the profile, the rows at a time and the kind of each value. The page gives no value yet, which the operation would keep (the query plugin's README, "What a query was run with last"). No run |
| `POST …/queries/binds`, `…/query/NAME/compare` | `query.binds`, `query.compare`: of an edited text, which only a body can hold. They read, and are no runs |
| `POST …/query/NAME/save`, `…/query/NAME/rename` | `query.save`, `query.rename` |
| `POST …/query/NAME/rows` | `query.fetch_many`, or `db.fetch_many` for an edited text (`dataset.fetch_many` of a query over the lakes, whose `profile` is null), in a session and a thread of its own. It says the latest revision that the page shows (`seen`), or the one that was picked (`rev`) |
| `GET …/scratch`, `POST …/scratch` | `vault.list`: the profiles the Scratch page can run on. A page that has a `yes` posts it, and hears for how long it holds. No run |
| `GET …/scratch/ran` | `runs.latest`, `runs.show`: the last texts that ran and have no name |
| `GET …/scratch/names` | `dataset.tables`, `dataset.columns`, `storage.list`: the lake tables with their columns, all in one answer, or that they are the `same` as those of the `mark` it is given. `left` says how many are still to be read. No run |
| `POST …/scratch/binds` | `db.screen`, which refuses what does more than read, then `query.binds`; with no `profile`, for the lakes, that one alone. No run |
| `POST …/scratch/rows` | `db.fetch_many`, or `dataset.fetch_many` with no `profile`: the first rows, or the question about production with the id that the yes to it names; and the profile as it is now |
| `POST …/scratch/ask_again` | none: the console ends the `yes` that it holds |
| `GET …/cursors/ID`, `POST …/cursors/ID/next`, `…/end`, `…/cells` | none: how those rows go and which day each date word is (`dates`), the next batch, its end, and the whole texts of cells that were cut. They are no runs |

It is for the console's own page, which is built with it, and changes with it.

## When something is refused

| Code | What to do |
| --- | --- |
| `NO_TOKEN` | The link was used before, or the browser was closed and its cookie is gone. Open the newest link in the terminal the console runs in, or start it again. |
| `LINK_PASSED_ON` | A page or a service worker opened the link, of another program that had this address before. What it left in the browser is removed: close its tabs, and open the newest link. |
| `NOT_THE_CONSOLE` | Something else answers at the console's address, which the page sent nothing to. Stop that program, start the console again, and open its link. |
| `NOT_THIS_ADDRESS`, `ANOTHER_SITE` | Use the address the console printed, not `localhost`. |
| `TOKEN_MISPLACED` | The token was in an address. Leave it out: the browser sends it. |
| `CONSOLE_STOPPING` | The console was stopped (Ctrl-C) before the request had its turn: it was not done. Start the console again, then do it again. |
| `CALL_CANCELLED` | Its Cancel was pressed, on this page or another: the program it waited for was ended, and its run says `cancelled`. Start it again if it is still needed. |
| `CALL_STOPPED` | The page's own word for a call that ended before it was done and names no error, such as one that Ctrl-C stopped. Its run's log says how far it came. |
| `LEVEL_BUSY` | A call of the level still runs, and the page asks again a few seconds later. `toft --tenant NAME runs list --status running` shows what runs meanwhile. While a restore has the level to itself, wait for it: Backups shows how far it is. |
| `LAST_TEXT_WAITS` | A restore was not made, as what was typed last on a closed page is not kept yet, and the reason stands beside it. The console goes on trying: restore again a moment later. |
| `OPERATION_NOT_OFFERED` | It takes or gives rows for code, or opens a program in your terminal (`docs edit`): run it in a notebook or a terminal, as the hint says. A re-run or a preset is no way around it. |
| `UNKNOWN_OPERATION` | Pick one in Tools, or with Ctrl+K; `toft --help` lists every command. The hint has the closest name. |
| `COLUMNS_NOT_KEPT` | A search looked for a column in only a part of the tables, as their columns are more than the console keeps. Look for the table by its name, or on the Lakes page. |
| `TOO_MANY_STARTED` | 20 calls started here still run. Start it again when one has ended. |
| `CONSOLE_BUSY` | Other large texts are being read. The page sends its own again by itself. |
| `HOLDS_LINK` | The document holds a link that lets a browser in here. Open that link, which uses it up, and then the document. |
| `LAST_TEXT_WAITS` (a warning) | What was typed last on a page that was closed can't be written yet. Do what it says, and leave the console running: it tries again until it can. |
| `LAST_TEXT_NOT_KEPT` (a warning) | It can't be kept at all. Look what is missing in the document, and type it again: then the warning goes. |
| `TRASH_NOT_EMPTIED` (a warning) | Do what it says, then `toft docs gc` in that level. |
| `STARTED_NOT_FOUND` | The console was started again, or 50 later calls ended: the call's run is in Runs and jobs. |
| `NOTEBOOK_OPEN` | Undo of a new pipeline: another tab or browser has its notebook open in JupyterLab, or JupyterLab gives no answer. What is not saved there would be lost. Look there; Undo again takes it all the same. |
| `NOTEBOOK_SILENT` | JupyterLab runs and does not answer now. Wait a moment, or press **Stop** on the Notebooks screen, which ends it. |
| `NOTEBOOK_UNSAVED` | Undo of a new pipeline: its notebook has cells in JupyterLab here that are not saved, so it stays. Save it, or close it there without them. |
| `NOTEBOOK_NOT_RUNNING` | JupyterLab ended meanwhile. **Start JupyterLab** on the Notebooks screen, or `toft --tenant NAME notebook start`. |
| `NOT_INSTALLED` (Notebooks) | JupyterLab, or VS Code's `code` command, is not there: the hint has the command that installs it. |
| `LEVEL_NOT_FOUND` | Pick a level that `toft tenant list` shows. |
| `PATH_OUTSIDE_SCOPE` | An address was changed by hand to lead out of its scope. Go back to the scope's page. |
| `FORM_TOO_LARGE` | A form holds more than 1 MiB, so it was not sent. Make the call in Python, or put the data in a file. |
| `FILE_NOT_SENT` | The page was left or its connection dropped while it sent a file: nothing of it was kept. Send it again. When it says that the file may be there, all of it had gone before the connection broke: look for it first. |
| `NO_PREVIEW` | The browser shows no file of this type here, whatever its name says. Download it. |
| `FILE_GONE` | The file was deleted just as the page was to get it. Load the page again. |
| `ZIP_NOT_FOUND`, `ZIP_NOT_WHOLE` | The seven days of a kit's zip are over, it was deleted, or a program changed it. **Get as zip** on the kit's page makes it again. |
| `DESCRIPTION_CHANGED`, `GOAL_CHANGED`, `NOTE_CHANGED` | The text is another one than when you began: the form shows it. Save yours over it, or discard yours. |
| `DRAFT_STALE` | Another page typed there meanwhile: the page shows both, and you pick one. |
| `INVALID_REQUEST`, `METHOD_NOT_ALLOWED`, `BODY_TOO_LARGE` | The request is none that the page of this toft makes. |
| `PAGE_IS_OLDER` | toft was updated while the page was open: reload it. Its top says whether what you typed is kept. |
| `CONSOLE_NOT_BUILT` | `git checkout -- src/toft/console/web`, or build it: `console/README.md`. |
| `CONSOLE_NOT_INSTALLED` | `uv sync --all-packages --extra all` in the checkout. |
| `HOME_IN_CHECKOUT` | Start it from your work folder. |

## Files

| File | What it has |
| --- | --- |
| `command.py` | `toft console`: making the console and what opens its sessions, both with the modules that the command has; opening the browser, printing its links, stopping on a signal. |
| `run_script.py` | What the run scripts ask: no home in the checkout, and hints with a command as the owner types it. |
| `server.py` | The HTTP server (Tornado): one handler, which asks the guard first. |
| `guard.py` | Which requests are answered, the link and the cookie; and which on JupyterLab's addresses. |
| `levels.py` | A session and a thread for each level, opened again when its tenant is archived or brought back; and the tenant commands. |
| `labs.py` | The address of each level's JupyterLab: what it hands on, what it takes out, and how it takes the console's look. |
| `address.py` | The port that the home keeps, what takes its place while it is taken, and the proof by which a page knows its console again. |
| `listener.py` | How the console listens, on its own address and on those. |
| `sizes.py` | What each scope takes, counted beside the page. |
| `doctors.py` | Doctor, run beside the page when the owner asks. |
| `starts.py` | The calls a page starts and does not wait for, each with its own session and thread. |
| `changing.py` | What counts as a change that `Ctrl+Z` goes back through, and which refusals of an undo are its end. |
| `backs.py` | What takes back a change whose module keeps nothing of it, and what the console remembers for that. |
| `leaving.py` | What a page sent as it closed and could not be kept at once: tried again until it is. |
| `transfers.py` | Files that go through the console: one that a page sends, and one that it is given. |
| `tidy.py` | `docs.gc` and `toolkit.gc` (the kits' zips after their seven days) as the console starts, in a thread of its own: looked at first, and a run only where something goes. With `TOFT_TENANT`, in that tenant alone. |
| `screens/` | What each screen may ask: its routes. |
| `pages.py` | The built page, read once at the start and answered by exact path; and the look that is written into it. |
| `look.py` | Which look a page gets, before it is drawn. |
| `web/` | The built page. Never edit it: build it from `console/`. |
