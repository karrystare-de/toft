# 90: Pipeline: JSON steps

**What to build:** Two steps for JSON held in a text column: `json_flatten` turns an object's
keys into columns, and `json_explode` turns an array into rows. Both run in DuckDB, in main, as
saved steps and as direct functions, and a row with broken JSON gives NULL instead of failing
the run.

**Blocked by:** 86 Pipeline: core steps and sources

**Status:** ready-for-agent

**Design:** "Step catalogue", "Expressions", "Execution"

**Port from:** debox plan Task 47.

## Acceptance criteria

- [ ] `json_flatten(column, prefix=None, depth=1)` finds the keys in the data and adds one
      column per key, named with the prefix; a nested object flattens to `depth` levels, with
      exact output in a test.
- [ ] `json_explode(column, path)` gives one row per element of the array at `path`, with
      exact output in a test.
- [ ] A row whose JSON is broken gives NULL, and the run goes on.
- [ ] Both give the same rows as saved steps and as direct functions, and a pipeline that uses
      them runs in main.
- [ ] The plugin's README shows both steps with an example, and this ticket's status in the
      plan is updated.
