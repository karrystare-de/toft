# 127: Runs: change one value, find an error, search a log

**What to build:** A run is made again with one value changed, runs are found by their error,
and a log can be searched.

**Blocked by:** None (can start at once)

**Status:** done

**Design:** "Runs (module `runs`)", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 28, 37, 39.

## Acceptance criteria

- [x] "Change and run again" beside Run again always opens the form, filled in; what history
      does not keep is asked for. A tool's last runs have it too.
- [x] A failed row says its code and first sentence; the filter finds both, and takes words
      apart.
- [x] A log has a find field with next and previous over the whole file, answered by the server,
      with the line's place in it.
- [x] A refused load or a failed test of data says on the page "The rows that break it are
      below", with a link there, or how to get them after a reload; words in backticks are drawn
      as code.
- [x] Secrets stay out of what is found and shown: the texts are the ones that were kept.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `RerunRun.vue` starts at once when history kept everything; `runs/listing.py`
  looks in operation, id, artifacts and params as one phrase; `RunLog.vue` has no find. The
  hints that speak of `verdicts` and `sample_rows` are in dataset's `quality.py` and pipeline's
  `report.py`.
- 2026-12-26: Built. `dataset.write` takes rows, which only code can give, so the page of a refused
  load says to make the call again where it was made; a test of data has a button there that tests
  again and shows the rows. A log is searched by `runs.log_find` (for modules and the console; a
  terminal searches the text of `toft runs log` itself). The words of a filter are taken apart by
  `wanted_words` and `missing_words` of `toft.core.search`, which ticket 117 takes over.
