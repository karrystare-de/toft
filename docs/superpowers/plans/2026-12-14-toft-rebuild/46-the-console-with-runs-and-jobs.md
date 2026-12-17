# 46: The console, with Runs and jobs

**What to build:** `toft console` starts the console on `127.0.0.1` and opens it in the owner's
browser; `run.sh [TENANT]` and `run.bat [TENANT]` do the same with the current folder as
`TOFT_HOME`. Every request needs the start token and passes Host and Origin validation, and
every action is a dispatch through the session of the level the owner picked in the level
switcher. Its first screen is 28, Runs and jobs: live and past runs with their logs, Cancel on
a running job, and the open sessions with "Finish now".

**Blocked by:** 30 Jobs outlive their kernel, 45 Mockups: runs, artifacts, storage, projects,
runtimes, notebooks

**Status:** ready-for-agent

**Design:** "The console", "What it is", "Security", "Screens", "Console QoL", "Runs (module
`runs`)", "Sessions", "The CLI", "Tests"

**Port from:** Nothing: new in toft. (debox's `run.sh` and `run.bat` at 1291f13 set the home
folder and open the notebook; toft's start the console instead.)

## Acceptance criteria

- [ ] `toft console` listens on `127.0.0.1` only, on a port chosen at start, makes a new token
  at each start and opens the browser at a URL that carries it once; the browser keeps it in a
  cookie. Ctrl-C stops the console and closes its sessions. `run.sh [TENANT]` and
  `run.bat [TENANT]` set `TOFT_HOME` to the current folder and start the console with TENANT
  selected when given; they set no `TOFT_TENANT` and use main's `.venv` from `uv sync`.
- [ ] A request without the token, with a `Host` that is not the console's own address, or
  with an `Origin` of another site is refused before anything is dispatched. The token never
  appears in run history, a run log or a response body.
- [ ] The server opens one session per level (personal, each tenant) the first time that
  level is used and keeps it while the console runs. Each request names its level and runs in
  that session only, never the process's current session; requests to one session run one at
  a time, and the server keeps no tenant data between requests.
- [ ] The level switcher lists personal and every tenant, and switching changes which session
  the requests use; inside a tenant, personal artifacts show read-only.
- [ ] Everything that changes something or starts a job is a recorded run. The console's own
  reads (page loads, polling running jobs) dispatch S0 operations with recording off, so
  browsing adds nothing to `toft runs list`.
- [ ] Screen 28 lists live and past runs (operation, status, started, duration) with filters
  on operation, status and the keys run history keeps (`runs.list --where`). A run's page
  shows its sanitized params, its result, its child runs, the artifacts it touched and its log;
  a running job's log follows live.
- [ ] Cancel on a running job dispatches `runs.cancel`; the job stops and shows as
  `cancelled`, whichever session started it.
- [ ] The open sessions show each session from `sessions.list` (notebook, tenant, environment,
  jobs, expiry) with "Finish now" (`sessions.finish`). Opening a level's session finishes that
  level's expired sessions, as `toft.init()` does.
- [ ] Tests drive the server with a fake session: every action is a dispatch, and no response
  holds a planted secret. The console's server imports only each module's `cli` and `facade`
  submodules and `MODULE`, and the architecture checker covers it.
- [ ] The console's Vue app (Vue 3, TypeScript, Vite) is built to static files the server
  serves, and has its own tests. The server library and how the built files ship with the
  checkout are chosen A/B and recorded in the PR description.
- [ ] The shared layout has the navigation of every screen group, back and forward, keyboard
  hints on every button, empty states that say what to do next, and a notice with Undo after
  each change that can be undone. It matches the approved mockup (ticket 45).
- [ ] The README, `toft console --help` and the ticket's status are updated (`Status: done`,
  criteria ticked).
