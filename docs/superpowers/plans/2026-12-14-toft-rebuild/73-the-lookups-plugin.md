# 73: The lookups plugin

**What to build:** The owner keeps small named reference values (code tables, mappings, shared
defaults) in the `toft-lookups` plugin and reads them from the CLI and notebooks. Everything
runs in main, and a runtime operation's plan reads a value with `ask lookups.get(name)`, so a
value reaches a job only through its ticket.

**Blocked by:** 23 Worker cursors, 27 Selection, auto install, expiry, locks and the runtime
executor

**Status:** done

**Design:** "lookups (`toft-lookups`)", "The plugins at a glance", "Planning a call: features
and the ticket", "Catalogs"

**Port from:** debox plan Task 28; the old lookups at
`git show dc3289409f21:src/debox/registry/lookups.py` and its operations in
`registry/handlers.py` there.

## Acceptance criteria

- [x] The `toft-lookups` plugin keeps `LookupCatalog`, runs every handler in main and starts no
      runtime; its light part imports with only `toft` installed, and it is in the `main`
      extra and `FIRST_PARTY`.
- [x] `lookups.set` (S1) keeps a JSON value under a name: a value that is not JSON (NaN
      included) or is over 1 MiB is `INVALID_VALUE`, a value holding a key that names a secret
      is `SECRET_IN_SETTINGS` (naming the key, never the value), and a bad name is refused with
      the name rule in the hint.
- [x] `lookups.get(name)` (S0) returns the value; an unknown name is refused with close names.
- [x] `lookups.list` (with `--json` and `to_arrow()`) and `lookups.search` (full text) find
      lookups, and `lookups.remove` (S1) deletes one.
- [x] A runtime operation that plans `ask lookups.get(name)` gets the value in its ticket, and
      the inline executor's stand-in answers it from there, never from the catalog.
- [x] `set` and `remove` are refused on an archived tenant with `TENANT_ARCHIVED`; from a
      tenant session, personal's lookups read with the `personal:` prefix, and changing one is
      `PERSONAL_READ_ONLY`.
- [x] The old lookups tests are ported to toft's names; names complete in the shell, and a
      missing name is asked for in a terminal.
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, settled in review: a value of no JSON type as the whole value (a date, a set,
  bytes) is `INVALID_PARAMS`, not `INVALID_VALUE`. It comes from the Dispatcher's own check
  of `data`'s declared type, which refuses it before the handler (a params field is never
  `Any`), and the hint names the JSON types. Inside a list or a mapping, and a mapping key
  that is no text at any level, it is `INVALID_VALUE`. A value nested deeper than core's
  `MAX_NESTING` (100) is core's `INVALID_PARAMS` too, JSON text given with `--json-value`
  included.
- 2026-12-22, the owner's answer: Copy to use covers lookups. A tenant's plan or run that
  asks for `personal:NAME` is `PERSONAL_NOT_COPIED`; `toft lookups copy personal:NAME`
  takes a copy, `derived_from` it.
