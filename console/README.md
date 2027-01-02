# The console's front end

For whoever builds the console's page; to use toft you need none of this.

The page of `toft console`: Vue 3, TypeScript and Vite. Its server, and what the console does for
the person using it, are in [src/toft/console/README.md](../src/toft/console/README.md).

You need Node (22.18 or later) only to change it. The build is committed, in
`src/toft/console/web/`, with the licence notices of the packages in it (`licences.md`, which the
build writes, those of the worker that draws diagrams too: `vite.config.ts`).

```sh
cd console
npm ci --ignore-scripts         # the packages the lock file names, none of their scripts run
npm run check                   # lint, types and tests, as CI runs them
npm run build                   # writes ../src/toft/console/web: commit it with your change
npm run dev                     # builds again at every change: start toft console again to see it
```

CI builds the page again and fails when it is not what is committed.

## The tests in CI

CI runs the console's front end in three parts, each on a runner of its own. The first one also has
lint, types and the build. `shards.ts` deals the test files to them, the longest first, each to the
part with the least so far: a new file goes by its size, and the few that take much longer than their
size tells stand there with their seconds. To run one part as CI does:

```sh
npm run test -- --shard=2/3
```

A part has five minutes, and should stay well under 200 seconds on a slow runner. When one gets slow:

- Look at its log, which has the time of each file (`✓ tests/pressed.test.ts (165 tests) 40000ms`).
  When one part takes much longer than the others, bring the seconds in `shards.ts` up to date.
- Runners differ: one takes half as long again as another over the same tests.
- The time goes into drawing pages, not into waiting: a test's clock is made up (`later(500)` takes no
  half second). A test file that opens every page takes as long as hundreds of other tests, so put a
  new thing to look for on every page into one that opens them already.
- Nothing may hold on to a page that its test closed: at 10 MB each, a file of a hundred pages spent a
  third of its time on collecting them. `tests/forgotten.test.ts` fails then, and a heap snapshot
  (`node:v8`, `writeHeapSnapshot`) says who holds it.
- No file can be split over two parts, so a file that takes a third of all the tests' time is as long
  as its part.

## Where things are

