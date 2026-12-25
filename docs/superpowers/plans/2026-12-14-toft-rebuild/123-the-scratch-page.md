# 123: The Scratch page

**What to build:** One page for each level where SQL runs without a name: "how many orders
today?" is typed and run.

**Blocked by:** 112 Mockups: what the screen review adds, 120 Queries keep what was typed, 121
The SQL box: its keys, and the line that is wrong

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Screens", "Security", "query (`toft-query`)"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 30.

## Acceptance criteria

- [ ] The Scratch page is the first thing on the Queries screen: a profile, a box with several
      statements, Ctrl+Enter for the one at the cursor, the rows below.
- [ ] Its text is kept as a draft; there is one for each level.
- [ ] It only reads: anything else is refused as `READ_ONLY_SQL` with the way to the operation
      that changes data.
- [ ] A production profile asks once, then not until the page was left or 30 minutes have
      passed; the profile's environment is always seen beside the box. While it is open, a red
      band over the box says until when, with "Ask again from now on". Everywhere else asks as
      before.
- [ ] "Save as query" asks for a name and takes the statement along. The last texts that ran
      stand below, from run history.
- [ ] Each run is recorded as a query's is, its text through the secret scrubber, never a row or
      a value.
- [ ] Matches the approved mockup (ticket 112).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `db.fetch_many` runs unsaved SQL already; ticket 67 lets a saved query's edit run
  without saving. `console/screens/production.py` asks each time.
- 2026-12-25, from the approved mockup (ticket 112, board `Main`): Queries has two tabs,
  Scratch first, then Saved queries. The statement at the cursor has a blue bar, and the button
  names it: "Run statement 2". Picked words that hold two statements do not run. After a refusal the
  cursor stands behind the wrong word, which is not picked: the next Ctrl+Enter would run it alone.
- The 30 minutes count from the yes, not from the last run. Leaving the page, by the menu, a tab or
  another level, closes production and the cursor, and a line says so. A statement that changes data
  is refused before the question comes. "Save all rows" on production asks each time.
- A text from "The last texts that ran" goes to the end of the box and the profile stays; a button
  offers the one it ran on. Values stay in the page until it is left, and are kept nowhere.
- F6 goes to the rows and back; Tab leaves the box; Ctrl+] and Ctrl+[ move lines in and out.
