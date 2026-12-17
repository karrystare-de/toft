# 14: Artifact search and the graph operation

**What to build:** The owner finds any artifact by words in its name, description or tags, best
matches first, each with a highlighted snippet, and narrows the results with filters.
`artifacts.graph` returns the nodes and links of a level, or of one artifact's neighbourhood to a
given depth, which the console's search and graph build on later. From a tenant, both include
the personal level read-only; from personal, neither ever shows a tenant.

**Blocked by:** 13 Artifacts

**Status:** done

**Design:** "Artifacts (module `artifacts`)", "Personal, tenant and global"

**Port from:** Nothing: new in toft (it builds on `artifacts.find` and `artifacts.related`,
ported in ticket 13).

## Acceptance criteria

- [x] An FTS5 index over names, descriptions and tags stays in step with every `register`,
      `rename`, `describe`, `tag`, `untag` and `remove`: a test makes each change and searches
      for the old and the new words.
- [x] `toft artifacts search TEXT` returns matches best first, each with its id, type, name,
      level and a snippet with the matched words highlighted; empty text is `INVALID_PARAMS`
      with an example.
- [x] Filters on type, kind, tag (`oracle` also matches `oracle/performance`), level, stage and
      date (created or updated since or before) narrow the results and combine; an unknown
      type or stage is `INVALID_PARAMS` with the close name.
- [x] Text holding FTS5 syntax (quotes, `*`, `-`, `NEAR`, a lone `"`) is searched as plain
      words and never fails with a syntax error.
- [x] `artifacts.graph` with a filter returns a level's nodes (id, type, name, level, stage,
      status) and links (id, source, type, target, written_by); with an artifact and a depth it
      returns that artifact's neighbours in both directions up to the depth. A link to
      `run:<run_id>` keeps the run as its target, and no run becomes a node of its own type.
- [x] From a tenant session, search and the graph include personal artifacts, marked personal
      and named `personal:<id>`, read-only; from a personal session, a test finds no tenant's
      artifact in either.
- [x] Both operations are S0, take `--json`, and return facade results with `_repr_html_` and
      `to_arrow()`.
- [x] The artifacts README explains search, its filters and the graph with commands that run;
      ticket 14 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 14, the calls made while building it:
  - **Kind.** The catalog had no kind, so migration 2 adds a nullable `kind` column that a
    module sets when it registers an artifact (`register(kind=...)`), and `--kind` filters on
    it in any case. Nothing sets it yet; nothing changes it after registering either: the
    ticket that first needs that (51, documents: a note given another kind) adds an
    owner-only `artifacts.set_kind`, as `set_classification` is. Storage could set a
    project's kind when tickets 24 and 38 leave storage.
  - **The index** is a contentful FTS5 table (`unicode61 remove_diacritics 2`) under each
    artifact's rowid, written by triggers in the same statement as the row, so no crash can
    fall between the two. An external-content table over a view was tried first, but FTS5
    may not run `json_each` (which turns the stored JSON tags into text) when it reads the
    content, so the table keeps its own copy. Migration 2 builds it from the rows of a
    catalog ticket 13 made. `name_key` is indexed too, so `STRASSE` finds an artifact named
    `Straße`; in a description or a tag, unicode61 folds case letter by letter, so there it
    does not (the README says so). The index is keyed by the row's rowid, which only a VACUUM
    could renumber: `artifacts.doctor` lists `SEARCH_INDEX_STALE` when the index holds other
    text than the rows, and `--repair` writes it again. A personal catalog still at version 1
    is read-only from a tenant, so it can't be migrated there: a tenant's search and graph
    leave personal out with the warning `CATALOG_OUTDATED` (its hint says to open a personal
    session); `get personal:...` and the other reads that name personal still stop with it.
  - **Search** shows every status (the result says which) and has no status filter; the
    ticket's filters are type, kind, tags, level (`tenant` or `personal`), stage, and
    `--since`/`--before` (an age or an ISO time, as `runs list --since` takes; that parsing
    moved to `toft.core.ages.parse_moment`) on `--date updated|created`. A snippet is the
    part of the description, else the tags, else the name holding the match, on one line,
    each matched word between `**`, cut with `…`. `--limit` defaults to 20. From a tenant the
    two levels' matches are merged by bm25 rank, each ranked within its own index, so the
    order across them is close, not exact.
  - **The graph** draws every status too. With an artifact, the filters narrow the
    neighbours shown, never the one asked for, and the walk goes through artifacts the
    filters leave out; the links between the outermost neighbours are drawn too. A link whose target artifact is gone is left out (doctor lists it);
    a link to a run is kept with `run:<id>` as its target. A personal link read from a tenant
    has `personal:` before its id, as its ends do. `--limit` (500 nodes) cuts with the warning
    `GRAPH_CUT`. There is no link-type filter: the console (ticket 54) can filter the links
    it is given.
  - **Core.** An optional `Literal` (`Stage | None`) now names the closest choice when a
    value is off the list (it listed nothing before), so `find --stage desgined` gains the
    hint too. `parse_moment` gives UTC and refuses a time with no UTC time (year 1 east of
    UTC), which `runs list --since` crashed on with an explicit offset.
  - **The facade.** An `Item`'s value that is a list of records (the graph's `nodes` and
    `links`) shows in a notebook as a table of its own (changed after review: see below).
- 2026-12-18, from ticket 14's review, the calls made fixing it:
  - **An outdated personal catalog** is left out of every read from a tenant with one
    `CATALOG_OUTDATED` warning, whose hint is the command that upgrades it
    (`toft --tenant personal artifacts doctor`); a reference that names personal
    (`personal:...`) still stops with that error. In the doctor it is a finding, which
    `--repair` reports as failed, since only a personal session can upgrade it.
  - **A damaged index** (FTS5's `integrity-check`, a missing table or trigger, or rows out of
    step) is one code, `SEARCH_INDEX_STALE`, whose hint is `toft artifacts doctor --repair`;
    personal's, read from a tenant, is a warning and its matches are left out.
  - **Names match casefolded both ways**: each word is also tried casefolded, on the
    `name_key` column only, so descriptions and tags keep unicode61's letter-by-letter
    folding (the README says what matches what, and the CJK and emoji limits).
  - **Declared tables.** A handler declares its report's tables and their column types
    (`Handler.tables`, on `OperationInfo`); a facade gives each as `Rows` whose `to_arrow()`
    is typed even with no row. An item holding tables refuses its own `to_arrow()` and
    `to_pandas()` with `RESULT_HAS_TABLES`, naming `.nodes.to_arrow()`. Only declared tables
    nest in an item's HTML. Graph and search declare theirs, every column text.
  - **Personal ids from a tenant.** A personal link is `personal:<link_id>`, and `unlink`
    of one is `PERSONAL_READ_ONLY`; a personal link to a run keeps `personal:run:<id>`, which
    `related` shows as `run`, `unread`. `--level tenant` in a personal session is
    `INVALID_PARAMS` (search and graph).
  - **A leading `-`** goes after `--` on the command line (`search -- -draft`), as the
    `text` help says, rather than a parser change for one operation.
  - **The tags filter** is unrecorded in `find` too, since `find` and the filters share it.