| Path | What it has |
| --- | --- |
| `src/screens.ts` | Every screen, in the navigation's order: its number, name, address and pages, the letters that open it after G (`go`, the one place for them), the other words that find it (`also`), and what it shows in Global (`across`). `AT_GLOBAL` has the few that Global's own menu names, and `RECENT` the page "All of them", which no menu's group has. |
| `src/screens/<name>/` | A screen's pages, and what only they use. |
| `src/shell/` | What is around every page: the navigation, the header, Ctrl+K, the tabs, the page beside, Global. |
| `src/tabs.ts` | The pages that are open, by level: in the page's memory only. A tab is of one level, so `goToLevel` leads back to where the reader was. The page beside has a router of its own (`shell/SidePane.vue`), so a page asks `useRoute` and `useRouter`, never `window.location`. |
| `src/levels.ts` | The levels there are. `pageIn(level, 'runs', id)`: every page's address (ESLint refuses one built by hand). |
| `src/colours.css` | Every colour by its name, light and dark (`light-dark(…)`), and what it is for: the one file that has a colour written out. `src/colours.ts` gives the value of a name to what can't take the name: a canvas (`valueOf`, of either look), and the tab's icon (`lightOf`). |
| `src/look.ts` | The look: light, dark, or as the computer. `look`, `pick`, and `isDark` for what draws by itself. It stands in the page's `<meta name="color-scheme">`, where the server wrote it before the page came. `shell/LookSwitch.vue` is the switch. |
| `src/tones.ts` | The colour of a level. `toneOf`: the class (`tone-blue`) that gives an element and what is in it `--tone`, whose two values, light and dark, are in `colours.css` (`--tone-blue`). `iconOf`: the browser tab's icon. A new colour needs its name there, its class in `style.css`, and its line here and in `TenantColour` (`toft/core/tenant.py`), at the same place: `tests/contrast.test.ts` and `tests/unit/console/test_tenants_screen.py` hold them together, and the first refuses one that is hard to read, or too near another for eyes that see no red or no green. The tenant list needs no migration for it, and the one that gave the colours stays as it is: a toft that doesn't know the colour goes on with the list, and draws that tenant in grey (`tone-none`) under the colour's name. |
| `src/othertabs.ts` | Tells the other tabs of the browser that the levels changed, as a tab that nobody sees asks for nothing and still shows its icon. |
| `src/editor/` | The editor of a text, CodeMirror 6 (`openEditor`). It is larger than all the rest, so only a page that needs it asks for it (`await import`). `load.ts` does that. `exact.ts`: a text in, and the same one out. `links.ts`: where a `[[link]]` is, and following one; what it names is the server's to say. `linknames.ts`: the names behind a `[[`, and `peek.ts` the look at what a link leads to; both ask the page (`naming`, `peeks`). `stands.ts`: a part of the text that was put there, wherever it is by now: for an Undo from outside the text, and `swap`. `sections.ts`: where a section and a code block start. `starts.ts`: where a text opens. `near.ts`: which lines show their Markdown signs, `preview.ts` what the others show instead, with `tables.ts`, `ticks.ts` and `code.ts`. What a key writes: `lists.ts` (Enter), `ticks.ts`, `emphasis.ts` (bold, italic), `cells.ts` (Tab, rows, columns), `menu.ts` (the `/` menu), `sheets.ts` (cells from Excel, and what is pasted into a cell). `held.ts`: what a held or a second Enter must not write. `picked.ts`: what is picked over several lines is taken out by the editor, never by the browser. `diagrams.ts`: the drawing under a Mermaid block. `untaken.ts`: says when an exception kept a letter out of the text. `language`: Markdown (`look.ts`) or SQL (`sql.ts`). For SQL, `tokens.ts` splits a text as its engine does, `statements.ts` cuts it into statements, and `box.ts` has the keys, what a run would send, and the word that is wrong. `names.ts` says which names a text could go on with, `offers.ts` shows them as they are typed, and `sqlwords.ts` has the words of each engine and says when a name needs quotes. `listbox.ts` draws that list, the `/` menu's and that of `[[`. |
| `src/diagrams/` | Mermaid diagrams. `render.ts` alone knows Mermaid: a text in, a picture or a fault out. It runs in a worker (`worker.ts`), which `draw.ts` starts with the first diagram, asks for one at a time, and ends when one takes over 4 seconds, when the worker does not start in 10, and when the console is gone. |
| `src/graph/` | A graph of artifacts, on screen 13 and on an artifact's page: `GraphPicture.vue` is the one part that shows one, `NeighboursGraph.vue` an artifact's own. `draw.ts` alone knows Cytoscape.js, which is loaded with the first graph (`load.ts`), and writes the names. `layout.ts` says where each goes, the same each time, in turns that leave the page free; `places.ts` keeps it while the page is open. `look.ts` has the colours, and the words that say the same. |
| `src/screens/documents/keeper.ts` | `keepText`: what keeps a document's text as it is typed, also once its page was left. The one place that sends one. One document has one keeper, however often it is open: what is typed in one of its editors is put in the others (`typed(by, made)`), and what the document is (`about`) and where its cursor stands (`spot`) are there for the next page of it. |
| `src/screens/documents/open.ts` | `useDocument`: a document that a page has open, with its keeper, and what the page says when it was changed elsewhere. The document's page and the daily log use it. |
| `src/screens/designs/` | The design space. A design's page is the document's (`screens/documents/DocumentPage.vue`), with these parts around the text; `design.ts` (`useDesign`) has its baseline and its checklist, asked for apart from the text. The parts come in one file of their own (`pages.ts`), so others import them from `load.ts` there. |
| `src/screens/documents/fresh.ts` | What a document's page opens with: the cursor in a new one's text, or at a section. In the page's memory, for once: a heading is never in an address. |
| `src/screens/documents/InText.vue` | What a text shows of the library (`embedded.ts` asks for the links in sight), and files that are pasted or dropped in it (`bringing.ts`). Loaded with the first `![[` or the first file. |
| `src/screens/documents/naming.ts`, `looking.ts`, `unlinked.ts`, `broken.ts` | What the page does for links: finds names and makes the note, says what a link leads to, and has the two lists of its panels (`UnlinkedPanel.vue`, `BrokenLinks.vue`). A fix is put in by the editor (`Editor.swap`), only while `keeper.isAt` the edit that the list is of; "Link it" is the server's, in another document. |
| `src/screens/notebooks/`, `public/lab.js` | JupyterLab in the page: `frames.ts` keeps one frame for each level, `LabFrames.vue` lays it, and `lab.js` runs in JupyterLab's own page. |
| `src/screens/library/` | Loaded when it is opened (`load.ts`). `copying.ts`: the files on their way, which go on while the reader is elsewhere in the console. `sending.ts`: one file in one request. `weighing.ts`: what the server says of files before one is sent. `PdfView.vue` has a frame in it. |
| `src/drops.ts` | Whether what is dragged or pasted has files. |
| `src/onelines.ts` | What is pasted with line breaks into a field of one line, one rule for every one: a page does nothing for it, but `data-between=", "` on a field whose words have commas between them. |
| `src/components/` | The parts screens are made from. A `toft` command is a `TypedCommand`, so it works as it is typed. `SqlEditor`: SQL to read and to edit, with its keys under it; `engine` says whose SQL it is, and what it exposes is in its one `defineExpose`: `focus()`, `part()` (what a run would send now), `sends(part)` (say that it goes out) and `wrong(at)` (mark the letters of it that the server says are wrong). A page that runs it asks `useToRun`, not these last three. `DataGrid`: rows of data by the thousand, of which only what is in sight is drawn (`src/grid.ts`). Its reader picks, copies, finds and sorts in them with the keys; `tools` puts buttons over them too, and its slot more of those. Give it `whole` where a cell may be cut. `DiffTable`: what changed between two texts, by line. `KeysWhile`: the keys of a part of a page, only while it shows. `OwnKeys`: a menu's, before the page's until it goes. `LevelSquare`: a level's sign, its number on its colour, for the switcher, a row or a title; `LevelDot`: the one without a number, beside an artifact. A name stands beside either: neither says anything to who can't see it. A round `dot` is for how a run is. `PopList`: a short list under the button that opens it, for the arrows and Esc; it stays inside the window. |
| `src/diff.ts` | `diffLines`: the server's diff as lines to show; `changeSaid`: `3 lines added, 1 removed`. |
| `src/screens/queries/keeper.ts` | `editOf`, `newOf`: what keeps the SQL of a query, or of the new one, as it is typed, also once its page was left; one for each at a level. The one place that sends one. `components/KeptLine.vue` says how it is with it, `components/KeptBox.vue` why it is not kept and which of two texts goes on, `LeftText.vue` what was typed for a query whose name another one has now. |
| `src/screens/queries/given.ts` | What a query's runs are given. The profile, the rows at a time and the kind of each value are kept with the query; the values are in the page's memory, by level and query. The Scratch page's go when it is left (`holdValues`). |
| `src/typed.ts` | `keepTyped`: what keeps a text that is typed and not saved as its draft on the server, also once its page was left, and has both of two that were typed at once. The keepers of queries and of forms are made of it. |
| `src/drafts.ts` | `useDraft`: the draft of what is typed for an operation's params, by what it changes (`work.update` of a task), or for what it would make. Its `saves()` goes with the request that saves it (`draft`), which has the console drop it. `savedUndo` is the Undo of a save that has the text as the draft again. |
| `src/components/TextForm.vue`, `DraftLine.vue` | One text that is typed for something, with its draft: `Esc` closes and keeps. The line says that something is typed there while its form is closed. `TypedForGone.vue`: a button that copies what was typed for a thing which is gone; `screens/lakes/OtherNote.vue` finds a table's note by the name of then. |
| `src/sending.ts` | What the keepers share: how long they wait, how much a closing page may send (`Closing`), and that nothing waits when it closes (`leaveAll`). |
| `src/gridpick.ts`, `gridsort.ts`, `gridfind.ts`, `gridcopy.ts` | What `DataGrid` does with its rows, each without a page: which are picked, in what order they show, which cells hold a word (`marks.ts` says when), and what goes on the clipboard. `src/gridfinding.ts` is what its find bar (`GridFind`, which a log has too) looks for and says; a log's is `src/screens/runs/logfinding.ts`, which asks the server. A value is text from the server to the clipboard and never one of the browser's numbers, which would lose digits. |
| `src/screens/queries/rows.ts` | `useRows`: the rows of a cursor that the console holds, and that it is closed when their reader goes. Each run gives it `all`, the call that saves every row (`SaveRows.vue`). |
| `src/screens/queries/torun.ts` | `useToRun`: what a run of a `SqlEditor` sends (give that `runs`): the words that are picked, the statement at the cursor, or the whole text without the `;` that ends it. `take()` at each run gives what goes out, and how a refusal of *that* is told: with the box's own line and its word marked, or without the mark once another run went out. |
| `src/screens/queries/ScratchPage.vue` | The Scratch page: the box, what it runs on, the band and the question. `yeses.ts` (`useYeses`) has the ids of its yeses to production, which the console's server holds: this side only shows until when, and says when the page is left. `run.ts` (`useRun`) is what a run is for this page and a saved query's: how its binds are asked for, the question that comes first, and why nothing began. `puts.ts`: where a text goes that is put in the box, so that all that stood there stays. `carried.ts` (`carry`, `carriedTo`): a statement that another page takes here, in the page's memory alone, for the Scratch page that opens next. `BindFields.vue`, `QueriesHead.vue` (the two tabs) and `ResultCard.vue` are a saved query's too. The draft is `scratchOf` of `keeper.ts`. |
| `src/screens/lakes/` | `trust.ts`: how far a table's rows can be trusted, of its newest version, the last write and the last check. `facts.ts`: what a list says of each table, asked a part at a time, by marks. `jobs.ts`: `useJob`, a job of a table that its page finds again; what it found is asked of the console each time. `statement.ts`: a table's name, and that of an older version, as DuckDB reads it (`inSql`), and the statement for the rows that break a rule, under what it says of them (`finds`). |
| `src/lazy.ts` | `lazily`: a page, or a part of one, that is loaded when it is first opened, so that the console's own file stays small. Export a screen's pages from one file, and give the list of screens `lazily(async () => (await import('./pages')).PipelinesPage)` for each (`src/screens/pipelines/load.ts`); a part has a second argument, what it is in words. One that can't be had is among what the shell could not ask: its **Try again** loads it where it is, and so does the next visit. No other loader for a component is needed. |
| `src/screens/pipelines/` | `layout.ts`: where each step stands in the diagram, and the lines between them. `words.ts`: what a run and each of its steps is said to have done. `given.ts`: the form of a pipeline's variables. `mine.ts`: `useMine`, a run that the page started, and the rows it alone has. `newone.ts`: `useLook`, what is known of the answers for a new pipeline (`NewPipeline.vue`). `uses.ts`: `useUses`, which pipelines use a table or a query, and `UsedIn.vue`, which lists them: for the page of anything a pipeline finds by its name. Both are in the console's own file, as other screens show them. |
| `src/screens/notebooks/frames.ts` | JupyterLab's frames, and what they are told. `show(level, notebook)`: have that notebook in front, as soon as there is a JupyterLab, for a page that made one; then go to the Notebooks page. `closed` when it was taken back. |
| `src/screens/search/names.ts` | `useNames`: the names there are for a field of an operation, searched on the server as one types. For `NameOptions.vue`. |
| `src/screens/vault/` | `clipboard.ts`: the secret that was copied last and how long it stays there, asked of the server until it is off, wherever the reader is; the secret itself is never in the page. `typed.ts`: what a profile's form holds, and what is sent of it: of a change only what changes. `words.ts`: where a system is, as its settings say it, whatever its platform. |
| `src/screens/tenants/tenants.ts` | The tenants there are, and each change of one. `useNewTenant`: the form of a new one, which opens its Today, for the list and for the page of a console without a level (`src/shell/NoLevel.vue`, which `App.vue` shows at every address until there is one). |
| `src/screens/global/` | `numbers.ts` (`useNumbers`): the numbers of every level, for Global and for a tenant's page, and the sizes, asked of one level at a time. `trends.ts`: what is counted, its units, and the bars and the numbers under them as they are drawn (`drawn`); a new kind of number is one more of `MEASURES`. `week.ts`: the week over all levels: a tenant's entry in the shape that the schedule's pages draw, what overlaps, and what is left of a day. |
| `src/screens/search/HiddenInput.vue` | A secret's field, for every form: it shows nothing, not even how long the secret is, and says beside it that something is typed. `field`: what the form around it calls it, which then keeps nothing of it. |
| `src/screens/weekly/` | The weekly review, at the address `review`. `week.ts`: `useWeek`, the parts of a week, made as Today's are (`usePart`, `PartCard.vue`), and where its notes are typed. `OpenCard.vue`: what is to plan or drop. `NotesCard.vue`: the notes and the finish; `FinishedCard.vue` stands in place of both once the week is finished. |
| `src/screens/today/` | The day. `parts.ts`: `useDay`, each part asked for by itself, how often, and the day that all of them are of. A part is its name there and a card in `TodayPage.vue`, made of `PartCard.vue`, which says what is asked for, not known or old: a card draws only what an answer said. `visit.ts`: what counts as a look at the failures. Those that ran well since are in the page's line under the title, which opens them in `FailuresCard.vue`. `started.ts`: which task a run was begun for, so that its notice can ask about it on any page. `start.ts` and `StartCard.vue`: the first things of a tenant, asked for by the card itself, only in an active tenant; its forms are those of their own screens (`AddProfile`, `CallBox`, `UseHere`). |
| `src/screens/inbox/` | Quick capture and the Inbox. `capturing.ts`: which box is open, of what, and what a text or a file is taken for. The box is there at the press of its key, before the server says anything, so that it has every letter; the shell asks before that what was typed in it the last time (`readTyped`). `CaptureForm.vue` keeps them as the draft of `inbox.capture`. What is sent is `underway.ts`'s until it is captured, and with "Keep it open" the box is empty again at once: each is a draft of its own, they go one after the other, one that got no answer is sent again by the same word (`once`), and one that is refused comes back into the box, or stands below it (`UnderWay.vue`) when something else is typed there. `SortCard.vue`: what the capture with the focus, or all that are ticked, are filed as. `takeNote(level, text)` opens the box with words that a page has already, as if they were typed there; what was left in it then stands below. `UnsortedLine.vue`: for the page of a thing that waits. |
| `src/screens/templates/` | Templates (screen 14). `working.ts` (`useWorking`): the template a page has open, what is typed over it (a draft of `docs.template_save`, which holds only what differs, and the version it was typed over), and its saves. `rules.ts`: what the page itself says of a text, its fill-ins and its sections; the server's `toft_docs/fill_ins.py` has the last word, and `tests/templaterules.test.ts` holds the two to the same words. The pages come in one file of their own (`pages.ts`), by `load.ts`. |
| `src/screens/review/` | The Review queue (screen 15). `queue.ts`: its rows, the group each is in, and what is said of it. `beside.ts` (`useBeside`): Alt+Enter shows the row's page beside the list without the focus, and the row it goes to next in its place. A row (`ReviewRow.vue`) has a button for each thing that can be done to it, and no key reaches another row than the one with the focus. The form that files a capture is the Inbox's (`SortCard.vue`, with `inRow`). |
| `src/about.ts` | `useAbout`: what a page is about, for a capture that is begun over it. `MakeTask` (`screens/inbox/`) says it and has the button: put one in the head of a page of one thing. `aboutIn`: what the page with the focus says. |
| `src/screens/initiatives/` | `InitiativeField`: which initiatives a thing belongs to, and putting it in one, for the thing's own page: take it from `load.ts`. `PickOne.vue`: an artifact by part of its name, on the page itself. |
| `src/screens/schedule/` | The schedule. `schedule.ts`: where an entry stands, in a week and in a month, and the minutes of a day. `WeekGrid.vue` moves one with the mouse and the keys, and sends where it was set down. `command.ts`: what the form does, as a command of toft's to copy. `fields.ts`: what the form sends, which is only what was typed; the server says when that is (`schedule/read`), so no page works out a date. `changes.ts`: each change with its notice, for the form, the week and the cards. `whole.ts`: one entry as it is now, also a day of a series that got another time meanwhile: a day is named by its date there and the time the series had. `EntryLink.vue` is an entry everywhere. |
| `src/screens/calls/` | What a page started about one thing, and what still runs of it: `useCalls` (`begin`, `follow`, `look` for a dry run) keeps them while the reader is elsewhere, and finds those of another page or a terminal in run history (`runs/about`). `CallsCard` shows them, each with its log and its Cancel; `OperationBox` is an operation's form that starts one, `DryRunBox` shows what one would do and then does it. `told` gives words for a call that ended well only: one that was stopped says that. A project's page and a runtime's use them. |
| `src/screens/runs/cancel.ts`, `CancelBox.vue` | `cancelRun`: cancels a run and says how it ended. `CancelBox` asks first, and says what becomes of what the run did. No other words for either. |
| `src/screens/search/RunForm.vue` | The form of any operation. A field that a flag stands in for (`stood_in_by`, from the param's `ask_unless`) goes away while the flag is on, and what was typed in it with it. `CallBox.vue` gives its slot what is filled in by then (`typed`), for a plan that depends on it. |
| `src/screens/search/started.ts` | `follow`: how a started call goes, until its end. `failureIn`: why a call that ended did not do what it was asked for, null when it did; ask it before you say that something was done, as a call that was stopped may name no error. `make`: a call that needs no form. |
| `src/brokenrows.ts`, `src/screens/lakes/BrokenRows.vue` | A rule that rows break. `besidesReport`: its error without the words on a report, for a page that says itself where the rows are; `hadRows`: whether some were in a report. `BrokenRows` shows them, a heading for each rule, and `go` takes the reader there. |
| `src/screens/search/answer.ts` | `useAnswer`: how a call goes that a page began, and its answer, for a page with no form of its own for it. |
| `src/screens/tools/zips.ts` | A kit as a zip: `useZips`, what a level has and what is being made in it, whoever asked; `getZip`, which the tab that calls it follows to its end and then has the browser save; `notSaved`, the notice of one whose tab is gone, which saves it; `picked` and `pick`, the size and the system of last time. `ZipCard.vue` is a kit's page's, `KeptZips.vue` the list's. For a test, `tests/zipping.ts` is the server's side of it. |
| `src/screens/projects/`, `src/screens/runtimes/` | `acts.ts`: what a project's **More** has, with the letter of each. `would.ts`: which of a runtime's calls show what they would do. `words.ts` in each: what a call that ended well did, in a sentence. |
| `src/screens/search/CallBox.vue` | An operation's own form over a page, held to `src/forms.ts` as any other. `sent`: what goes with the call and has no field; `stays`: it stays until the call ended, so a refusal shows beside what was typed; `edits`: what is filled in is what there is, and only what is changed is sent; `undone`: the page's own Undo brings back what is lost, so nothing is asked first; `draft`: what is typed is the page's `useDraft`, so `Esc` keeps it. |
| `src/unsaved.ts` | `askBeforeLosing`: the browser asks before a reload throws away what is typed and kept only in the page: for as long as the page lives, or the component that it is called in. |
| `src/forms.ts`, `src/keptforms.ts`, `src/components/KeptHere.vue` | What every form that closes keeps to: see "One rule for every form" below. `keptforms.ts`: what is kept of those that are closed, and which are open. `useForm` for one whose text is in the page's memory, `useDrafted` for one whose text is a draft on the server. Both are made of `useSending`, which sends a form once and begins the next. `KeptHere` is what a form says of it. |
| `src/lastword.ts` | `useLastWord`: what a page says to the console as it goes, with `sayLast` (`api.ts`): that its cursor can be closed, say. A page that closes has no time to ask who is there, so while there is something to say the console proves itself every 0.7 s (`staySure`). |
| `src/recognise.ts`, `src/proven.ts` | Whether it is this page's own console that answers. `get` and `post` see to it by themselves. What the browser asks for by itself needs one of these: `components/ProvenFrame.vue` for a frame, `useProven` for a picture, `onceSure` for one that no component draws, `beSure` (`api.ts`) before a download, `fromConsole` for code (`lazily` has it), `isThere` to end what must not outlive the console. `tests/ways.test.ts` fails for a way to ask that it does not know. |
| `src/api.ts` | `get`, `post` and `inLevel`: asking the server. `post` gives each change a key, and asks for a lost answer once more with it: the server does nothing twice. `Failure.unsure`: no answer came then either, so it may be done or not, and no screen may say that it was not (`tellNotDone` in `src/notices.ts` has the words). `isSending`, `allSent`: whether something is on its way that `Ctrl+Z` has to wait for. `sayLast`: what a page says as it goes. `Failure`: why not, with its hint. `isOlder`: toft was updated since this page was loaded, which `/api/start` tells; it is asked for that when something is refused or not loaded that a page of its own toft would have (`isUpdated`, `notLoaded`), and `shell/OlderPage.vue` says it. |
| `src/following.ts`, `src/ends.ts` | The calls that were started here, followed to their end by one question for all of them, at most once a second. `useClaim`, `useClaims` and `saw`: this page shows how a call goes, or several, so no notice does. `turn`, `atOnce`: wait for the turn to ask. `goingOn`: what the tab's title says. `ends.ts` has the words of the notice. What a page shows of a call that it does not know it claims by the run (`runKey`) or by the kit of a zip (`zipKey`). |
| `src/poll.ts` | `usePoll`: ask now and again while the page is open and seen. `turn` is what each question waits for, as one about a started call does. `now` asks at once and gives up the one before; `plan` asks when `every` says by now, after the rest that a slow answer is followed by, or at once what is older than it is told. The shell shows what it could not ask, with **Try again**, and a text that this page alone has, to copy or let go (`shell/NotAnswered.vue`), and the warnings of the answers (`shell/LeftOut.vue`): a page has nothing to do for either. |
| `src/across.ts` | `useAcross`: what each level says in Global. Of why one can't say it, which the server may say with a name in it, only that its page has that. |
| `src/size.ts` | `humanSize`: bytes as the command line writes them; `unitOf`: the unit it takes, for several in one. |
| `src/filters.ts` | `useFilters(picked, typed)`: a list screen's filters. Those picked from a list are in the address; those typed are in none (`looking.ts`), and `typing` waits for a pause. |
| `src/keeps.ts` | What each screen keeps of how it is left, in one table: the filters that hide something, with the words for them, and an order or a view, which hides nothing. A second one, `KEEPS_NOTHING`, says why each other screen keeps nothing. `tests/keeps.test.ts` opens every page of `src/screens.ts` and fails for one that is in neither, and for a filter that is not in the table. |
| `src/asleft.ts` | Screens open as they were left. `useFilters` tells it what is picked, and the router asks it before a page opens; a page does nothing for it. `shell/AsLeft.vue` is the line that says what is hidden. A link that must show a list as it is by default takes `asItIs(pageIn(…))` of `looking.ts`. |
| `src/menu.ts` | The menu as it is left: the open groups by level (none of them says anything while only the one of the page that is open is, so that is how it starts), and `folded`, for every level. `followMenu` has a page wait for it, and for `awaitPages` as a level opens. `narrow`: the window has under 1,000 px, so the menu is a drawer (`shell/MenuDrawer.vue`) and a second page opens in a tab. `turnMenu` is what its button and its key do at any width. |
| `src/pageroom.ts` | How much room a page has, which is less than the window's: the menu and a page beside take theirs. Under 1,000 px `components/PageFilters.vue` puts a page's filters behind one button, where the page has its `<FiltersPlace />`. |
| `src/heads.ts` | What stays under the header while a list scrolls: the row with the filter, and the head of a table. A page does nothing for it: the row is found by its filter, and the heights are measured, before Tab too. As the filter is typed in, the list shows from its start. |
| `src/focusmode.ts` | Focus mode, F8: `focusing`, by which a page leaves out what is around its text, and `useText`, with which it says that it has one. A page with a text has a `FocusButton`. |
| `src/editor/heads.ts`, `outline.ts` | The headings of a text and the one its reader is under. The first needs no editor, and `OutlineBox.vue` shows what the second says. |
| `src/screens/daily/month.ts`, `LogMonth.vue`, `DayField.vue` | The small month of the daily log and the field over it: which days a month shows and what the server is asked for them. The words for a day are the server's to read. |
| `src/foot.ts` | What stays at the foot of the window over a list: `useFoot` with the element (`data-foot`). Its height is in `--foot`, by which rows and what Tab goes to stop clear of it, and the notice makes way as it comes. |
| `src/tips.ts` | A tip stays in the window, or in the page beside: one rule for every `.tip`, moved as it shows. |
| `src/looking.ts` | What is typed on a page to look for something: never in an address, but in the state of the page's step in the browser's history. `lookingFor(pageIn(level, 'search'), text)` and `filteredBy` lead to a page with it; `placeOf` is where a page is, with it, for a tab and the page beside. `tests/everykey.test.ts` types in every field of every screen, and looks for it in the addresses. |
| `src/list.ts` | `useList`: the rows of a list screen, the newest asked again and again, older ones a page at a time. Never a gap, nor a row of other filters. For a list that is newest first. `useSortedList`: one its reader sorts, which asks again for all it shows (`own`: the page shows its failure itself; `now` asks at once). |
| `src/goto.ts` | The screens, and the levels, by words of their name: `screensLike` says which come first. A screen is found by its label, its tabs and what its pages show one of, in either number, so only a word that is none of these is an `also` of its. `screenIn(level, screen)`: a screen's address. |
| `src/begins.ts` | What Ctrl+K begins in plain words (New task, Back up now): each names a page and the button to press there, what it makes (`thing`), other words that find it, and what keeps a draft of what is typed in its form (`draft`), so that who is led back from it is told where that is (`keptIn`). `tests/begins.test.ts` presses each, and types in each. `newNote` is the last line, and New note, which open quick capture (`takeNote`). |
| `src/screens/search/deeper.ts` | What says the words elsewhere than in a name or a document: SQL, tasks, columns. `useDeeper` asks each on its own, `useStanding` gives their lines an order that no late answer changes, and `useClosest` has what is called nearly so. Ctrl+K and the Search page use the three. |
| `src/shell/going.ts`, `GoTo.vue`, `GoList.vue` | G and a letter, or the number of a pin: what waits, what it opens, and the list, which F1 shows too. The keys themselves are heard in `src/keys.ts` (`hearNext`), as all are. |
| `src/screens/artifacts/address.ts` | Where an artifact opens, by its type: `openIn(level, it)`, and `endOf` for the other end of a link. The one table for all links, so none is built from a type by hand: `tests/opens.test.ts` refuses that in the sources, but for a screen's own folder, which knows what it lists. The type of what you give says what else has to be there: a document's `kind`, and the `status` of what opens by its name. `openNamed(level, type, name)` is for a text or a step that names a thing and has no id of it. One that is archived opens on its artifact page (a profile on its own, by its id: `byIdWhen`), and a design on its own. A new type gets its line in `PAGES`, or in `NO_PAGE` with why; the same test goes through the types of the server. |
| `src/recent.ts` | What was open for two seconds goes first in Recent: the level is told (`pages/visit`), once for each address and again each time that its tab or window comes back to the front and stays there as long. A page does nothing for it but say its name (`useTitle`): null while it is not known, so that the page of what isn't there is never told of. `pageAt(route, title)` is the page's address as it is kept and pinned, with the filters that `KEEPS` lists and nothing that was typed: of a value that the server can't find among those that can be picked it keeps nothing (`picked.py`). `useRecentWhile` is for what opens over a page and has one of its own. A new screen, or a filter of one, goes in `src/toft/artifacts/addresses.py` too: `tests/recent.test.ts` opens every address, and says what is missing. It also holds the values of each filter, and where each type of thing opens, to what the server has. |
| `src/pages.ts` | `usePages(level)`: what is pinned and what was opened last, by one call; `pagesOf(level)` is what is known of it now, without asking. All who show some of it show the same: an answer to an earlier question never comes over a later one. `useLists` (`App.vue`) alone asks by the clock, and `awaitPages` as a level opens, for 250 ms at most. After each change of this page they are asked for again by themselves (`onChanged`, `onUnsure`), so no screen has to say that it changed something; `lookAgain()` is for who waits for them. |
| `src/quicks.ts` | What stands in Pinned and Recent, for the menu, Ctrl+K, the Knowledge home and G: `useQuicks(level)`. What is open now is not in Recent. `wayTo` is where one opens, `calledIn` its name, `wordOf` and `iconOf` what it is: a document says its kind, where it has one. `components/KeptLink.vue` is its link, which knows what to do with a pin of what is gone. |
| `src/pinning.ts` | `usePinning(level)`: each change of a pin, with its notice and Undo. It takes the level as the change begins and never again, as another may be open when the answer comes. `usePagePin`: the pin of the page that is open, or of another by `of` (`screens/tools/RowPin.vue`), for `components/PagePin.vue`, which `components/PageTitle.vue` has beside the title. Alt+. is that button's; where none shows, `shell/PageKeys.vue` has the key and says why there is none. |
| `src/shell/QuickLists.vue`, `QuickLine.vue`, `PinName.vue` | Both lists in the menu: opened, named and taken off, with the mouse and with the keys. While its reader is in the menu (`held`) no line of Recent goes from its place. |
| `src/shell/carrying.ts`, `CarriedPin.vue` | `useCarrying`: a pin that is moved, with the mouse or with the keys, always by the lists as they are at that moment. From the press until the button is up the window hears of the mouse: a browser takes a pointer's capture back as the line that it pressed is moved. |
| `src/links.ts` | `byClick`: a link that goes its own way, as to where a level was left, and is still a link for Ctrl and the middle button. |
| `src/unsent.ts` | `useUnsent(name)`: a line that is typed and not sent yet, there again for who comes back to the page. In the page's memory only, so the browser asks before a reload, and leaving the page tells that it is kept, with **Discard**. Say what became of a line that was sent: `refused(line)` puts it back, also for who left meanwhile, and `taken(line)` forgets one that stayed in its field. `notAdded(line)` in `changes.ts` is the notice that says which it was. |
| `src/behind.ts` | `useAsked`: what a page has asked for and not got yet, so that no key goes to a row that its filter leaves out. `useFilters`, `useList` and `useSortedList` say it for their page. |
| `src/rows.ts` | The rows of every list, on the keyboard. A page marks each with `data-row`, and that is all: see "What every screen keeps to". `toRow` goes to one, `inRow` is for the key of a button that each row has, `rowKept` gives the focus back to one, or to its neighbour. `goOn` is for a page that knows better than its neighbour what has the focus after a change, as the trash of Storage does: nothing there takes a second press for half a second. |
| `src/picker.ts` | One of a list that the arrows pick from a text field. |
| `src/marks.ts` | Finding words, by the one rule of toft (`toft.core.search` has the server's half): `wordsOf(typed)`, `holds(text, words)` for a filter, and `marked(text, words)`, the text in pieces with what was found, for `MarkedText`. `folded` gives a text without case or marks. Never compare what a person typed with `toLowerCase()`: `đ` would hide. |
| `src/visits.ts` | `useKept`: what the browser's back and forward give a page at once, so the reader's place in it holds. A value that no filter in the address changes is given with `always`, or going back after a change of filters loses it. A list's rows are kept by `useList`. |
| `src/title.ts` | `useTitle`: the page's name, once it is known, for the browser's title and its tab. |
| `src/counts.ts` | What `runs.counts` says, and a filter's choices with how many each leaves. |
| `src/time.ts` | A moment, in the reader's own time: `when` writes it for all pages, `wholeMoment` is what its hover says, `midnight` is today, and `lasted` is a length (`1m20s`). `soFar` (`3h07m`) and `leftUntil` (`34m left`) go on by the page’s one clock, `followClock`. A page shows one with `TimeOf`: see "A moment has one form" below. |
| `src/days.ts` | A day (`2026-12-24`) without a time, as a task is due on one: how near it is in words, its week, and the days after it. |
| `src/changes.ts` | `useChanges`: a page's changes, one at a time, each with its Undo. `change` does nothing while one is made, so that a second press is none; `changeOf` does so for one thing of several, as a row is, and has two presses on two things be two (a button in each row takes it, with `makingOf` of its row, and its list gets a line in `tests/two-rows.test.ts`); `inTurn` waits for it, for what was typed or set down. What the notice says may come from the answer, and `refused` shows a refusal where it belongs, such as on its field. A page that says more than that of a change takes `attempt` and `changed` (`src/notices.ts`), and `useOneAtATime` (with `aloneOf` for a row) or `useInTurn`: a second press that means something else, such as another stage, is taken after the first, and shows at once. |
| `src/copy.ts` | `copyText`: put a text on the clipboard, or say why the browser did not. |
| `src/notices.ts` | `attempt` a change, then say it was `changed`, with `takenBack` of its answer (see **Undo** below), and with what the reader may want next (`act`, a `nextAct`, `Alt+D`): the run that a re-run became. Its notice shows the answer's warnings too. `heard`: what another tab did to what shows here, with an Undo that goes with its notice. `on`, with `awayFrom(level, text)`: what it says in another level and in Global; see **A notice names a thing in its own level alone** below. |
| `src/undos.ts` | The changes that `Ctrl+Z` goes back through, by their runs: this page's, and of the level it shows those of every tab (`GET …/changes`). They are in the page's memory, as their words may be a level's alone. `onChanged` tells of each change that this page made and each Undo, in whatever level, for what shows names of things. |
| `src/undoing.ts` | What a press of `Ctrl+Z` does, one after the other, and what it says: which change was taken back, why not, or what is newer and can't be. |
| `src/keys.ts`, `src/text.ts` | The keyboard (`pageActs`: the buttons of the page that Ctrl+K lists, also while it is open over it; `pressNow`, `pressSoon`: press one from elsewhere); text of other programs. `number` and `many` (`text.ts`) write every count, `1,675`: `tests/counts.test.ts` opens each page with thousands of everything, and finds a bare one. |
| `src/letters.ts` | Which letter is typed to nobody, and so is no key of a page: the cursor is on its way, its field is gone, or it follows another letter. A page that sends its reader to a text that takes a while calls `toText()`. |
| `src/modal.ts` | The dialogs that are open over the page (`openOver`, `closeBox`). The notice of the last change goes into the one on top, as a browser lets nothing behind it be pressed: its Undo works with a form open too. Close a box by `closeBox` alone: in Edge the field below gets no caret else, and what is typed there is lost. |
| `tests/` | The whole page, with a server made up for the test (`tests/page.ts`). `tests/docserver.ts` is one of a single document, as `docs` writes, which a test has slow, gone or losing an answer. A test may take 60 s, as a busy computer needs, and a page that was closed takes no more keys or clicks. `tests/answers.json` is what the real server answers, and `tests/mentions.json` which `[[links]]` it sees in random texts, which the editor must see too. `tests/sqltokens.json` has how `toft.core.sql_text` splits random SQL, which `tokens.ts` must do too: write it again with `TOFT_WRITE_ANSWERS=1 uv run pytest tests/unit/core/test_sql_text.py -k console`. `tests/outline.json` has the list points and the headings that the server finds in random texts, which the editor must find too. `tests/cells.json` has a column of every type of data as the server says it, with its order and what Excel must get of each: write it again with `TOFT_WRITE_ANSWERS=1 uv run pytest tests/unit/console/test_rows.py`. `tests/binds.json` is typed by hand: the values of binds, which the server's test reads too. So is `tests/inputs.json`: what is said of a pipeline's inputs, which the command line must say in the same words. |

## Add a screen

Its server part comes first: "Add a screen" in the server's README. Then:

1. Write its view, `src/screens/<name>/<Name>Page.vue` (Recipes, here, is made up). It gets `level`, and each `:name` of its
   address, as props. It is made anew for each level and address, so it needs no clearing.

   ```vue
   <script setup lang="ts">
   import { shallowRef } from 'vue'
   import { get, inLevel } from '../../api'
   import { useChanges } from '../../changes'
   import KeyButton from '../../components/KeyButton.vue'
   import PageTitle from '../../components/PageTitle.vue'
   import { usePoll } from '../../poll'
   import { visible } from '../../text'
   import { useKept } from '../../visits'

   const props = defineProps<{ level: string }>()
   const found = shallowRef<{ id: string; name: string }[]>([])
   useKept('found', found) // back gives it at once
   const { now } = usePoll<{ recipes: { id: string; name: string }[] }>({
     ask: (signal) => get(inLevel(props.level, 'recipes'), {}, signal),
     got: (answer) => { found.value = answer.recipes },
     every: () => 5000, // null: only when something changes
   })
   // a run, then a notice whose Undo takes back that run (`artifacts.undo`), and `now()`
   const { change, making } = useChanges(() => props.level, now)
   const star = (id: string) => change(['recipes', id, 'tag'], { tags: ['star'] }, 'Tagged it star.')
   </script>

   <template>
     <section class="page">
       <PageTitle>Recipes</PageTitle>
       <div v-for="one in found" :key="one.id" :data-row="one.id">
         {{ visible(one.name) }} <KeyButton alike small :unavailable="making" @press="star(one.id)">Star</KeyButton>
       </div>
     </section>
   </template>
   ```

   `PageTitle` is the `<h1>` with the pin beside it. A new screen goes in `src/toft/artifacts/addresses.py` too, with its
   filters, or it can't be pinned: `tests/recent.test.ts` says what is missing. One whose page is no place to come back to,
   as it goes on to another, has a bare `<h1>`.

   A list with filters takes both from the shell, so back gives the reader the same filters,
   rows and place:

   ```ts
   const { filters, filtered, clear, one, typing } = useFilters(['type'], ['text'])
   const text = typing('text') // v-model of a text field; one('type') of a ChoiceRow
   const { rows, more, loadOlder } = useList<Row, typeof filters.value>({
     question: () => filters.value,
     ask: (of, before, signal) => get(inLevel(props.level, 'recipes'), { ...of, before }, signal),
     id: (row) => row.id,
     every: () => 5000,
   })
   ```

   Such a list opens as it was left, once `src/keeps.ts` says what becomes of each filter: a line for
   the page's address, with each in one of four lists.

   ```ts
   recipes: {
     // kept, and named as the page opens. Give the words of every value: one that is not here is taken
     // for a choice the page has no more, and left out. For names of the level's own, give a function.
     hides: { type: ['Type', { soup: 'Soups' }], tag: ['Tag', visible] },
     looks: { sort: ['newest'] },                  // kept, with each value it can have; "Clear filters" leaves it
     // links: only a link sets it, so it is not kept; places: where in the page one is, as a tab or a day
   },
   ```

   When a filter names a thing of the level, as a tag or an initiative, it gets a line in `STILL` of the
   server's `screens/asleft.py` too: one that is gone would hide everything. `tests/kept.json` has those lines
   and the values that the server takes, for `keeps.test.ts` to compare: write it anew with
   `TOFT_WRITE_ANSWERS=1 uv run pytest tests/unit/console/test_asleft.py`. Words that are typed are
   in no list. A page with no filter goes into `KEEPS_NOTHING` with the reason.

   While the line over a page says what is hidden, its button has `clearFilters`, and yours with the same act
   shows no key (`useOverPage` in `keys.ts`). A page that has typed words elsewhere than in `useFilters` empties
   them with `useAllShown`. A link to a list says `asItIs(pageIn(…))` when it speaks of all there is, or how many
   that are; any other gets its place in the table `AS_LEFT` of `keeps.test.ts`.

   The server answers `{rows, more}`, 50 rows or so at a time. `tests/parts.test.ts` has such a
   screen whole. A filter by text goes by one rule in both: `holds(row.name, wordsOf(text))` in a
   page that has all its rows, `holds_words(row.name, folded_words(text))` in the server.

2. Give the screen's line in `src/screens.ts` its `pages`, as `RUNS` has them:

   ```ts
   {
     number: 35, label: 'Recipes', path: 'recipes',
     about: 'Every recipe, and what each is linked to.',
     pages: [
       { path: 'recipes', view: RecipesPage, title: 'Recipes' },
       { path: 'recipes/:id', view: RecipePage, title: 'Recipe' }, // useTitle gives its name, once known
     ],
   }
   ```

   Its navigation entry is no longer grey, its addresses work, and switching level stays on it. In
   Global it says how many runs each level had; `across: RecipesAcross` shows something else there,
   made of `shell/AcrossLevels.vue`: counts, never a name. A page with `global: true` shows itself
   there, at `/global/PATH`, without a `level`: Tenants and settings, which is of no one level.

   The pages of a large screen are loaded with the first of them, so that the console's own file does
   not grow: `src/screens/<name>/pages.ts` exports the views, `load.ts` wraps each in `lazily`, and
   `screens.ts` takes them from there. `tests/page.ts` imports `pages.ts`, so a test needs no wait.

   Its styles are a part of `src/style.css`, which is one file for the whole console: a class with a
   common name (`bar`, `steps`, `narrow`) reaches every page. Give those of the screen names of its own,
   under a comment with the screen's name, and put that in `OWN` in `tests/styles.test.ts`: it fails when
   another page has one of them.

3. Test it through the whole page: `await open('/l/acme/recipes', { '/api/levels/acme/recipes': … })`
   gives a page to read, `click` and `press` keys on, and what the server was asked. An error the
   page throws fails its test. What an empty level answers to every page is in `NOTHING`
   (`tests/page.ts`); give each address of the screen its line in `SAMPLES`
   (`tests/addresses.ts`), and what shows there only once something was done or refused (a question, a
   box about two texts) its line in `FURTHER` (`tests/states.ts`): the tests of the keys open both, and
   say which button they never saw.

4. Test it with the server's own answers too, so that its types are true: a null they leave out
   stops the page. Ask for them in `tests/unit/console/test_answers.py`, of data of every kind
   (a run that failed, an artifact that is gone), and write the file again:

   ```sh
   TOFT_WRITE_ANSWERS=1 uv run pytest tests/unit/console/test_answers.py
   ```

   Then give it its type in `console/tests/answers.ts`, which `npm run types` holds it to, and
   show it in `console/tests/answers.test.ts`. The Python test fails in CI once the server
   answers something else.

## What every screen keeps to

- **A colour is taken by its name**, `var(--bad)`, from `src/colours.css`. `tests/colours.test.ts` refuses
  one that is written out anywhere else in `src/` and `public/`, says the file and the line, and refuses a name that nobody
  gave, also as a text in a script (`'--kind-blue'`), or that nobody uses. Take the name by what it says, as
  stands beside each: an error is `--bad`, on `--bad-soft` in a pill and on `--bad-paper` in a box; `--picked` is what is picked, `--tint` the row under
  the mouse. White text stands on `--fill`, `--fill-bad`, `--ink` or `--notice`, each with its own `--on-…`,
  never on `--accent` or `--bad`: those are text and signs, which are light in the dark. A colour that says
  something new gets a new name there, with a value for each look. `transparent`, `currentcolor` and the system's own (`Highlight`) are
  no colours of the page's.
- **A text is read, and a sign seen**, in both looks: 4.5 to 1 for a text on its ground, 3 to 1 for a dot, a line of a
  diagram and an edge that says a state. `tests/contrast.test.ts` takes the pairs from the rules in
  `style.css` and in the editor's looks, so a new rule needs no line there. It refuses a name that has one value for both,
  unless `ALIKE` there says why.
- **Both looks come of the names alone.** A rule for the dark (`prefers-color-scheme`, `isDark` in a page) is never
  needed: a name has both values, and the browser takes the one of the element's `color-scheme`. So a part that has to stay
  light says `color-scheme: light` and nothing else, as a picture does, which stands on `--paper`, and the whole page
  when it is printed. Only what has no names takes `isDark` (`src/look.ts`): the graph's canvas is painted again
  (`Drawing.recolour`), and a diagram is drawn in both looks at once and shows the one. What prints takes the light one of each.
  Look at a new part in a real browser in the dark, not only at the numbers.
- **A page goes by its own width**, not by the window's: `@container (max-width: …)`, as the menu and a page beside take
  their part. `@media` is for the header, a box over the page, and whether there is room for two at all. Nothing makes a
  page wider than it is from 700 px on: a name wraps (`overflow-wrap`), a table that needs more is in a `.scroll`.
  Look at it in a real browser at 700, 860, 1,024 and 1,440 px, with the longest names there are, as a test lays out nothing.
- **What stays over a list needs nothing of the page**: its filter stands in a `.row` right over the list, and its
  table in a `.scroll`. What a page has stay by itself goes under them, `top: calc(var(--over) + var(--filters, 0px))`,
  and what stands in a box that scrolls by itself has `--over: 0px`: name the box in the rule of `style.css` that
  has them all. Not one that scrolls with the page, or what Tab goes to in it stops under the header. Filters in a column are `<PageFilters :on="[…]">`, with what is
  picked in each, and `<FiltersPlace />` beside the filter's field for where there is no room for a column.
- **A round dot is a run's**: `StatusDot` alone draws one, and `tests/dots.test.ts` refuses another. Only the card
  of a preset in a text has a copy (`.cm-dot` in `editor/look.ts`), as no style of the page reaches in there; the test holds both to the same colours. Anything
  else is said by a word, or by a sign of its own shape (`ShapeIcon`), and nothing by its colour alone. Whose a
  row is says `LevelDot`: Personal's has a lock and its name in a tenant, or with `said` the lock alone, where the
  words beside it have the name (`personal:orders`). `SavedSign` says whether what was typed is kept.
- **A moment has one form**: `today 09:58`, `yesterday 17:52`, `tomorrow 08:00`, `24 Dec 06:30`, and `24 Dec 2025`
  when it is of another year and half a year away or more, with the whole of it on hover, seconds too. `<TimeOf :at="run.started_at" />` shows one.
  Within a sentence that a function makes, put it there with `timed(at)` and show the sentence with
  `<TimedWords :text="said" />`, so that each has its own hover. Only a run's page shows seconds (`exact`).
  "3 min ago" is no form of it: it gets wrong while it is looked at, and two of them are hard to compare. What
  goes on says how long beside it, `for {{ soFar(run.started_at) }}`, and what ends soon what is left (`leftUntil`). Not
  meant are a day without a time (`days.ts`), a length, and a time that was planned, as in the schedule.
  `tests/times.test.ts` and `tests/everykey.test.ts` look at every page, and say which text is not so. `followClock`
  has all of them written again at midnight, and the lengths every ten seconds.
- **A button is a `KeyButton`**, and shows its key. It names its act, never a key: `act="rename"` has
  F2 from `src/acts.ts`, the one place where keys stand, so one act has one key on every screen. A
  button in every row is `alike` and has none, or `in-row="tomorrow"`: the key of that act presses the
  one in the row with the focus. An act is registered once on a page: when several of its lists have it,
  the page does that, and no list (`run` in `TodayPage.vue`). One that ends or replaces something and neither asks nor leaves an
  Undo has none either. ESLint refuses a plain `<button>`. One that switches something on and off says
  so with `on`, and the one of several places that shows with `current`. One that can't be pressed yet
  stays, and says why: `unavailable="Not built yet: …"`. Where a click asks for more first and the key
  should not, `byKey` is what the key does, as `Ctrl+S` keeps a version and its button asks for a name:
  that works in the middle of an input method's word too, so give it only what takes nothing from the
  text.
- **An act that is new gets its line in `src/acts.ts`**, and `tests/acts.test.ts` holds it to the
  design's tables ("One set of keys"): a key of the owner's table does nothing else, the browser's
  own are taken by nothing, two buttons with the same words have the same key, and one that says Rename,
  Delete or Archive has the table's. One that ends, deletes, discards
  or replaces something stands in `HARMS` too: `tests/pressed.test.ts` presses it wherever it is, and
  it asks or leaves an Undo. No test sees a harm that is called a yes: under `confirm`, `yes` or `doIt`
  with no question or form before it, it runs at one press, so a reviewer looks for that.
- **A key is heard by `useKey`**, by a part of the page (`usePartKeys`), and by a field its Enter, Esc and
  arrows. `tests/acts.test.ts` reads the sources and refuses any other listener, an `accesskey`, and an
  act whose name it can't read: one in a list of the page's own gets its line in `BY_NAME`
  (`tests/buttons.ts`).
- **The shell's keys are no page's.** The shell has `Alt+1` to `Alt+9` and `Alt+0` (the levels, by their numbers, archived ones too), `Ctrl+\` (the menu), `Alt+←`,
  `Alt+→`, `Alt+A` (a new tab), `Alt+J` (a page beside), `Alt+.` (pin the page), `Ctrl+K`, `Ctrl+Shift+Space`, `Alt+T` (try
  again), `Ctrl+Z` (undo), `Alt+D` and `Alt+H` (a notice), `F1` (the sheet of keys). `?` opens that sheet
  too, and `Alt+Z` undoes too, which the sheet says and no button: it switches a Vietnamese keyboard. While there are
  tabs it has `Alt+PgUp`, `Alt+PgDn` and `Alt+End` too, and `Alt+V` with a page beside. A letter alone is
  `F`, which follows a log, and those of a menu that is open. `G`, on every page and on no button, waits for
  the letters of a screen (`go` in `src/screens.ts`). A letter does nothing in a field, an editor or the
  rows of a result (`isKept` in `src/keys.ts`), and G does nothing either while there is something that Esc
  closes: a new part of a page that takes letters needs `role="grid"` or a field in it, or its own keys
  (`useOwnKeys`).
  A key for two things in one view is an error the page shows, and `tests/everykey.test.ts` opens
  every address to find one, and any other letter alone. A form's keys, such as its Enter and Esc,
  are its own (`useOwnKeys()`), and a dialog over the page takes them all (`useOwnKeys(true)`;
  `FormBox` is one with fields).
- **What only a screen reader says of a name** is in a `<span class="hidden">`, with the space before it:
  `Remove <span class="hidden">{{ visible(name) }}</span>`. A space inside, before the `{{`, Vue drops.
  `tests/hiddenwords.test.ts` finds one that runs into the word beside it.
- **`Del` is the page's only where the page's own thing has the focus**, or nothing has: the element with
  that thing's title and buttons is marked `data-del`. In a list, a card, a panel, a text, on a tab, on
  a link and in a small form there (`data-del="off"`) it does nothing, as a person who presses it there means another thing. `tests/inside.test.ts`
  sends the focus through every page that has it: a new page gets its line in `HEADS` there.
- **F1 shows what works now, made of what registered**, so nothing writes that list: a button's line is
  its own words, and a key that no button shows says what it `does` (`useKey`). What a part of the page
  takes itself while it has the focus (rows, a picture, a text) it registers with `usePartKeys`, with
  the few words that a person needs and how to get there. What the page has on such a key waits meanwhile, and F1
  says that too. A key that does the same in there, with what has the focus, is in `takes`: the menu has `pin` and
  `rename` so, and no other part may have a key of its page's. What takes Esc beside a page, as a pin that the mouse carries, has keys of its own (`useOwnKeys`):
  the page may have an Esc already.
- **A row of a list is marked `data-row`, with what it is known by**: its id, or another name that stays
  when its title changes, and is no other row's in the list. `src/rows.ts` does the rest, once for each side of the page, so
  no screen listens for an arrow or looks after the focus of its rows. It walks from the filter (the field
  that `useFilterKey` was given) to the rows and back, opens a row in a tab or beside, ticks its box with
  Space (or presses the button that has `data-space`, whose words F1 shows; on a box `data-space` makes Space
  go there first), says the keys to F1, and keeps the focus on the row, and the row at its place on the screen,
  whatever comes, goes or moves. A row is walked by its first link, else by its box, else it has the focus
  itself. When it is gone, its neighbour has the focus, and takes no Enter, no Space and no key of a row
  for half a second: a second press was meant for the first. An arrow to that neighbour is the step that
  was taken already, and stays there. A key that is held does nothing more.
  - **A page that looks for its rows in a way of its own says so with `useAsked`** (`src/behind.ts`):
    `behind` while its rows are not yet what its filters say, `now` to ask at once, `failure` when no
    answer came, `further` to get more of them while a row is looked for that others pushed down (500 at
    most), `entered` for a row that is opened in place, as a folder is. A page with `useFilters` and
    `useList` or `useSortedList` has it from them. Without it `↓` goes to a row that the text leaves out,
    and Space or Enter acts on that one: `tests/lists.test.ts` has a list with slow answers for this.
  - `data-rows="next"` on what holds some of the rows makes a list of them, for two on one page: each has its
    own Home, End and neighbours. Give it a `tabindex="-1"`, and it has the focus when its last row is gone;
    else the filter has.
  - `data-walks` beside it is for a part that walks its rows itself, as the board does. Leave it the
    arrow up at its top: that is the way back to the filter.
  - `data-rest` on the words that say how many are shown: a screen reader hears them on the last row.
  - A table whose head stays in sight says how high that is with `--list-head`, in `style.css`, so
    that a row stops under it.
  - `tests/lists.test.ts` walks every list, and has a line for each. It also opens every page, and fails
    where a thing that the page lists has no row, be it a card or in a table.
- **What opens gives the focus back** to what opened it when it closes, as `ConfirmBox` does (`giveBack` in
  `src/focus.ts`: to the page, when nothing had it as its key was pressed);
  `focused()` in a test says which button has it. The focus is never nowhere: a page that a link opened
  has it, Back puts it on that link again (`followFocus`), and a button that goes with what it removed
  gives it to what is beside it (`followLost`, also when another page or a terminal removed it). In a
  list `rows.ts` does that.
- **Text that came from the server goes through `visible()`**, in tips and titles too. A name, a
  param or a log line is another program's text. `v-html` and `innerHTML` are refused by ESLint, a
  `style="…"` by the console's Content-Security-Policy: use a class.
- **What an editor shows is in a tree of its own** (a shadow root): there CodeMirror's styles are
  sheets made by script, which the Content-Security-Policy allows, so it stays as strict as it is.
  `src/style.css` doesn't reach in: `src/editor/look.ts` does, with the page's colours by name. A
  key the editor takes is not the page's too (`defaultPrevented`), and `Tab` leaves it, but in a table,
  where `Esc` comes first.
  The page knows each such key (`usePartKeys`), so that nothing else there takes it.
- **What a picture shows, a list says**: a graph is a `listbox` whose options are its artifacts, and
  the arrows, Enter and Esc go through it. Cytoscape.js would write a `<style>` in the page, which the
  Content-Security-Policy refuses: `draw.ts` keeps it out, and `src/style.css` says the one thing that
  is in it (`.graph-drawn`). Look at that again with another version of it, which `package.json` pins.
  A test has no canvas: `tests/drawing.ts` is a drawing made up, that keeps what it was told to show.
- **A diagram is a picture, never a part of the page**: an `img` whose address holds all of it
  (`data:`), so nothing a text says runs, is a link or asks another host. Its text stays above it,
  which is also what it says to a screen reader, and a fault shows under the last picture there was.
  In the dark its dark drawing lies over the light one, which is what paper and a copy get. One whose text brings a
  colour of its own is light in both looks: `render.ts` finds that in the drawing, as a colour that both have.
  A new Mermaid version, which `package.json` pins, is looked at again with `tests/diagrams.test.ts`.
- **JupyterLab is over the page, not in it** (`screens/notebooks/frames.ts`): a frame that is taken from
  the page or moved in it loads anew, and what was not saved is lost. So each level's frame stays
  where `LabFrames.vue` has it, under the whole console, and is laid over the place that the screen
  keeps for it, or is hidden and `inert`. It is on another address, so the page can't look into it:
  `public/lab.js`, which the server puts into JupyterLab's page, tells what is open and hands the
  console's keys over. What it says is another program's text, and may be a cell's own: only those keys
  and names are taken from it. JupyterLab goes with the console's look until its owner picks a theme: `lab.js` tells it that
  the look's theme is set, and takes that out again of what it writes. JupyterLab asks for the keyboard whenever it
  likes, and gets it only once the reader is in there. Look at this again in a real browser with another JupyterLab: a test has
  no second page.
- **A look never changes a text.** What `preview.ts` shows is decorations over the letters: nothing of it is a
  change, and no sign is put in, taken out or laid out again unless a key asked for that. A key that writes
  is one transaction with `isolateHistory`, so that one undo takes it back, does nothing in a read-only text, and
  leaves the rest of the line alone. `tests/documents.test.ts` types a document letter by letter and compares what
  the server got: give a new helper its line there.
- **Where to hook in to the editor.** Offering something as it is typed: a field and a tooltip as `menu.ts` and
  `linknames.ts` have them (that one asks the server), which opens only for what is typed, and writes nothing until something is chosen; `held.ts`'s
  `chosen` keeps a held Enter, and a second quick one, from writing a line after that. What a line shows in place of its text (a card, a preset): a part of
  `preview.ts`, inside the line and never a block of its own (see the next point), and only where `isBare` says no.
  Going to a place in an open text: `Editor.goTo` takes a heading, `goToSpot` a line, and `light` the words and the
  line of a hit; all of them go by `goAnd` (`sight.ts`). **What stays at the top of a page over a text** is said once,
  by `--over` (`style.css`), which the `scroll-margin` of `.editor` and the text's own margin go by (`clearOfPage`, which
  also has the page around a text stay where it is as CodeMirror jumps in it). What gives the box
  of a text another size does it in `Editor.staysPut`, so that the line of the cursor stays where it was. As a text opens, `EditorBox.vue` says which comes first: a heading that was asked for, what a search found it
  by, where this visit left it, then `startOf`.
  A link to a hit is made with `atWords(address, { id, text, snippet })` (`sought.ts`), never with the words in its
  address, and has `:data-found="foundOf(place)"`, which Ctrl+Enter and Alt+Enter on its row read. A page with a text
  has Ctrl+F by `useTextFind` (`textfind.ts`) and `useKey(() => 'find', find)`, and gives its editor `pageFinds`. What brings the reader there says `toText()` (`letters.ts`), and takes
  it back when no cursor comes; `useComing` in `documents/fresh.ts` does for a text that comes by itself. Something in `/`: a line in `BLOCKS` or `itemsAt`,
  and in the table of `src/toft/console/README.md`, which `tests/menu.test.ts` reads. Its text in full is `Editor.text`; a print shows
  the signs of no line, as none has the focus.
- **CodeMirror reads a typed letter back from the page**, and 6.44.5 still forgets the line break
  behind a block (`block: true`) that stands between two lines. So a drawing stands in its fence's
  last line. The gap above the drawn part of a long text is such a block as well: when several lines
  come at once (an IME, dictation), all that is drawn is read back, and `exact.ts` puts that break
  back. What stands in a line has no margin of its own, or a click lands beside its place. Look at
  this again in a real browser with another version, composing several lines in a scrolled text.
- **A letter stands in the page before the editor has it.** An exception on the way loses it, and the
  page would go on saying "Saved". So `untaken.ts` compares what the page shows with the text as an
  exception comes, and again a moment later: a page that opens an editor has to say what it is told
  there (`Opening.untaken`).
- **A text that is being typed is never replaced, nor dropped, without a word**: ask a document's keeper
  (`flush`) before a change that is about the text, and have it show another one (`seen`). Only
  toft's own changes are made in it: the new title of what it links to (`State.renames`), and the
  lines that are carried over into a daily log (`State.carries`). SQL has a keeper of its own
  (`screens/queries/keeper.ts`): a save goes through it (`saving`), a text that came from elsewhere is
  shown by it (`seen`, which gives the one it took the place of, for the notice's Undo), and no page
  says "Kept" but by its `state`. A form's texts go the same way with `useDraft`.
- **The operations are one list** (`screens/tools/tools.ts`), by module (`groups.ts`): a new module needs
  its few words there, with the path of the screen that shows what it works on. A test says when one
  has none.
- **A call's params are typed in a `RunForm`** (`screens/search/`), on an operation's page, a preset's,
  and over the page (`in-box`) for a run again. There is no second one. What a call is made again
  with comes from the server beside the form (`values`, `again`), and only what was changed or given
  again goes back. A screen that offers an operation of its own uses a `CallBox`: the form over the
  page, `filled` with what the page knows, and `then` once the call has ended (the Storage screen's
  Mark, Trash and fixes). `shown` names the optional params that show at once, and `said` is what the
  notice says of the answer (a new task). One that shows first what the call would do puts that in the
  box's slot, `waits` until it is there, and is `fixed`: what the slot is about can't be changed below
  it (`screens/storage/BackupPlan.vue`). `act` is its button's word; `see` is
  told how the call goes, also once the page is gone. `make` (`search/started.ts`) makes a call that
  needs no form, such as an undo. A page that starts a call by itself follows it with `follow`, or with a
  `usePoll` whose `turn` is `turn()` and a `useClaim`: a poll of its own beside those would ask more than
  once a second. A card that shows several (`screens/calls/CallsCard.vue`) follows each `aside` and claims
  them while it is there (`useClaims`), so a notice says how one ended once the page was left.
  What else a page does with what is typed goes in the form's slots `command` and `acts`: `typed()`
  gives the values, never a hidden one, and `show()` says on the fields what is wrong with them
  (`screens/tools/SaveForm.vue`).
- **What stands above Run of a call with date words is what the call has** (`screens/search/days.ts`): the
  server says which day `@yesterday` is, for what is typed now, again every half minute and whenever the
  page is shown again. The start sends it along (`days`), and when the server has another day by then, or
  the page had none to show, nothing starts: the new days stand there, and the button rests a moment. When
  they can't be read the line says why, and asks again. The page works out no date
  word itself, and shows no line that is of what was typed before. A form has it when its operation says
  so (`dated`). A word that can't be read is said at its field: a page with a field for each variable
  gives `placed`, which finds it. What is kept of a form, in the page or as a draft, is the word.
- **A notice names a thing in its own level alone** (`src/notices.ts`). Another level, or Global, may be open when it comes, or be
  opened while it shows. There it says whose it is, what kind of thing happened and whether something is left to do, and no name.
  For a new notice:
  - A text that stands in the source as it is needs nothing: `tell('Copied.')`. Once something is put into it the types ask for
    `on`: `tell(`Copied ${name}.`, { on: awayFrom(level, 'the name of a table was copied.') })`. Take `level` before the first
    `await`, or from the props of the page, never from what is open by then.
  - The words for elsewhere take nothing that is put into them: the types refuse it. Of something that failed they are
    `failedFrom(level, 'a file was not added.')`, which adds that a page of that level says why. They follow "In acme: ", so they begin
    small, are one whole sentence, and have no second colon.
  - `on: NAMES_NOTHING` says that the notice names nothing of a level: a number, a tenant, a tool. `namesNothing(text)` says so of words
    for elsewhere that something is put into, such as an operation. `wordsBy` is for a notice with words of its own in each level.
    `tests/noticewords.test.ts` has a list of these with the reason of each, and fails until yours is in it. Nothing checks the words that
    `namesNothing` and `wordsBy` are given: read them twice, and give them a row in `tests/namesaway.test.ts`.
  - `changed` with the Undo of its answer (`takenBack`, `inPage`), `partly`, `heard`, `tellNotDone` and every form of `src/forms.ts` have
    the words by themselves. So has what the console refused or warned of: `src/api.ts` gives it the level it was asked in
    (`Failure.level`), and `attempt` and `tellFailure(failure)` say elsewhere only that a page of that level says why, or says more.
    So give a failure that the page composes itself the `level` of what it names.
  - A button is `nextAct('Open it', run)`. One whose label has a name is told what it is called elsewhere:
    `` nextAct(`Pick ${name}`, run, level, 'Pick where it ran') ``.
  - No `as` has a place here (`as Notice`, `as Failure`, a text `as 'x'`): it says to the types what nobody has looked at.
  - What the shell says above every page of a text that is not kept (`failing` in `src/poll.ts`) has `on` in the same way.
- **One rule for every form** *(2026-12-29, ticket 99)*, held by `src/forms.ts` and by no form itself:
  - *What is typed outlives the form.* After `Esc`, Back, another page or another level it is there when the
    form is opened again for the same thing, until it was sent or thrown away. It is in the page's memory only,
    so the browser asks before a reload. A notice says that it is kept, with **Discard**, and in another level it
    names nothing, as every notice. The cursor is at its
    end then, and at the end of a refused one that is put in the form, so the next letter goes on in it. Only a
    text that was sent, or the one that a thing has, is picked for the next letter to take its place.
  - *A form that is opened in two ways is two forms.* What was typed in one is found by its address alone
    (`addressOf`): the level, `form` and `of`, or where its store keeps it (`at`). "Re-run" and "Change and run
    again" have each what was typed there before. Where that is shown no sentence says that it is the run's, the
    file's or the preset's. `twoways.test.ts` has such pairs; `pressed.test.ts` opens every small form there is, also
    one behind a menu (a state in `FURTHER` shows it), and finds two that share an address, and one of two pages
    that says no `of`.
  - *What goes its way in parts*, as files that are copied one after the other, has what was typed for the refused ones
    again (`letGo`): their titles, the source and the tags. The files are given again. A form that has something in
    it beside its fields says what (`holds`, and `isOne` which two are the same): what was typed for other files goes in
    only when its reader puts it there, and waits beside until then. A title of a file that was not given again yet
    waits too when the others go. A form that stays open once what it was sent for is done keeps what is typed
    next as any other.
  - *A thing that was picked* is called by its name of now when the form is opened again (`useNameNow`), there and in the
    notice.
  - *A dialog hears its own `cancel` alone* (`@cancel.self`): a file picker that is closed with nothing picked says it
    too, and it goes up to the dialog. `cancels.test.ts` finds one that hears any.
  - *A secret is not kept*, and the form says so when one was typed, and only then: type it in a `HiddenInput`, whose
    `field` says which one it is. The other fields stay. One that is on its way goes from the page with its answer.
  - *A form that changes something* keeps with each field what the thing had when its reader began (`was`), and never
    what was sent. When the thing says something else by now the form shows that beside it (`newer`), and the
    fields that nobody typed in follow.
  - *It is sent once, and the next one begins at once.* While one is on its way the key that opened the form, or
    the first change of what it says, begins the next one in the same box: a letter, `Backspace`, a paste, a
    dictation or an input method, which the browser tells of before it does it (`beforeinput`, `compositionstart`),
    and a list, a tick or an editor once it says something else. `Ctrl+Z` is such a change too: it begins the next
    one, empty. When the first is refused both are there, that one as it was sent.
  A new form calls `useForm`, sends by its `send`, shows `KeptHere`, and is closed by `close` alone. `of` says what
  it is about, all of it: a name for one statement is none for another. `typesOn` is for the text of one thing, as a
  title or an edit: it has no next one, and what is typed while it is saved goes on from what was saved. What was done
  is said inside of `send`, with the way there unless the form `goes()` with it. Why it was not done is given to
  `send` and said by it (`orWhy` for a change that says the rest itself), as the form may be gone by then. A box that
  asks for its form first calls `useOpener`. `begins.test.ts`, `typedforms.test.ts` and `typedpages.test.ts` hold the
  forms to it.
- **What was typed in a run form and not run is there for who comes back to it** by any way: by level and
  form, in the page's memory only, and never what is typed hidden or what run history does not keep (`butFor` says
  which it was). On a page of its own by
  `screens/search/left.ts`, over a page by the rule above. A run that ended well drops it.
- **A refusal is shown at its field** when the error names the param (`HandlerError.param`, set by
  `about(param)` in the operation): the answer's error has it as `field`. A page never looks for one in
  the words of an error.
- **What is typed in a field is not for the browser to remember**: each has
  `autocomplete="one-time-code" form="nowhere"`, and `tests/fields.test.ts` finds one that has not.
  It says why: with `autocomplete="off"`, or without the form (`App.vue`), Edge writes the text to
  its profile.
- **The browser's spell help is off at the root** (`<html spellcheck="false">`, `index.html`), for all that is in the page,
  a shadow tree too: a new field says nothing of it. Edge asks Microsoft while one types where it is on. An editor
  that a document is written in turns it on for itself (`spells` of `Opening`), and no other: `tests/fields.test.ts`
  names a file that does. A page in a frame has a root of its own.
- **What a level alone may show is in the memory of the component that shows it**: a tenant's promote
  words are not given to `useKept`, which would hold them for Back in another level.
- **Work that outlives its page is a store of its level** (`screens/promote/store.ts`): what is picked
  and changed for a promote, one store for each tenant, in the tab's memory and nowhere in the
  browser. Only that tenant's page asks for it, and `beforeunload` asks before a reload loses it.
- **A secret is typed in a `HiddenInput`** (`screens/search/`), and goes nowhere but the request's
  body. Bind it with `v-model`: Vue writes a bound `:value` into the page's HTML too. It is never
  given to `useKept`, an address or a `GET`, and is dropped once the call has started.
- **Nothing to show is an `EmptyState`** that says what to do next. An error is an `ErrorBox`, with
  its hint; that of a poll, and an error of the page itself, the shell shows, with the one **Try again**
  of the page. A part that says its own (`own`) needs none: the shell's asks for that too. Only a box
  over the page, which covers it, has one of its own (`act="tryAgain"`, for a failure that is
  `passing`: what the server refused, it refuses again). `tests/asksagain.test.ts` opens every address
  with no answer. Where a page shows the
  words of an error itself, it does so with `SaidWords`, which draws what is in backticks as code
  and leaves the text as it was for a copy; `tests/said.test.ts` has a line, with the reason, for each
  template that shows a `.message` or a `.hint` without it. The shell also shows the
  **warnings** of an answer: a level that can't be read leaves its rows out, and the list would
  look complete. Only a dialog, which covers them, shows its own (`own: 'all'`).
- **A change that can't be undone is asked about first** (`ConfirmBox`: Esc keeps, Enter does). A second
  question after the first has another key (`by="yes"`), or two Enters would answer both. One
  that can is not: its notice has Undo. No box takes a yes for half a second after what it asks can be
  read (`moment.ts`): `ConfirmBox`, and a `FormBox` that nothing was typed in. `DryRunBox` answers by
  itself only the one sentence that its operation asks and its own words say.
- **The second of two quick presses is for the box that the first one closed.** Quick capture stands
  over anything and closes by Ctrl+Enter, so what was under it has the focus when that comes again: a
  form that is half filled in, a query. An Enter there sends, runs and answers nothing until it was let
  go and half a second has passed, nor does the second click of a double click (`useSecond` in
  `moment.ts`). Another box that closes by the key that sends what is in it, over a page, calls it too.
- **Undo.** Every change gives its whole answer to `takenBack`, also one that nothing takes back:

  ```ts
  if (await attempt(async () => (answer = await post(inLevel(level, 'notebooks', id, 'close'), {})))) {
    changed(`Closed ${name}.`, takenBack(level, answer, now))
  }
  ```

  The answer says which runs were made for it (`runs_made`) and whether each can be undone; a page never
  says so itself, and sends nothing but a run's id to take one back. So there is no `back: () => post(…)`
  that puts back what was, and no thing found again by its name. `useChanges` does all of that, and so
  does an operation's form (`CallBox`).
  - *`then`*, the third argument, shows what there is once a change was taken back, or was not.
  - *`within`*, the fourth, is for what the page itself has to do around it:
    `(undo) => { …; await undo(); return 'what stays, and why' }`. When it throws, nothing was undone.
  - *A change that is no call*, such as a text that was thrown away, is
    `inPage(level, 'what was typed was discarded', back)`: the words are what it is called in other levels. `back`
    throws `changedSince('the text was typed in since')` when it is no longer as the change left it.
  - *One call that ended* on the page that follows it (`usePoll`, `follow`) has `runs_made` too, and goes to
    `takenBack` as an answer does.
  - *Which can be undone* is the server's to say: a module's own `undo`, or a row in `BACKS`
    ([the console](../src/toft/console/README.md#a-change-that-can-be-undone)). A change that neither knows
    is said to be one that can't be undone, and `Ctrl+Z` names it before it goes past it.
  - *A reload* forgets what was `inPage`, the page's own words of a change, and which changes were made as
    one: five files that were added together go back one by one.
- **Nothing is fetched from another site**: no CDN, font or image. A new package needs a reason, an
  exact version, and no install script.
