# tenants: one sealed level per employer, and personal

A **tenant** is one employer's sealed level: its work, data, credentials, documents and
tasks. Nothing of one tenant reaches another. Every operation runs in a tenant, except the
tenant commands here, which make and look after them.

**Personal** is your own level, above every tenant: what you keep from job to job. toft
keeps it like a tenant, under the reserved name `personal`. It is made with your first
tenant and is never archived. Every tenant can read it; only a personal session changes it.

## Where they live

Everything toft keeps is under `TOFT_HOME` (`.toft` in your user folder when it is not set):

```
TOFT_HOME/
  tenants.sqlite            # the tenant list: name, display name, status, created, archived,
                            #   and each tenant's settings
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

## The commands

| Operation | Tier | What it does |
|---|---|---|
| `tenant.create(name, display_name=None)` | S1 | Makes the tenant's folders and its row; on a home without personal, makes personal first. The display name is what the console calls it: at most 200 characters on one line, and none when it is empty. |
| `tenant.list` | S0 | Every tenant, personal first, with its status; marks personal and the current one. |
| `tenant.show(name)` | S0 | One tenant: status, display name, when it was created and archived, its folder. |
| `tenant.archive(name)` | S1 | Sessions opened in it from now on can read but not change it. Says how many runs still go on there, and how many jobs wait. |
| `tenant.unarchive(name)` | S1 | Makes it writable again. |
| `tenant.settings(name)` | S0 | The tenant's settings: its promote word list; and for each setting its last change (`changes`): when, how many there were (`edit`), and the run whose change can still be undone (`undo`). |
| `tenant.set_promote_words(name, words, base=None, dry_run=False)` | S1 | Replaces the promote word list. |
| `tenant.undo_settings(name, run_id)` | S1 | Takes back the last change of a setting, within an hour of it: the one that run made. |

Archiving or unarchiving a tenant that already is changes nothing; the report says
`already: True`. An archived tenant still runs its `S0` operations (reads); the Dispatcher
refuses its `S1` and `S2` ones with `TENANT_ARCHIVED`.

The current tenant in the list is the tenant toft takes when none is named (below).

The module lists the tenants' names for the CLI (`MODULE.names`): `toft tenant show` lists
them when asked in a terminal, and Tab completes them; `--tenant` completes the active ones.

The tenant commands are the only operations without a tenant context: they run on a
Dispatcher with no tenant, as the CLI's `toft tenant ...` does. A session in a tenant cannot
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

In the console all of this is **Tenants and settings** (screen 32).

## Settings: the promote word list

A tenant's **settings** are records in the tenant list, changed only through these commands. There
is no settings file. The first setting is the **promote word list**: the companies, systems, hosts
and codes that give the employer away. Promote looks for each one in what you take to personal, in
any case and inside longer words.

```sh
toft tenant set-promote-words acme "Acme Retail" ORA7 legacy-dw   # replaces the whole list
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
- **The words stay in their tenant.** Only `tenant.settings` gives them. Every other answer, each
  error, warning and run says how many there are (`word_count` in `tenant list` and `tenant show`)
  or a word's place. Personal has none, as nothing is promoted out of it
  (`PERSONAL_HAS_NO_WORDS`).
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
  `tenant.restore_settings`, for the backup module alone (`NOT_FOR_CALLER` for another).

An older toft can't open a tenant list that has settings: it says to upgrade (`CATALOG_TOO_NEW`).

## In run history

A tenant command stands in the run history of the tenant it names, as if that tenant's own session
had made it: `tenant.create` is its first run, and `toft --tenant acme runs list` shows when it was
archived and brought back. Personal's own (`tenant show personal`) stand in personal's. These leave
no run, as there is no history they belong to:

- `tenant list`, which is about no one tenant;
- a command that names a tenant there is none of, and a `tenant create` that was refused;
- while `TOFT_TENANT` is set, one about any other tenant. Personal can be seen from there, and
  `tenant show personal` leaves no run in it, as a session of that tenant could not either.

A run of `tenant.set_promote_words` keeps how many words were given, never one of them.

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

## Errors

| Code | When | Hint |
|---|---|---|
| `INVALID_NAME` | The name breaks `^[a-z0-9][a-z0-9_-]{0,99}$` or is a Windows reserved name (`con`, `nul`, `com1`, ...). | The rule, and a name that would do: `Acme Retail` could be `acme-retail`. |
| `INVALID_PARAMS` | A display name over 200 characters, or with a line break or a character that does not show. | Pass a shorter one, or none. |
| `TENANT_NAME_RESERVED` | `tenant.create personal`. | Pick another name. |
| `TENANT_EXISTS` | The name is taken. | `toft tenant show NAME`, or another name. |
| `TENANT_FOLDER_BLOCKED` | A link or a file is where one of the tenant's folders goes. | Move it aside, then create the tenant again. |
| `TENANT_NOT_FOUND` | No tenant has that name. | The closest name and every tenant, or `toft tenant create NAME`. |
| `PERSONAL_NOT_ARCHIVABLE` | `tenant.archive personal`. | Personal is never archived. |
| `PERSONAL_HAS_NO_WORDS` | Personal's promote word list set or undone. | Set the words of the tenant you promote from. |
| `INVALID_WORD` | A word that can't be kept, or that no text would ever match. | What to do about it, by the word's place. |
| `TOO_MANY_WORDS` | More than 1,000 words. | Keep the words that give the tenant away. |
| `CHANGED_SINCE` | The settings were changed since `--base`, or since the change to undo, by its own undo too. | Read them as they are now: `toft tenant settings NAME`. |
| `SETTINGS_UNREADABLE` | A restore whose backup has settings this toft can't read. | Update toft, or restore another backup. |
| `CHANGE_NOT_FOUND` | The change to undo is over an hour old, or the settings were never changed. | Set the words as you want them now. |
| `TENANT_ARCHIVED` | The settings of an archived tenant changed or undone. | `toft tenant unarchive NAME`. |
| `TENANT_REQUIRED` | No tenant named, and not exactly one active employer tenant. | The tenants, `toft tenant unarchive NAME` when all are archived, or `toft tenant create NAME`. |
| `TENANT_COMMAND_IN_TENANT` | A tenant command on a tenant's Dispatcher (a session in a tenant), or another tenant's settings there. | Run it on its own, with no tenant: `toft tenant list`. |
| `TENANT_LOCKED` | A tenant other than a set `TOFT_TENANT` (and, for the tenant commands, personal). | Leave it out, or start a new process; for the tenant commands, unset `TOFT_TENANT`. |
| `OTHER_TENANT_PATH` | A path in another tenant's folder. | Open a session in that tenant. |

## Tests

```sh
uv run pytest tests/unit/tenants tests/unit/core/test_tenant.py tests/unit/core/test_paths.py
```
