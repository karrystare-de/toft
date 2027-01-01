# artifacts: what each module made, and how it connects

An **artifact** is something a module made and keeps: a scope, a project, a lake, a query, a
notebook, a document. Each module keeps the artifact itself; this module, `artifacts`, keeps one
catalog of them per level
(`TOFT_HOME/tenants/<tenant>/catalogs/artifacts.sqlite`, and personal's own), so you can find,
tag, describe, search and link them in one place, draw how they connect, and name the last
one with `@last`.

```sh
toft --tenant acme storage create work/q3 --purpose "Q3 numbers"   # a scope: an artifact
toft --tenant acme artifacts find --type scope
toft --tenant acme artifacts tag work/q3 finance oracle/performance
toft --tenant acme artifacts set_stage @last researching            # @last: work/q3
toft --tenant acme artifacts get work/q3
toft --tenant acme storage create work/q4
toft --tenant acme artifacts link work/q4 derived_from work/q3
toft --tenant acme artifacts related work/q3
toft --tenant acme artifacts search "q3 numbers"                    # best match first
toft --tenant acme artifacts graph work/q3 --depth 2                # its neighbourhood
toft --tenant acme artifacts doctor
```

```python
import toft

s = toft.init(tenant="acme")
print(s.artifacts.find(tags=["finance"]))  # a table in a notebook; .to_arrow() too
print(s.artifacts.search(text="numbers", type="scope"))  # each with its snippet
q3 = s.artifacts.get(id="work/q3")
print(q3.id, q3.stage, q3.tags)
s.artifacts.link(source="work/q4", type="derived_from", target=q3.id)  # linked once only
s.close()
```

Every command takes `--json`, and the shell completes artifact names, tags and saved views (Tab after
`toft artifacts get`), artifact types (after `--type`), stages, levels and link types.

## What an artifact holds

| Field | What it is |
|---|---|
| `id` | A ULID. A scope's artifact has its scope's id. |
| `type` | One of the types its module declares (`ModuleSpec.artifact_types`); `toft artifacts types` lists them. Storage's are `scope`, `project` and `lake`. |
| `kind` | What its module calls it within its type, if anything: a document's `note` or `design`. Only its module sets it, when it registers it or later. |
| `module` | The module that registered it: its owner. |
| `name` | Unique per type among active artifacts, in any case and Unicode form: kept in NFC and compared casefolded, so `Report` and `report` are one name, and so are `Straße` and `STRASSE`. An archived one frees its name. A type whose module lets its artifacts share names (`ModuleSpec.shared_names`: a task's title, which comes back each week) has no such rule. |
| `made_in` | `main`, or the project scope it was made in: kept by the project's id and shown by its name now, so renaming the project never leaves it stale. |
| `description`, `tags` | Text anyone at the level sets: `describe`, `tag`, `untag`. A tag may nest (`oracle/performance`); `find --tags oracle` finds it too. |
| `classification` | How sensitive its data is; only its module sets it. |
| `status` | `active`, `archived` or `superseded` (then `superseded_by` names the newer one). An archived one keeps why (`archived_because`): `chosen` (a person or a module archived it) or `gone` (its scope or document went to the trash). |
| `stage` | Where the work is: `captured`, `researching`, `designed`, `building`, `validated`, `reusable`, `in_use` or `archived`, in any order (`set_stage`). Optional; it moves with the status (see Stages). |
| `unsorted` | It waits in the Inbox, until it is sorted there (`inbox.sort`) or `sort` takes it out. |
| `created_at`, `updated_at` | In UTC. `find` lists the newest change first. |
| `mark` | Of its last change: when that was, and which change, as two can have one time (Windows' clock goes in steps of 16 ms). It says whether an artifact was changed since somebody looked, and nothing else. In `find --wide`. |

Only its module **registers, updates, renames, removes or classifies** an artifact (a child
call from that module; `update` gives it another kind, or says that what it stands for changed,
and `touch` says so of several at once);
anyone else is `NOT_OWNER`, with the module's commands in the hint.
Everything else is open to anyone at the level. A module that finds its artifact by name and
then renames it passes that name as `expected`: when another call renamed the artifact
meanwhile, the rename is `ARTIFACT_RENAMED` and changes nothing. `remove` deletes the links an
artifact makes; links to it stay, broken, until `toft artifacts doctor --repair` drops them.
A module that is asked to take back one it made holds `marks` of it (the `mark` of its last change,
its links both ways, whether it is pinned) against what they were when it was made: anything
else is something its owner did.

A former name goes on naming the artifact in the `[[links]]` of a text, until another artifact has
that name: a rename breaks none. Nothing else finds an artifact by a name it gave up.

A module may keep a name one artifact's alone, also while that is put away: it registers and
renames with `instead_of`, the ids of those that give the name up. Any other that has it, of
whatever status, is `ARTIFACT_EXISTS`. A `[[link]]` then names the last one that took the name, and
nothing when that one is removed. The library's files are such: what a document shows never turns
to another file by itself.

Nothing an artifact keeps may hold a secret: a name, description, tag or saved view that
looks like one is `SECRET_IN_TEXT`, which names the field and never the text. Keep
credentials in the vault. The text is read as given and URL-decoded, for what run logs
redact (`toft.core.redact`): a connection string, a bearer credential, a token known by its
shape (`ghp_...`, `github_pat_...`, `xoxb-...`, `AKIA...`, a JWT, `sk-...`), and a value after
a secret's name. That last is refused only when the value looks like a secret (8 characters
of two classes, or 20 in one word), so `token=bucket rate limiter` and `password: see vault`
are kept: refusing what a person wrote costs more than a log line redacted. Prose such as
"my password is X" can't be told from plain text, and is not caught.

Run history keeps ids and counts: an artifact's description, its tags and a saved view's
filter are kept there as their length only (`<12 not recorded>`). A refusal may name a thing that
you did not name so yourself: what is called almost as you typed, or what you gave the id of. So
does `doctor`, of what it finds. You see that name, in the terminal and the console; run history
has `<redacted>` in its place, in the call's own run and in that of the call that made it.

## Finding one

A field that takes an artifact takes its id, the first characters of its id (in any case), or
its name when that is unique; `get --type TYPE --name NAME` names one by both. Several matches
are `ARTIFACT_ID_AMBIGUOUS`, with the matches in the hint, `get` by type and name too when several
active artifacts share it; none is `ARTIFACT_NOT_FOUND`, with
the closest name.

```sh
toft --tenant acme artifacts find --name q                 # words of the name, or parts of them
toft --tenant acme artifacts find --name work/q3 --exact   # the whole name
toft --tenant acme artifacts find --text "q3 review" --status all
toft --tenant acme artifacts find --stage researching
toft --tenant acme artifacts find --unsorted               # the inbox (--no-unsorted: the rest)
toft --tenant acme artifacts find --broken                 # with a link to one that is gone
toft --tenant acme artifacts recent --limit 5              # what the latest runs touched
toft --tenant acme artifacts find --level all --sort=-stage --wide   # personal's too, sorted
toft --tenant acme artifacts counts --level all --tags finance       # how many each filter leaves
```

`find` takes search's filters too (`--type`, `--kind`, `--without-kind`, `--tags`, `--stage`,
`--since`, `--before`, `--date`). It lists the level the command runs at; `--level all` adds personal's from a
tenant, and `--level personal` lists only those. `--sort COLUMN` sorts by any column an artifact
has, and `--sort=-COLUMN` the last first; what has no value there goes last both ways, and a
stage goes by its place in the list above. `--wide` adds the kind, the level, the classification,
how many links it has and whether one of its own is broken, and with `--json` its `mark`. `counts` says how many artifacts each
value of each filter would leave, given the other filters: what the console's Artifacts screen
shows beside its list. `--no-trash` leaves out what is in the trash, as `graph` does.

**`@last`** in a field that takes an artifact names the last artifact the tenant's runs touched
(its id); in a scope field, the last scope, project or lake (its name); in a project field
(`storage run`, `test`, `git`...), the last project (its name); in a runtime field
(`runtimes show`, `install`...), the last runtime made or changed (its name); in a query field
(`query show`, `fetch-all`...), the last saved query (its name); in a document field (`docs show`,
`save`...), the last document (its id, as an archived one may share its title); in a preset field
(`runs preset_run`...), the last preset (its name); in a task field (`work show`, `set_status`...),
the last task (its id). A field that takes several takes it as one of them. An archived one counts
too, and the operation refuses what it can't take: `storage trash @last` twice trashes the scope
once, and the second call is `SCOPE_NOT_FOUND`. A read (`get`, `find`) touches nothing, so it never
moves `@last`. Each tenant has its own. `recent --of scope` (or `--of project`, `--of runtime`,
`--of preset`) lists what `@last` reads in that field.

**`personal:`** names one of personal's artifacts from a tenant: `personal:orders`, or
`personal:<id>`. `find --name personal:orders`, `get personal:orders`, completion and `@last`
show them that way. From a tenant they are read-only (`PERSONAL_READ_ONLY`): change them in a
personal session. A personal session reads no tenant's artifacts.

A tenant reads personal's catalog read-only, so it never brings one an older toft made up to
date. Until a personal session opens it, every read from a tenant (search, the graph,
`related`, `find --name personal:`, doctor) leaves personal out, with one warning,
`CATALOG_OUTDATED`, whose hint names the command that brings it up to date:

```sh
toft --tenant personal artifacts doctor
```

When personal's folder is gone, the warning is `LEVEL_MISSING`, and says where to put it back.

A read that names a personal artifact (`get personal:orders`) stops with that error instead,
`related` shows a link to one as `unread`, and doctor lists it as a finding (never a broken
link).

## Searching

`search TEXT` finds artifacts by the words of their name, description and tags, the best
match first: a word in the name counts most, then one in a tag, then one in the
description. Every word must match, in any order, in any case and with or without its marks
(`doi soat` finds `Đối soát`). What has the marks as you typed them comes first: `đối` finds
`Đối tác` before `Doi tac` and `đồi`. Each result has its id, type, name, level, status and a
**snippet**: the part
of the description (or else the tags, or else the name) that holds the words, each matched
word between `**`, cut with `…` around them. A search that finds nothing says where else to look:
`docs search` reads what the documents say, and `query search` the SQL of the saved queries.

```sh
toft --tenant acme artifacts search "q3 numbers"
toft --tenant acme artifacts search numbers --type scope --tags finance
toft --tenant acme artifacts search numbers --stage researching --since 7d
toft --tenant acme artifacts search numbers --since 2026-12-01 --date created
toft --tenant acme artifacts search numbers --level personal --limit 5
```

| Filter | Keeps |
|---|---|
| `--type TYPE` | That type (`toft artifacts types`); another is `INVALID_PARAMS` with the closest. |
| `--kind KIND` | That kind, in any case. |
| `--without-kind KIND` | Every kind but that one, and what has none: `--without-kind "daily log"`. |
| `--tags TAG ...` | Those with every tag given, in any case; a nested tag counts for its parent, so `--tags oracle` keeps `oracle/performance`. |
| `--level tenant\|personal` | One level. From a tenant both are searched; from personal, only personal, so `--level tenant` there is `INVALID_PARAMS`. |
| `--stage STAGE` | That stage; another is `INVALID_PARAMS` with the closest. |
| `--since`, `--before` | Those changed since or before an age (`2d`, `12h`) or a time (`2026-12-01`, `2026-12-01T09:30`, local unless it names a zone); with `--date created`, made since or before. |

Filters combine, and every status is searched (the result says which). Only what is in the
trash is left out, a scope or a document, until it is restored. `--limit` keeps the first 20
unless you say otherwise. Empty text is `INVALID_PARAMS`, with an example. From a
tenant, its matches and personal's are merged by rank, each ranked against its own level's
artifacts, so the order across the two is close, not exact.

`--part` matches while you type: a word may be only the start of one (`orch` finds `orchard`), and
a name also matches by any part of it (`dger` finds `walnut_ledger`), after every match by the
start of a word. The console's Ctrl+K searches so.

The text is only ever words. Each one is searched as it is, so FTS5's own syntax (`"`, `*`,
`-`, `NEAR`, `AND`, `name:`) is plain text and never a syntax error: `-draft` finds `draft`,
`NEAR` finds the word near. On the command line a word that starts with `-` goes after `--`,
which ends the flags:

