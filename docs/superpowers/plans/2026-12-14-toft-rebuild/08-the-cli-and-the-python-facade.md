# 08: The CLI and the Python facade

**What to build:** The owner runs every operation from a terminal as `toft <module> <operation>`
and from Python through facades, both generated from each operation's typed params and both
going through a session and the Dispatcher. In a terminal the CLI asks for what is missing,
prints a short readable result (or the result contract with `--json`), prints each error's hint
and exits with a code that says what went wrong; shell completion knows every operation, flag
and known name. In a notebook, facade methods have real signatures and docstrings, and results
show as HTML tables and turn into Arrow.

**Blocked by:** 07 Sessions

**Status:** done

**Design:** "The CLI", "Quality of life", "Settled when it was built (Task 14)", "Settled when
it was built (Task 17a)", "Settled when it was built (Task 17b)"

**Port from:** debox foundation plan Task 7
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`), with the generic CLI
rulings of debox Tasks 14 and 17; debox `src/debox/cli/` (`main`, `render`, `complete`) and
`src/debox/api/` at 1291f13.

## Acceptance criteria

- [x] `toft [--tenant T] [--environment E] [--json] <module> <operation> [--field value ...]`
      is generated from every registered operation's `params_cls`, and a dashed name works as
      well as the operation's own (`fetch-many`, `fetch_many`). Hidden, child-only operations
      are not offered. Each command opens one short session with no token and always closes
      it, on Ctrl-C too. `toft tenant create acme`, `list`, `show`, `archive` and `unarchive`
      work.
- [x] Plain output is a short table or `key: value` lines, never a raw dict; `--json` prints
      the result contract. An error prints `error CODE: message` and then `hint: ...`. Exit
      codes: 0 success, 2 invalid input, 3 not found, 4 permission, 5 partial or findings,
      1 anything else.
- [x] In a terminal, a missing required param is asked for, with the choices of a `Literal`
      listed; an optional field marked `ask` is asked for and Enter leaves it out; a secret is
      typed hidden; a field marked `confirm` is typed twice, and after three mismatches the
      command fails with `CONFIRM_MISMATCH` having done nothing. Off a terminal, a missing
      param is `INVALID_PARAMS` with a hint naming its flag.
- [x] A tuple or list param takes a positional with one word each, a repeated flag, or one JSON
      list. A mapping param with text keys takes a repeated `--settings KEY=VALUE`, each VALUE
      read as JSON only when it reads back the same (`1521`, `true` and `[1,2]` do; `3.10`,
      `01` and `True` stay text), or one JSON object.
- [x] An unknown flag gets the closest valid flag in its hint, and nothing typed after a flag
      is echoed (it may be a password); an unknown module or operation gets "Did you mean".
- [x] `toft completion bash|zsh|powershell` prints a completion script. The hidden
      `toft _complete` offers modules, operations, flags, `Literal` choices and names through
      each field's `complete` type, records no run and sweeps nothing.
- [x] A field marked `complete` accepts `@last` in the CLI and the facade, resolved through a
      hook the artifacts module fills (ticket 13); until then `@last` fails with
      `NOT_AVAILABLE` and a hint.
- [x] `s.<module>.<operation>(...)` has a real keyword-only signature and the fields' help as
      its docstring, so Jupyter's `?` and Tab work. An operation named like a Python keyword
      gets a trailing underscore (`s.vault.import_`) while the CLI keeps `import`. A failure
      raises an error that carries the code, message and hint.
- [x] Facade results (`Rows`, `Item`) have `_repr_html_`, which escapes HTML (a test puts
      `<script>` in a value), `to_arrow()`, and `to_pandas()` when pandas is installed (an
      error with the install hint when it is not).
- [x] No secret field's value appears in the CLI's output, its errors or its prompts' echo: a
      test passes a marker secret through a secret field and finds it nowhere.
- [x] `toft --help` and each operation's `--help` show every field's help; the README's CLI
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
- 2026-12-17, calls made while building:
  - `Dispatcher.operations()` gives `OperationInfo` (`toft.dispatch`, `handler.py`) with the
    fields ticket 04's comment names; the cursor, preview and value fields wait for the
    tickets that add them. CLI words become values in `toft.core.params` (`cli_value`,
    `cli_mismatch`, `list_type`, `pairs_type`), next to `parse`.
  - A new root, `toft.api`, holds `Facade`, `Item`, `Rows` and `OperationError`; it replaces
    ticket 07's minimal facade. Facade methods and `s.run()` return `Item` or `Rows` (each
    keeps the `ExecutionResult` as `.result`) and turn the call's warnings into Python
    warnings at the caller's line; `s.dispatch()` still returns the `ExecutionResult`. The
    tenant group has no facade: `s.tenant` and `toft.tenant` say to run it in a terminal.
  - `Session(record=False)` records nothing of itself (no token): a CLI command's.
    `runs=False` also records no run: completion's. `toft.session.TenantCommands` runs the
    tenant commands on a Dispatcher with no tenant.
  - `@last`: `ModuleSpec.shortcuts` maps a word to a `Shortcut(types, find)` (a word toft
    lacks is `SHORTCUT_UNKNOWN`, a second module filling one `SHORTCUT_EXISTS`); a word with
    none, or a field type it does not name, is `NOT_AVAILABLE` (NOT_FOUND, exit 3), and Tab
    offers a word only where it is filled. Ticket 13 fills `@last`, ticket 09 `@last-run`.
  - Names for Tab and the prompts: `ModuleSpec.names` maps a `complete` type to
    `NameSource(operation, key, field, where)`, the operation that lists them (a second module
    listing one type is `NAME_SOURCE_EXISTS`). The tenants module lists `tenant` and
    `active-tenant` (`--tenant`).
  - `toft` alone prints its help and exits 0 (ticket 01's test); `--json` with no command is
    `INVALID_ARGS`. `TENANT_FLAG_IGNORED` (debox's code) covers `--environment` too. A
    character the output's code page lacks is printed as an escape, not a crash.
  - `toft.use()` keeps no way back to no environment: `toft.init()` opens a fresh session
    in the same tenant with none, and `environment=""` would break the name rule ticket 07
    tests. The vault's ticket may revisit it if untagged profiles need it mid-kernel.
  - Not ported, each left to the ticket that brings its feature: `toft doctor`, debox's
    `_tenant` (run scripts), `params_of` nesting, `-- ARGS`, the `DIR/NAME` split, cursors,
    `value_required`, previews, `ASK_AFTER`, `RENAMED_FLAGS` and `moved_hint`.
- 2026-12-17, for later tickets:
  - 09: in a tenant's command, the name list a prompt shows (a vault command asking which
    profile) is a run of the command's session; mark list operations unrecorded if that
    is noise. Completion's lists record no run. The runs module fills `@last-run` with its
    own `ModuleSpec(shortcuts={"@last-run": Shortcut({"run"}, find)})`.
  - 11: completion's session (`runs=False`) must not sweep temp scopes.
  - 13: the artifacts module fills `@last` with `ModuleSpec(shortcuts={"@last":
    Shortcut(types, find)})`, `find(dispatch, complete)` dispatching at the call's own
    level; nothing in `toft.session` needs to change.
  - 19: `NameSource` runs its operation with no params; profile names will need some (a
    note on ticket 19 says so).
- 2026-12-17, fixes from the standards and spec reviews:
  - Windows: a secret piped to `-` is read as UTF-8 from `stdin.buffer` (a BOM dropped; other
    bytes are `STDIN_NOT_UTF8`, never shown) instead of the cp1252 text layer; a terminal is
    a console (`GetConsoleMode`), so `< NUL` asks nothing and never hangs in getpass;
    completion and `toft completion` write `\n` line ends, and the bash round trip runs on
    Windows with Git's bash (tested through the real CLI). Prompts read only a console,
    whose input is already Unicode, so no other stdin read needed the change.
  - Call: with `TOFT_TENANT` set, the tenant commands reach only its tenant and personal:
    `tenant list` shows those two, and showing, archiving or creating another is
    `TENANT_LOCKED` (checked before the lookup, so no name leaks), hinting to unset it.
    Naming the locked tenant itself still works (`create` included).
  - Flags are never abbreviated (`allow_abbrev=False` on every parser); `--json` is read
    from the parsed flags (or, on an error before parsing ends, by a parser of the global
    flags alone), never from a raw word. A hint suggests only a flag valid where it was
    typed; `--version` after a command says it goes right after `toft`.
  - `--json` names flags in params errors as plain output does; Ctrl-C and SIGTERM print
    the result contract of the stopped run with `--json` (its run id, which the Dispatcher
    now attaches to the exception: `cancelled_run`), `INTERRUPTED`. Call: SIGTERM exits 143
    (128 + 15), documented beside 130, as the design maps neither.
  - Usage shows a required positional bare (`TEXT`) and `--help` marks it `(required)`; the
    tenant commands' help and completion leave `--tenant` and `--environment` out (still
    accepted, to warn `TENANT_FLAG_IGNORED`).
  - Completion catches only what it expects (`HandlerError`); any other error is one line
    on stderr naming its type, file and line (never its message), exit 1.
  - Names and homes: `check_cli` is `cli_mismatch`, `checked` is `raise_or_warn`, `Names` is
    `NameSource`; shortcuts are `ModuleSpec.shortcuts`; the global flags are one table
    (`cli/flags.py`) and `"completion"` one constant; one `command_groups` serves the CLI,
    completion and the facades; one `operation_flags` serves hints and completion;
    `render.plain` reuses `is_table`; `with_names` moved beside `did_you_mean`;
    `api.facades()` is gone and `operation_info` is the Dispatcher's own; `NameFinder`
    takes explicit lazy runners; a session's groups travel as `SessionGroups`; `Call` is a
    Protocol; `Parser.error` is `NoReturn`; the prompts moved to `cli/prompts.py`.
  - Docs: the pandas hint no longer says "environment"; the CLI README's escape example
    shows `\u2603`; the root README activates main's `.venv` before
    `eval "$(toft completion bash)"` (checked in Git Bash), as the script calls `toft` by
    name. The Dispatcher's "registry" comments say "registering".
