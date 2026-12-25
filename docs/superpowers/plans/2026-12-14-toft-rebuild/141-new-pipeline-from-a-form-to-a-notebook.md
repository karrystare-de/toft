# 141: New pipeline, from a form to a notebook

**What to build:** A new feed starts from a notebook that is laid out, not from last month's
cells.

**Blocked by:** 48 Notebooks in the console, 88 Pipeline: shape and analytics, 112 Mockups: what
the screen review adds

**Status:** ready-for-agent

**Design:** "Pipeline (`toft-pipeline`)", "Notebooks", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 41.

## Acceptance criteria

- [ ] "New pipeline" asks for a name, a source (a saved query and a profile, or a scope and a
      file) and a target table, and offers what is there.
- [ ] It writes a notebook with `toft.init()`, the source, a place for steps, a rule on the
      data, a dry run and the save, and opens it on screen 25; it runs top to bottom as it is.
- [ ] A name that is taken, or a notebook that is there, is refused before anything is written.
- [ ] `toft pipeline new` does the same. It saves no pipeline and starts nothing.
- [ ] Matches the approved mockup (ticket 112).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: The empty Pipelines page shows two lines of code and opens Notebooks.
- 2026-12-25, from the approved mockup (ticket 112, board `NewPipeline`): the table's name follows
  the pipeline's until it is changed. A table that is there is no mistake: the field says so, and the
  notebook appends to it. A production profile is allowed, and the form says that the notebook opens a
  production session. A cell each for the session, the source, the steps, the rules and the table, the
  dry run and `p.save()`; `p.run()` is only named in the text, so "Run all" writes to no table.