```sh
toft --tenant acme artifacts search -- -draft
```

What matches what:

- **A letter** matches in any case and without its marks, however the text writes them: `CAFE`
  finds `café`, `don hang` finds `Đơn hàng`, and `STRASSE` finds `Straße`. A letter of another
  alphabet is itself: `и` does not find `й`. The filters of `find`, and of every list in toft,
  go by the same rule.
- **Words** are split at spaces and punctuation only. A run of Chinese, Japanese or Korean
  letters with no space is one word: `東京タワー` finds `東京タワー guide`, but `東京` does
  not. A sign, a dash or an emoji is no letter, so it is never part of a word and can't be searched:
  beside a word it asks for nothing (`launch 🚀 – 12` finds `launch plan 12`), and alone it finds
  nothing.

The index lives in the catalog beside the rows, and each change to an artifact rewrites its entry
in the same statement, so the two never disagree. If the index is damaged anyway (a disk fault, a
hand edit), the artifacts are not: `toft artifacts doctor` finds it (`SEARCH_INDEX_STALE`) and
`--repair` makes it again from them. A search that finds nothing looks first whether the pages it
read were overwritten, and says that instead of "nothing"; one that finds something may still lack
what stood on such a page, which only the doctor tells. A catalog made before search came gains
the index, built from its rows, the first time its own level opens it (personal's in a personal
session: see `personal:` above), and so does one whose index did not find a word without its
marks: 100,000 artifacts take 4 s. An older toft can't open the catalog afterwards. A damaged page
in the index from before stops none of it: that index stays in the file, unread, and `toft backup
create` refuses such a file, as it does any damaged one.
Search is a read (S0): it works in an
archived tenant and on personal from a tenant, and moves no `@last`. Run history keeps the
search text as its length and the tags filter as how many tags it holds, and never a
snippet.

