# 48: Notebooks in the console

**What to build:** Screen 25 shows the level's JupyterLab inside the console, rooted at the
level's `notebooks` scope, with a jobs sidebar beside it that lists the jobs of the open
notebook's session as they run. The owner starts or stops JupyterLab from the screen, and opens
the same notebooks in VS Code with one button.

**Blocked by:** 15 Notebooks, 46 The console, with Runs and jobs

**Status:** ready-for-agent

**Design:** "Notebooks", "Sessions", "The console", "Security", "Screens"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Opening screen 25 at a level starts that level's JupyterLab with `notebook.start` when
  none is running (one recorded run) and reuses a running one; Stop dispatches
  `notebook.stop`.
- [ ] JupyterLab is embedded in the screen. Its file browser shows only the level's
  `notebooks` scope, and its terminal is off.
- [ ] A notebook opened there runs `toft.init()` with no arguments and gets the level's
  tenant; asking for another tenant is refused (`TENANT_MISMATCH`).
- [ ] JupyterLab's own token never appears in a result, run history, a run log or on a
  screen: only the console's server hands it to the embedded JupyterLab, and JupyterLab lets
  only the console's own address embed it.
- [ ] The jobs sidebar lists the jobs of the open notebook's session as they run (operation,
  status, elapsed time), with Cancel (`runs.cancel`) and a link to the job's run and log on
  screen 28. Below them it names the level's other open sessions. Keeping it current records
  nothing.
- [ ] After a kernel restart, a running job stays in the sidebar under the session that
  resumed it, and its result still arrives.
- [ ] "Open in VS Code" dispatches `notebook.open --vscode`; without the `code` command the
  screen shows `NOT_INSTALLED` with its hint.
- [ ] Without JupyterLab installed, the screen shows `NOT_INSTALLED` with the command that
  installs the `notebook` extra. The global level has no Notebooks screen.
- [ ] Switching level shows that level's JupyterLab, never another level's, and never changes
  a running kernel's tenant.
- [ ] Matches the approved mockup (ticket 45).
- [ ] The README, the help text and the ticket's status are updated (`Status: done`, criteria
  ticked).
