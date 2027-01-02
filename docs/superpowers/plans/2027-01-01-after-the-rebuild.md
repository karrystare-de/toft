# After the rebuild: tickets

Designs: `docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md` and
`docs/superpowers/specs/2027-01-01-sharing-between-computers-design.md`. The owner confirmed what is built, and its four parts in
this order, on 1 January 2027.

- **Numbers go on from the first plan's** (`2026-12-14-toft-rebuild.md`, 01 to 143), so that "ticket 79" in the code and the designs is
  one ticket.
- **Slices, blockers and status** are as there and in `docs/agents/issue-tracker.md`.
- **No screen before its mockup:** every ticket with a screen waited for 152. The owner approved all eleven boards on 1 January 2027
  (https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush), so all can start as their other blockers allow.
- **190 to 193 came with the mockups' approval**: one wish of the owner's, one fault, and two pieces without a screen that can be built before
  their pages.
- **194 to 197 came on 2 January 2027**, when the owner asked for many notes in the Notepad, unsaved and saved, and approved its new mockup. 177 and 178 keep
  their numbers and say what changed.
- **198 came on 2 January 2027** too: the owner asked for the main README to be brought up to date.
- **199 to 204 came on 2 January 2027** as well: Tryouts, a quick place for Python, with a design of its own
  (`docs/superpowers/specs/2027-01-02-python-tryouts-design.md`). They are built after part 3.
- **Each part is whole without the next one.** Within a part, what can run at once runs at once, two builders at a time.

