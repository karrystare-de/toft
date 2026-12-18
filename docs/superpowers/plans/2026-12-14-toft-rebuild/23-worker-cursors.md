# 23: Worker cursors

**What to build:** A `fetch_many` job keeps its worker open. The worker sends the first batch,
then answers each next-batch request on the same channel until the source runs out, a `close`
arrives or main goes away; then it closes the source and sends the final result with the
cursor's effects. A request carries only a size, so it can never widen what the ticket granted.

**Blocked by:** 20 Fetch verbs and cursors, 22 The worker

**Status:** ready-for-agent

**Design:** "Cursors (`fetch_many`)", "The worker: running one ticket"

**Port from:** debox plan Task 9; debox `src/debox/worker/__main__.py` and
`src/debox/dispatch/channel.py`, with `tests/unit/worker/test_worker_cursor.py`, at 1291f13.

## Acceptance criteria

- [ ] For a `fetch_many` ticket the worker sends a batch frame (`rows`, an Arrow file in the
  temp scope, `done`), keeps its stdin open, and answers each request frame with the next batch,
  read through the same buffered stream that read the ticket.
- [ ] On `close`, on the batch in which the source runs out (`done`), or when its stdin ends,
  the worker closes the source, sends the final result with the cursor's effects and child runs,
  and exits.
- [ ] A request frame with extra fields is read as a size only, and a source that asks, in a
  later batch, for a call the ticket did not grant fails the cursor with `NOT_GRANTED`; the
  effects deferred until then still come back.
- [ ] `fetch_one` and `fetch_all` tickets open no cursor: the worker closes its stdin after the
  ticket and exits after its result.
- [ ] A batch that can't be sent (over the frame limit, or its file not written) closes the
  cursor and fails the call, keeping its effects; a source that fails in a batch closes the
  cursor as FAILED with the effects deferred until then.
- [ ] A source whose own cleanup fails adds a `SOURCE_NOT_CLOSED` warning naming the error's
  type only; the rows already sent stand.
- [ ] The README describes the cursor protocol and the plan's ticket status is updated (there is
  no new help text).

## Comments

- 2026-12-18, from ticket 22: main's side of the cursor protocol is already built and tested in
  `toft.dispatch.channel`: `WorkerChannel.request` and batch frames in `receive`, and
  `CURSOR_DONE` for a request after the last batch. What is left is the worker's side: today it
  closes stdin once the ticket is read (`toft.worker.__main__.serve`), so a cursor call keeps
  it open and serves requests there.
- 2026-12-18, from ticket 22: `toft.dispatch.values.write_value_in` is there for main's side of
  a runtime call: main writes the call's input value with it into the call's temp scope and
  names the file in `Ticket.value_in`. The worker reads it (`read_value`); nothing in main calls
  it yet.
