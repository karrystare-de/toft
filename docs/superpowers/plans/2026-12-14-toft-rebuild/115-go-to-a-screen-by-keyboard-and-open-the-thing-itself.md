# 115: Go to a screen by keyboard, and open the thing itself

**What to build:** G and a letter goes to a screen; Ctrl+K puts a screen first when its name is
typed, and opens a query, a preset or a scope on its own page.

**Blocked by:** 113 One set of keys, and F1 shows them

**Status:** done

**Design:** "One set of keys", "What the screen review settled", "Screens"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 19, 20.

## Acceptance criteria

- [x] A screen whose name, number or other word (sql, password, log) starts with what is typed
      comes first in Ctrl+K, so "que" and Enter opens Queries.
- [x] G and a letter opens a screen outside a field, and the menu shows the letters; a G that no
      letter follows does nothing.
- [x] Ctrl+K, a link in a document, and "what it touched" on a run open a query, a preset, a
      scope, a project and a runtime on the screen that is theirs; a test holds that every type
      with a screen opens there.
- [x] A name that Ctrl+K finds in personal from a tenant opens where it can be read.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `SearchPalette.vue` adds operations before screens; `goto.ts` matches the bare
  label; `address.ts` `PAGES` lacks query, preset and scope; `RunPage.vue` links touched
  artifacts to the generic page.
- 2026-12-25, from the approved mockup (ticket 112): the letters are in the design under
  "One set of keys". The list of letters opens a third of a second after G, so who knows the letter
  never sees it. They belong in one column of `console/src/screens.ts`, from which the menu, the F1
  sheet and that list are made.
- 2026-12-26: done in PR #182. The calls (what ends the wait after G, which screens come first, where
  each type opens) are in the design under "One set of keys". A name typed without its marks, `doi soat`
  for "Đối soát", is still not found: the server looks for the artifacts, and ticket 117 brings its rule
  for that. The screens are found by `folded`, which `console/src/goto.ts` takes from one place.