## Links

`link SOURCE TYPE TARGET` says how one artifact relates to another, to a run (`run:RUN_ID`), or,
from a tenant, to a personal artifact (`personal:NAME`). A link keeps its target's id, so a rename
breaks nothing. Linking twice changes nothing; an artifact can't link to itself (`SELF_LINK`). When
two types have an artifact of the source's name (a saved query and a lake table called
`sales.orders`), `--source-type lake_table` says which.

| Type | Source ... target |
|---|---|
| `explains` | explains the target (a document explains a pipeline). |
| `supports` | is evidence for it. |
| `references` | cites it. |
| `derived_from` | was made from it. |
| `produced_by` | was made by it (a run, a pipeline). A pipeline links what it wrote to its run; that link goes when `runs gc` deletes the run. |
| `depends_on` | needs it to work. |
| `part_of` | belongs to it. |
| `supersedes` | replaces it: the target becomes `superseded` (a cycle is `SUPERSEDES_CYCLE`). |
| `related_to` | is related, no more said. |
| `implements` | builds what it designs. |
| `used_by` | is used by it. |
| `alternative_to` | does the same another way. |
| `solves` | answers it (a task, a question). |
| `validates` | confirms it works. |
| `mentions` | names it in passing. |

Any other type is `INVALID_PARAMS`, with the closest one. `related ID` shows an artifact's links
both ways (`--direction out|in`, `--depth 1-5`), each with its link id, the type and kind of its
other end, who wrote it (`owner`, or the module that did) and when, and the `revision` of the target
it means, when a module that made a copy of it said so (`toft use`); `unlink LINK_ID` (or its first
characters) removes one (`LINK_NOT_FOUND`). From a tenant, a link personal's catalog keeps is shown
as `personal:LINK_ID`, and is read-only there like personal's artifacts (`unlink` is
`PERSONAL_READ_ONLY`). `set_status ID superseded --superseded-by NEW` and the `supersedes` link are
one: each sets the other, `set_status ID active` drops the link, and unlinking it makes the artifact
it superseded active again.

