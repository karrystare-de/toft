# 119: Nothing typed is lost: tasks, Ctrl+S and the console's address

**What to build:** A task's text survives a wrong key, a refusal and a crash; Ctrl+S keeps a
version without taking the cursor away; and the console has the same address after a restart.

**Blocked by:** 48 Notebooks in the console

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Security", "The editor"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 1, 5, 10.

## Acceptance criteria

- [ ] A task's description and an initiative's text are drafts on the server two seconds after a
      letter; Esc, leaving, a reload and a killed console lose nothing, and "Discard" has Undo.
- [ ] A refused day in a new task shows at its field, with the title and the text still there.
- [ ] Ctrl+S in a document, a daily log and a design keeps a version at once, the cursor stays
      where it was, and the notice offers "Name it". With nothing new it says so. The button
      still asks for a name.
- [ ] The console takes the port it had before; when it is busy it takes another, says so in the
      terminal and on the page, and tries the first one again at the next start. Two consoles at
      once each have one.
- [ ] Tabs that were open before a restart go on once the fresh link was opened, and send what
      they still hold. Until then the save line says that the console does not answer.
- [ ] The one-time link, the token, and the Host and Origin validation are as before, with their
      tests unchanged.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `TextForm.vue` keeps its draft in itself; `TasksPage.vue` gives `CallBox` neither
  `stays` nor `keeps`; `lakes/NoteBox.vue` shows how a draft is kept. `server.py` binds port 0;
  ticket 48 adds a listener for each level's JupyterLab.
- `SaveVersion.vue` opens a name field on Ctrl+S and gives the focus to its button.