## Part 1: the inside, the menus, pinned and recent, three small things

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 144 | [One clock](2027-01-01-after-the-rebuild/144-one-clock.md) | none | One `now()` in `toft.core.ages` that every module's clock asks, and one clock for a whole test. |
| 145 | [The Dispatcher's registry](2027-01-01-after-the-rebuild/145-the-dispatchers-registry.md) | none | What is registered, and every rule a module's spec is checked by, in a file of its own. |
| 146 | [The one clock everywhere](2027-01-01-after-the-rebuild/146-the-one-clock-everywhere.md) | 144 | The other places that read the system's clock ask `ages.now()` too, and ruff refuses a new one. |
| 147 | [Run history as a part of its own](2027-01-01-after-the-rebuild/147-run-history-as-a-part-of-its-own.md) | 144, 145 | How a run is written, and what happens when the store fails, in a file of its own. |
| 148 | [The list of modules is handed in](2027-01-01-after-the-rebuild/148-the-list-of-modules-is-handed-in.md) | none | CLI, tenant commands and console take the list of modules; 77 patches in tests become about 30. |
| 149 | [Calls in progress as a part of their own](2027-01-01-after-the-rebuild/149-calls-in-progress-as-a-part-of-their-own.md) | 147 | Which thread and context belongs to which call, in a file of its own. |
| 150 | [uv and git behind one seam](2027-01-01-after-the-rebuild/150-uv-and-git-behind-one-seam.md) | none | Storage finds and runs uv and git through one interface with a test's adapter. |
| 151 | [Open results as a part of their own](2027-01-01-after-the-rebuild/151-open-results-as-a-part-of-their-own.md) | 149 | Everything about a result that stays open, and that its run ends once, in a file of its own. |
| 152 | [The mockups of January approved](2027-01-01-after-the-rebuild/152-the-mockups-of-january-approved.md) | none | The owner's yes to each new screen, one by one. |
| 153 | [A tool's zip is kept for seven days](2027-01-01-after-the-rebuild/153-a-tools-zip-is-kept-for-seven-days.md) | none | `toolkit.zip`: a kit as a zip that toft keeps for 7 days and then deletes. |
| 154 | [Get as zip, on Tools](2027-01-01-after-the-rebuild/154-get-as-zip-on-tools.md) | 152, 153 | A button on a kit's page and in its row that saves the kit as a zip. |
| 155 | [Pages seen and pinned](2027-01-01-after-the-rebuild/155-pages-seen-and-pinned.md) | none | toft remembers the pages that were open and the ones that are pinned, for each level and for Global. |
| 156 | [The menus, Pinned and Recent](2027-01-01-after-the-rebuild/156-the-menus-pinned-and-recent.md) | 152, 155 | A level's menu without Global, Global's menu of five entries and the levels, and the two short lists on top. |
| 157 | [The Global dashboard](2027-01-01-after-the-rebuild/157-the-global-dashboard.md) | 152, 156 | Overview at Global: what needs a look, a card for each level, the week; the comparisons in a second tab. |
| 158 | [A saved query over lake tables](2027-01-01-after-the-rebuild/158-a-saved-query-over-lake-tables.md) | none | `query.save(engine="lakes")`: a saved query that needs no profile. |
| 159 | [A query's rows into a lake table](2027-01-01-after-the-rebuild/159-a-querys-rows-into-a-lake-table.md) | 158 | `dataset.write_query`: the rows of a statement become a version of a lake table. |
| 190 | [Spell help in documents alone](2027-01-01-after-the-rebuild/190-spell-help-in-documents-alone.md) | none | The browser's spell help is off in every field but where a document is written. |
| 191 | [An undo sees a change of the same moment](2027-01-01-after-the-rebuild/191-an-undo-sees-a-change-of-the-same-moment.md) | 144 | Two changes within one step of the clock are told apart. |
| 160 | [Today leaves out a mended failure](2027-01-01-after-the-rebuild/160-today-leaves-out-a-mended-failure.md) | none | A run that failed and ran well since is no longer among Today's failures. |
| 198 | [The README says what toft is now](2027-01-01-after-the-rebuild/198-the-readme-says-what-toft-is-now.md) | none | The main README names what January brought, and links where toft is going. |

The structure work (144 to 151) has two lanes: 145, 147, 149 and 151 are all in `dispatcher.py` and go one after the other; 144, 146, 148 and
150 go beside them. Left out on purpose: `_dispatch` itself in three steps.

## Part 2: parcels, the Queries catalog, the quick panel

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 161 | [A parcel: the file, its password, and documents](2027-01-01-after-the-rebuild/161-a-parcel-the-file-its-password-and-documents.md) | none | The plugin `toft-parcel`: documents go into one file and come out in another toft. |
| 162 | [In a parcel: queries, pipelines, presets, lookups, profiles](2027-01-01-after-the-rebuild/162-in-a-parcel-queries-pipelines-presets-lookups-profiles.md) | 161 | What runs can be carried, with what it needs. |
| 163 | [In a parcel: tasks, initiatives, templates, library files, notebooks](2027-01-01-after-the-rebuild/163-in-a-parcel-tasks-initiatives-templates-library-files-notebooks.md) | 161 | The rest of daily work can be carried. |
| 164 | [In a parcel: lake tables and projects](2027-01-01-after-the-rebuild/164-in-a-parcel-lake-tables-and-projects.md) | 161 | The large things can be carried, and toft asks before it takes 20 GB along. |
| 165 | [Names that are taken, and what came home changed](2027-01-01-after-the-rebuild/165-names-that-are-taken-and-what-came-home-changed.md) | 162, 163, 164 | A parcel's things find their place: another name goes through everything, a changed thing comes on top or beside. |
| 166 | [A whole tenant in one file](2027-01-01-after-the-rebuild/166-a-whole-tenant-in-one-file.md) | 161 | Export and attach a tenant; export personal. |
| 167 | [Detach, and bring back](2027-01-01-after-the-rebuild/167-detach-and-bring-back.md) | 166 | A tenant leaves this toft in a file that was read again to its last byte, and can come back for 30 days without it. |
| 168 | [A parcel for someone else](2027-01-01-after-the-rebuild/168-a-parcel-for-someone-else.md) | 165, 166 | What may not leave stays here, is named here, and not there. |
| 169 | [Parcels in the console](2027-01-01-after-the-rebuild/169-parcels-in-the-console.md) | 152, 167, 168 | Export, Detach and Attach on the pages, with what stays and what is missing in plain sight. |
| 170 | [As a file: the Share sheet's first tile](2027-01-01-after-the-rebuild/170-as-a-file-the-share-sheets-first-tile.md) | 152, 168 | Share on every thing, with one tile: a file. |
| 192 | [What the catalog of queries asks](2027-01-01-after-the-rebuild/192-what-the-catalog-of-queries-asks.md) | 158 | All that the page shows of a query in one answer: uses, runs, what was typed last. |
| 193 | [What the quick panel asks](2027-01-01-after-the-rebuild/193-what-the-quick-panel-asks.md) | 155 | One search over five kinds, what was used last, and a short look at a table. |
| 171 | [The Queries catalog](2027-01-01-after-the-rebuild/171-the-queries-catalog.md) | 152, 158, 159, 192 | G Q: all saved queries on the left, the one in focus on the right, its rows when it is run. |
| 172 | [The quick panel](2027-01-01-after-the-rebuild/172-the-quick-panel.md) | 152, 155, 193 | Ctrl+`: a query, a login, a table, a preset or a tool, without leaving the page. |

## Part 3: Running, the Notepad, diagrams

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 173 | [A limit for lake queries in main](2027-01-01-after-the-rebuild/173-a-limit-for-lake-queries-in-main.md) | none | A query over the lakes takes 2 GiB and 4 threads at most, and writes to disk past that. |
| 174 | [Open results close by a clock](2027-01-01-after-the-rebuild/174-open-results-close-by-a-clock.md) | 151 | A result unused for 10 minutes closes by itself, in main as in a worker; a session that was dropped is closed. |
| 175 | [Who is running, and Stop](2027-01-01-after-the-rebuild/175-who-is-running-and-stop.md) | 174 | `sessions.running`: all that toft has going on, in every process, and a way to end each. |
| 176 | [The Running page](2027-01-01-after-the-rebuild/176-the-running-page.md) | 152, 175 | One page that shows it all, in a level and at Global. |
| 177 | [The Notepad: its notes](2027-01-01-after-the-rebuild/177-the-notepad-its-notes.md) | none | Many notes in each level, kept as they are typed, without a name and out of Knowledge. |
| 194 | [A note is saved](2027-01-01-after-the-rebuild/194-a-note-is-saved.md) | 177 | A name, a kind and tags: the note is a document, and stays in the Notepad. |
| 195 | [A part of a note gets its place](2027-01-01-after-the-rebuild/195-a-part-of-a-note-gets-its-place.md) | 177, 194 | Out of a note a document, task, query, capture or a line of the log. |
| 178 | [The Notepad page](2027-01-01-after-the-rebuild/178-the-notepad-page.md) | 177, 194 | After G: Z. The list on the left, the note on the right: write at once, save when one wants to. |
| 196 | [A part gets its place, on the page](2027-01-01-after-the-rebuild/196-a-part-gets-its-place-on-the-page.md) | 178, 195 | Alt+K and a letter, with the form filled in. |
| 197 | [Cards, and several notes at once](2027-01-01-after-the-rebuild/197-cards-and-several-notes-at-once.md) | 178 | The notes as cards, as on a phone; several put together, saved, tagged or deleted at once. |
| 179 | [draw.io on this computer, in a frame of its own](2027-01-01-after-the-rebuild/179-draw-io-on-this-computer-in-a-frame-of-its-own.md) | none | draw.io is fetched once, checked file by file, and served apart from toft's page. |
| 180 | [A diagram: kept, versioned, shown in documents](2027-01-01-after-the-rebuild/180-a-diagram-kept-versioned-shown-in-documents.md) | none | The artifact type `diagram`, with versions, search, pictures and `![[title]]`. |
| 181 | [The diagram's page](2027-01-01-after-the-rebuild/181-the-diagrams-page.md) | 152, 179, 180 | Draw in toft, save in Knowledge or a design, give the picture away. |

## Tryouts: after part 3

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 199 | [The mockup of Tryouts approved](2027-01-01-after-the-rebuild/199-the-mockup-of-tryouts-approved.md) | none | The owner's yes to the seven boards. |
| 200 | [Storage runs one file](2027-01-01-after-the-rebuild/200-storage-runs-one-file.md) | none | A module has one Python file run, with its own packages and nothing of toft's. |
| 201 | [Tryouts in the terminal](2027-01-01-after-the-rebuild/201-tryouts-in-the-terminal.md) | 200 | Small Python files without a name, kept as they are typed, run and thrown away. |
| 202 | [The Tryouts page](2027-01-01-after-the-rebuild/202-the-tryouts-page.md) | 199, 201 | After G: D T. Type, Ctrl+Enter, see what it prints. |
| 203 | [A tryout is kept: as a project, or written up](2027-01-01-after-the-rebuild/203-a-tryout-is-kept.md) | 201, 202 | One step from a tryout to a project or a document. |
| 204 | [A tryout with a login, or with rows to work on](2027-01-01-after-the-rebuild/204-a-tryout-with-a-login-or-with-rows.md) | 201, 202 | A login for one tryout, and a copy of a query's rows beside it. |

With 202 it is of use. Whether part 4 comes before or after 203 and 204 is the owner's to say once part 3 is done.

## Part 4: sharing between computers

| # | Ticket | Blocked by | What it delivers |
|---|---|---|---|
| 182 | [The share door and known computers](2027-01-01-after-the-rebuild/182-the-share-door-and-known-computers.md) | 168 | Two tofts that know each other's key move a parcel, in the terminal. |
| 183 | [The PIN](2027-01-01-after-the-rebuild/183-the-pin.md) | 182 | A computer that isn't known gets one parcel with six digits that are new every 30 seconds. |
| 184 | [Arrivals](2027-01-01-after-the-rebuild/184-arrivals.md) | 182 | What comes in waits, is looked at, and is accepted into a level or refused. |
| 185 | [A security review of the door, the PIN and Arrivals](2027-01-01-after-the-rebuild/185-a-security-review-of-the-door-the-pin-and-arrivals.md) | 183, 184 | Someone who didn't build them tries to get in, and what they find is mended before any page is built. |
| 186 | [The Share sheet](2027-01-01-after-the-rebuild/186-the-share-sheet.md) | 152, 170, 185 | Pick who gets it, press Send. |
| 187 | [Known computers and Arrivals, the pages](2027-01-01-after-the-rebuild/187-known-computers-and-arrivals-the-pages.md) | 152, 185 | Two pages at Global: who I know, and what came. |
| 188 | [Computers nearby](2027-01-01-after-the-rebuild/188-computers-nearby.md) | 186 | A computer that can be reached shows itself on the local network, and the sheet has a tile for it. |
| 189 | [Sharing from a notebook, and a whole tenant](2027-01-01-after-the-rebuild/189-sharing-from-a-notebook-and-a-whole-tenant.md) | 186, 187 | `toft.share(…)` in one line, and a tenant as a thing that can be shared. |
