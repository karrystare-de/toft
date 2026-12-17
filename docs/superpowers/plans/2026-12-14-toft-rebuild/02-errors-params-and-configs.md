# 02: Errors, params and configs

**What to build:** The building blocks every operation uses to take input and to fail well.
An expected failure is a `HandlerError` with a category, a stable upper-case code, a message
that never echoes a value, and a hint that says how to fix it, with "Did you mean" for close
names. Operation params are frozen, keyword-only `Params` classes that refuse unknown, missing
and wrongly typed keys, and module and engine configs are frozen `Config` classes validated
when they are made. The small shared helpers (ids, names, sizes and ages) come with them.

**Blocked by:** 01 Repository skeleton and checks

**Status:** done

**Design:** "`toft.core`", "Handlers", "Quality of life"

**Port from:** debox foundation plan Tasks 2 and 3
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox `src/debox/core/`
(`errors`, `config`, `params`, `ids`, `names`, `sizes`, `ages`) at 1291f13.

## Acceptance criteria

- [x] `HandlerError(category, CODE, message, hint=...)` takes one of the categories
      `INVALID_INPUT`, `NOT_FOUND`, `PERMISSION`, `CONFLICT`, `UNSUPPORTED`, `RESOURCE`,
      `EXTERNAL` and `INTERNAL`; the close-name helper turns `tabel` against `table` and
      `tables` into the hint "Did you mean `table`?".
- [x] `parse(cls, raw)` refuses an unknown key (naming the closest field), a missing required
      key and a wrongly typed value with `INVALID_PARAMS`. The message names the field's whole
      type and what was given with its items' types (`expected tuple[int, ...], got list of
      str`), the hint gives an example (`Set ids to a list or tuple of int, e.g. ids=[1]`), and
      no given value appears in either.
- [x] Field types are limited to `str`, `int`, `float`, `bool`, `None`, `Literal`,
      `Sequence`/`Mapping` of those and nested `Config`. A `bool` is never taken for an `int`;
      a list is taken for a tuple field and stored as the tuple; text is turned into `int`,
      `float` or `bool` only with `from_cli=True`.
- [x] A field marked `internal` is refused from a top-level caller with `INVALID_PARAMS` and
      taken from a child call. `describe(cls)` gives each field's name, type, required,
      default, help, choices (for a `Literal`), `secret`, `complete`, `ask`, `confirm` and
      `positional`.
- [x] `sanitize(params)` drops secret fields and bind values, keeps an `unrecorded` field as
      its count (`"<2 not recorded>"`; None stays None), and redacts a value at any depth of a
      mapping, list or tuple under a key that names a secret (`password`, `passwd`, `pwd`,
      `secret*`, `passphrase`, `token`, `*_token`, `api_key`, `apikey`, `private_key`,
      `privatekey`, `credential`, `credentials`, in any case), while `token_url` and `keyspace`
      are kept.
- [x] A `Config` subclass is frozen and `kw_only`. A wrongly typed field fails with
      `INVALID_CONFIG` naming `<Class>.<field>` and the expected type; `replace(...)` validates
      again; `from_dict` refuses an unknown key with the close name; a list for a tuple field
      is stored as the tuple, so the config stays hashable. `ModuleConfig` adds `scope` and
      `catalog`; `ConnectorConfig` is the base for engine configs.
- [x] `new_id()` gives a 26-character, time-ordered ULID: 1,000 ids made in a row are all
      different and sort in the order they were made.
- [x] The name helpers take a scope segment matching `^[a-z0-9][a-z0-9_.-]{0,99}$` and refuse
      with `INVALID_NAME`, and a hint that states the rule, every Windows reserved name (`con`,
      `prn`, `aux`, `nul`, `com0`-`com9`, `com¹`-`com³`, `lpt0`-`lpt9`, `lpt¹`-`lpt³`,
      `conin$`, `conout$`, `clock$`, in any case and with any extension) and a segment ending
      in a dot.
- [x] `human_size` writes sizes as people read them (`3.4 GiB`); `Progress` writes progress
      lines at most once a second, and only to a terminal's stderr; the age parser takes `1h`,
      `2d` or `90d` and refuses anything else with `INVALID_PARAMS` and an example.
- [x] Each refusal above has a unit test; `uv run pytest tests/unit/core` passes; the core
      README explains errors, params and configs with examples; ticket 02 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, after review: sanitize also redacts inside nested configs; the `INVALID_NAME`
  refusal no longer holds the name; a required `internal` field is `INVALID_PARAMS` at the
  top level; `from_dict` reads JSON at any depth; CLI numbers are ASCII; a class that is not
  a frozen `kw_only` dataclass of its own is `CLASS_NOT_FROZEN_KW_ONLY`; `describe` gives
  `params_of`; the `check_*` names became `matches_type` and `validate_segment`.