**What is in the trash is not made active here.** A scope, a lake table, a document or a library file
in the trash has an artifact still, which is archived. Making that active would bring nothing back, so
`set_status`, `set_stage`, `link`, `unlink` and `undo` refuse it, and the hint has the command that
does:

```text
$ toft --tenant acme artifacts set-status 01MAN active
ARTIFACT_TRASHED: that scope is in the trash
  Bring it back first: toft storage restore 01MAP
```

Its module says where the thing is (`ModuleSpec.whereabouts`), and `artifacts.whereabouts ID`
reads it for a page: `there`, in the `trash` (and until when), `gone`, or `away`, when the module
has no trash to ask and archived it as its file went. The artifact of a profile that was archived
in the vault is `gone` too: its secret was deleted, and nothing takes that back. One you archived
yourself is `there`, and is made active as ever. One of personal's is asked about in personal's own
catalogs, which a tenant only reads, and its restore is a command of personal.

**`[[Name]]` in a text** is a `mentions` link that the text's module writes, a document's today
(`plugins/docs/README.md` says what may stand between the brackets). Two hidden operations are for
such a module. `artifacts.mentioned` says what each target names, for the artifact whose text it is
in; `artifacts.mention` brings that artifact's `mentions` links in step with its targets. It writes
and drops only those of the module that calls it: one the owner wrote to the same artifact counts as
there, and linking over a module's own makes it the owner's. The longest start of a target that is a
name is the name, whether its artifact is active or put away. Of several artifacts with it, it is
an active one before one put away, a document before any other type, then the one made first: also
of active ones that share it, as tasks may; with `alike=True` it says which those are, for a page that
has to tell which one is meant, as Today does. A tenant's text names personal's with `personal:`, and
personal's text never a tenant's.

Two more help who writes such a link, and keep no run. `artifacts.linkable` offers the names that hold
the words typed so far, the nearest first, and `artifacts.near_names` those that are spelled most like a
name that nothing has. Each comes with the target that leads to that artifact and to no other, and nothing in
the trash is among them. Both read every name of the level and of personal, without an index: 0.1 s for
20,000.

**Many links at once.** Three more hidden operations are for a module that gathers things by their
links, as the work plugin's initiatives do. `artifacts.linked` gives the links of up to a whole
list of artifacts in one read, each with what its other end is (`trashed` for one in the trash,
`missing` for one that is gone, `run` for a run, which `runs.named` names), and with the `revision`
that a copy was made of, on the link that Use here wrote. `artifacts.copies` gives the active copies
that Use here made in a tenant, the one taken last first, each with its original's id (`of`), and how
many there are: a tenant's "Start here" asks it. It reads nothing of personal's. `artifacts.relink` makes
some links and takes others away, takes things out of the inbox or puts them back, and gives a thing
other tags when it has those that its caller saw, all of it or none. Those links are the owner's
(`written_by`), and `artifacts.undo` has nothing to do with them: the report holds what they replaced,
and the module's own undo gives it back (`restore`, `unsort`, and `takes_back`, with which a thing that
nobody changed since has the time and the `mark` it had before).

## The graph

`graph` gives the **nodes** (id, type, kind, name, level, stage, status, tags) and **links**
(id, source, type, target, written_by) that a picture of the work draws: the console's graph
reads it. With no artifact, it is every artifact of the level the filters keep, the newest change
first, and the links between them, the newest first. With an artifact, it is that artifact (first) and its
neighbours in both directions, `--depth` steps out (1 to 5), with the links walked and those
between the neighbours; the filters narrow the neighbours shown, never the one asked for.

The filters are search's (every status), and those of a picture:

- `--kinds design,runbook,scope`: several at once, each a document's kind, or the type of an
  artifact that has no kind.
- `--link-types explains,part_of`: only links of these types, and with an artifact only the
  neighbours they lead to.
  The Tab key completes both.
- `--linked`: only artifacts that a link shown joins to another one. A cut keeps them so: it goes
  through them in their order (below), and takes one that is linked to one it has, or else that one
  and the first of those it is linked to, while there is room for both.

`--counted` adds **counts** (filter, value, count): how many artifacts each level, kind,
type (of those with no kind) and tag has and how many links each type of link, each with every
other filter but `--linked` as it is given, and how many artifacts (`total`), `links` between them
and links to `runs` all the filters keep, before a limit cuts. The artifact asked for is always
among them, as it is in the graph, whatever the filters are. With an artifact, each type of link
near it is counted, also when another is picked: how many links of that type there would be with
it picked beside those that are. That is 0 for one that leads nowhere from the artifact, such as a
`solves` between two of its neighbours.

