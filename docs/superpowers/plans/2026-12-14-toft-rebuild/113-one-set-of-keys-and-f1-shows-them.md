# 113: One set of keys, and F1 shows them

**What to build:** One act has one key on every screen. F1, or ? outside a field, shows the keys
that work on this page now.

**Blocked by:** 48 Notebooks in the console, 50 The Projects and Runtimes screens, 63 Stages and
starting a project from a design, 97 The vault screen and copy without showing, 98 Use here:
personal items in a tenant, 112 Mockups: what the screen review adds

**Status:** ready-for-agent

**Design:** "One set of keys", "Console QoL"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 15, 16.

## Acceptance criteria

- [ ] Every screen uses the design's table; the keys it replaces are gone. Alt+X only clears
      filters, Alt+R only runs, Del is the only key that trashes, archives or deletes, F2
      renames.
- [ ] A test reads every button that registers a key and fails when one act has two keys, when a
      key of the table does something else, or when a key that deletes also does another thing.
- [ ] No key that the browser or JupyterLab keeps for itself is taken.
- [ ] F1, and ? outside a field, open a sheet of the keys that work on this page now, made from
      the same registrations, with the keys of the grid, the graph, the board and the editor,
      which no button shows.
- [ ] Archiving a profile (it deletes its secret) still asks, and the yes is on another key than
      the act.
- [ ] What each hint, notice and README says about keys is true.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `console/src/keys.ts` is where buttons register; `console/tests/everykey.test.ts`
  holds that one view gives a key one meaning.
  `D:/Proj/toft-wt/_handoff/ui-review/keys/shortcuts.md` lists every key in use on 2026-12-25.
- "Show more" had Alt+M, L, U, P and N; rename Alt+E or R; Alt+X also trashed a document and a
  scope; Alt+R also archived a tenant.
- 2026-12-25, from the approved mockup (ticket 112, board `Keys`): F1 shows only what
  works now, and a quiet line says where the other keys are. G does nothing in a field, and goes by
  the key's place, so Vietnamese typing can't change it.
- Edge keeps Alt+I for itself in a text of several lines, and the page hears no key after it. Today
  `DocumentPage.vue` has it for Versions and `RunForm.vue` for a dry run: both need another. The
  board has Versions on Alt+S, Backlinks on Alt+B and More on Alt+U; `UnkeptBox.vue` takes Alt+S and
  Alt+B and `ApartBox.vue` Alt+S on that same page, so theirs change too.
- The boards take Alt+E and Alt+F, which open menus of the browser where a page does not. It was
  tried without a window only: the owner tries them once in the real one.
- 2026-12-25, from ticket 121: a SQL box has its keys under it, and they are to stand in the sheet
  too. They are registered: `useTakenKey` (`console/src/keys.ts`) for Ctrl+/, Ctrl+] and Ctrl+[, which
  the editor takes itself, and `useKey` for F6, each with what it `does`. Enter, the brackets and Tab
  are not: they are what a person expects of an editor.
