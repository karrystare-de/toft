# notebook: main's notebooks, in JupyterLab or VS Code

Main's notebooks run in main, on main's Python, in JupyterLab or in VS Code. Both work on the
same files: the tenant's `notebooks` scope (`TOFT_HOME/tenants/<tenant>/files/notebooks/`),
which this module owns and storage makes the first time it is used. JupyterLab comes with toft's
install (`uv sync --all-packages --extra all` in toft's checkout).

## JupyterLab

```sh
toft --tenant acme notebook start              # in the background, on a free port
toft --tenant acme notebook start --port 8890  # on this port (1-65535), or fail if it is taken
toft --tenant acme notebook start --wait       # in the foreground, with a browser, until Ctrl-C
toft --tenant acme notebook open q3/orders.ipynb  # the notebook in the browser, logged in
toft --tenant acme notebook list               # the running server: pid, port, URL, since when
toft --tenant acme notebook stop
```

`start` runs JupyterLab rooted at the tenant's notebooks folder, so its file browser shows
only that folder; reach other scopes through toft calls. One server runs per tenant: a second
`start` reports the running one and how to restart it (`stop`, then `start`), and one that
comes while another start goes on waits for it. `stop` ends once the server is gone. A server
that runs and gives no answer now (a busy computer, or one that wakes up) is still the running
one: `list` says `answers: no`, no other is started beside it (`NOTEBOOK_SILENT`), and `stop`
ends its process. In the background its output goes to `temp/notebook/server.log` in the tenant, which `start`
reports; Ctrl-C on `--wait` stops the server and its kernels.

**`open [NOTEBOOK]`** opens a notebook (a path in the folder, `q3/orders.ipynb`), or the
folder with none, in JupyterLab in your browser. It uses the running server, or starts one as
`start` does. The browser gets a page in the tenant's private `temp/notebook/` that logs it
in, so the token is on no command line. A notebook that is not in the folder is
`NOTEBOOK_NOT_FOUND`, with the closest names.

**In the console**, the screen Notebooks shows the same server inside its page, and starts it
when none runs (the console's README, "JupyterLab in the page").

**The URL that logs in** holds JupyterLab's token. It goes only to a terminal: `start`
prints it to stderr when stderr is one. Reports, `--json`, run history and the run's log
carry the URL without the token (`http://127.0.0.1:8888/lab`), so from a script or a pipe,
run `open`, open the URL `start` printed in the terminal, or run `start --wait`, which opens
a browser.

**What keeps it yours.** toft writes JupyterLab's config for each start in the tenant's
private `temp/notebook/` folder, and passes nothing secret on its command line:

- it listens on 127.0.0.1 only, never as root, behind a new token each start (never
  disabled), with no password, and answers no other origin;
- its terminal is off (`ServerApp.terminals_enabled=False`) and its extension manager is
  read-only: either could install packages into main and break what toft fixed. A cell's
  `!pip install` still can: `toft doctor` reports it (Drift, below);
- it reads no Jupyter config but toft's: its own Jupyter folders are in `temp/notebook/`
  (`JUPYTER_CONFIG_DIR`, `JUPYTER_DATA_DIR`, `JUPYTER_RUNTIME_DIR`, and `tmp/` for its
  temporary files, emptied as the next server starts), `JUPYTER_NO_CONFIG` is set and every
  other `JUPYTER_` variable is dropped. Your `~/.jupyter`, `%PROGRAMDATA%` or the virtual
  environment's config can't reach it, nor your own kernel specs; and the settings above
  are also pinned on its command line, which wins over any file;
- it runs the server extensions toft names, on its command line: JupyterLab, its code
  intelligence (`jupyter_lsp`) and the classic notebook's routes (`notebook_shim`). The
  terminal's (`jupyter_server_terminals`) is refused, and no other is loaded from any config;
- a link or junction in the notebooks folder that leads out of it is refused (403) for
  every read and write, and left out of the file browser, so one tenant's JupyterLab never
  reaches another's files;
- its kernels get `TOFT_HOME`, `TOFT_TENANT` and the environment `start` ran in
  (`TOFT_ENVIRONMENT`, when it has one), and the tenant's `temp/` as `TEMP`, `TMP` and
  `TMPDIR`, through the kernel spec toft writes in its data folder: main's Python with
  ipykernel, found before any other `python3` spec. What is typed in their cells stays in the
  tenant (below);
- a job goes on when its kernel is started again or shut down, and when JupyterLab is stopped.
  JupyterLab interrupts a kernel before it ends it, which would cancel the job the cell waits
  for; toft's kernel manager ends such a kernel at once instead, and the notebook's next
  `toft.init()` takes the job over. *Interrupt Kernel* still cancels it, and an open cursor
  ends with its kernel. **A restart in the job's first half second,** or as it puts its
  finished file in place, still ends it as `cancelled`, with no file: run it again.

## VS Code

```sh
toft --tenant acme notebook open --vscode
```

`open --vscode` opens the same notebooks folder in VS Code (its `code` command must be on
PATH) and reports that folder, as `start` does. It writes two files into the folder's
`.vscode/`:

- `settings.json`: main's Python as the interpreter (`python.defaultInterpreterPath`) and the
  env file below (`python.envFile`), kept with your own settings. If the file has comments
  or trailing commas, toft leaves it as it is and warns `VSCODE_SETTINGS_KEPT` with the two
  settings to add.
- `toft.env`: what JupyterLab's kernels get (`TOFT_HOME`, `TOFT_TENANT`, the environment,
  the tenant's `temp/` and the file for IPython's history), so VS Code's kernels get it too. A folder
  that an older toft opened gets that last one with the next `open --vscode`.

VS Code needs the Python and Jupyter extensions; pick main's Python as the kernel if VS Code
asks. A notebook outside these folders runs on whatever Python VS Code picks: a project's
notebooks run on the project's venv and can't reach toft.

## What you type in a cell is kept

A cell is kept in two places, with whatever was typed in it, **a password too**:

- **the notebook's file** (`.ipynb`), as soon as it is saved. A backup of the tenant has it, and it may
  be in git;
- **IPython's history,** which `%history -g` and a console's arrow keys read. IPython has one such file for all
  that you do, in your user folder. The kernels of a tenant's notebooks, in JupyterLab and VS Code, keep
  theirs in the tenant instead: `temp/ipython.sqlite`. So no other tenant's notebook reads it, no backup
  has it, and it goes with the tenant's folder. To clear it, stop the kernels and delete the file.
  A file that is damaged stops no kernel *(2026-12-30, ticket 99)*: the next one that starts puts it aside
  as `ipython-damaged-<day>.sqlite`, which you may delete, and begins a new one. While another program
  holds the file, or it is read-only, a kernel that starts then keeps its cells until it ends, and no longer. Each is said in
  the kernel's output: `server.log` of JupyterLab, or VS Code's "Jupyter" output. Your own
  IPython profile and its startup files stay in use, and what your profile says of the history counts.

To give toft a secret without a trace, run `toft vault add NAME --platform PLATFORM` in a terminal, which
asks for it and shows nothing, or let the cell ask:

```python
import getpass

s.vault.add(name="erp", platform="oracle", settings={"host": "db1"}, secret=getpass.getpass())
```

A secret that you typed in a cell already: change it where it is used, then `toft vault edit NAME
--secret -`. Until December 2026 toft left the history of its notebooks in your user folder, where it
still is: `.ipython/profile_default/history.sqlite`. A project's own notebooks run on the project's
Python, not on toft's, and keep theirs there now too. So does `%store`, which is IPython's own.

## `toft.init()` in a notebook

A notebook starts with:

```python
import toft

s = toft.init()  # the tenant comes from the kernel, or from where the notebook is kept
s.storage.list()
```

- **In JupyterLab** the kernel has `TOFT_TENANT` and the notebook's path
  (`JPY_SESSION_NAME`), in that tenant's folder, so `toft.init()` opens that tenant with no
  argument, and asking for another is `TENANT_MISMATCH`.
- **A notebook kept in a tenant's notebooks folder belongs to that tenant,** in JupyterLab
  and in VS Code: `toft.init()` takes the tenant from the folder, and naming another, or a
  `TOFT_TENANT` that names another, is `TENANT_MISMATCH`. Work for beta goes in beta's
  folder: `toft --tenant beta notebook start`.
- **The environment** is `TOFT_ENVIRONMENT`, unless you name one: `toft.init(environment=
  "prod")`, or `toft.use(environment="prod")` at any time.

The sessions README says the rest: resuming after a kernel restart, and why a kernel never
changes tenant.

## Notebooks are artifacts

Each notebook in the folder is an artifact of type `notebook`, named by its path in the folder
(`q3/orders.ipynb`), so you can tag, describe and link it (`toft artifacts find --type
notebook`). JupyterLab and VS Code make and delete the files, so the module brings its
artifacts in step at each `start`, `stop` and `open`: a new notebook is registered, one gone
is archived (because it went), one back is the same artifact again, and one you archived
stays archived. A renamed notebook is one gone and one new, but a rename that changes only
the case (`Orders.ipynb`) renames its artifact. Hidden folders (`.ipynb_checkpoints`,
`.vscode`) are left out, and so is a name toft can't serve, with a warning: a link out of the
folder (`PATH_OUTSIDE_SCOPE`), or a name storage refuses, such as one written in decomposed
Unicode (`INVALID_NAME`: rename it). A step that fails is a warning, and the next `start`,
`stop` or `open` tries again. In an archived tenant `stop` leaves the artifacts as they are. The
folder's own scope is made at its first use: when that one could not be registered, the call says so
(`ARTIFACT_MISSING`), and `toft artifacts doctor --repair` mends it.

**A notebook that toft writes** (`toft pipeline new`) is in the format JupyterLab writes itself, with
the kernel it starts, no outputs and an id for each cell, so opening and saving it changes nothing in
the file. It is registered as it is written; when that fails the notebook is made all the same, with a
warning (`ARTIFACT_MISSING`, `ARTIFACT_STALE`), and the next `start`, `stop` or `open` does it. A file
that is there is never written over (`FILE_EXISTS`). JupyterLab need not be installed for that: a
`NOT_INSTALLED` warning says that nothing here opens it yet.

## Drift

`toft doctor` runs `notebook.doctor`, which compares main's installed packages with the
repository's `uv.lock`. Each package whose version the lock does not hold, that the lock does
not hold at all (a `!pip install` from a cell), or that main needs but is missing (a `!pip
uninstall`), is a `PACKAGE_DRIFT` finding whose fix is the `uv sync` command that puts main
back as it was installed:

```text
notebook.doctor: found
  warning PACKAGE_DRIFT: pandas 2.2.3 is installed in main, and the lock does not hold it (a !pip install from a cell?)
  hint: In toft's checkout, run: uv sync --all-packages --extra all
```

A JupyterLab still running for an archived tenant is a finding too
(`NOTEBOOK_IN_ARCHIVED_TENANT`, fix: `toft --tenant acme notebook stop`). A clean install
reports nothing. VS Code's missing `code` command is a note
(`VSCODE_NOT_INSTALLED`), never counted; so is main installed from no checkout
(`NOT_A_CHECKOUT`), which has no lock to compare with.

## Operations

| Operation | Tier | What it does |
|---|---|---|
| `notebook.start` | S1 | Start JupyterLab for the tenant (`--port`, `--wait`), or report the running one. |
| `notebook.list` | S0 | The running servers: pid, port, URL without its token, folder, since when, and whether each `answers` now. |
| `notebook.reach` | S0 | How the console's server reaches the running one: its token is in the value, which no result shows and no run keeps. No command. |
| `notebook.stop` | S0 | Stop the tenant's servers, and wait until they are gone; one that gives no answer is ended by its process. Says so when none runs. |
| `notebook.open` | S1 | Open a notebook, or the folder, in JupyterLab in the browser; `--vscode`: the folder in VS Code on main's Python. |
| `notebook.write` | S1 | Write a new notebook of given cells, for a module that lays one out (`toft pipeline new`); never over one that is there. No command. |
| `notebook.trash` | S1 | Put a notebook into the trash, for the console's Undo of making one. One that is open in JupyterLab is `NOTEBOOK_OPEN`, but for `while_open`, or when no more pages have it open than `saved_in`. Hidden. |
| `notebook.doctor` | S0 | Main's packages against the lock, and servers of archived tenants; needs no tenant. |

Every one takes `--json`. Start and open are changes, so an archived tenant refuses them
(`TENANT_ARCHIVED`); `list` still shows a server started before the archive, and `stop`
stops it: stopping changes no data, so it is never refused.

## Errors

| Code | When | Fix |
|---|---|---|
| `NOT_INSTALLED` | JupyterLab, or ipykernel (VS Code's kernel), is not in main; or VS Code's `code` is not on PATH. | `uv sync --all-packages --extra all`; or install VS Code and its `code` command. |
| `NOTEBOOK_FAILED` | JupyterLab stopped while starting (a port taken with `--port`, say). | The hint has the end of its log, the token redacted. |
| `NOTEBOOK_SLOW` | JupyterLab did not answer within 120 s, or another start goes on for so long. | It may still start: `toft notebook list`. |
| `NOTEBOOK_OPEN` | `notebook.trash` was asked for a notebook that JupyterLab has open, where cells may not be saved; or JupyterLab gives no answer, so nobody can tell. | Save or close it there, or ask with `while_open`. |
| `NOTEBOOK_SILENT` | JupyterLab runs and does not answer now, so `start` and `open` start none beside it. | Wait a moment, or end it: `toft --tenant NAME notebook stop`. When toft can't tell whether that process is JupyterLab (one an older toft started), the hint names the process and the file to delete if it is another program's. |
| `NOTEBOOK_NOT_FOUND` | `open` or `trash` names a notebook that is not in the folder. | The hint has the closest names and the folder's notebooks. |
| `INVALID_PARAMS` | `start --port` outside 1-65535; `open --vscode` with a notebook. | Leave the port out for a free one; open the notebook from VS Code's explorer. |
| `EDITOR_FAILED` | VS Code's `code` command ended with an error. | Run `code .` in the folder to see why. |
| `PATH_OUTSIDE_SCOPE` | The tenant's `temp/notebook/` leads elsewhere through a link (an error); a link in the notebooks folder leads out of it (a warning: it is left out). | Remove the link itself. |
| `TENANT_MISMATCH` | A notebook in one tenant's folder asked for another (sessions README). | Leave the tenant out, or keep the notebook in the other tenant's folder. |
