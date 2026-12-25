# 48: Notebooks in the console

**What to build:** Screen 25 shows the level's JupyterLab inside the console, rooted at the
level's `notebooks` scope, with a jobs sidebar beside it that lists the jobs of the open
notebook's session as they run. The owner starts or stops JupyterLab from the screen, and opens
the same notebooks in VS Code with one button.

**Blocked by:** 15 Notebooks, 46 The console, with Runs and jobs

**Status:** done

**Design:** "Notebooks", "Sessions", "The console", "Security", "Screens"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Opening screen 25 at a level starts that level's JupyterLab with `notebook.start` when
  none is running (one recorded run) and reuses a running one; Stop dispatches
  `notebook.stop`.
- [x] JupyterLab is embedded in the screen. Its file browser shows only the level's
  `notebooks` scope, and its terminal is off.
- [x] A notebook opened there runs `toft.init()` with no arguments and gets the level's
  tenant; asking for another tenant is refused (`TENANT_MISMATCH`).
- [x] JupyterLab's own token never appears in a result, run history, a run log or on a
  screen: only the console's server hands it to the embedded JupyterLab, and JupyterLab lets
  only the console's own address embed it.
- [x] The jobs sidebar lists the jobs of the open notebook's session as they run (operation,
  status, elapsed time), with Cancel (`runs.cancel`) and a link to the job's run and log on
  screen 28. Below them it names the level's other open sessions. Keeping it current records
  nothing.
- [x] After a kernel restart, a running job stays in the sidebar under the session that
  resumed it, and its result still arrives.
- [x] "Open in VS Code" dispatches `notebook.open --vscode`; without the `code` command the
  screen shows `NOT_INSTALLED` with its hint.
- [x] Without JupyterLab installed, the screen shows `NOT_INSTALLED` with the command that
  installs the `notebook` extra. The global level has no Notebooks screen.
- [x] Switching level shows that level's JupyterLab, never another level's, and never changes
  a running kernel's tenant.
- [x] Matches the approved mockup (ticket 45).
- [x] The README, the help text and the ticket's status are updated (`Status: done`, criteria
  ticked).

## Comments

- **Left as it is: a restart in a job's first or last moment.** A kernel that is started again in the
  first 0.1 to 0.6 s of a job, or in the 0.3 s in which a finished job's file is put in its place, ends
  that job as `cancelled`, with no file. The kernel manager looks for the job's worker, and just then
  there is none: main has not started it yet, or it has ended and main applies its result. The rules of
  tickets 30 and 48 don't cover that cheaply: they begin with a job that a worker holds. Nothing half
  done stays, and the notebook README says to run it again.
