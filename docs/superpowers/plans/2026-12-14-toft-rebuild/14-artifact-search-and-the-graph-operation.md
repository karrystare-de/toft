# 14: Artifact search and the graph operation

**What to build:** The owner finds any artifact by words in its name, description or tags, best
matches first, each with a highlighted snippet, and narrows the results with filters.
`artifacts.graph` returns the nodes and links of a level, or of one artifact's neighbourhood to a
given depth, which the console's search and graph build on later. From a tenant, both include
the personal level read-only; from personal, neither ever shows a tenant.

**Blocked by:** 13 Artifacts

**Status:** ready-for-agent

**Design:** "Artifacts (module `artifacts`)", "Personal, tenant and global"

**Port from:** Nothing: new in toft (it builds on `artifacts.find` and `artifacts.related`,
ported in ticket 13).

## Acceptance criteria

- [ ] An FTS5 index over names, descriptions and tags stays in step with every `register`,
      `rename`, `describe`, `tag`, `untag` and `remove`: a test makes each change and searches
      for the old and the new words.
- [ ] `toft artifacts search TEXT` returns matches best first, each with its id, type, name,
      level and a snippet with the matched words highlighted; empty text is `INVALID_PARAMS`
      with an example.
- [ ] Filters on type, kind, tag (`oracle` also matches `oracle/performance`), level, stage and
      date (created or updated since or before) narrow the results and combine; an unknown
      type or stage is `INVALID_PARAMS` with the close name.
- [ ] Text holding FTS5 syntax (quotes, `*`, `-`, `NEAR`, a lone `"`) is searched as plain
      words and never fails with a syntax error.
- [ ] `artifacts.graph` with a filter returns a level's nodes (id, type, name, level, stage,
      status) and links (id, source, type, target, written_by); with an artifact and a depth it
      returns that artifact's neighbours in both directions up to the depth. A link to
      `run:<run_id>` keeps the run as its target, and no run becomes a node of its own type.
- [ ] From a tenant session, search and the graph include personal artifacts, marked personal
      and named `personal:<id>`, read-only; from a personal session, a test finds no tenant's
      artifact in either.
- [ ] Both operations are S0, take `--json`, and return facade results with `_repr_html_` and
      `to_arrow()`.
- [ ] The artifacts README explains search, its filters and the graph with commands that run;
      ticket 14 is `Status: done`, criteria ticked.
