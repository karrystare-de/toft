# 77: The kit interface in the toolkit

**What to build:** Each kit keeps working as a quick-fix script (`uv run csvdoctor.py ...`),
and also gains an importable interface like a module's: a frozen `Config` (what its `.env`
holds), a frozen `Params` (what its command line takes, with file fields marked) and a
`process(config, params)` that only does the work. The shared block gains `run_standalone`, so
a converted kit's script is a thin shell over its `process`. The first batch of kits is
converted.

**Blocked by:** 40 The toolkit project, 44 Port the utilities, second half

**Status:** ready-for-agent

**Design:** "Toolkit and kits", "What stays", "What each kit adds: an importable interface,
like a module", "Special file handling is a kit", "The main notebook's kits"

**Port from:** debox plan Task 32; debox `toolkit/` at 1291f13 (the template's shared blocks,
`template/sync_common.py`, `template/gen_readmes.py` and the test harness).

## Acceptance criteria

- [ ] A converted kit defines `Config` (frozen, `kw_only`, secret fields marked `secret`),
      `Params` (frozen, `kw_only`, file fields marked `file`: `input`, `output` or
      `output_dir`) and `process(config, params) -> dict`, which never reads `.env`, parses
      arguments, prints or picks where files go.
- [ ] The shared block gains `run_standalone(Config, Params, process, argv=None, environ=None)
      -> int`: `.env` to `Config` (keys `<PREFIX>_<FIELD>`), the command line to `Params`,
      local paths as given, then `process`, then the report printed and the exit code as
      before. It is edited in the template and copied by `uv run python
      template/sync_common.py`, whose `--check` passes.
- [ ] The test harness gains `load_interface(path)`, which returns a kit's `Config`, `Params`
      and `process` without running it.
- [ ] The first batch is converted: csvdoctor, filecrypt, fixedwidth, pdftools, xmltable,
      jsonflatten, splitfile, regextest and netpath. Each has a test that calls `process`
      directly, and its existing standalone tests pass unchanged.
- [ ] A toolkit test fails for any kit that defines `process` without a frozen `kw_only`
      `Config` and `Params`, or with an unknown file marker.
- [ ] A kit still imports neither toft nor `toft_kit`, keeps exactly the files the toolkit's
      rules list, and imports its drivers lazily through `need()`, so importing its script is
      cheap.
- [ ] From `toolkit/`, `uv run pytest -m "not integration"` over the kit's own tests and the
      converted kits passes, and `uv run python template/gen_readmes.py --check` passes after
      the converted kits' READMEs are regenerated.
- [ ] The toolkit's READMEs explain the interface with a converted kit as the example, and this
      ticket's status is updated (`Status: done`, criteria ticked).
