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
      passed; the profile's environment is always seen beside the box. Everywhere else asks as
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
