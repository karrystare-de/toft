# notebook: main's notebooks, in JupyterLab or VS Code

Main's notebooks run in main, on main's Python, in JupyterLab or in VS Code. Both work on the
same files: the tenant's `notebooks` scope (`TOFT_HOME/tenants/<tenant>/files/notebooks/`),
which this module owns and storage makes the first time it is used. JupyterLab is the
`notebook` extra:

```sh
uv sync --extra main --extra notebook
```

## JupyterLab

```sh
toft --tenant acme notebook start              # in the background, on a free port
toft --tenant acme notebook start --port 8890  # on this port, or fail if it is taken
toft --tenant acme notebook start --wait       # in the foreground, with a browser, until Ctrl-C
toft --tenant acme notebook list               # the running server: pid, port, URL
toft --tenant acme notebook stop
```

`start` runs JupyterLab rooted at the tenant's notebooks folder, so its file browser shows
only that folder; reach other scopes through toft calls. One server runs per tenant: a second
`start` reports the running one and how to restart it (`stop`, then `start`). In the
background its output goes to `temp/notebook/server.log` in the tenant, which `start`
reports; Ctrl-C on `--wait` stops the server and its kernels.

**The URL that logs in** holds JupyterLab's token. It goes only to a terminal: `start`
prints it to stderr when stderr is one. Reports, `--json`, run history and the run's log
carry the URL without the token (`http://127.0.0.1:8888/lab`), so from a script or a pipe,
open the URL `start` printed in the terminal, or run `start --wait`, which opens a browser.

**What keeps it yours.** toft writes JupyterLab's config for each start in the tenant's
private `temp/notebook/` folder, and passes nothing secret on its command line:

- it listens on 127.0.0.1 only, never as root, behind a new token each start (never
  disabled);
- its terminal is off (`ServerApp.terminals_enabled=False`) and its extension manager is
  read-only: either could install packages into main and break what toft fixed. A cell's
  `!pip install` still can: `toft doctor` reports it (Drift, below);
- its kernels get `TOFT_HOME`, `TOFT_TENANT` and the environment `start` ran in
  (`TOFT_ENVIRONMENT`, when it has one), and the tenant's `temp/` as `TEMP`, `TMP` and
  `TMPDIR`.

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
  the tenant's `temp/`), so VS Code's kernels get it too.

VS Code needs the Python and Jupyter extensions; pick main's Python as the kernel if VS Code
asks. A notebook outside these folders runs on whatever Python VS Code picks: a project's
notebooks run on the project's venv and can't reach toft.

## `toft.init()` in a notebook

A notebook starts with:

```python
import toft

s = toft.init()  # the tenant comes from the kernel, or from where the notebook is kept
s.storage.list()
```

- **In JupyterLab** the kernel has `TOFT_TENANT`, so `toft.init()` opens that tenant with no
  argument, and asking for another is `TENANT_LOCKED`.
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
stays archived. A renamed notebook is one gone and one new. Hidden folders
(`.ipynb_checkpoints`, `.vscode`) are left out, and so is a link out of the folder, with a
`PATH_OUTSIDE_SCOPE` warning. A step that fails is a warning, and the next `start`, `stop` or
`open` tries again.

## Drift

`toft doctor` runs `notebook.doctor`, which compares main's installed packages with the
repository's `uv.lock`. Each package whose version the lock does not hold, or that the lock
does not hold at all (a `!pip install` from a cell), is a `PACKAGE_DRIFT` finding whose fix
is the `uv sync` command that puts main back as it was installed:

```text
notebook.doctor: found
  warning PACKAGE_DRIFT: pandas 2.2.3 is installed in main, and the lock does not hold it (a !pip install from a cell?)
  hint: In toft's checkout, run: uv sync --all-packages --all-extras
```

A clean install reports nothing. VS Code's missing `code` command is a note
(`VSCODE_NOT_INSTALLED`), never counted; so is main installed from no checkout
(`NOT_A_CHECKOUT`), which has no lock to compare with.

## Operations

| Operation | Tier | What it does |
|---|---|---|
| `notebook.start` | S1 | Start JupyterLab for the tenant (`--port`, `--wait`), or report the running one. |
| `notebook.list` | S0 | The running servers: pid, port, URL without its token, folder. |
| `notebook.stop` | S1 | Stop the tenant's servers; says so when none runs. |
| `notebook.open` | S1 | `--vscode`: open the notebooks folder in VS Code on main's Python. |
| `notebook.doctor` | S0 | Main's packages against the lock; needs no tenant. |

Every one takes `--json`. Start and stop are changes, so an archived tenant refuses them
(`TENANT_ARCHIVED`); `list` still shows a server started before the archive.

## Errors

| Code | When | Fix |
|---|---|---|
| `NOT_INSTALLED` | JupyterLab, or ipykernel (VS Code's kernel), is not in main; or VS Code's `code` is not on PATH. | `uv sync --extra main --extra notebook`; or install VS Code and its `code` command. |
| `NOTEBOOK_FAILED` | JupyterLab stopped while starting (a port taken with `--port`, say). | The hint has the end of its log, the token redacted. |
| `NOTEBOOK_SLOW` | JupyterLab did not answer within 120 s. | It may still start: `toft notebook list`. |
| `EDITOR_REQUIRED` | `open` without `--vscode`. | `toft notebook open --vscode`, or `toft notebook start`. |
| `EDITOR_FAILED` | VS Code's `code` command ended with an error. | Run `code .` in the folder to see why. |
| `PATH_OUTSIDE_SCOPE` | The tenant's `temp/notebook/` leads elsewhere through a link (an error); a link in the notebooks folder leads out of it (a warning: it is left out). | Remove the link itself. |
| `TENANT_MISMATCH` | A notebook in one tenant's folder asked for another (sessions README). | Leave the tenant out, or keep the notebook in the other tenant's folder. |
