# 112: Mockups: what the screen review adds

**What to build:** Clickable mockups of what the screen review adds and no approved mockup
shows, in one batch, so the owner approves all of it once.

**Blocked by:** None (can start at once)

**Status:** done

**Design:** "What the screen review settled", "One set of keys", "The console"

**Port from:** Nothing: new in toft. For 8, 16, 30, 32 to 34, 41, 44, 46 to 48, 58, 60, 62.

## Acceptance criteria

- [x] The Scratch page: the profile or the lakes, several statements, the rows, the last texts
      that ran, a wrong word marked with its line, the question before production, names offered
      as they are typed.
- [x] The sheet of keys (F1) on a list, on a document and on the Scratch page, with a letter for
      every screen (G, then the letter).
- [x] The menu as a drawer in a window of 900 px, and the header with a tenant's colour.
- [x] The trash as a list, with Restore on each entry, and the question before it is emptied.
- [x] The capture window of its own, and Quick capture with what it read shown as chips, "About:
      this run" and the daily log's line.
- [x] "New pipeline": its name, source and target, and the notebook that comes of it.
- [x] "Start here" on Today of an empty level.
- [x] The dark look on three screens that differ (a list, a document, a pipeline's diagram).
- [x] Each is shown at 1440 and at 1024 px wide, works by keyboard, holds made-up data only and
      shows no secret.
- [x] The owner has approved each, and what they picked is written into the tickets it touches.
- [x] The PR links the mockups, and this ticket's status is updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: No other mockup is changed: the approved batches stay as they are. Small additions
  to screens that are approved (a button, a line in a card) go without a mockup (owner,
  2026-12-25).
- 2026-12-25, the owner approved all nine boards as shown: https://claude.ai/artifact/1ChPGGyv4D3quVjra1woyq
  (version `1798168791-a1d0`; private to the owner). `Main` is the Scratch page (21); `Keys`,
  `Narrow`, `Colours` and `Dark` hold for every screen; then `Capture` (3), `NewPipeline` (22),
  `StartHere` (1) and `Trash` (33).
- **Approved with them,** each in the design marked *(owner, ticket 112)* and in its ticket:
  1. Scratch shows that production is open with a red band, "open until 10:12", and "Ask again
     from now on" (123).
  2. A third press on a column's head brings back the order the rows came in (122).
  3. A statement on the lakes can't be saved as a query yet; the button is grey and says why (124).
  4. Ctrl+\ folds and opens the menu (133).
  5. The browser's tab shows the tenant's letter, white on its colour (134).
  6. A colour that another tenant has is swapped with it, with Undo (134).
  7. A note that ends in a day or `!high` stays a note; Alt+T makes it a task (59, 140).
  8. The small capture window closes itself 2.5 seconds after it saved, with Undo (140).
  9. "New tenant" opens Today with "Start here"; "Three things to do first" goes (142).
- **Where the design is silent, and the boards had to choose:** in the comments of the ticket that
  builds each. The codes, operations and numbers on the boards are the designer's: the real ones win.
- **Not drawn:** JupyterLab, the graph, a diff and a printed page in the dark look; Windows' own
  contrast colours; the frame that Windows gives the small window. They are looked at when built.
