# 45: Mockups: runs, artifacts, storage, projects, runtimes, notebooks

**What to build:** Clickable mockups of six console screens, approved by the owner before
their build tickets start: 24 Projects, 25 Notebooks, 27 Runtimes, 28 Runs and jobs,
29 Artifacts, and 33 Storage, Doctor and backups. They are throwaway. Once approved they are
the reference for the layout and content of those screens in tickets 46 to 50, and the
design's text wins where the two differ.

**Blocked by:** None (can start immediately)

**Status:** done

**Design:** "The console", "Screens", "Console QoL", "Runs (module `runs`)", "Notebooks",
"Project QoL", "The `runtimes` module (main)", "Doctor"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Every screen uses the console's shared layout and navigation from the existing mockups
  (screens 1–5, 9–13 and 16–18): the level switcher, Ctrl+K, back and forward, keyboard hints
  on buttons, and empty states that say what to do next.
- [x] 28 Runs and jobs: live and past runs in a record table with filters; a run's page with
  its params, result, child runs and the log viewer following a live log; Cancel on a running
  job and Re-run; and the open sessions (notebook, tenant, environment, jobs, expiry) with
  "Finish now".
- [x] 29 Artifacts: every artifact of the level in a record table with filters (type, kind,
  tag, level, stage, date) and saved views; the generic artifact page (name, type,
  description, tags, stage, status, links in both directions, the runs that touched it) with
  its actions and an Undo notice; personal artifacts shown read-only inside a tenant.
- [x] 33 Storage, Doctor and backups: scopes with kind, status, classification and size; a
  scope's folders and files; storage usage; Doctor's findings, each with the command that fixes
  it; and a backups area.
- [x] 24 Projects: the list (kind, stage, last lint and test results) and the project page:
  status, last lint and test results, git state, linked designs, tasks and initiative, the
  README, a read-only file tree, buttons for the project operations, and "Open in VS Code".
- [x] 25 Notebooks: JupyterLab embedded in the console with the jobs sidebar beside it, and an
  "Open in VS Code" button.
- [x] 27 Runtimes: runtimes with features, status, size, last used and expiry; a runtime's
  page (its definition, installed packages, recent runs) with Doctor and Reset; and the store's
  size.
- [x] No mockup shows a secret value: profiles and approved secrets show names only.
- [x] The owner has approved each of the six screens, after the changes they asked for.
- [x] The mockup link is recorded under a `## Comments` heading in this ticket, and the
  ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, the owner approved all six screens as published:
  https://claude.ai/artifact/44Z6m9U8xX3MLoB83yWose (version `1797927238-b50a`; private to the
  owner). One page per screen: `Main` is 28 Runs and jobs, `Artifacts` 29, `Storage` 33,
  `Projects` 24, `Notebooks` 25 and `Runtimes` 27.
- Which jobs the Notebooks screen's sidebar lists: those of the open notebook's own session, as
  the design says. The level's other open sessions are named below them, with a link to Runs and
  jobs, which lists every job. Ticket 48 says the same now.