A page or a script that asks again and again passes `--unless-state`: empty the first time, and then
the `state` that the last answer had. While the answer would be the same, `unchanged` is true and it
has no node and no link: that takes less than 0.05 s, also where the whole graph takes a second.

```sh
toft --tenant acme artifacts graph                          # the whole level
toft --tenant acme artifacts graph --type scope --tags finance
toft --tenant acme artifacts graph work/q3 --depth 2 --json
toft --tenant acme artifacts graph --kinds design,runbook --linked --counted
```

```python
g = s.artifacts.graph(id="work/q3", depth=2)
print(len(g.nodes), len(g.links))
nodes = g.nodes.to_arrow()  # each a table of its own, typed even when empty
links = g.links.to_arrow()  # g.to_arrow() is RESULT_HAS_TABLES: take one of the two
```

A run is never a node: a link to one keeps `run:RUN_ID` as its target. A link whose target
artifact is gone is left out (`toft artifacts doctor` lists it), and so is what is in the trash,
with its links; asked for itself, it is shown with its neighbours. From a tenant, personal's
artifacts and links are in the graph too, read-only, their ids and names after `personal:`
(`personal:<id>`, and a personal link's id too); a personal link to a run keeps
`personal:run:RUN_ID`, a run in personal's history, which `related` shows as `unread`
(`toft --tenant personal runs show RUN_ID` shows it). From personal, no tenant is ever read,
so `--level tenant` is `INVALID_PARAMS`, as in `search`.
More nodes than `--limit` (500) keeps are cut, with the warning `GRAPH_CUT`: those changed last
stay, or with an artifact those nearest to it, and of those as near the ones linked last. Of the
links between those nodes the newest 4,000 (`--link-limit`) stay, with the warning
`GRAPH_LINKS_CUT`: one made just now is always there. With `--linked`, one link of each artifact
goes before the others. Links to runs take none of that room: they are cut on their own, to as
many (`GRAPH_RUNS_CUT`).

## Stages

An idea, a design and a project have a stage, as their modules say (`ModuleSpec.stages`); anything
else is `NO_STAGE`, and is put away with `set_status ID archived`.

`set_stage ID STAGE` moves one to any stage, in any order: work is revisited.
Status and stage move together, so they never disagree: stage `archived` is status
`archived`, and moving it from `archived` to another stage makes it active again.
`set_status ID archived` moves a stage to `archived` too, and `set_status ID active` returns
the stage it had before (an artifact with no stage keeps none).

**A move is never refused for what is still open.** A design that is moved ahead with open
questions, or with lines of its review checklist open, moves, and the warnings name them:

```text
$ toft --tenant acme artifacts set-stage 01MAN building
warning QUESTIONS_OPEN: 2 open questions: “Who owns the vault entry?”, “Which slot?”
```

What is named is your own text, so run history keeps the warning without it. The console asks
first, with `Move anyway`; it reads the same from `artifacts.unfinished ID`, which moves nothing.

## Many at once

`tag_many`, `untag_many` and `archive_many` change up to 200 artifacts of any type in one call. It is
one change: all of it or none is written, and one `undo` takes all of it back.

```sh
toft --tenant acme artifacts tag_many work/q3 work/q4 --tags finance,oracle/performance --dry-run
toft --tenant acme artifacts tag_many work/q3 work/q4 --tags finance       # undo: 01K...
toft --tenant acme artifacts untag_many work/q3 work/q4 --tags finance
toft --tenant acme artifacts archive_many work/q3 work/q4
```

- `--dry-run` says of each what would change, and changes nothing.
- One that is so already (it has the tag, or is archived) is `unchanged`, which is no error.
- **Named by hand**, all of them go through or none: the error says which one can't, by its place.
- **Picked from a list**, you say how you saw them: `--seen '{"01K...": "2026-12-28T..."}'`, each id with
  its `mark` from `toft --json artifacts find --wide`. One that changed since, or is gone, is left as it is.
  An `updated_at` is taken in place of a `mark`, as toft asked for it before there were marks. It says
  less: a second change in the same millisecond is not seen.
  The report says so (`left`, and `why` for each) with the warning `ARTIFACTS_LEFT`, and the rest goes
  through. The console does this with the rows you tick.
- **One tag has one spelling.** `tag_many --tags Oracle` puts on `oracle` where the level has that, and
  `Oracle/new` becomes `oracle/new`; the report's `tags` says what was put on. Of two spellings that are
  there from before, the one you typed stays, else the one that more things have. `artifacts tag` keeps
  what you type, as a script may count on it; `--as-known` has it do the same, as the console does.
- A tag is taken off by its whole name: `untag_many --tags oracle` leaves `oracle/performance`. An `untag`
  that takes none off says so (`note`), and is no change.
- The kind of many documents is their module's to change: `toft docs set-kind-many`.

## Undo

`tag`, `untag`, `describe`, `set_stage`, `set_status`, `sort`, `link`, `unlink` and the three for many
give back
`undo`, the run's id, when they changed something. `undo RUN_ID` takes that change back:

```sh
toft --tenant acme artifacts tag work/q3 draft       # undo: 01K...
toft --tenant acme artifacts undo 01K...
```

It takes back that change and no other. Tags added since stay, and a dropped link comes back as
it was, with its id. A description, stage or status that was changed again since is
`CHANGED_SINCE`, and nothing happens: undoing it would take the later change back too. A change to
many goes back as a whole or not at all: one of them that was changed again since stops it, and the
error names those. One that somebody put back by hand already is passed over, and so is one that
was removed for good since: the report says how many are back (`artifacts`) and how many are `gone`.
Several changes of one artifact are undone one after the other, the last one first. The
catalog keeps what the last 100 changes of a level replaced, each until it is undone, for an hour;
the first change to the level's artifacts after its hour erases it. Run history never holds it.
What a module changed for a call of its own (a trashed scope's artifact is archived) is taken back
by that module (`storage restore`), so it is not kept.
`artifacts.undoable` (hidden) lists the runs whose change can be taken back now, the newest first,
each with its operation, its artifact and when: the console asks it for Ctrl+Z and for Undo on a
run's page. A module with an `undo` of its own has an `undoable` beside it (`work`, `docs`), so
the console finds it without being told.

**A password typed into a description** is refused when it looks like one (`password=...`,
SECRET_IN_TEXT). One that does not is on disk like any text. Describe it again without it: the old
text goes from the row and the search index at once (`secure_delete`), and from what Undo keeps
with the first change to the level's artifacts after the hour, a module's too. To look at them
erases nothing, as a read writes nothing: `artifacts doctor --repair` does it if no change comes.
An archived tenant is not written, so its last changes wait until it is active again. The catalog's
`-wal` file may hold old pages until the last session of the level closes. Copies elsewhere (a
backup, the text in your shell's history) are not toft's to clean: change the password.

## What is typed and not saved

`artifacts.draft` and `artifacts.typed` (hidden: for a page) keep what was typed for the params of an
operation: a task's description, the goal of an initiative, a table's note, or the whole form of a
task that is not made yet. A draft is of that operation (`save`) and of the thing it changes (`of`: an
artifact's id, a lake table's own `delta_id`, or nothing for one that it would make). One each: whoever
types later goes on from it.

A table goes by its own id, as another lake may have its name tomorrow. `was` has that name, so
`artifacts.typed` with a name finds the last draft of a table which was called so, and says in `of`
which one that is.

`artifacts.drafts` (hidden too) lists every draft of one operation. So a page can have several of one
form at once, each `of` a name that it makes up: what was sent from quick capture and is not saved yet.

- **`texts`** has what was typed, by param, and **`was`** what each said when it was begun. A text that
  is what it was is none, and a draft of none is gone; so is one that is sent without `texts`.
- **Two that type at once** never replace each other's text (`DRAFT_STALE`): a page sends the `edit` it
  knows as `base`, its `writer` and a `number`, as for a document's draft.
- **It is no run,** and no search, log or report but its own has a word of it. A line that looks like a
  password is not kept, nor is any line of a private key (`SECRET_IN_TEXT`, a warning), and the answer
  says which; what the text was before (`was`) goes by the same rule. Half a password that was kept as
  you typed it goes from SQLite's log as soon as the whole is left out. While another program is in the
  middle of reading the catalog it can't: then it goes with the next question of the page, in ten
  seconds at most, or when the last one that has the catalog open closes it.
- **It goes** when it is saved or thrown away, or with its artifact. Whoever saves it drops it, with the
  `number` after the text's. `run_id` says with a text which run is about to save it: when nobody was
  left to drop it, that run's page in history says whether it is saved. An archived artifact keeps it. While a
  thing has a draft, the undo that would take the thing away is refused.
- **A save says what it goes over.** `describe` takes `was`, the description it was read as: when
  that is another one by now it is `DESCRIPTION_CHANGED`, and nothing changes. `work.update`,
  `work.initiative_update` and `dataset.annotate` do the same.

A backup has the drafts as it has the rest; a restore gives back the backup's. An older toft can't open
a catalog that this one has changed (`CATALOG_TOO_NEW`).

## How a screen was left

`artifacts.keep_screen` and `artifacts.screen` (hidden: for a page) keep what a screen of the console
was left with: the filters that were picked on it, its order and its view, by name. `changed` holds only
what changed, so two pages never take back each other's; an empty value is the default, and a screen
that is at its default has no row.

It is no run, and it never holds a word that was typed to find something: the console sends none. A
value that looks like a password is refused (`SECRET_IN_TEXT`), and so is what is no size of a screen's:
a level keeps at most 60 screens (`TOO_MANY_SCREENS`), each at most 40 names. A backup has it, and a
promote and a copy into another level leave it. An archived tenant keeps nothing new.

## Saved views

`artifacts.views` keeps, per level, saved views: a `find` filter, the columns and the sort a
list shows. A view whose filter `find`
would refuse is refused, so a saved one always runs; saving a name again replaces it. Its columns
may be those of a wide list too (`level`, `links`, `broken`), which the console shows. `pin NAME`
pins a view: it goes before the others.

```sh
toft --tenant acme artifacts views save weekly --filter type=scope --filter tags=finance \
  --columns name --columns stage --sort=-updated_at
toft --tenant acme artifacts views pin weekly
toft --tenant acme artifacts views                         # views, pins, recent
toft --tenant acme artifacts views delete weekly           # a terminal asks first
```

## Pinned, and Recent

Two lists in each level, of artifacts and of pages of the console alike: at most 12 pins, in an order
that you set, and Recent: what was open in the console for two seconds, the newest first. Of that the last 100 are kept,
a page once for each day that it was open: what you had open on Monday is there, though you opened it again today. A
tab that is left open counts again each time you come back to it and stay for two seconds, so also on the next day. A
day is one of your own time, as your computer has it. The menu, the Knowledge home, Ctrl+K and `artifacts views` have each once, at its newest time; "All of them" in the menu has
each on every day that it was open.

```sh
toft --tenant acme artifacts views pin --id work/q3                       # an artifact
toft --tenant acme artifacts views pin --page 'runs?status=failed'        # a page, by its address after the level
toft --tenant acme artifacts views rename "Red runs" --page 'runs?status=failed'   # that of a filtered list
toft --tenant acme artifacts views move --id work/q3 --place 1            # first, from now on
toft --tenant acme artifacts views unpin --id work/q3
toft --tenant acme artifacts views visit --page lakes/sales.orders        # as if it was open
toft --tenant acme artifacts views forget                                 # empties Recent; the pins stay
```

- **A thing is one, whatever address it was opened at.** It is kept by its artifact's id, so a pin of it has the
  name that it has now. A page that is of no artifact (a screen, a list with a filter, a run, a day) is kept by
  its address, without the level.
- **An address that is kept holds nothing that was typed.** A filter that is picked from a list is in it, with a value
  that can be picked: a status of the list, a tag that the level has, a module that it has runs of. With any other value, as
  one that was typed in the address bar, the page is kept without that filter, and its title without the words of it. A word to
  look for, a filter over a table's rows, a tab and the day of a calendar are not in it: an address with one is
  refused, and the refusal doesn't repeat it. Each screen's filters and what they take are in `addresses.py`, and
  `picked.py` looks for what is in no fixed list. The page of a thing that isn't there
  is not kept (`PAGE_NOT_FOUND`), as its address is what somebody typed.
- **Only the pin of a filtered list takes a name,** of 60 characters at most. Without one it is called by its page and its filter.
- **A thirteenth pin is refused** (`PINS_FULL`). One whose thing is in the trash takes no place meanwhile.
- **What is in the trash is in neither list,** and is back in both with its restore, at its place. What is gone for
  good is in Recent no more. A pin of it stays, with `gone`, until it is taken off. Each module says it of its own things, in
  one call for all of them: a dropped table, and one whose lake is in the trash; a folder of a lake that toft did not write, by
  its name; a removed runtime; a profile that was archived. A query, a pipeline and a preset have no trash: an archived one stays in
  both. A notebook whose file is not there is marked too, until the notebook module finds it again.
- **`forget` empties Recent.** In a terminal nothing takes that back, so it asks first. What is forgotten in
  the console has an Undo for an hour, and the console asks nothing: it keeps the list in memory meanwhile, and no file has it.
  What you opened since stays in front of what comes back.
- **Each level has its own,** and a backup has them. A tenant may pin what it reads of Personal's, and its catalog then
  has the id alone. What is pinned and was opened in Personal is told to no tenant: `artifacts.pages` and `artifacts.visits`
  refuse it there (`PAGES_OF_PERSONAL`).

`artifacts.pages` (hidden: for a page) gives both lists in one call, and is no run. `recent` has each once, without what is pinned;
with `by_day` it has each once for each `day` it was open, what is pinned too. All of a day stand together there, also when
the clock was put back: who shows them begins a day where `day` is another. `opened` is how many those are, whatever is asked for: the
console's menu says it beside "All of them".
`limit` is up to 100, and `text` finds by words of the name.
Each pin says its `place`, its `title`, its `own_name` if it has one, and whether its thing is `gone`: none is opened for that. A row has an `id`
when it is an artifact, and a `page` when it is not. `artifacts.visit` (hidden too) is what the console sends after two seconds. For its Undo of a `forget` it reads
`artifacts.visits` before, and passes that to `artifacts.visit_again`, whose run keeps how many they were and no address.

## Scopes are artifacts

Storage registers each scope a person makes (`storage create`: a `scope`, `project` or
`lake`) and each module's own scope (on its first write), under the scope's own id; `storage
list` shows each scope's `artifact_type`. `rename` and `move` rename the artifact, `mark`
keeps its classification and purpose (its description), and `trash` archives it (because it
is `gone`), which frees the name. The scope is written first, its artifact second: when
registering fails, the scope is undone; when the undo fails too, the call warns
`ARTIFACT_MISSING`. Any other update that fails is a warning too. `doctor` finds them all.

## Doctor

`toft artifacts doctor` lists what is out of step, each with its fix, and changes nothing;
`toft doctor` runs it with every other module's doctor (exit 5 when any finds something):

| Code | What | Fix |
|---|---|---|
| `SEARCH_INDEX_STALE` | The search index is missing, a trigger that keeps it in step is gone, it is damaged (FTS5's integrity check fails), or it holds other text than the artifacts (a VACUUM by hand renumbered their rows, say). | `--repair` makes it again from the artifacts. |
| `ARTIFACT_ORPHANED` | An active scope artifact whose scope is gone. | `toft artifacts set_status ID archived` |
| `ARTIFACT_MISSING` | A scope with no artifact. | `--repair` registers it, under the scope's id. |
| `ARTIFACT_STALE` | A scope whose artifact has another name or classification. | `--repair` brings it in step. |
| `ARTIFACT_INACTIVE` | A scope back from the trash whose artifact is still archived because the scope went. | `--repair` makes it active, at the stage it had. |
| `ARTIFACT_SUPERSEDER_GONE` | An artifact superseded by one that is gone. | `--repair` clears `superseded_by`: it is active again. |
| `ARTIFACT_LINKS_BROKEN` | A link whose target is gone. A live scope's id is alive, even while its artifact is missing. | `toft artifacts unlink LINK_ID` |
| `CATALOG_OUTDATED` | From a tenant: personal's catalog is older than this toft, so every read leaves personal out. `--repair` can't fix it (it lists it as `failed`). | `toft --tenant personal artifacts doctor` |
| `LEVEL_MISSING` | From a tenant: personal's folder is gone, so every read leaves personal out. `--repair` can't fix it (it lists it as `failed`). | Put the folder back where the hint says. |

Doctor never reactivates what a person or module archived or superseded: only an artifact
archived because its scope went, once the scope is back.

`toft artifacts doctor --repair` fixes each finding on its own, in the order above (what
mends the others writes to the index, and an orphan archived frees its name for the scope that
needs it), and lists how each went in `repaired`:
`fixed` with what was done, or `failed` with the error and a hint. A failure leaves the rest
fixed and the run `partial`. Storage registers and updates a scope's artifact for it, as only
storage changes those. Two scopes whose artifacts hold each other's names fail with a hint
that says which scope to rename out of the way and back. `--repair` is refused in an
archived tenant (`TENANT_ARCHIVED`) and on personal read from a tenant
(`PERSONAL_READ_ONLY`); the plain run works everywhere. Links to runs are left alone.

## Errors

| Code | When |
|---|---|
| `NOT_OWNER` | `register`, `update`, `touch`, `rename`, `remove` or `set_classification` from anyone but the artifact's module. |
| `ARTIFACT_EXISTS` | An active artifact of that type has the name; the hint names it. |
| `ARTIFACT_RENAMED` | `rename` of an artifact that has another name by now than the one `expected`. |
| `ARTIFACT_NOT_FOUND`, `ARTIFACT_ID_AMBIGUOUS` | No artifact, or several, match; the hint has the closest name or the matches. |
| `NO_ARTIFACTS` | `@last` with no artifact of that type touched yet. |
| `SECRET_IN_TEXT` | A name, description, tag or view that looks like it holds a secret. |
| `SELF_LINK`, `SUPERSEDES_CYCLE` | A link to itself; a supersedes chain that would loop. |
| `ARTIFACT_TRASHED` | `set_status`, `set_stage`, `link`, `unlink` or `undo` would make an artifact active, or superseded, whose thing is in the trash; the hint has the command that restores it. |
| `ARTIFACT_GONE` | The same for one whose thing is gone for good, or whose module archived it as it is not there. |
| `LINK_NOT_FOUND`, `LINK_ID_AMBIGUOUS` | `unlink` of no link, or of a first part several share. |
| `CHANGE_NOT_FOUND`, `CHANGED_SINCE` | `undo` of a run whose change is not kept (it changed nothing, was undone, older than an hour or than the last 100), or of one a later change went over. |
| `ARTIFACTS_LEFT` | A warning: of the many that `tag_many`, `untag_many` or `archive_many` was given with `seen`, some changed meanwhile or are gone. They are as they were. |
| `DESCRIPTION_CHANGED` | `describe` with `was`, and it says something else by now. |
| `DRAFT_STALE` | `draft` of a text that was not made from the one there is. |
| `VIEW_NOT_FOUND` | `views delete`, `unpin`, `move` or `rename` of what is not there. |
| `PINS_FULL` | `views pin` of a thirteenth artifact or page. |
| `PAGE_NOT_FOUND` | `views pin` or `visit` of the page of something that is not there. |
| `PAGES_OF_PERSONAL` | `artifacts.pages` or `artifacts.visits` of Personal from a tenant. |
| `PERSONAL_READ_ONLY`, `TENANT_ARCHIVED` | A change to personal from a tenant, or in an archived tenant. |
| `INVALID_PARAMS` | A type, stage, status, tag, column or filter it does not take; the hint has the closest. A name, tag or description with a character that shows nothing (a zero-width space). |
| `GRAPH_CUT` | A warning: `graph` found more artifacts than `--limit` keeps. |
| `GRAPH_LINKS_CUT`, `GRAPH_RUNS_CUT` | A warning: more links between those artifacts, or to runs, than `--link-limit` keeps. |
| `SEARCH_INDEX_STALE` | The search index is damaged or gone, and the artifacts are whole: a search (or a change, when the index can't be written) fails, its hint `toft artifacts doctor --repair`, which makes it again. From a tenant, personal's broken index is a warning, and personal is left out of the search. |
| `CATALOG_OUTDATED` | Personal's catalog waits for a personal session to bring it up to date (`toft --tenant personal artifacts doctor`): a warning (and a doctor finding) where a tenant's read leaves personal out, an error from a read that names a personal artifact. |
