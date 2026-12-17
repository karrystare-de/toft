# 08: The CLI and the Python facade

**What to build:** The owner runs every operation from a terminal as `toft <module> <operation>`
and from Python through facades, both generated from each operation's typed params and both
going through a session and the Dispatcher. In a terminal the CLI asks for what is missing,
prints a short readable result (or the result contract with `--json`), prints each error's hint
and exits with a code that says what went wrong; shell completion knows every operation, flag
and known name. In a notebook, facade methods have real signatures and docstrings, and results
show as HTML tables and turn into Arrow.

**Blocked by:** 07 Sessions

**Status:** ready-for-agent

**Design:** "The CLI", "Quality of life", "Settled when it was built (Task 14)", "Settled when
it was built (Task 17a)", "Settled when it was built (Task 17b)"

**Port from:** debox foundation plan Task 7
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`), with the generic CLI
rulings of debox Tasks 14 and 17; debox `src/debox/cli/` (`main`, `render`, `complete`) and
`src/debox/api/` at 1291f13.

## Acceptance criteria

- [ ] `toft [--tenant T] [--environment E] [--json] <module> <operation> [--field value ...]`
      is generated from every registered operation's `params_cls`, and a dashed name works as
      well as the operation's own (`fetch-many`, `fetch_many`). Hidden, child-only operations
      are not offered. Each command opens one short session with no token and always closes
      it, on Ctrl-C too. `toft tenant create acme`, `list`, `show`, `archive` and `unarchive`
      work.
- [ ] Plain output is a short table or `key: value` lines, never a raw dict; `--json` prints
      the result contract. An error prints `error CODE: message` and then `hint: ...`. Exit
      codes: 0 success, 2 invalid input, 3 not found, 4 permission, 5 partial or findings,
      1 anything else.
- [ ] In a terminal, a missing required param is asked for, with the choices of a `Literal`
      listed; an optional field marked `ask` is asked for and Enter leaves it out; a secret is
      typed hidden; a field marked `confirm` is typed twice, and after three mismatches the
      command fails with `CONFIRM_MISMATCH` having done nothing. Off a terminal, a missing
      param is `INVALID_PARAMS` with a hint naming its flag.
- [ ] A tuple or list param takes a positional with one word each, a repeated flag, or one JSON
      list. A mapping param with text keys takes a repeated `--settings KEY=VALUE`, each VALUE
      read as JSON only when it reads back the same (`1521`, `true` and `[1,2]` do; `3.10`,
      `01` and `True` stay text), or one JSON object.
- [ ] An unknown flag gets the closest valid flag in its hint, and nothing typed after a flag
      is echoed (it may be a password); an unknown module or operation gets "Did you mean".
- [ ] `toft completion bash|zsh|powershell` prints a completion script. The hidden
      `toft _complete` offers modules, operations, flags, `Literal` choices and names through
      each field's `complete` type, records no run and sweeps nothing.
- [ ] A field marked `complete` accepts `@last` in the CLI and the facade, resolved through a
      hook the artifacts module fills (ticket 13); until then `@last` fails with
      `NOT_AVAILABLE` and a hint.
- [ ] `s.<module>.<operation>(...)` has a real keyword-only signature and the fields' help as
      its docstring, so Jupyter's `?` and Tab work. An operation named like a Python keyword
      gets a trailing underscore (`s.vault.import_`) while the CLI keeps `import`. A failure
      raises an error that carries the code, message and hint.
- [ ] Facade results (`Rows`, `Item`) have `_repr_html_`, which escapes HTML (a test puts
      `<script>` in a value), `to_arrow()`, and `to_pandas()` when pandas is installed (an
      error with the install hint when it is not).
- [ ] No secret field's value appears in the CLI's output, its errors or its prompts' echo: a
      test passes a marker secret through a secret field and finds it nowhere.
- [ ] `toft --help` and each operation's `--help` show every field's help; the README's CLI
      and notebook sections use commands that really run; ticket 08 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 04's review: the Dispatcher has no `operations()` yet. This ticket
  adds it: `Dispatcher.operations()` gives one record per registered operation (name, module,
  safety tier, the docstring's first line as help, `params_cls`, `needs_tenant`, `hidden`,
  `child_only`, `runs_in`, and whether the params take `dry_run`), as debox's
  `operation_info` did (`runtime/dispatcher.py`). `--help`, completion and the facade's
  signatures read it; hidden and child-only operations stay out of help and completion.
- 2026-12-17, from ticket 05's review: `tests/unit/core/test_light_main.py` imports every
  plugin's light part with the drivers refused and runs `toft --help`; the design also has
  main build completion from the plugins with no driver ("Rules every plugin follows",
  `test_plugins_import_without_drivers`). When this ticket adds completion, extend that test
  to build it too, so CI's `light main` job covers it.
- 2026-12-17, from ticket 07's review: the hint of `SESSION_ONLY` (the sessions module's
  bookkeeping operations) says to see the open sessions with `toft.sessions.list()`, the form
  that works before this ticket. When the CLI has `toft sessions list`, give that form too.
  Ticket 07's Comments list what else it leaves to this ticket.
