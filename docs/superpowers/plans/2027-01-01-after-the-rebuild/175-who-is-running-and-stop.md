# 175: Who is running, and Stop

**What to build:** One operation that lists the jobs, workers, open results, notebooks, sessions and the console of a level, and at Global of all, and one that
ends one of them.

**Blocked by:** 174 Open results close by a clock

**Status:** ready-for-agent

**Design:** "The inside", 5; "Running" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] The sessions module keeps a row for each result that stays open, for as long as it is open. Closing it, a kill and a restart of the computer leave no row that says it lives.
- [ ] Memory and whether a process lives are asked of the system by its pid and start time, on Windows, Linux and macOS, with no new dependency; a pid that is used again is never taken for the old one.
- [ ] Stop does what the design's table says for each kind. In another process it is a wish in that row, done within 5 seconds.
- [ ] JupyterLab and a notebook's kernel are ended only by the owner's own act, which says what is lost.
- [ ] At Global: kind, level, memory, times, and no text of a query, no name of a table, profile or notebook; a test looks for markers.
- [ ] A lake query says how much it has written to disk, and that it is at its limit. A notebook says when its kernel worked last, and whether a cell runs now. The answer has the computer's memory: all, free, toft's.
- [ ] What could not be ended is told with its process number and what it waits for: a job after 5 seconds, a result of another process after 15.
- [ ] `toft running` and `toft running stop ID` in the terminal. A list of 200 takes under 300 ms.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
