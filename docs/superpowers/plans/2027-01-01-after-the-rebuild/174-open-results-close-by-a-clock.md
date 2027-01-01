# 174: Open results close by a clock

**What to build:** A clock in each process that holds open results, and the closing of sessions nobody has any more.

**Blocked by:** 151 Open results as a part of their own

**Status:** ready-for-agent

**Design:** "Running" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] An open result unused for 10 minutes *(owner)* closes with its connection, in the console, a notebook, a script and a worker. Its run ends as it does now when it is closed.
- [ ] The clock only says what is to close: nothing is closed while the main thread reads from it, and no close runs inside the garbage collector (each tried).
- [ ] The page says so a minute before, and "Keep it open" gives another 10.
- [ ] A session dropped without `close()` is closed when Python throws it away (`close_dropped`), at the latest at the end of the process, and its stderr wrapper goes with it.
- [ ] With nothing open there is no thread. Ctrl-C at any moment of the clock leaves the result open or closed, never between.
- [ ] The tests hand the time in: no test waits.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
