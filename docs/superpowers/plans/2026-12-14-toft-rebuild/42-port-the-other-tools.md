# 42: Port the other tools

**What to build:** debox's 25 other connection tools work in toft's toolkit: object storage
and file transfer, mail and directory, HTTP and gRPC APIs, messaging, caches and coordination,
and compute. Each is a standalone script the owner runs with `uv run <name>.py`, or as a bundle
on another machine, to reach the service, log in and report what the account can do, writing
nothing unless asked. Each comes with its tests, its generated README and, where debox had one,
its live run against a throwaway service. They are ported as they are: the importable
interface comes in ticket 77.

**Blocked by:** 40 The toolkit project, 41 Port the database tools

**Status:** done

**Design:** "Toolkit and kits", "What stays"

**Port from:** Not marked in the index. debox `toolkit/tools/` at 1291f13: the Files, Mail and
directory, APIs, Messaging, Caches and coordination, and Compute tables of
`toolkit/README.md`, the tools' notes in `toolkit/template/readme_notes.py`, and their steps
in the `files`, `apps`, `messaging` and `compute` parts of
`.github/workflows/toolkit-live.yml`.

## Acceptance criteria

- [x] These 25 tools are in `toolkit/tools/`, each with exactly `.env`, `<name>.py`,
  `pyproject.toml`, a generated `README.md` and `tests/`: sftp, ftp, smb, s3, azureblob, gcs,
  webhdfs; smtp, imap, exchange, ldap; httpapi, grpc; kafka, rabbitmq, activemq, mqtt, nats,
  pulsar; redis, memcached, zookeeper; spark, sparkconnect and flink.
- [x] Each behaves as in debox: the common flags (`--info`, `--perms`, `--all`, `--json`,
  `--env`, `--ask`, `--timeout`, `--deadline`, `--strict`, `--quiet`, `--self-test`,
  `--version`), the exit codes 0, 1, 2, 3, 4 and 130, `PLACEHOLDER_SETTING` on a shipped
  `.env`, and a hint naming the `.env` key on every `RULES` code.
- [x] Writing is off by default: a tool that can test a write (a file, a message, a key) does
  it only with its `*_WRITE_TEST=1` or `*_SEND_TEST=1` key, deletes what it wrote, and reports
  a failed delete with the name of what was left.
- [x] A tool that would send a password unencrypted (plain SMTP, IMAP, LDAP or FTP) refuses
  with `PLAIN_PASSWORD` unless its `*_ALLOW_PLAIN=1` is set. HTTP-based tools honour
  `HTTPS_PROXY` and `NO_PROXY`, and warn when a server's certificate expires within 30 days.
- [x] Each tool's tests pass on Linux and Windows with a fake driver or fake requests (no
  network): a good login with `--all`, each `RULES` code, missing settings, and no password or
  token in the output, including inside a URL.
- [x] Every `.env` holds only empty values or `<placeholders>`; every dependency has a lower
  bound and a cap on the next major; kafka and sparkconnect keep `glibc = "2.28"` in
  `[tool.kit]`.
- [x] `uv run python template/sync_common.py --check` and `template/gen_readmes.py --check`
  pass, and each README keeps debox's hand-written notes, in toft's names.
- [x] `kit bundle NAME --mode package` builds each for `--target linux` and `--target
  windows`, and in CI each bundle builds its venv with no network and stops at the placeholder
  `.env` with exit 2.
- [x] The live run starts the tools debox ran against service containers (sftp, ftp, smb, s3,
  azureblob, gcs, smtp, imap, ldap, httpapi, grpc, kafka, rabbitmq, activemq, mqtt, nats,
  pulsar, redis, memcached, zookeeper, spark, sparkconnect and flink): `--all` exits 0, and a
  wrong password exits 3 where the service takes one.
- [x] No `debox` name is left in these folders, and the toolkit README's tables list the 25
  tools by kind.
- [x] The ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 40: ticket 40 left out debox's `toolkit/tests/live_grpc_server.py`,
  the throwaway gRPC server the grpc tool's live job starts (`toolkit-live.yml`, the `apps`
  part, ports 50051 and 50052). Port it with the grpc tool and its live job.
- 2026-12-17, ticket 42 at close: Kafka and Pulsar cannot delete one message and a sent
  SMTP test message cannot be taken back, so those write tests say in their step and `.env`
  what stays. RabbitMQ, Redis, Memcached and ZooKeeper write things that go away by
  themselves (an exclusive queue, keys that expire in 60s, an ephemeral znode); a failed
  delete there is named in the step. A Livy session or SQL Gateway session the test could
  not close is named in a warning.
- 2026-12-17, ticket 42 after review: fixed what the standards and spec reviews found.
  Secrets: a token as a URL's user info (`nats://TOKEN@host`) is scrubbed; `API_HEADERS`,
  `GRPC_METADATA` and `SPARK_CONNECT_HEADERS` go through one shared `header_pairs`, which
  scrubs each value and the credential after an auth scheme; key=value secrets (a SAS `sig`)
  are scrubbed decoded too; driver messages are scrubbed before they are cut (`clip`).
  Writing nothing unless asked: Memcached sends a `-Y` login only when the server asks for
  one, so a default run stores nothing; `write_then_delete` names what a write that stopped
  part-way may leave; one shared `clean_up` names what a failed delete leaves, with the
  reason; the MQTT, NATS and ActiveMQ steps say other subscribers get the message (and a
  JetStream stream or durable subscription keeps it); ActiveMQ acknowledges only its own
  marker. Shared helpers replace copies: `tls_context`, `http_session`, `kerberos_auth`,
  `as_text`, `failure_reason`. Tests: `writes_nothing_case` and `failed_delete_case` for the
  file tools, `refuse_network` in the harness, FTP's settings test. Live runs: helpers run
  through `template/with_deps.py` with their kit's dependencies; a change to a
  `toolkit/tests/live_*.py` server runs the job that starts it; `changed_items.py` reads
  `git diff -z`. Pulsar bundles for glibc 2.28, so Linux gets pulsar-client 3.13 like Windows.
  A `uv.lock` in a kit folder is git-ignored and refused by the kit contract. The fake uv
  archive in `test_downloads.py` carried the time, so the checksum test failed when a second
  passed under load; it is now the same bytes every time.
