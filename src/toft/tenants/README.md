# tenants: one sealed level per employer, and personal

A **tenant** is one employer's sealed level: its work, data, credentials, documents and
tasks. Nothing of one tenant reaches another. Every operation runs in a tenant, except the
tenant commands here, which make and look after them. What you wrote yourself can go along to
personal, once nothing in it gives the tenant away: that is
[promote](#promote-take-what-you-wrote-to-personal). And what personal has, a tenant takes a copy of
to run or to change it: that is [Use here](#use-here-take-a-copy-of-what-personal-has).

**Personal** is your own level, above every tenant: what you keep from job to job. toft
keeps it like a tenant, under the reserved name `personal`. It is made with your first
tenant and is never archived. Every tenant can read it; only a personal session changes it.

## Where they live

Everything toft keeps is under `TOFT_HOME` (`.toft` in your user folder when it is not set):

```
TOFT_HOME/
  console.json              # the console's port and key (see console), once it was started
  tenants.sqlite            # the tenant list: name, display name, number, colour, status,
                            #   created, archived, and each tenant's settings
  tenants/personal/         # your own level, laid out like a tenant
  tenants/<tenant>/
    catalogs/               # one SQLite catalog per module that keeps records
    files/                  # storage's root: the tenant's scopes
    temp/                   # the tenant's scratch
```

On Linux and macOS the folders are made at mode 0700 and the tenant list at 0600: only you can
read them. `tenant.create` makes each folder itself, and refuses a link (a symlink or a
junction) or a file where one goes: a link there would let the new tenant read and write
wherever it leads, another tenant's folder included. Folders left by a create that stopped
part way are taken over.

**A backup is an ordinary folder outside all this,** and toft guards it for no level. From another
tenant the folder of acme is refused (`OTHER_TENANT_PATH`), but a file in a backup of acme, in
`TOFT_BACKUP_DIR`, is taken as any other file of your computer. Whoever can read the backup folder can
read all of a backup but its secrets.

## Create your first tenant

Pick a short name for the employer: lower-case letters, digits, `_` and `-`, starting with a
letter or digit, at most 100 characters. From the command line:

```sh
toft tenant create acme
```

The same call through the Dispatcher, as the CLI makes it:

```python
from toft.dispatch import Dispatcher, NullRunStore
from toft.tenants import MODULE

with Dispatcher(None, {}, NullRunStore()) as tenants:  # the tenant commands need no tenant
    tenants.register(MODULE)
    made = tenants.dispatch("tenant.create", name="acme", display_name="Acme Corp")
    print(made.report["name"], made.report["status"], made.report["personal_created"])
    for t in tenants.dispatch("tenant.list").report["tenants"]:
        print(t["name"], t["status"], t["personal"], t["current"])
```

```text
acme active True
personal active True False
acme active False True
```

The first tenant also made `personal`, marked as the personal level. `acme` is current: it is
the only employer tenant.

What a new tenant wants first is a profile, a lake, what you bring from Personal, and a backup.
`toft --tenant acme today start` says which of them are there, and the command of each that is not; in the
console the card **Start here** does, on the Today that opens once the tenant is made.

## The commands

| Operation | Tier | What it does |
|---|---|---|
| `tenant.create(name, display_name=None)` | S1 | Makes the tenant's folders and its row; on a home without personal, makes personal first. The display name is what the console calls it: at most 200 characters on one line, and none when it is empty. |
| `tenant.list` | S0 | Every tenant by its number, so personal first, with its colour and status; marks personal and the current one. Warns of one [whose folder is gone](#a-tenant-whose-folder-is-gone). |
| `tenant.show(name)` | S0 | One tenant: number, colour, status, display name, when it was created and archived, its folder. Warns when that is gone. |
| `tenant.overview(name=None, by=["week"], sizes=False)` | S0 | Every level side by side: what each holds, when it was last active, and its trends: [below](#every-level-side-by-side). |
| `tenant.week(day=None)` | S0 | When you are busy in a week, over all levels: from when until when, and never what for: [below](#one-week-over-all-levels). |
| `tenant.archive(name)` | S1 | Sessions opened in it from now on can read but not change it. Says how many runs still go on there, and how many jobs wait. |
| `tenant.unarchive(name)` | S1 | Makes it writable again. |
| `tenant.set_colour(name, colour, swap_with=None, dry_run=False)` | S1 | Gives the tenant another colour. A tenant that has it gets this one's: [below](#a-number-and-a-colour). |
| `tenant.settings(name)` | S0 | The tenant's settings: its promote word list; and for each setting its last change (`changes`): when, how many there were (`edit`), and the run whose change can still be undone (`undo`). |
| `tenant.set_promote_words(name, words, add=False, base=None, dry_run=False)` | S1 | Replaces the promote word list, or adds to it. Says which words it took away. |
| `tenant.undo_settings(name, run_id)` | S1 | Takes back the last change of a setting, within an hour of it: the one that run made. |
| `tenant.promote(items, rename={}, replace={}, copies={}, texts=False, confirm=False)` | S1 | Copies what you wrote in this tenant to personal; without `confirm` it only says what it would copy and what it found. It runs in the tenant it copies from. |
| `tenant.use_here(name, to=None, type=None, dry_run=False)` | S1 | Takes a copy of something of personal's into this tenant: `toft use personal:NAME`. |

Archiving or unarchiving a tenant that already is changes nothing; the report says
`already: True`. An archived tenant still runs its `S0` operations (reads); the Dispatcher
refuses its `S1` and `S2` ones with `TENANT_ARCHIVED`.

The current tenant in the list is the tenant toft takes when none is named (below).

The module lists the tenants' names for the CLI (`MODULE.names`): `toft tenant show` lists
them when asked in a terminal, and Tab completes them; `--tenant` completes the active ones.

The tenant commands (all of these but `promote` and `use_here`) need no tenant context:
they run on a Dispatcher with no tenant, as the CLI's `toft tenant ...` does. A session in a tenant cannot
run them (`TENANT_COMMAND_IN_TENANT`), so it cannot see, archive or make another tenant. It
reaches its own settings alone: the last three commands, with its own name.

**Archiving stops what comes after it.** A session that is open already, and the calls it makes,
go on as they began until it closes: they may still write. The console opens its own session of
that level again, so its pages change nothing from then on.

What still runs in the tenant runs to its end: archiving says how many runs do (`running`, the
warning `RUNS_GO_ON`). **A job that has ended waits.** When its session has closed by then, no
session of the archived tenant finishes it: its run and its temp scope, with the files it made,
stay as they are, whatever tidies up. A session says so as it opens, and archiving says how many
wait already (`waiting`, the warning `JOBS_WAIT`). The first session after `toft tenant unarchive
NAME` finishes them as any other, and what they made is put in place then.

Archiving leaves the tenant's secrets in the OS keyring, and says so (the warning `SECRETS_STAY`).
Archive its profiles first (`toft --tenant NAME vault archive PROFILE`) when you are done with them
for good.

In the console all of this is **Tenants and settings** (screen 32), promote is **Promote** (screen
31), and **Use here** (`Alt`+`N`) is a button on the page of what personal has.

## A number and a colour

Each tenant has a **number** and a **colour** of its own, so that a note or a run does not go to the
wrong employer. In the console both are on the tenant's square, and its name is in its colour.

```sh
toft tenant list                      # each tenant's number and colour
toft tenant set-colour acme brown --dry-run    # which tenant it would swap with
toft tenant set-colour acme brown     # another colour; Tab completes their names
```

- **The number is for good.** Personal is 1, and the first tenant 2. A new one takes the lowest
  number that is free. An archived tenant keeps its own, so a tenant's key in the console, which is
  its number, opens the same one next year. From 10 on there is no key: `Ctrl`+`K` finds each level
  by its name. (0 is the console's global view.)
- **The colours** are blue, brown, teal, pink, olive, wine, navy and slate. A new tenant gets the
  first one that no other tenant has, an archived one included, so no two of the first eight are
  alike. After that they repeat: the new one gets the colour that the fewest active tenants have.
- **A colour that another tenant has is swapped with it**, in one step: the report says with which
  (`swapped_with`). When several have it, the active one with the lowest number swaps, or the one that
  `--swap-with` names. To swap them back, give both that the report said, its `was` and its
  `swapped_with`: `toft tenant set-colour acme blue --swap-with beta`. A tenant that is not there is
  `TENANT_NOT_FOUND`, with the closest name.
- A later toft may have more colours. This one lists a tenant with such a colour by the colour's name,
  and the console draws it in grey.
- Personal has a colour of its own that no tenant can have (`PERSONAL_HAS_ITS_COLOUR`).
- The tenant's own run history, which its backups have too, says which colour it got and had, and
  never which other tenant was part of it, nor which there are when a name was mistyped. While `TOFT_TENANT` is set, a colour that another tenant has is `TENANT_LOCKED`.
- **A backup has both**, in its `backup.json`. A restore gives the tenant the number and colour it
  had, and says what changes (`NUMBER_CHANGED`: another key opens it from then on; `COLOUR_CHANGED`),
  its dry run too. It takes neither from another tenant: when one has it by then, or this toft does
  not know the colour, the tenant keeps its own (`NUMBER_KEPT`, `COLOUR_KEPT`).

### The upgrade from a toft without them

A tenant list from before there were numbers is brought up to date by the first toft command that
opens it. Its tenants get the numbers of the places they stood in, by name with personal first and
the archived ones among them, so each keeps its key. **This goes one way:** an older toft can't open
the list from then on (`CATALOG_TOO_NEW`), and toft makes no copy of it. So before the first start of
the new toft, close every console, session and notebook, and copy the list, which is one small file
in `TOFT_HOME` (the folders of the tenants are not changed):

```sh
mkdir ~/toft-list-before
cp ~/.toft/tenants.sqlite* ~/toft-list-before/     # the same in PowerShell
```

To go back to the older toft, close toft again and put the copy in the list's place:

```sh
rm ~/.toft/tenants.sqlite*
cp ~/toft-list-before/tenants.sqlite* ~/.toft/
```

What the list got since is not in the copy: a promote word list as it was changed, who was archived,
and a tenant made since. Its folder is still there: `toft tenant create NAME` with the same name
takes it over, with all it holds.

## Settings: the promote word list

A tenant's **settings** are records in the tenant list, changed only through these commands. There
is no settings file. The first setting is the **promote word list**: the companies, systems, hosts
and codes that give the employer away. [Promote](#promote-take-what-you-wrote-to-personal) looks for
each one in what you take to personal, in any case and inside longer words.

```sh
toft tenant set-promote-words acme "Acme Retail" ORA7 legacy-dw   # replaces the whole list
toft tenant set-promote-words acme shop-dw --add                  # adds to the list
toft tenant set-promote-words acme - < words.txt                  # one a line, from a file
toft tenant set-promote-words acme ORA7 --dry-run                 # how many would come and go
toft tenant settings acme                                         # the list, and its last change
toft tenant undo-settings acme RUN_ID                             # `undo` in what they printed
toft tenant set-promote-words acme '[]'                           # clears it
```

- **What a word is.** Up to 200 characters, spaces inside it included; a list holds up to 1,000.
  Each is trimmed, an empty one is dropped, and one given twice in another case is kept once
  (`repeated` says how many). One that holds a character that shows nothing (a zero-width space, a
  control character, a Hangul filler), is too long or looks like a secret is `INVALID_WORD`, which
  names its place, never the word. One under three characters is kept with a warning (`WORD_SHORT`): it is inside many
  other words.
- **The words stay in their tenant.** Only `tenant.settings` gives them, and a change names those it
  took away (`taken_away`), as promote looks for them no more. Every other answer, each error,
  warning and run says how many there are (`word_count` in `tenant list` and `tenant show`) or a
  word's place. Personal has none, as nothing is promoted out of it (`PERSONAL_HAS_NO_WORDS`).
- **Undo.** The list that the last change replaced is kept in the tenant's record for an hour. Then
  no answer has it, also when the clock was set back meanwhile, and the next change of the tenant
  list (a tenant made, archived or brought back, words set or undone in any tenant) erases it from
  the disk. Reading erases nothing. An undo is a change too, so it can be undone. Once another
  change came, an undo of that same change included, it is `CHANGED_SINCE`.
- **Two at once.** `edit` counts the changes. Pass the one your list was made from as `--base`: when
  the list was changed since, yours is refused (`CHANGED_SINCE`) and nothing is lost. The console
  always does.

- **Backups.** A backup of the tenant ([toft-backup](../../../plugins/backup/README.md)) has a copy
  of its settings, without the list that an undo keeps, and a restore puts them back, which can be
  undone like any change. So a word you take off the list is still in the backups made before:
  delete those too when it must be gone. Two steps do it, `tenant.copy_settings` and
  `tenant.restore_settings`, for the backup module alone (`NOT_FOR_CALLER` for another). The tenant's
  number and colour go with them, beside the settings and not among them.

An older toft can't open a tenant list that has settings: it says to upgrade (`CATALOG_TOO_NEW`).

## Every level side by side

```sh
toft tenant overview                    # personal and every tenant, archived ones too
toft tenant overview acme --by day      # one level, its last fifteen days
toft tenant overview --by week --by month --sizes --json   # what the console's screen 34 shows
```

Only counts, dates and lengths of time leave a tenant for this: no name, no title, no path, not even the
text of an error. The report has:

- **`levels`:** for each level its status, when it was created, archived and last active, and how much it
  holds now: documents, tasks (and how many are open), projects, lake tables, runtimes, scopes, profiles,
  saved queries, pipelines, lookups and entries of the schedule (a series is one). What is in the trash or put away is not
  counted, nor is a subtask.
- **`trends`:** a line for each of the last nine weeks (`--by day`: fifteen days; `--by month`: last month
  and this one) that the level was there in. What was done is added up: `runs`, `failed`, `job_seconds`
  (the time that runs in a runtime took: null when no such time is known), `jobs_untimed` (the jobs whose
  time is not in it, by the day they began: they were killed or still run, and nobody knows how long they
  worked), tasks `done`, documents `created` and `changed` (documents, not
  saves: one that was changed on five days of a week is one of that week, and is one of the next again when
  it is changed then), and the hours up to now in meetings and in time blocks (`meeting_seconds`, `block_seconds`): a series on
  each day that it falls on, and none of an entry that takes no time. How
  it stood is as the week ended: tasks `open` and `late`. `failed` is every run that failed, also one that ran well later: Today's page shows what is still to look
  at, so it can say fewer. `late` is what [`work`](../../../plugins/work/README.md) says is late, as on every page.
- With **`--sizes`**: what the level's files take (`bytes`, `size`), how much of that the lakes' folders
  are (`lake_bytes`), and by week `lake_size` and `lake_growth`: the bytes of the tables' versions of then,
  without the files of older ones. This reads every folder, so it takes longer the more there is.
  `unread_folders` says how many folders could not be read: `bytes` is what the others take then.
- **`unread`:** the levels that could not be read whole, by module, each with a code. A warning
  (`LEVEL_NOT_COUNTED`) says what to do. Their numbers are null (`-`), never 0, and all others are shown.
  So is what a lake holds whose folder is not there, or that can't be looked into whole. What another
  program has locked is waited for half a second in each level, and is `CATALOG_BUSY` then: Global asks for
  it again after 15 seconds.

**What is worked out, and not kept:** toft keeps no history of your tasks. What was open and late in a
week gone by comes from when each task was made and closed and the day it is due *now*: one that was put
off is counted as late by its new day, one that was opened again as open all along, and one that waits for
somebody now is late in no week. A lake's size on a
day gone by comes from its tables' own versions, so a table that was dropped is in none of them, and a day
from before the oldest version that is kept is not known.

A level is told from the day it was made on, or from the first thing in it: one that was restored on
another computer keeps its weeks. A catalog that is gone from a level's folder by itself counts as one that
was never made, so what it held is 0, as toft's own lists have nothing of it either. A level whose folder is
gone is `LEVEL_MISSING` in `unread`.

**Last active** is when the last run in the level ended; of one that was killed, or still runs, when it
began. To show, archive or colour a tenant is no work in it, and so doesn't count.

### One week over all levels

```sh
toft tenant week                        # this week: when you are busy, and at which level
toft tenant week "next week"            # or a day of it: 28 Dec, 2026-12-28
```

`busy` has the meetings and time blocks of personal and of every tenant that is not archived, by this
computer's clock: the day, from when until when, how long, and which level. Of an entry nothing else is
told: no title, not whether it is a meeting or a time block, and not that it repeats. What takes no time is
not in it: a deadline, and an entry with `free`, as a birthday. The first week that is told begins on 5 January 1970. What personal's are, `toft --tenant personal schedule list` tells, and the
console's screen 34 shows them with their titles.

A level whose entries could not all be read is in `unread`, with a warning: an hour that looks free may
not be. `ENTRIES_LEFT_OUT` there says that the times of some are not known (the warning says of how many).

Nothing is written for it: no answer is kept, no run is recorded, here or in the level, and no catalog is
made or brought up to date. A level that is being restored is said to be, without a wait.

Each module tells its own numbers and may tell nothing else
([dispatch](../dispatch/README.md#numbers-for-the-global-view)); `gate.py` holds each answer to that, and
takes one with anything else in it for none.

## Promote: take what you wrote to personal

Your own documents, saved queries, saved pipelines, presets and projects can go along to personal, as
copies. Data never does: a lake table, a file in a scope, a project's `inputs/` and `outputs/` and a
run are refused (`NOT_PROMOTED`).

```sh
toft --tenant acme tenant promote query:orders "document:Order rules"
```

```text
picked: 1 query, 1 document
found: 1 email address, 1 word of the list
open: 2
copied: 0
things:
  thing                 to           findings  problem  copy  id
  query:orders          orders       2         -        -     01MAJ8RPMCH0QJNJZAVGGYPE13
  document:Order rules  Order rules  0         -        -     01MAJ8QJN1F9GAHNKBG4F4DB8H
findings:
  thing         part  line  kind   matched               around
  query:orders  SQL   1     word   ora7                  ora7_orders
  query:orders  SQL   2     email  ops@kestrel.internal  -
notes: none
```

That is a dry run, and nothing is copied. Say what to put in place of what was found until `open` is
0. Then add `--confirm`:

```sh
toft --tenant acme tenant promote query:orders "document:Order rules" \
  --rename query:orders=orders_by_day \
  --replace ora7_orders=orders --replace ops@kestrel.internal="the team" --confirm
```

- **Naming a thing.** `TYPE:NAME` (`document`, `query`, `pipeline`, `preset`, `project`), its name
  alone when only one thing has it, or its artifact id.
- **You change the copy, never the original.** `--replace OLD=NEW` puts another text everywhere in
  the copies; an `OLD` that is in none of them is told (the warning `REPLACED_NOTHING`). `--rename THING=NAME` gives a copy another
  name, which it needs when personal has that name already. Or leave the thing out of the call. The
  console's page lets you edit each copy's text.
- **What is confirmed is what is scanned.** The confirmed call scans again, and copies the very
  text it scanned. It takes the last saved version of each: a draft and a project's uncommitted
  changes stay behind, and a note says so.
- **All or nothing, as far as it can be.** Every copy is looked at before the first is made, and
  personal is asked whether it would take it: a name or a text that it refuses is told in the dry
  run (`Personal won't take this name: ...`). One that personal then can't take (a full disk, say)
  stops the rest: the call fails, and its report has the
  copies that were made. Run it again for the others. A name personal has is refused, so no second
  copy is ever made of one.

### What the scan looks for

| Kind | What it is |
|---|---|
| `word` | A word of the promote word list, in any case, inside longer words (`KESTREL_DW`), with other accents, in bold, with a hyphen where a line ends, or as a URL, HTML or a string in code writes it (`Nestl%C3%A9`, `Nestl&eacute;`, `Nestl\xe9`). |
| `tenant` | The tenant's name and its display name, the same way. A name of one or two characters only as a word of its own (the warning `SHORT_TENANT_NAME`). |
| `credential` | A key, a token, a password or a connection string with one. A password is what stands with a word for one (`password`, `pwd`, `pw`, `pass`, `passphrase`, `secret`, `token`, `apikey`, `passwort`, `kennwort`, also inside a longer name), whatever is between them: `**Password:** x`, a table's cell, `cfg["password"] = "x"`, `<password>x</password>`, `user:x@host`, and what SQL sets (`IDENTIFIED BY x`). A token is known by its shape (GitHub's, AWS's, a client's secret of Azure, a private key of age and [more](../core/README.md#text-toftcoreredact)), and the code in an address when it is random (`?code=0.AXoA9f3K...`). Only its kind is told (`a password`), also in what you edited: its text is in no answer, run or log. |
| `email`, `ip`, `host` | Email addresses, IP addresses (never this machine's, nor those kept for examples) and hostnames: any name that ends as one on the internet or in an office does (`db.halde.shop`, `srv.corp`), and a bare one with a user or a port of a database, SFTP or mail (`ann@oradb`, `oradb:1521`). Never `example.com` and the like, nor well-known public sites. |

It reads every text that would be copied: the SQL, a pipeline's steps, a preset's params, each file
of a project and the files' names, the description, the tags and the name of the copy.

It leans to finding: a password missed is worse than one click for a false one. `password: string`,
`<your password>`, `${DB_PASSWORD}` and an empty value are none.

**It can't know everything.** Read each copy once before you confirm. It does not see:

- a person's name, a figure, or a rule that only that employer has;
- what is in a picture, a long text in base64, or a word with a letter of another alphabet that only
  looks like a Latin one. A note says so of each thing that holds one: `Its text holds a picture,
  which the scan can't read: look at it.`;
- a password that nothing says is one: `Login: ann / x`, `connect("ann", "x")`, a bare key of 40
  letters. Once it stands anywhere in the call with its name, it is found everywhere (one that is an
  ordinary word, only where the texts hold it at most 20 times);
- a hostname that is one bare word in a sentence (`runs on ORADB07`), and an address split up or
  written in another way (`10[.]20[.]30[.]40`, `ann (at) halde`);
- a word put together by code (`"Hal" + "den"`), or shortened (`HM`).

Put such words in the tenant's list: a word there is found wherever it stands. With an empty list the
scan looks for the tenant's name alone, and says so (`NO_PROMOTE_WORDS`).

### What the copy has, and what stays

- A copy is made by personal's own operations. It has a new id, no link to the original, and nothing
  that says where it came from.
- **A document's `[[links]]`** to the tenant's other things become plain text: `[[Columns]]` is
  `Columns`, and `[[Columns|the list]]` is `the list`. One to personal's (`[[personal:MERGE notes]]`)
  stays a link, `[[MERGE notes]]`. A link in the copy means what personal has of that name, so the dry
  run says which will name nothing there: `Personal has nothing that this link names: [[Gone]].` The
  tenant's name or a word of the list between the brackets is a finding like any other.
- **A design** keeps its template, its stage, its ticks and the lines that were added to its review
  checklist. Those lines are a part of their own, `checklist`: they are scanned, and you can edit
  them. Its baseline stays, as only the last version of a document is copied; the dry run says so.
- **Tasks stay.** They are the plan of the work there, so none is promoted, and a document goes without
  the tasks that are linked with it. The dry run says how many there are of those, and of anything
  else it is linked with.
- **What it names is not copied with it**: the query a preset runs, a pipeline's lake tables, the
  scope of a file it reads, a lookup, a profile (also one in a project's `[tool.toft.secrets]`). The
  dry run has a note for each, and says whether personal has one of that name. A lake table that the
  copy writes is made by its first run, in a lake that has to be there. The tables in the SQL of a
  query have no note, over the lakes as in a database: look for them yourself.
- **A pipeline that runs a saved query** needs one of that name in personal, or it is refused there:
  take the query along in the same call, and it is copied first. The copy runs the revision that
  personal's query is at. So it is with a query over the lakes, whose step names no profile.
- **A project** goes as its committed text files, into a new project with one commit. Its git
  history, `inputs/`, `outputs/` and links stay behind. A notebook goes without its outputs. What can't be
  looked through stays too, each with a note: a file that is not text or is over 5 MB, a `.env`, a
  submodule. A file that git marks as executable is a plain one in the copy, and a note names it.
- **Two histories.** The tenant's has the promote, with a child run for each copy that names its id in
  personal. Personal's has what any new query or document leaves (`query.save`), with no parent.
- **An archived tenant** can still be promoted from. Promote changes nothing in the tenant, so it is
  not `TENANT_ARCHIVED`; its run is recorded there all the same.
- **Not while personal is being restored** from a backup: a promote waits a moment, and is then
  `LEVEL_BEING_RESTORED`, its dry run too. Nor can personal be restored while one runs.
- Only you promote, in a terminal, a notebook or the console: a job or another module is
  `PROMOTE_IS_YOURS`. A process that `TOFT_TENANT` holds to its tenant can look, and not confirm (`TENANT_LOCKED`).

In a notebook it is `s.tenant.promote([...])`. `texts=True` gives each copy whole, as `copies` takes
it back with what you changed: `{"query:orders": {"name": ..., "parts": {"SQL": ...}, "seen": ...}}`.
`seen` is a short sum of the original: when that changed since you looked, a confirmed call is
refused (`PROMOTE_CHANGED`).

## Use here: take a copy of what personal has

Every tenant can read personal's queries, pipelines, presets, documents and the templates of new
documents, and runs none of them: a
run, a job or a cursor uses only what its tenant has, so nothing you change in personal changes a
result here. To run one, or to change it here, take a copy:

```sh
toft --tenant acme use personal:orders                 # acme has its own query `orders` now
toft --tenant acme use personal:orders --dry-run       # what would be copied, and what acme lacks for it
toft --tenant acme use personal:orders --to orders-eu  # under another name
toft --tenant acme use "personal:Order rules"          # a document or a design, by its title
toft --tenant acme use "personal:decision template"    # what personal's new decisions start from
```

`toft use` is a short word for `toft tenant use-here`. Tab completes the names from `personal:` on,
and `--json` prints the result contract. In a notebook it is `s.tenant.use_here("personal:orders")`.

- **The copy is the tenant's own,** a new artifact with a new id, of the newest saved revision. It
  begins at revision 1, with the original's description and tags; a document has its kind, its fields
  and, for a design, its template and its ticks too. A draft that was never saved stays.
- **Its link says what it was made of:** `derived_from personal:ID`, with the revision (`toft
  artifacts related ID`). The two are apart from then on. Change, rename, archive or delete the
  original, and the copy and its results stay as they are; the copy's page in the console says that
  the original changed, and shows the change, or why it can't tell. Nothing takes that over: take another copy, or
  write it in yours.
- **What it names is the tenant's from then on.** `personal:` goes from the names that a pipeline or
  a preset has, wherever one stands (a lookup in an expression too), so a step that read
  `personal:rates` reads the tenant's `rates`. Nothing of that is copied along. A dry run and the
  call both say what the tenant doesn't have (`COPY_NAMES_MISSING`), with the command that gets each:
  a query first, say, or a profile. A lake table that a pipeline writes and never reads, or that a
  preset's rows go to, is not missing, as its first run makes it; the lake it goes in may be. A `[[link]]` in a document still
  means personal's, and so does a file it shows: `[[Columns]]` is `[[personal:Columns]]` in the copy.
  The links that personal has of the original stay there, and the report's `notes` say so.
- **A revision of personal's means nothing in the tenant,** so no copy keeps to one: a preset's
  `rev=1`, a table's `raw.orders@2` and the revision a pipeline's query had all stay behind, and the
  copy runs the tenant's newest. The dry run and the call name each one (`COPY_NOT_PINNED`, `pins` in
  the report) with how to keep to one of the tenant's own. They say nothing where the copy runs the
  same text: the original kept to personal's newest, or the tenant's own was copied from that very
  revision. What an operation can't do without (`a` and `b` of `query.diff`) the copy asks for.
- **A name the tenant has** gives no copy (`USE_NAME_TAKEN`): a terminal asks for another, and the
  hint has a free one (`orders-2`). Only the same type counts: a query and a pipeline may share a
  name, as everywhere. When personal has two things of one name, say which with `--type`. When the
  one that is there has no link that says what it was made of, the hint adds what to do if it is a
  copy that was cut short.
- **A document's template** keeps its name, as that says what it is for, so it takes no `--to`. The
  copy is what the tenant's new documents of that kind start from; those that are there stay as they
  are. A tenant with a template of its own for it is `USE_NAME_TAKEN`: go back to the built-in one
  first (`toft docs template-reset decision`), which keeps every version of yours. No template is
  promoted.
- **A second copy** is a thing of its own; the report's `earlier` and the warning `USED_BEFORE` say
  which there are, also one that was renamed or archived.
- **What is not copied this way:** a lookup has its own copy (`toft lookups copy personal:NAME`), a
  kit of the toolkit is the same in every tenant, so its presets are what you copy, and a project
  goes the other way alone (promote). A lake table's rows are copied in a notebook, with `s =
  toft.init()`: `s.dataset.write("raw.orders", value=s.personal.dataset.fetch_all(table="raw.orders"))`.
- **An archived tenant takes nothing** (`TENANT_ARCHIVED`); its dry run is refused too. From
  personal there is nothing to take (`USE_IN_TENANT`), as personal reads no tenant.
- Only you take a copy, in a terminal, a notebook or the console: a job or another module is
  `USE_IS_YOURS`.

It reads and makes a copy with the same code as promote (`written.py`, `making.py`), the other way
around and without the scan, as personal holds nothing that a tenant may not see. A new type of thing
is a new `Kind` there, and both know it.

## In run history

A tenant command stands in the run history of the tenant it names, as if that tenant's own session
had made it: `tenant.create` is its first run, and `toft --tenant acme runs list` shows when it was
archived and brought back. Personal's own (`tenant show personal`) stand in personal's. These leave
no run, as there is no history they belong to:

- `tenant list`, which is about no one tenant;
- a command that names a tenant there is none of, and a `tenant create` that was refused;
- while `TOFT_TENANT` is set, one about any other tenant. Personal can be seen from there, and
  `tenant show personal` leaves no run in it, as a session of that tenant could not either.

A run of `tenant.set_promote_words` keeps how many words were given, never one of them. A run of
`tenant.promote` keeps what was picked and how many findings of each kind there were (`toft runs list
--where open=0`), never what matched, a thing's name or a changed text. A run of `tenant.use_here`
keeps the type, the two ids and the revision, and no name: a document's title may say anything.

## Which tenant a call runs in

`toft.core.tenant.resolve_tenant(home, requested)` gives the `TenantContext` a session runs
in:

1. the tenant you name (`--tenant NAME`, `toft.init(tenant=NAME)`), `personal` included;
2. else `TOFT_TENANT`;
3. else the only employer tenant that is not archived. Personal is not counted: with `acme`
   and `personal`, toft takes `acme`; with `acme` and an archived `old`, it takes `acme` too.

With two or more active employer tenants and none named, the call is `TENANT_REQUIRED` and its
hint lists them, the archived marked. When every employer tenant is archived, the hint says
`toft tenant unarchive NAME`; naming one still opens it, to read. While `TOFT_TENANT` is set,
naming any other tenant is `TENANT_LOCKED`: a process started for one tenant stays in it.
The tenant commands hold to it too: they reach only that tenant and personal (`tenant list`
shows those two; showing, archiving or creating any other is `TENANT_LOCKED`, before it is
looked up, so not even whether it exists comes out). Unset `TOFT_TENANT` to work with the
others.

A path you give toft (a file to copy in, say) is refused with `OTHER_TENANT_PATH` when it lies
in another tenant's folder, whatever its spelling: on Windows and macOS `TENANTS\Acme` is
acme's folder too, and a link is followed to where it leads. Personal's folder is not refused
to a tenant: every tenant may read it. A personal session reaches no tenant's folder.

## A tenant whose folder is gone

A tenant that toft lists and whose folder is not under `TOFT_HOME/tenants` any more (it was moved, a sync
took it away, its disk is not there) is **missing, not empty**. Every call in it is refused with
`LEVEL_MISSING`, in a terminal, a script, a notebook and the console, and toft makes no new folder in its
place. Put the folder back where it was, or connect its disk, and all goes on. The hint says where that is, and so do
`toft tenant list`, `toft tenant show NAME` and `toft --tenant NAME doctor`, which still work.

If the folder is lost, restore a backup, in a terminal: `toft --tenant NAME backup list`, then
`toft --tenant NAME backup restore BACKUP`. That makes the folder again. Where a link to a disk that is
lost still stands, move it aside first (`TENANT_FOLDER_BLOCKED`): toft never takes your link away.

It is the same when only the `catalogs` folder in it is gone. toft makes that folder with the tenant, so
without it the tenant has lost what it knows of its files. The hint says then where that one goes. A new
tenant, whose `catalogs` folder has nothing in it yet, is not missing.

When personal is missing, the lists of your other tenants leave out what is personal's, and say so.

## Errors

| Code | When | Hint |
|---|---|---|
| `LEVEL_MISSING` | The tenant's folder, or the `catalogs` folder in it, is gone. | Where to put it back, and how to see its backups. |
| `INVALID_NAME` | The name breaks `^[a-z0-9][a-z0-9_-]{0,99}$` or is a Windows reserved name (`con`, `nul`, `com1`, ...). | The rule, and a name that would do: `Acme Retail` could be `acme-retail`. |
| `INVALID_PARAMS` | A display name over 200 characters, or with a line break or a character that does not show. | Pass a shorter one, or none. |
| `TENANT_NAME_RESERVED` | `tenant.create personal`. | Pick another name. |
| `TENANT_EXISTS` | The name is taken. | `toft tenant show NAME`, or another name. |
| `TENANT_FOLDER_BLOCKED` | A link or a file is where one of the tenant's folders goes. | Move it aside, then create the tenant again, or restore it again. |
| `TENANT_NOT_FOUND` | No tenant has that name. | The closest name and every tenant, or `toft tenant create NAME`. |
| `PERSONAL_NOT_ARCHIVABLE` | `tenant.archive personal`. | Personal is never archived. |
| `PERSONAL_HAS_ITS_COLOUR` | `tenant.set_colour personal`. | Change an employer tenant's colour. |
| `COLOUR_NOT_THERE` | `--swap-with` names a tenant that does not have the colour. | `toft tenant list` shows who has it; or leave it out. |
| `PERSONAL_HAS_NO_WORDS` | Personal's promote word list set or undone. | Set the words of the tenant you promote from. |
| `INVALID_WORD` | A word that can't be kept, or that no text would ever match. | What to do about it, by the word's place. |
| `TOO_MANY_WORDS` | More than 1,000 words. | Keep the words that give the tenant away. |
| `CHANGED_SINCE` | The settings were changed since `--base`, or since the change to undo, by its own undo too. | Read them as they are now: `toft tenant settings NAME`. |
| `SETTINGS_UNREADABLE` | A restore whose backup has settings this toft can't read. | Update toft, or restore another backup. |
| `CHANGE_NOT_FOUND` | The change to undo is over an hour old, or the settings were never changed. | Set the words as you want them now. |
| `NOT_PROMOTED` | Something that is data, archived or personal's own was named to promote. | What qualifies. |
| `PROMOTE_NOT_FOUND`, `PROMOTE_AMBIGUOUS` | Nothing you wrote has that name, or things of two types do. | What qualifies, and how to see them; the types to put before the name. |
| `PROMOTE_FINDINGS_OPEN` | A confirmed promote that found something, or a name personal can't take. Nothing is copied. | Edit the copy, or drop the thing. |
| `PROMOTE_CHANGED` | An original is not what you looked at any more (`seen`). | Look again, without `confirm`. |
| `NOTHING_TO_PROMOTE` | Every thing is left out. | Take one along again. |
| `PROMOTE_TOO_MUCH` | More than 30,000,000 characters in one call. | Promote fewer at a time. |
| `PROMOTE_FROM_TENANT` | A promote in personal. | Run it in the tenant that has the thing. |
| `PROMOTE_IS_YOURS` | A job, a runtime or another module promotes. | Do it yourself, in a terminal, a notebook or the console. |
| `USE_NAME_TAKEN` | The tenant has a thing of that type and name already. | A free name, in the command that takes it: `toft use personal:orders --to orders-2`. |
| `USE_NOT_FOUND`, `USE_AMBIGUOUS` | Personal has nothing of that name, or things of two types. | The closest name; `--type`. |
| `USE_NOT_PERSONAL` | The name has no `personal:` before it. | How to write it. |
| `USE_NOT_ACTIVE` | The original is archived, superseded or in the trash. | The command that makes it active again. |
| `USE_NOT_COPIED` | It is of a type that is not copied this way. | What to do instead, by its type. |
| `USE_UNREADABLE` | The original can't be read whole: its file was changed by hand, say. | Save it again in personal. |
| `USE_IN_TENANT` | Use here in personal. | Run it in the tenant that needs the copy. |
| `USE_IS_YOURS` | A job, a runtime or another module takes a copy. | Do it yourself, in a terminal, a notebook or the console. |
| `TENANT_ARCHIVED` | The settings of an archived tenant changed or undone, or a copy taken into one. | `toft tenant unarchive NAME`. |
| `TENANT_REQUIRED` | No tenant named, and not exactly one active employer tenant. | The tenants, `toft tenant unarchive NAME` when all are archived, or `toft tenant create NAME`. |
| `TENANT_COMMAND_IN_TENANT` | A tenant command on a tenant's Dispatcher (a session in a tenant), or another tenant's settings there. | Run it on its own, with no tenant: `toft tenant list`. |
| `TENANT_LOCKED` | A tenant other than a set `TOFT_TENANT` (and, for the tenant commands, personal). | Leave it out, or start a new process; for the tenant commands, unset `TOFT_TENANT`. |
| `OTHER_TENANT_PATH` | A path in another tenant's folder. | Open a session in that tenant. |

## Tests

```sh
uv run pytest tests/unit/tenants tests/unit/core/test_tenant.py tests/unit/core/test_paths.py
```
