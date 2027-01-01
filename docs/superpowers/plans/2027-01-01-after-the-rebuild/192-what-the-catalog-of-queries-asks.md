# 192: What the catalog of queries asks

**What to build:** One answer with all that the page Queries shows of a saved query, so that the page asks once and walking the list costs nothing.

**Blocked by:** 158 A saved query over lake tables

**Status:** ready-for-agent

**Design:** "Queries, as a catalog" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `query.search` finds by name, tags, description and SQL, and says for each hit where it was found.
- [ ] For each query: what it runs on, the last run with how it went, how often it ran in the last 30 days, its tags, pinned or not. 2,000 queries in under 200 ms.
- [ ] For one query: who uses it (notebooks, pipelines, documents, presets, tasks) by kind, name and id; the last five runs with rows and time.
- [ ] What was typed for its parameters last is kept for this query, never one marked secret, and never in run history; it goes with the query's trash and comes back with it.
- [ ] `toft query list` and `toft query show` in a terminal have the same.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
