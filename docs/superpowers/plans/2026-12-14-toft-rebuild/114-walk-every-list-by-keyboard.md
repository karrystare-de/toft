# 114: Walk every list by keyboard

**What to build:** From the filter of any list, Down goes into the rows; arrows walk them, Enter
opens one, and coming back returns to it.

**Blocked by:** 113 One set of keys, and F1 shows them

**Status:** ready-for-agent

**Design:** "One set of keys", "Console QoL"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 9.

## Acceptance criteria

- [ ] One shared part does it for Runs, Artifacts, Knowledge, Library, Lakes, Queries,
      Pipelines, Tools, Tasks (list and Next), Designs, Initiatives, Projects, Runtimes, Vault
      and Storage; no screen has a copy.
- [ ] Down from the filter goes to the first row, Up from the first row back to the filter;
      Home, End, Page Up and Page Down work; Enter opens, Ctrl+Enter in a tab, Alt+Enter beside.
- [ ] Back returns to the row that was opened, also when the list has changed; a row that is
      gone gives the focus to its neighbour.
- [ ] Space ticks a row where rows can be ticked. In Next, keys mark a task done, move it to
      tomorrow and give it a day, each with Undo.
- [ ] The row in focus is seen and is read out; a list that refreshes by itself keeps it.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: Only the data grid, the graph, the board, the step diagram and Ctrl+K took arrows
  on 2026-12-25. The Review queue's mockup (ticket 56) has it as `rowKey`.
