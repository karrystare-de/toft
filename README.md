# toft

toft is one place on your own computer for daily data work. It reads databases, files, APIs and
mail into tables, which you query with SQL, test with rules and fill with pipelines that you save.
Your documents, tasks, schedule and saved queries are kept beside that work and linked to it. Each
employer has a level of its own, a **tenant**, that no other one can see into; what is yours, and
moves with you from job to job, is in the level **personal**. You work in a notebook, in a terminal
or in the **console**, toft's web app: all three run the same operations, and toft records each run,
so you can look up later what ran and run it again.

toft has no account and needs [no administrator rights](docs/without-administrator-rights.md). All of it runs on your computer, and keeps files and SQLite databases there.

## Install

You need Git and [uv](https://docs.astral.sh/uv/) 0.13 or later, which brings Python 3.12 (an older uv:
`winget upgrade --id astral-sh.uv -e`, or `uv self update`). On Windows, in PowerShell:

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
```

Open a new window, so that it finds both, and go to the folder where toft's folder is to be:

```powershell
git clone https://github.com/karrystare-de/toft.git
cd toft
uv sync --all-packages --extra all
$env:PATH = "$PWD\.venv\Scripts;$env:PATH"
toft --version
```

The `PATH` line holds for this window, where `toft` and `python` are now this toft's. These two write it
into your PowerShell profile, for every new one:

```powershell
mkdir -Force (Split-Path $PROFILE)
Add-Content $PROFILE "`$env:PATH = '$PWD\.venv\Scripts;' + `$env:PATH"
```

PowerShell 7 loads the profile as it is. PowerShell 5.1, which comes with Windows, may say `running
scripts is disabled`: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` lets it run scripts made on
this computer, and downloaded ones only when signed.
[Tab completion](src/toft/cli/README.md#shell-completion) goes in the profile too.

- **Linux and macOS:** the same, but install uv as its page says, and type
  `source .venv/bin/activate` in place of the `PATH` line.
- **Git Bash:** `source .venv/Scripts/activate`. In its own window a program can't ask you
  anything, so where toft has to (a password, or whether to delete) type `winpty toft ...`.
- **A newer toft:** wait for the jobs that run (`toft runs list --status running`) and stop the console.
  Then `git pull` and `uv sync --all-packages --extra all`, and start the console and your kernels again.

## Start

Make a tenant for your employer. The first one brings personal with it:

```sh
toft tenant create acme --display-name "Acme Corp"
toft doctor
```

`toft doctor` looks over what toft keeps, and says with each thing it finds how to mend it. On a new
tenant it ends with exit code 5, and nothing is broken: there is no backup yet, and until
`TOFT_BACKUP_DIR` names a folder on another disk, backups go to the disk that toft itself is on.

With one tenant, every command runs in it. With more, say which: `toft --tenant acme ...`, or set
`TOFT_TENANT`.

## From a database to a table, a check and a pipeline

This example needs no server: a small SQLite file in your user folder stands for your employer's
database. Run it once, in a notebook (`toft notebook open` shows JupyterLab, and with `--vscode`
VS Code) or as a script with `python`. First the file:

```python
import sqlite3
from contextlib import closing
from pathlib import Path

shop = Path.home() / "shop.db"
rows = [(1, "EU", 120.0), (2, "US", 80.0), (3, "EU", 42.5)]
with closing(sqlite3.connect(shop)) as db, db:
    db.execute("CREATE TABLE orders (id INTEGER, region TEXT, amount REAL)")
    db.executemany("INSERT INTO orders VALUES (?, ?, ?)", rows)
```

A **lake** is a folder for tables. A **profile** says where a database is and how to log in; its
password, which this one has not, would be in your system's keyring. `to=` writes the rows to a
table of the lake:

```python
import toft

s = toft.init(tenant="acme")
s.storage.create(scope="sales", kind="lake")
s.vault.add(name="shop", platform="sqlite", settings={"path": str(shop)})
s.db.fetch_all(profile="shop", sql="SELECT id, region, amount FROM orders", to="sales.orders")
```

The first call that reads a database takes about half a minute and needs the network: it makes a
**runtime**, a Python of its own for database drivers. The next ones use it as it is.

Now query the table, and test it against a rule:

```python
totals = "SELECT region, sum(amount) AS total FROM sales.orders GROUP BY region ORDER BY region"
print(s.dataset.fetch_all(sql=totals).to_pylist())
print(s.dataset.check(table="sales.orders", rules=[{"type": "unique", "columns": ["id"]}]))
```

```text
[{'region': 'EU', 'total': 162.5}, {'region': 'US', 'total': 80.0}]
rule      type    name  level  passed  violations  sample
1:unique  unique  -     error  yes     0           []
```

A pipeline does such work in steps. A dry run runs them on the first rows and writes nothing. Save
it, and it runs by its name from anywhere:

```python
p = toft.pipeline.Pipeline("totals")
p.lake("sales.orders").group_by(["region"], {"total": "sum(amount)"})
p.write("sales.totals", mode="overwrite")
p.dry_run()
p.save()
s.close()
```

```sh
toft pipeline run totals
toft dataset fetch-all sales.totals
```

```text
region  total
EU      162.5
US      80.0
```

Look at it all in the console. `Ctrl`+`K` finds `sales.totals` or `totals` by its name, and Runs and
jobs has everything that ran:

```sh
toft console
```

It opens in your browser and answers on this computer only. `Ctrl`+`C` in the terminal stops it. Your
browser's history keeps the title and address of each page, with the names of your documents, queries
and tenants. If it syncs with an account, use a browser profile without sync for toft.

When you are done with the example, clear it away, and delete `shop.db`:

```sh
toft storage trash sales
toft artifacts set-status totals archived
toft vault archive shop
```

The lake stays in the trash for seven days, and `toft storage gc` empties it after that. `toft doctor`
then says how to remove what is left of its two tables.

## Ask toft

```sh
toft db fetch-all --help
toft runs list --failed
toft runs show @last-run
toft today
```

- **Help.** `toft` alone lists all there is. In a notebook, `s.db.fetch_all?` shows the same help.
- **An error** has a code, such as `TABLE_NOT_FOUND`, and says what to do in its line `hint:`.
- **`@last`** is the last thing you made or looked at, and `@last-run` the last run. PowerShell needs
  the quotes in `'@last'`: it reads the word without them as something of its own.
- **For a script,** `--json` prints the whole result, and the exit code says what kind of error it
  was ([the command line](src/toft/cli/README.md)).

## The map

| You want to know | Read |
|---|---|
| **Levels:** what a tenant and personal see of each other, and how something gets from one to the other | [tenants](src/toft/tenants/README.md) |
| **A session:** `toft.init()`, its environment (dev, prod), after a kernel restart | [sessions](src/toft/sessions/README.md), [results in Python](src/toft/api/README.md) |
| **Notebooks** in JupyterLab and VS Code | [notebook](src/toft/notebook/README.md) |
| **Where work runs:** in toft's own Python, or in a runtime, as what needs a driver does | [runtimes](src/toft/runtimes/README.md) |
| **Data in:** databases, files, APIs, SFTP, mail | [db](plugins/db/README.md), [files](plugins/files/README.md), [httpapi](plugins/httpapi/README.md), [transfer](plugins/transfer/README.md), [mail](plugins/mail/README.md) |
| **Tables:** lakes, versions, rules, what differs between two tables | [dataset](plugins/dataset/README.md) |
| **Queries and pipelines** that you save | [query](plugins/query/README.md), [pipeline](plugins/pipeline/README.md), [lookups](plugins/lookups/README.md) |
| **Logins** and where their secrets are | [vault](src/toft/vault/README.md) |
| **Folders, projects** and the trash | [storage](src/toft/storage/README.md) |
| **Your own code:** a project that you have goes on in toft with its history. Clone it into `tenants/acme/files/NAME`, then `toft storage create NAME --kind project` | [projects](src/toft/storage/README.md#projects) |
| **What you write and plan:** documents, designs, tasks, the schedule, the day | [docs](plugins/docs/README.md), [work](plugins/work/README.md), [schedule](plugins/schedule/README.md), [inbox](plugins/inbox/README.md), [day](plugins/day/README.md) |
| **Things in one file,** for another computer or for somebody else | [parcel](plugins/parcel/README.md) |
| **How things are linked,** and finding them | [artifacts](src/toft/artifacts/README.md) |
| **What ran,** its log, running it again | [runs](src/toft/runs/README.md) |
| **The console:** its screens, and the keys for them | [console](src/toft/console/README.md) |
| **Kits:** some 180 small scripts that run on their own, also on a server without toft. Few of them run inside toft yet: `toft toolkit list` says which | [toolkit](toolkit/README.md), [inside toft](plugins/toolkit/README.md) |
| **A word** that toft uses | [the glossary](GLOSSARY.md) |

## Where your things are

All of it is in one folder, `TOFT_HOME`, which is `.toft` in your user folder when it is not set:

```text
TOFT_HOME/
  console.json              the console's address
  tenants.sqlite            the list of tenants
  tenants/personal/         your own level, laid out like a tenant
  tenants/acme/
    catalogs/               the records of your things, a SQLite database for each part
    files/                  your lakes, projects, notebooks and folders
    temp/                   scratch, and the trash of storage
```

[What each folder is for](src/toft/tenants/README.md#where-they-live). **Secrets** are not in it: they
are in the keyring of your system.

**Backups** are not in it either: `toft backup create` copies one level to `.toft-backups` in your
user folder, or to where `TOFT_BACKUP_DIR` says. Of a backup only the secrets are encrypted, so
whoever can read its folder can read the rest. It leaves out what can be made again (runtimes, a
project's `.venv`), and the folders, files and lake tables in the trash. A document in the trash is in
it, with its text, and a restore brings it back there. [How to restore one](plugins/backup/README.md).

**The trash.** A folder, a file, a lake table or a document that you delete goes to the trash first.
A command that deletes for good shows what would go and asks; in a script, `--confirm` is the yes.

**To take toft away,** first copy out of `TOFT_HOME` what you want to keep: your documents, notebooks,
projects and tables go with it. Then:

1. If you made the shortcut for quick capture, run `toft capture --shortcut remove`.
2. Stop the console, JupyterLab and your kernels. Delete `TOFT_HOME`, the backups and toft's folder.
3. Delete the entries with `toft/` in their name from your system's keyring (Windows: Credential Manager).
4. Take toft's lines out of your PowerShell profile, and the variables that you set for it.

## What toft does not do

- **Nothing starts by itself.** There is no scheduler: you run a pipeline by hand, or your own
  scheduler runs `toft pipeline run NAME`.
- **No reminders and no notifications.** `toft today` and the console's Today show what is due.
- **No calendar sync.** Entries of the schedule are typed, or read from an `.ics` file.
- **No other users.** toft is for one person. The console answers only to the browser that it
  opened, on this computer.

## Change toft

[AGENTS.md](AGENTS.md) has the rules, for people and for coding agents, and
[docs/developing.md](docs/developing.md) says how to lint and test, and what CI runs.
[The design](docs/superpowers/specs/2026-12-13-toft-design.md) says why toft is as it is, and
[the decision records](docs/adr/) have the choices that are hard to undo. A new feature is a
[plugin](plugins/README.md).
