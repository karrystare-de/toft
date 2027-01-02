# 192: What the catalog of queries asks

**What to build:** One answer with all that the page Queries shows of a saved query, so that the page asks once and walking the list costs nothing.

**Blocked by:** 158 A saved query over lake tables

**Status:** done

**Design:** "Queries, as a catalog" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [x] `query.search` finds by name, tags, description and SQL, and says for each hit where it was found.
- [x] For each query: what it runs on, the last run with how it went, how often it ran in the last 30 days, its tags, pinned or not. 2,000 queries in under 200 ms.
- [x] For one query: who uses it (notebooks, pipelines, documents, presets, tasks) by kind, name and id; the last five runs with rows and time.
- [x] What was typed for its parameters last is kept for this query, never one marked secret, and never in run history; it goes with the query's trash and comes back with it.
- [x] `toft query list` and `toft query show` in a terminal have the same.
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- 2027-01-02, from ticket 158's review: a query over the lakes that is promoted alone, or taken with Use here, doesn't say which
  tables it reads, nor that the other level has none of that name. A pipeline's copy does, from `pipeline.named`. What a query reads
  is told by `toft.core.sql_text.lake_tables`, which takes a column for a table (`o.id`): that is right for who asks before a drop,
  and would be a false note here. So it needs the names that stand in a `FROM` alone, and `Query.names` in
  `src/toft/tenants/written.py`. "Who uses it" of the criteria above is the other way round, and can have the same answer.
- 2027-01-02, done here: `tables_in_a_from` reads the names in a `FROM`, and a copied query says which tables it reads and which of
  them the other level has none of.
- 2027-01-02, for ticket 171: the page asks `query.overview` once, and `query.show` of the query under the cursor when the level has
  more than 500 (`last` is 1 then). It gives what was typed to `query.remember` (`values`), whose answer says what was not kept and
  why (`not_kept`), and gets it from `query.values` for the query that it shows, which no run keeps. Both refuse who is not a page
  of the console (`CONSOLE_ONLY`); `kept_binds` says for which binds there is one. `query.forget` takes them away. The page's own join of `runs.latest` in `screens/queries.py` can go then.
- 2027-01-02, for ticket 171, what nobody can tell yet: a tenant gets null for what one of personal's queries runs on and for its
  last run, since it runs in personal alone; and a preset has no words for when it runs, as "weekdays 08:00".
