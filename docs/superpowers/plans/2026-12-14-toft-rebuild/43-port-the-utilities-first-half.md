# 43: Port the utilities, first half

**What to build:** The first 66 of debox's 132 utilities, in alphabetical order (airflowstatus
to loggrep), work in toft's toolkit. Each is a one-script quick fix the owner runs with
`uv run <name>.py` as shipped, or as a bundle on another machine: a oneshot (input in, result
out), a probe of a service that reports what it finds, or a server that runs until Ctrl-C or
`--duration`. Each comes with its tests, its generated README and, where debox had one, its
live run against a throwaway service. They are ported as they are: the importable interface
comes in ticket 77.

**Blocked by:** 40 The toolkit project, 42 Port the other tools

**Status:** done

**Design:** "Toolkit and kits", "What stays", "Special file handling is a kit"

**Port from:** Not marked in the index. debox `toolkit/utils/` at 1291f13 (airflowstatus to
loggrep), the Utilities table of `toolkit/README.md`, the notes in
`toolkit/template/readme_notes.py`, and their steps in `.github/workflows/toolkit-live.yml`.

## Acceptance criteria

- [x] These 66 utilities are in `toolkit/utils/`, each with exactly `.env`, `<name>.py`,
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
- [x] Each behaves as in debox: its own arguments plus `--json` (`schema:
  "kit-utility-report"`, `schema_version` 1, the findings in `result`), `--quiet`, `--env`,
  `--self-test`, `--version`, and `--duration` for servers; exit codes 0 ok, 1 failure, 2
  settings or input, 3 refused and 4 dependency; each error code in its README with what to
  do. Its `.env` has empty values, so it runs as shipped.
- [x] Each utility's tests pass on Linux and Windows, calling `main(["--json", ...], environ)`
  with real inputs: the happy path, each error code, no input, and no secret printed. No test
  binds a fixed port: servers use the harness's port helpers. The toolkit's contract test
  passes for every one.
- [x] Third-party modules are imported only inside functions (through `need`), so `--help`
  works with plain Python; every dependency has a lower bound and a cap on the next major and
  is in the toolkit's `utils` group, so the tests run against the real libraries.
- [x] `uv run python template/sync_common.py --check` and `template/gen_readmes.py --check`
  pass, and each README keeps debox's hand-written notes, in toft's names.
- [x] `kit list --kind utility` lists them. `kit bundle NAME --mode package` builds each for
  `--target linux` and `--target windows`, and in CI each bundle runs `--help` and
  `--self-test` with no network.
- [x] The live run starts the utilities debox ran against service containers (airflowstatus,
  avrodecode, bucketaudit, charsetcheck, dbspace, ddldump, explain, filewatch, grantdiff,
  heartbeat, invalidobjects, jobnotify, k8speek, kafkalag, kafkaproduce, kafkatail and
  kafkatopics), each with the exit code debox expects.
- [x] No `debox` name is left in these folders (user agents and temp-file names included), and
  the toolkit README's Utilities table lists them.
- [x] The ticket's status is updated (`Status: done`, criteria ticked).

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
- 2026-12-17, review fixes. Every item of the review (two axes, paused mid-way and resumed)
  is fixed, each change of behaviour test-first; main was merged in twice (tickets 09 and
  10, dec415b and 5a518f3).
  - **Leaks** (1e29012): `url_login` splits a URL's user info at the last `@` a host
    follows, as core's scrubber does, so a password holding `/`, `#`, `?` or `@` is hidden
    raw, %-, +-encoded and decoded. A login in a URL argument is a secret like a setting's;
    encode and curlconvert, which print what they are given, pass `argument_secrets=False`.
    certexpiry takes URL targets. envaudit also hides values by shape: known token
    prefixes, AWS key ids, JWTs, webhook URLs and URLs with a login.
  - **Over-scrubbing** (1e29012): a user with no password is hidden only inside its URL
    (`//***@`), so `"engine": "postgres"` prints; a NATS-style token stays hidden. Both
    are tested.
  - **Codes** (03adf06): pymssql's "TDS server is unavailable" is UNREACHABLE; the kafka
    block's `wait()` turns a future's timeout into one CANNOT_CONNECT can classify; a bad
    client key or certificate is the new BAD_CLIENT_CERT (exit 2); an Oracle URL with no
    password is MISSING_SETTING.
  - **Hints and calls** (6be405d): each hint the review named says its `.env` key. A README
    shows every distinct row of a code. The schema registry block names the carrier's
    own `<NAME>_REGISTRY_*` keys, and kafkatail's registry falls back to `KAFKATAIL_CA`
    (its `.env` and README say so). A refused login exits 3: llmping's BAD_KEY is 3,
    NO_ACCESS and kafkaproduce's TOPIC_ERROR stay 1.
  - **Wording** (2e580c6): "environment variable(s)" wherever the text meant them; envaudit
    is the "Environment variable audit", dnscheck a "DNS probe".
  - **Shared code** (d9c7875, afdf3b6): `kit_util` holds `write_atomic` (19 utilities
    staged by hand), `parse_duration`, `short_duration`, `human_size`, `open_url` and
    `read_url`. The database block holds `db_schema`, the data reader block `write_excel`,
    the kafka block `make_admin` and `kafka_self_check`, and a new excel block
    `open_workbook` and `save_workbook`.
  - **Blocks** (d9c7875, bfed56a): the database block's names carry `db_`/`DB_`/`Db`. The data
    reader, log and excel blocks list their codes in `READER_ERRORS`, `LOG_ERRORS` and
    `EXCEL_ERRORS`; the s3 block drops `parse_size` and `split_target`, which nothing
    called. Every `*_ERRORS` row uses `EXIT_*`. The contract scans codes raised inside
    blocks, and a test holds each block to its one table. `sync_common.carried_blocks` is
    the one reader of the marker (`carriers()` is gone). The notify block has one
    `CHANNELS` table, each hint once, `NOTIFY_PREFIX` only and a `Level` StrEnum. heartbeat
    sleeps instead of waiting on an Event nobody set.
  - **Tests and comments** (284c28e and the closing commit): the five port-1 tests hold a
    port with `closed_port`; the bundle-runner comment matches its numbers (and six runners,
    not three). Two timing tests no longer race a busy machine: linkcheck's slow page
    takes 600 ms against a 300 ms limit (150 against 100 failed one full-suite run in
    four), and heartbeat's loop has its own `clock` and `pause` to fake, where its test
    patched the time module every thread shares.
  - **Checks:** the reviewers' leak harness on all 66 utilities: 1182 runs, no marker in
    any form. Their copy finder finds no shared code of 5 or more lines left: only each
    utility's `main()`/`run(...)` call and import list, which every utility needs by its
    shape. The toolkit suite, `sync_common --check`, `gen_readmes --check` and ruff pass.
  - **Still not verified** (needs a real service): a server's 401 and a broker refusing a
    login through error_cb; Azure and GCP in costpeek and iamwhoami; the password prompts
    in encode and filecrypt; the POSIX kinit path.
