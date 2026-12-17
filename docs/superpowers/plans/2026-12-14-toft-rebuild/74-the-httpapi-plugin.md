# 74: The httpapi plugin

**What to build:** The owner reads an HTTP API into Arrow with the same fetch verbs as every
other source, or downloads what an endpoint returns as a file. `httpapi.fetch_*` flattens JSON
to Arrow and asks for pages only as it needs them; with `format=` it is a shortcut that
downloads the file into the call's temp scope and reads it with `files.fetch_*`. Calls run as
jobs, with the profile's secret only in the ticket.

**Blocked by:** 19 The vault, 21 File sources and targets, 23 Worker cursors, 27 Selection, auto
install, expiry, locks and the runtime executor, 31 Lake tables, read and written in main, 35
Reading files into Arrow, 73 The lookups plugin

**Status:** ready-for-agent

**Design:** "httpapi (`toft-httpapi`)", "The same verbs for every module that connects to
something", "Shortcuts: the flows, combined", "Writing files (`FileTarget`)", "The download
verb", "Shared params and planning (no copies)"

**Port from:** debox plan Task 29; the old API module and its request templates at
`git show dc3289409f21:src/debox/modules/api/`.

## Acceptance criteria

- [ ] The `toft-httpapi` plugin has the feature `httpapi` (HTTP through the standard library,
      pyarrow for results) and the connector config `HttpConfig(timeout_s=30, retries=2,
      page_size=None)`; `connector_schema` runs in main, and `probe(profile)` (runtime, S0) is
      what `toft vault test NAME` reaches.
- [ ] `httpapi.fetch_*(profile, path, method="GET", params={}, body=None, paginate=None,
      format=None)` (runtime, S0) flattens JSON records to Arrow as the old module did, and the
      old request templates are ported: their binds fill values and are never spliced into
      the request as text.
- [ ] `fetch_many` requests pages only as the cursor needs them, and `fetch_one` requests the
      first page only; a fake transport counts the requests.
- [ ] With `format="csv"` (or `xlsx`, `parquet`, ...), the call is a shortcut: a child
      `httpapi.download` into the call's temp scope, then a child `files.fetch_*` with the
      format's options (`csv={...}`); both child runs show under the parent's run, and the temp
      scope is gone when the fetch is done.
- [ ] A template that refers to a lookup plans `ask lookups.get(name)`, and the job reads the
      value from its ticket.
- [ ] `httpapi.download(profile, path, method="GET", params={}, body=None, +FileTarget)`
      (runtime, S1): `to_name` defaults to the `Content-Disposition` name, else the URL's last
      segment; only the last segment is kept, characters Windows forbids are replaced, and an
      empty, reserved or too-long name is `INVALID_NAME`. The file moves into place through
      storage, and the report lists it with its size and SHA-256.
- [ ] `fetch_all(..., to=...)` lands the rows in a lake through a child `dataset.write`, with
      the profile's classification.
- [ ] A secret header or token never appears in a report, error, run history, log or temp
      file (a planted-secret test).
- [ ] Unit tests use a fake transport and no network.
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
