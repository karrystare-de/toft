# 43: Port the utilities, first half

**What to build:** The first 66 of debox's 132 utilities, in alphabetical order (airflowstatus
to loggrep), work in toft's toolkit. Each is a one-script quick fix the owner runs with
`uv run <name>.py` as shipped, or as a bundle on another machine: a oneshot (input in, result
out), a probe of a service that reports what it finds, or a server that runs until Ctrl-C or
`--duration`. Each comes with its tests, its generated README and, where debox had one, its
live run against a throwaway service. They are ported as they are: the importable interface
comes in ticket 77.

**Blocked by:** 40 The toolkit project, 42 Port the other tools

**Status:** in-progress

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
- 2026-12-17, paused mid-review (the owner paused all work). The ticket was built (031aedd)
  and reviewed on two axes; none of the fixes below is started. Status is back to
  in-progress until they land. Each item says what was found, how to see it and the call made.
  - **Leaks, all inherited from debox (no new ones in 1044 paired runs):**
    - A URL password holding an unencoded `/`, `#` or `?` is not found by `kit_util`'s
      scrubber, so it prints: httpbench's text header, httptrace's `url` (and part of it in
      the proxy's DNS_FAILED message), llmping's "No answer from", jwtdecode's JWKS_FAILED,
      certexpiry's `source`. Split user info at the last `@` before the host, as core's
      scrubber does since ticket 09.
    - Credentials in a URL given as an argument (`harreplay --base http://u:pw@…`,
      certexpiry targets) are never treated as secrets: register them with the scrubber
      the way `.env` secrets are.
    - envaudit hides values by key name only, so `GITHUB_PAT=ghp_…` and Slack webhook URLs
      print. Also hide values by shape (known token prefixes, webhook URLs, URLs with a
      login).
  - **Over-scrubbing (from ticket 42's token-only rule):** `embedded_secrets`'s
    `elif parts.username` adds a password-less URL's user name to the secret values, so with
    `DEMO_URL=postgresql://postgres@db:5432/sales` a result's `"engine": "postgres"` prints
    as `***`. Scrub a token-only user in place inside the URL only, never as a value
    everywhere; keep a NATS-style token hidden. Test both.
  - **Errors that miss their code:** an unreachable SQL Server gives NO_TABLE (exit 2) in all
    7 database utilities, because pymssql 2.4.8 says "TDS server is unavailable or does not
    exist" and the unreachable rule matches only "Adaptive Server". kafkalag on an
    unreachable broker gives `UNEXPECTED: TimeoutError` about half the time (the future's
    timeout in the kafka block's `wait()` is not classified). A bad Kafka client key gives
    `UNEXPECTED: KafkaException`. An Oracle URL with no password gives UNEXPECTED.
  - **Hints that don't name their `.env` key:** graphqltry HTTP_ERROR, jwtdecode JWKS_FAILED,
    linkcheck START_FAILED, llmping BAD_KEY, httptrace PROXY_REFUSED, heartbeat NO_TARGET,
    and the 4 Kafka utilities' MISSING_SETTING ("Edit .env."). A README showing only the
    first row of a code drops block hints: kafkaproduce's and avrodecode's FILE_NOT_FOUND
    lose the CA keys, and kafkatail never names `KAFKATAIL_REGISTRY_CA`. Show every row's
    hint, or merge them.
  - **Calls changed:** kafkatail's new `KAFKATAIL_REGISTRY_CA`/`_VERIFY` silently breaks a
    setup that used `KAFKATAIL_CA` for the registry too (debox did): fall back to
    `KAFKATAIL_CA` when unset, and say so in the README. Exit codes follow one rule: a login
    the server refuses exits 3, anything else 1. So llmping's BAD_KEY (a 401) becomes 3, and
    kafkaproduce's TOPIC_ERROR stays at 1.
  - **Wording (GLOSSARY):** "environment" means only toft's environment. Ticket 40 changed
    it to "environment variables"; it is back in `certgen/.env:25`, `jwtdecode/.env:3` and
    their READMEs, `httptrace/.env:8`, `keystore.py:8`, `curlconvert.py:893`,
    `readme_notes.py:100` and `:497`, and envaudit's title. ddldump's "compare two
    environments" may stay. "DNS check" only looks things up, so it becomes a probe, like
    kerberoscheck and charsetcheck. Java check (certificate checks) and Link check (tested
    against rules) may stay. The folder names charsetcheck, dnscheck, javacheck, kerberoscheck
    and linkcheck are kept as ported (no kit folder was ever renamed); this note records that.
  - **Copies to fold into shared code:**
    - Database block: `schema_name` and `DEFAULT_SCHEMA` (dbspace, ddldump).
    - Data reader block: `write_excel` (convert, fileql).
    - `kit_util`: `write_atomic`, whose staging, replace and clean-up appear in csvdoctor,
      firewallmatrix and keystore, with about 20 more hand-written `mkstemp` and
      `os.replace` pairs.
    - `kit_util` or a block: the duration parser `DURATION`/`SCALE` (filewatch, heartbeat,
      jobnotify, k8speek), `took()`, and `human()` (diskhog's copy of the s3 block's).
    - The workbook opener (excelcompare, excelmerge), and `check_offline`/`make_admin`
      (kafkalag, kafkatopics).
    - The 2-line `open_url` in 9 utilities.
  - **Blocks:**
    - Give the data reader, log and s3 blocks their own `*_ERRORS` rows, and make
      `kit_contract.unlisted_code_problems` scan the codes raised inside blocks too.
      Today it removes named blocks first, so bucketaudit's s3 block can raise BAD_INPUT
      without the utility listing it.
    - Parse the named-block marker in one place: `kit_contract` can import `sync_common`.
      `sync_common.carriers()` is used only by its own test.
    - The database block's bare `RULES`, `connect`, `fetch` and `Target` get a prefix like
      the other blocks. The notify and schema registry blocks both define `open_url`, with
      different signatures: give it one home.
    - Replace literal exit codes 1, 2 and 3 in `REGISTRY_ERRORS` and the kafka and s3
      FILE_NOT_FOUND rows with `EXIT_*`.
    - Notify block: make `Message.level` a StrEnum; settle `prefix` versus
      `NOTIFY_PREFIX`; write the NO_CHANNEL hint once; one channel table instead of four
      places to edit.
    - The kafka block's `wait()` only wraps `future.result(timeout)`. heartbeat's `stop`
      Event is never set.
  - **Tests and comments:** graphqltry, harreplay, httpbench, k8speek and llmping connect to
    `127.0.0.1:1`; use `closed_port`. The comment in `changed_items.py` says 20 items take
    about a minute, against its own "266 s for 36 items".
  - **Not yet verified:** CI on 031aedd (b980118 was green on all three workflows, longest
    job 173 s); `kit bundle` and `--self-test` per target; a server's 401 and a broker
    refusing a login through error_cb; Azure and GCP in costpeek and iamwhoami; the password
    prompts in encode and filecrypt; the POSIX kinit path. Fidelity was sampled (18
    utilities, 45 cases across all 7 blocks): exit codes, error codes and result shapes
    match debox apart from the intended hint and stderr changes.
