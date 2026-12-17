# 15: Notebooks

**What to build:** The owner works in main's notebooks in JupyterLab or VS Code, on the same
notebook files kept in the tenant's `notebooks` scope. `notebook.start` runs JupyterLab for the
tenant rooted at that scope, with its terminal off and the tenant fixed for its kernels, so
`toft.init()` in a notebook needs no arguments; `notebook.open --vscode` opens the same scope
in VS Code on main's Python. `toft doctor` tells the owner when main's packages have drifted
from what toft installed, with the command that puts them back.

**Blocked by:** 07 Sessions, 10 Scopes and scoped paths

**Status:** done

**Design:** "Notebooks", "Sessions", "Storage", "Doctor"

**Port from:** debox foundation plan Task 11, the main notebook part
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/notebook/` and `src/debox/core/jupyter.py` at 1291f13. `notebook.open`, the
terminal switch, `TENANT_MISMATCH` and the drift finding are new in toft.

## Acceptance criteria

- [x] `toft notebook start` starts JupyterLab in the background for the session's tenant, its
      root the `notebooks` scope (owned by the `notebook` module and made on first use), on a
      free port or `--port`; `--wait` keeps it in the foreground until Ctrl-C. A second start
      reports the running server and how to restart it.
- [x] JupyterLab's terminal is off (`ServerApp.terminals_enabled=False`): a test reads the
      server's settings, and a request to open a terminal is refused.
- [x] Its kernels get `TOFT_HOME`, `TOFT_TENANT` and the session's environment, with `TEMP`,
      `TMP` and `TMPDIR` pointing at the tenant's `temp/`; `toft.init()` in such a kernel
      opens that tenant with no argument, and asking for another is `TENANT_MISMATCH` (the
      kernel's notebook, `JPY_SESSION_NAME`, is in that tenant's folder).
- [x] A notebook kept in a tenant's notebooks folder belongs to that tenant: `toft.init()`
      takes the tenant from there, and asking for another is `TENANT_MISMATCH`.
- [x] Without JupyterLab installed, `toft notebook start` fails with `NOT_INSTALLED` and the
      hint `uv sync --extra main --extra notebook`.
- [x] JupyterLab's access token never reaches a result, run or log: reports carry the URL
      without it, and the full URL goes only to a terminal's stderr.
- [x] `toft notebook list` shows the running servers (pid, port, URL without its token), and
      `toft notebook stop` stops them, saying so when none runs.
- [x] `toft notebook open --vscode` opens the tenant's `notebooks` scope in VS Code with main's
      Python as the kernel and the tenant set; it reports the same folder `notebook start` uses.
      Without VS Code's `code` command it fails with a hint to install it, and `toft doctor`
      notes the missing command without counting it as a failure.
- [x] `toft doctor` lists each of main's packages whose installed version differs from the
      repository's lock, or that the lock does not hold (a `!pip install` from a cell), with
      the `uv sync` command that puts main back; a clean install reports nothing.
- [x] Every notebook command takes `--json`; the notebook README explains JupyterLab, VS Code
      and `toft.init()` in a notebook; ticket 15 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 11: `toft doctor` runs every module's operation named
  `<module>.doctor` (no `ModuleSpec` field names it): S0, in main, on the CLI, every param
  with a default (`DOCTOR_INVALID` otherwise). Each drifted package is a warning
  whose hint is the `uv sync` command. The missing `code` command is a note, not a finding:
  put it in the report as `report["notes"] = [{"code": ..., "message": ..., "hint": ...}]`;
  `toft doctor` prints notes below the doctor and never counts them. Main's packages need
  no tenant, so the doctor can set `needs_tenant = False` and run with no tenant chosen. The
  contract is in `src/toft/dispatch/README.md`, "A module's doctor".
- 2026-12-18, for ticket 38: drift's package-name rule is `_canonical` in
  `src/toft/notebook/drift.py`, private, because `toft.core.packages` (ticket 38's
  `normal()`) was not merged when this landed. Whichever of 15 and 38 merges second folds
  `_canonical` into `toft.core.packages.normal()` and deletes it.
- 2026-12-18, for ticket 29 (session resume), found in ticket 15's review; test 29's last
  criterion once both tickets are merged:
  - `_owner_choice` runs before `Choice.resolve(belongs_to=)`, so 29's
    `self._open(choice.resolve(self._home), ...)` must pass `belongs_to`;
  - a resumed environment wins over `TOFT_ENVIRONMENT`;
  - `tenant_mismatch` here and 29's `token_mismatch` both raise `TENANT_MISMATCH`: fold
    them into one builder;
  - resuming tenant b's token from tenant a's notebooks folder must not hint "Leave the
    tenant out".
