# 20: Fetch verbs and cursors

**What to build:** A module that reads data writes one generator of Arrow record batches, and a
shared base turns it into `fetch_one`, `fetch_many` and `fetch_all`, which work like a DB-API
cursor. `fetch_many` returns a cursor that keeps its place between calls from a notebook or a
script, and it is one recorded run however many batches it serves. In a terminal, the CLI's
`fetch-many` pages through the rows. Cursors run through the inline executor here; ticket 23
serves them from the worker.

**Blocked by:** 18 Grants, stand-ins, effects and the inline executor

**Status:** ready-for-agent

**Design:** "The fetch verbs work like a DB-API cursor", "Cursors (`fetch_many`)", "Shared
params and planning (no copies)", "The Dispatcher"

**Port from:** debox plan Task 6; debox `src/debox/dispatch/fetch.py`, `src/debox/api/cursor.py`,
the CLI's `fetch-many` paging and the echo plugin's row source (`echo.rows`) at 1291f13.

## Acceptance criteria

- [ ] `FetchConfig` defaults to `max_rows=1_000_000` and `fetch_size=10_000`. A module's
  `batches(params, context)` gives it `<module>.fetch_one`, `fetch_many` and `fetch_all`: runtime
  operations at S0 that return a value, each taking `allow_classification`.
- [ ] `fetch_all` returns the whole result as a table; past `max_rows` it is PARTIAL with
  `TRUNCATED`, and the hint names `fetch_many` and `to=`.
- [ ] `fetch_one` returns the first row as a one-row table and closes the source (the echo
  source counts one open and one close); with no row it returns an empty table that keeps the
  columns.
- [ ] `cur = s.echo.fetch_many(n=25, size=10)` returns the first 10 rows (the default size is
  the module's `fetch_size`); `cur.fetch_many()`, `cur.fetch_one()` and `cur.fetch_all()` go on
  from where it stopped. Once the source runs out, fetches return an empty table with the
  columns; after `cur.close()` they raise `CURSOR_CLOSED`, and closing twice does nothing.
- [ ] A cursor is one run, recorded when it opens and finished when it closes, with `rows` and
  `batches` in its metrics; next-batch requests are not runs, and its effects are applied when
  it closes.
- [ ] A next-batch request for an id with no open cursor is `CURSOR_NOT_FOUND`; a size under 1
  is `INVALID_PARAMS` and the cursor stays open.
- [ ] A cursor dropped without `close()` (`del cur; gc.collect()`) closes its source and
  finishes its run at the session's next call, and `Session.close()` closes every open cursor.
- [ ] In a terminal, `toft <module> fetch-many --size 1000 ...` shows 1,000 rows and asks
  whether to show more; with `--json`, or outside a terminal, it returns the first batch only.
  `fetch-many` and `fetch_many` both work.
- [ ] A fetch from Python returns the table itself; a cursor works as a context manager and has
  `_repr_html_`.
- [ ] The README and help text describe the three verbs and the cursor (one thread per cursor),
  and the plan's ticket status is updated.

## Comments

- 2026-12-18, from ticket 22: main's end of a cursor on the worker's channel is already built
  and tested in `toft.dispatch.channel`: `WorkerChannel.request(BatchRequest)` sends a
  next-batch or close request, `receive()` gives each `BatchMessage` and then the result, and a
  request after the cursor's last batch is `CURSOR_DONE`. Reuse it rather than writing another.
