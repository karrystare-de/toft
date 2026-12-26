# 128: Dates as words: @today, @yesterday, @month

**What to build:** A daily run needs no date typed by hand: a variable's default or a preset's
value can be a word.

**Blocked by:** 88 Pipeline: shape and analytics, 108 The pipeline plugin takes its names from
`toft.dispatch.named`

**Status:** done

**Design:** "What the screen review settled", "Pipeline (`toft-pipeline`)", "Runs (module
`runs`)"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 38.

## Acceptance criteria

- [x] `@today`, `@yesterday`, `@today-7` (any number of days), `@month` and `@last-month` work
      as a variable's default, as a preset's value and as a value typed for a date, from the
      console, the CLI and Python.
- [x] They are worked out once, as the call is planned, by this computer's day; above Run stands
      what they are ("@yesterday is 24 Dec"), also when the page was open over midnight.
- [x] Run history keeps the day it was; a run that is made again uses that day, a preset works
      it out anew.
- [x] A word that is misspelt is refused with the ones there are; a text that starts with `@` in
      a text variable stays a text.
- [x] A `file` step's path takes `{date}` as `to_dir` and `to_name` do.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `toft_docs/daily.py` reads "yesterday" for the log alone; `core/days.py` reads a
  typed day. A preset keeps no bound value today (runs README): what it may keep is a word,
  which is no value of a row.
- 2026-12-26: built. One fact gives every day of a run: `pipeline.run`'s `today`, by default this
  computer's day as the run is called. The console sends the day that stood above Run with the
  start, and nothing starts when it is another by then. A document with a word or `{date}` has schema
  version 2. The words are for a pipeline's variables and binds: `--due` and the like refuse them and
  say where they go.
- 2026-12-26, after two reviews: the day is kept with the words before anything can refuse the run, and
  a record with a word and no day asks for it. A document of version 1 keeps its texts, read as version 2
  writes them (`@@today`, `{{date}}`). A date takes a day or a word and nothing else, which main let
  through. The console starts nothing with a day that did not stand above Run.
