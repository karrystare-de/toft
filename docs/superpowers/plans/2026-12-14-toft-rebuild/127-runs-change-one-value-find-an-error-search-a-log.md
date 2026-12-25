# 127: Runs: change one value, find an error, search a log

**What to build:** A run is made again with one value changed, runs are found by their error,
and a log can be searched.

**Blocked by:** None (can start at once)

**Status:** ready-for-agent

**Design:** "Runs (module `runs`)", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 28, 37, 39.

## Acceptance criteria

- [ ] "Change and run again" beside Run again always opens the form, filled in; what history
      does not keep is asked for. A tool's last runs have it too.
- [ ] A failed row says its code and first sentence; the filter finds both, and takes words
      apart.
- [ ] A log has a find field with next and previous over the whole file, answered by the server,
      with the line's place in it.
- [ ] A refused load or a failed test of data says on the page "The rows that break it are
      below", with a link there, or how to get them after a reload; words in backticks are drawn
      as code.
- [ ] Secrets stay out of what is found and shown: the texts are the ones that were kept.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `RerunRun.vue` starts at once when history kept everything; `runs/listing.py`
  looks in operation, id, artifacts and params as one phrase; `RunLog.vue` has no find. The
  hints that speak of `verdicts` and `sample_rows` are in dataset's `quality.py` and pipeline's
  `report.py`.
