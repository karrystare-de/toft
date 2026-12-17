# 44: Port the utilities, second half

**What to build:** The last 66 of debox's 132 utilities, in alphabetical order (mailsend to
xmltable), work in toft's toolkit. Each is a one-script quick fix the owner runs with
`uv run <name>.py` as shipped, or as a bundle on another machine: a oneshot (input in, result
out), a probe of a service that reports what it finds, or a server that runs until Ctrl-C or
`--duration`. Each comes with its tests, its generated README and, where debox had one, its
live run against a throwaway service. They are ported as they are: the importable interface
comes in ticket 77.

**Blocked by:** 40 The toolkit project, 43 Port the utilities, first half

**Status:** done

**Design:** "Toolkit and kits", "What stays", "Special file handling is a kit"

**Port from:** Not marked in the index. debox `toolkit/utils/` at 1291f13 (mailsend to
xmltable), the Utilities table of `toolkit/README.md`, the notes in
`toolkit/template/readme_notes.py`, and their steps in `.github/workflows/toolkit-live.yml`.

## Acceptance criteria

- [x] These 66 utilities are in `toolkit/utils/`, each with exactly `.env`, `<name>.py`,
  `pyproject.toml` (`kind = "utility"` and its `shape` in `[tool.kit]`), a generated
  `README.md` and `tests/`: mailsend, masker, mockapi, netpath, notify, ntpcheck, numwords,
  oauthtoken, objectfind, openapitry, oracleunwrap, parquetmeta, passgen, pdftools, peek,
  piiscan, portscan, portwho, presign, procwatch, proxycheck, pythoncheck, qr, queuedepth,
  regextest, registrycheck, render, retry, rowcountcompare, s3du, s3synccheck, samldecode,
  sample, schemadiff, schemainfer, schemaregistry, secretscan, seqcheck, sessiontop, snapshot,
  soapcall, sparklog, splitfile, sqlformat, sqlrun, sqltranslate, sshcheck, subset, sysinfo,
  tablechecksum, tcprelay, textclean, timeline, tlsinspect, tzconvert, uptimewatch, uuidulid,
  vietqr, vnid, vnlunar, vntext, webhookcatch, whichall, workdays, wsprobe and xmltable.
- [x] Each behaves as in debox: its own arguments plus `--json` (`schema:
  "kit-utility-report"`, `schema_version` 1, the findings in `result`), `--quiet`, `--env`,
  `--self-test`, `--version`, and `--duration` for servers; exit codes 0 ok, 1 failure, 2
  settings or input, 3 refused and 4 dependency; each error code in its README with what to
  do. Its `.env` has empty values, so it runs as shipped.
- [x] Each utility's tests pass on Linux and Windows, calling `main(["--json", ...], environ)`
  with real inputs: the happy path, each error code, no input, and no secret printed (masker,
  piiscan, secretscan and oauthtoken included). No test binds a fixed port: servers use the
  harness's port helpers. The toolkit's contract test passes for every one.
- [x] Third-party modules are imported only inside functions (through `need`), so `--help`
  works with plain Python; every dependency has a lower bound and a cap on the next major and
  is in the toolkit's `utils` group, so the tests run against the real libraries.
- [x] `uv run python template/sync_common.py --check` and `template/gen_readmes.py --check`
  pass, and each README keeps debox's hand-written notes, in toft's names.
- [x] `kit list --kind utility` lists them. `kit bundle NAME --mode package` builds each for
  `--target linux` and `--target windows`, and in CI each bundle runs `--help` and
  `--self-test` with no network.
- [x] The live run starts the utilities debox ran against service containers (notify,
  objectfind, presign, queuedepth, registrycheck, retry, rowcountcompare, s3du, s3synccheck,
  schemadiff, schemaregistry, seqcheck, sessiontop, sparklog, sqlrun, sshcheck, tablechecksum
  and uptimewatch), each with the exit code debox expects.
- [x] No `debox` name is left in these folders (user agents and temp-file names included), and
  the toolkit README's Utilities table lists them.
- [x] The ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 40: ticket 40 left out two shared test helpers from debox's
  `toolkit/tests/`; ticket 43 ports them first. If it has not, port them with the first
  utility here whose tests import them:
  - `certs_helper.py`: pythoncheck and tlsinspect;
  - `s3_fixtures.py` (needs `moto[iam,s3,sts]>=5,<6` in the dev group): objectfind, presign,
    s3du and s3synccheck. presign's tests also import moto directly.
- 2026-12-18, from ticket 44's review: the shared code this ticket grew (kit_util and the
  blocks) changed how some first-half utilities behave, on purpose:
  - every utility: an error raised without a hint takes its code's hint from the ERRORS
    table; a URL setting whose user or password is not percent-encoded stops with
    BAD_SETTING; a `.env` file that is not UTF-8 stops with NOT_UTF8;
  - fileshare: an address the machine does not have is BAD_ADDRESS (exit 2);
  - httpbench and loadtable: bad input is BAD_INPUT; httptrace: a header without a colon
    names HTTPTRACE_HEADERS, and a raw proxy password is BAD_SETTING;
  - grantdiff: its hints name its own settings;
  - jsonflatten: writes its rows through the rows out block it now shares with xmltable;
  - envaudit: names holding webhook, dsn or pat, and URLs with a token in their query, are
    hidden whole;
  - certexpiry: endpoints are read by the host port block, so a login in one is dropped and
    a malformed one is labelled as the URL;
  - csvdoctor: its BAD_SETTING hint names CSVDOCTOR_ENCODING, CSVDOCTOR_FALLBACK and
    CSVDOCTOR_DELIMITER;
  - bulkrename, csvdoctor, excelmerge, firewallmatrix and fixedwidth: a CSV field may be as
    wide as the csv module allows (the csv fields block), not 128 KB.
