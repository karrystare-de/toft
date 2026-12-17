# 43: Port the utilities, first half

**What to build:** The first 66 of debox's 132 utilities, in alphabetical order (airflowstatus
to loggrep), work in toft's toolkit. Each is a one-script quick fix the owner runs with
`uv run <name>.py` as shipped, or as a bundle on another machine: a oneshot (input in, result
out), a probe of a service that reports what it finds, or a server that runs until Ctrl-C or
`--duration`. Each comes with its tests, its generated README and, where debox had one, its
live run against a throwaway service. They are ported as they are: the importable interface
comes in ticket 77.

**Blocked by:** 40 The toolkit project, 42 Port the other tools

**Status:** ready-for-agent

**Design:** "Toolkit and kits", "What stays", "Special file handling is a kit"

**Port from:** Not marked in the index. debox `toolkit/utils/` at 1291f13 (airflowstatus to
loggrep), the Utilities table of `toolkit/README.md`, the notes in
`toolkit/template/readme_notes.py`, and their steps in `.github/workflows/toolkit-live.yml`.

## Acceptance criteria

- [ ] These 66 utilities are in `toolkit/utils/`, each with exactly `.env`, `<name>.py`,
  `pyproject.toml` (`kind = "utility"` and its `shape` in `[tool.kit]`), a generated
  `README.md` and `tests/`: airflowstatus, avrodecode, backfillplan, bucketaudit, bulkrename,
  certexpiry, certgen, charsetcheck, convert, costpeek, cronexplain, csvdoctor, curlconvert,
  dataprofile, dbspace, ddldump, dedupe, diffdata, diffdir, diskhog, dnscheck, encode,
  envaudit, envdiff, epoch, errorgroup, excelcompare, excelmerge, explain, fakedata, filecrypt,
  fileql, fileshare, filewatch, firewallmatrix, fixedwidth, freeport, gitstats, grantdiff,
  graphqltry, harreplay, hashverify, heartbeat, httpbench, httptrace, iamwhoami, imageshrink,
  invalidobjects, javacheck, jobnotify, jsonflatten, jsonyaml, jwtdecode, k8speek, kafkalag,
  kafkaproduce, kafkatail, kafkatopics, kerberoscheck, keystore, limits, linkcheck, listener,
  llmping, loadtable and loggrep.
- [ ] Each behaves as in debox: its own arguments plus `--json` (`schema:
  "kit-utility-report"`, `schema_version` 1, the findings in `result`), `--quiet`, `--env`,
  `--self-test`, `--version`, and `--duration` for servers; exit codes 0 ok, 1 failure, 2
  settings or input, 3 refused and 4 dependency; each error code in its README with what to
  do. Its `.env` has empty values, so it runs as shipped.
- [ ] Each utility's tests pass on Linux and Windows, calling `main(["--json", ...], environ)`
  with real inputs: the happy path, each error code, no input, and no secret printed. No test
  binds a fixed port: servers use the harness's port helpers. The toolkit's contract test
  passes for every one.
- [ ] Third-party modules are imported only inside functions (through `need`), so `--help`
  works with plain Python; every dependency has a lower bound and a cap on the next major and
  is in the toolkit's `utils` group, so the tests run against the real libraries.
- [ ] `uv run python template/sync_common.py --check` and `template/gen_readmes.py --check`
  pass, and each README keeps debox's hand-written notes, in toft's names.
- [ ] `kit list --kind utility` lists them. `kit bundle NAME --mode package` builds each for
  `--target linux` and `--target windows`, and in CI each bundle runs `--help` and
  `--self-test` with no network.
- [ ] The live run starts the utilities debox ran against service containers (airflowstatus,
  avrodecode, bucketaudit, charsetcheck, dbspace, ddldump, explain, filewatch, grantdiff,
  heartbeat, invalidobjects, jobnotify, k8speek, kafkalag, kafkaproduce, kafkatail and
  kafkatopics), each with the exit code debox expects.
- [ ] No `debox` name is left in these folders (user agents and temp-file names included), and
  the toolkit README's Utilities table lists them.
- [ ] The ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 40: ticket 40 left out two shared test helpers from debox's
  `toolkit/tests/`, since no kit used them yet. Port each with the first utility here whose
  tests import it:
  - `certs_helper.py` (throwaway CAs and certificates for TLS tests): certexpiry, httptrace,
    javacheck and keystore;
  - `s3_fixtures.py` (an in-process S3 built on moto): bucketaudit.
- It also dropped `moto[iam,s3,sts]>=5,<6` from the toolkit's dev dependency group, which
  `s3_fixtures.py` and iamwhoami's tests need: add it back (with `uv add --group dev`, and
  commit `uv.lock`) when porting the first of them. debox's `utils` group (the libraries the
  utilities' tests run against) is empty in toft for the same reason; add each library with
  the utility that imports it.
