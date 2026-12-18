# 77: The kit interface in the toolkit

**What to build:** Each kit keeps working as a quick-fix script (`uv run csvdoctor.py ...`),
and also gains an importable interface like a module's: a frozen `Config` (what its `.env`
holds), a frozen `Params` (what its command line takes, with file fields marked) and a
`process(config, params)` that only does the work. The shared block gains `run_standalone`, so
a converted kit's script is a thin shell over its `process`. The first batch of kits is
converted.

**Blocked by:** 40 The toolkit project, 44 Port the utilities, second half

**Status:** done

**Design:** "Toolkit and kits", "What stays", "What each kit adds: an importable interface,
like a module", "Special file handling is a kit", "The main notebook's kits"

**Port from:** debox plan Task 32; debox `toolkit/` at 1291f13 (the template's shared blocks,
`template/sync_common.py`, `template/gen_readmes.py` and the test harness).

## Acceptance criteria

- [x] A converted kit defines `Config` (frozen, `kw_only`, secret fields marked `secret`),
      `Params` (frozen, `kw_only`, file fields marked `file`: `input`, `output` or
      `output_dir`) and `process(config, params) -> dict`, which never reads `.env`, parses
      arguments, prints or picks where files go.
- [x] The shared block gains `run_standalone(Config, Params, process, argv=None, environ=None)
      -> int`: `.env` to `Config` (keys `<PREFIX>_<FIELD>`), the command line to `Params`,
      local paths as given, then `process`, then the report printed and the exit code as
      before. It is edited in the template and copied by `uv run python
      template/sync_common.py`, whose `--check` passes.
- [x] The test harness gains `load_interface(path)`, which returns a kit's `Config`, `Params`
      and `process` without running it.
- [x] The first batch is converted: csvdoctor, filecrypt, fixedwidth, pdftools, xmltable,
      jsonflatten, splitfile, regextest and netpath. Each has a test that calls `process`
      directly, and its existing standalone tests pass unchanged.
- [x] A toolkit test fails for any kit that defines `process` without a frozen `kw_only`
      `Config` and `Params`, or with an unknown file marker.
- [x] A kit still imports neither toft nor `toft_kit`, keeps exactly the files the toolkit's
      rules list, and imports its drivers lazily through `need()`, so importing its script is
      cheap.
- [x] From `toolkit/`, `uv run pytest -m "not integration"` over the kit's own tests and the
      converted kits passes, and `uv run python template/gen_readmes.py --check` passes after
      the converted kits' READMEs are regenerated.
- [x] The toolkit's READMEs explain the interface with a converted kit as the example, and this
      ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-18, after review: two calls accepted and recorded in the design ("Settled when it
  was built (Task 32, ticket 77)"). A `.env` key that is an argument's default is a `Params`
  field falling back to `.env`, and `Config` holds only settings with no command-line twin
  (five kits have an empty `Config`). `.env` paths are relative to the kit's folder, as
  every README said, so a relative `CSVDOCTOR_FILE` run from another folder is now
  `FILE_NOT_FOUND`.
- 2026-12-18, after review: the kits print and exit as on main again (each difference the
  review found is a test against main's output). `process` takes an optional `progress`
  callback for lines shown as it works (netpath, regextest, pdftools' merge); `carrying`
  keeps the findings on a failure or Ctrl-C; field metadata (`range`, `seconds`,
  `placeholder_ok`, `by_hand`, `choices`, `command_line`) replaces the hand-written checks
  and output defaults, so `process` gets concrete paths; pdftools' split and CSV tables
  write into `folder` (marked `output_dir`), filled from `-o`. The interface contract runs
  for tools too.
- 2026-12-18, after review: an argument given on the command line always beats its `.env`
  default, even as `0`, empty or false; only one left out takes the setting. Where main read
  `args.x or env.x`, a `0` or an empty value now means what was typed (recorded in the
  design); `netpath --count 0` is refused, since zero tries measure nothing.
