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
  tenants.sqlite            # the tenant list: name, display name, status, created, archived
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
| `tenant.create(name, display_name=None)` | S1 | Makes the tenant's folders and its row; on a home without personal, makes personal first. |
| `tenant.list` | S0 | Every tenant, personal first, with its status; marks personal and the current one. |
| `tenant.show(name)` | S0 | One tenant: status, display name, when it was created and archived, its folder. |
| `tenant.archive(name)` | S1 | Sessions opened in it from now on can read but not change it. |
| `tenant.unarchive(name)` | S1 | Makes it writable again. |

Archiving or unarchiving a tenant that already is changes nothing; the report says
`already: True`. An archived tenant still runs its `S0` operations (reads); the Dispatcher
refuses its `S1` and `S2` ones with `TENANT_ARCHIVED`.

The current tenant in the list is the tenant toft takes when none is named (below).

The module lists the tenants' names for the CLI (`MODULE.names`): `toft tenant show` lists
them when asked in a terminal, and Tab completes them; `--tenant` completes the active ones.

The tenant commands are the only operations without a tenant context: they run on a
Dispatcher with no tenant, as the CLI's `toft tenant ...` does. A session in a tenant cannot
run them (`TENANT_COMMAND_IN_TENANT`), so it cannot see, archive or make another tenant.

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
| `INVALID_NAME` | The name breaks `^[a-z0-9][a-z0-9_-]{0,99}$` or is a Windows reserved name (`con`, `nul`, `com1`, ...). | The rule. |
| `TENANT_NAME_RESERVED` | `tenant.create personal`. | Pick another name. |
| `TENANT_EXISTS` | The name is taken. | `toft tenant show NAME`, or another name. |
| `TENANT_FOLDER_BLOCKED` | A link or a file is where one of the tenant's folders goes. | Move it aside, then create the tenant again. |
| `TENANT_NOT_FOUND` | No tenant has that name. | The closest name and every tenant, or `toft tenant create NAME`. |
| `PERSONAL_NOT_ARCHIVABLE` | `tenant.archive personal`. | Personal is never archived. |
| `TENANT_REQUIRED` | No tenant named, and not exactly one active employer tenant. | The tenants, `toft tenant unarchive NAME` when all are archived, or `toft tenant create NAME`. |
| `TENANT_COMMAND_IN_TENANT` | A tenant command on a tenant's Dispatcher (a session in a tenant). | Run it on its own, with no tenant: `toft tenant list`. |
| `TENANT_LOCKED` | A tenant other than a set `TOFT_TENANT` (and, for the tenant commands, personal). | Leave it out, or start a new process; for the tenant commands, unset `TOFT_TENANT`. |
| `OTHER_TENANT_PATH` | A path in another tenant's folder. | Open a session in that tenant. |

## Tests

```sh
uv run pytest tests/unit/tenants tests/unit/core/test_tenant.py tests/unit/core/test_paths.py
```
