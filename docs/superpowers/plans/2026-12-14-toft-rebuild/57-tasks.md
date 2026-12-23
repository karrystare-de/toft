# 57: Tasks

**What to build:** The owner tracks their work as tasks in toft. The `work` plugin keeps each
task with a title, a status, a due date, a priority, a repeat rule, one level of subtasks,
links, a level and a description; what to do today is just the tasks due today. Tasks are
made and changed from the CLI and from the Tasks screen (screen 6): a board, a list and a
task page.

**Blocked by:** 13 Artifacts, 46 The console, with Runs and jobs, 56 Mockups: tasks, schedule,
initiatives, templates, review queue

**Status:** ready-for-agent

**Design:** "Tasks and initiatives (`work` plugin)", "Artifacts (module `artifacts`)", "The
plugins at a glance", "What runs where", "Personal, tenant and global", "Screens", "Console
QoL"

**Port from:** Nothing: new in toft. The plugin's shape follows debox `plugins/README.md` and
`plugins/files/` at 1291f13.

## Acceptance criteria

- [ ] The `toft-work` plugin exists: its `MODULE` keeps `WorkCatalog` and registers the `task`
      artifact type, every handler runs in main, its light part imports with only `toft`
      installed, and it is in the `main` extra and `FIRST_PARTY`.
- [ ] Creating a task needs only a title: it starts `open`, with no due date, as a `task`
      artifact owned by `work`. There is one kind of task: what to do today is the tasks due
      today.
- [ ] A task's status is one of `open`, `in_progress`, `waiting`, `done` and `dropped`; any
      other value is refused with a hint naming the closest. A repeat rule is validated when
      it is saved, and an invalid one is refused with a hint.
- [ ] A task can have subtasks one level deep; making a subtask of a subtask is refused with a
      hint.
- [ ] A task can be linked to any artifact or run with the fixed link types, and the task page
      shows its links both ways.
- [ ] Tasks can be listed by status, due date (overdue, today, a range) and priority, with
      `--json`; a missing title is asked for in a terminal, and `@last` names the last task.
- [ ] Changing the status of several tasks at once takes `dry_run=True`, which lists the tasks
      it would change and changes nothing.
- [ ] From a tenant session, personal's tasks can be read and changing one is refused with
      `PERSONAL_READ_ONLY`; on an archived tenant every change is refused with
      `TENANT_ARCHIVED`.
- [ ] Screen 6: the board has a column per status, and moving a card changes the task's status
      as a recorded dispatch with an Undo notice; the list and the task page work through
      dispatches, and loading them records no run.
- [ ] Matches the approved mockup (ticket 56).
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 56 (the owner approved screen 6): a task set to `waiting` is asked what
  it waits for, and keeps it as a line of its own (a column, shown on the board, the list and the
  task page; optional from the CLI). A card is moved by keyboard with Space, the arrows and Space.
  The page starts with what is late or due today, beside what waits on others.
