# 75: The transfer plugin

**What to build:** The owner lists and downloads files from an SFTP source into a storage
scope, or reads one remote file straight into Arrow with the `fetch_*` shortcut. The remote
side is named like a file in storage, with `dir` and `name`, and every file lands through
storage. `transfer[sftp]` brings paramiko, installed only in runtimes. Files over HTTP are
httpapi's (ticket 74).

**Blocked by:** 19 The vault, 21 File sources and targets, 23 Worker cursors, 27 Selection, auto
install, expiry, locks and the runtime executor, 35 Reading files into Arrow

**Status:** done

**Design:** "transfer (`toft-transfer`)", "The same verbs for every module that connects to
something", "Shortcuts: the flows, combined", "Writing files (`FileTarget`)", "The download
verb", "Files from outside toft"

**Port from:** debox plan Task 30; the old transfer module (sftp) at
`git show dc3289409f21:src/debox/modules/transfer/`.

## Acceptance criteria

- [x] The `toft-transfer` plugin has the feature `transfer[sftp]` (the `sftp` platform,
      paramiko), with the old module's connector config (`SftpConfig`); `connector_schema`
      runs in main, and `probe(profile)` (runtime, S0, the old `test`) is what
      `toft vault test NAME` reaches.
- [x] An `http` profile is refused before anything runs, with `toft httpapi download` in the
      hint.
- [x] `transfer.list(profile, dir="", name=None)` (runtime, S0) reports the remote files, and
      `name` may be a pattern.
- [x] `transfer.download(profile, dir="", name, +FileTarget)` (runtime, S1) downloads every
      file `name` matches: each is staged in the temp scope and moved into place by a deferred
      `storage.write_file` under the granted folder (`path_under`), and the report lists each
      with its size and SHA-256. A file whose downloaded size differs from the remote one is
      `SIZE_MISMATCH` and is not moved into place.
- [x] A remote name is untrusted: only its last segment is kept, characters Windows forbids
      are replaced, an empty, reserved or too-long name is `INVALID_NAME`, and storage makes
      sure the final path stays inside `to_dir`.
- [x] `transfer.fetch_*(profile, dir="", name, format=None, ...)` (runtime, S0) reads one
      remote file with `FileSource`'s read options, planned as `download` into the temp scope,
      then `files.fetch_*`; the temp scope is gone when the fetch is done.
- [x] A shortcut whose `name` matches more than one file fails with `MULTIPLE_FILES`, listing
      them, with the hint to `download` them and read them with `files.fetch_*` and a pattern.
- [x] A `local` profile is refused with `PLATFORM_REMOVED` and the hint `toft storage copy-in`.
- [x] `if_exists` (`fail` as `FILE_EXISTS` listing the files, `overwrite`, `skip`) and
      `dry_run=True` work as for every download.
- [x] No password or private key appears in a report, error, run history, log or temp file.
      Unit tests use a fake SFTP and no network; an integration test marked `integration` and
      `sftp` runs against a real server.
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, the owner's call: files over HTTP go through httpapi only, so this plugin covers
  SFTP. Two plugins on the `http` platform made each other's settings invalid, `vault test`
  reached only the first one's probe, and a web server has no file list to offer.
- 2026-12-23, after the standards and spec reviews:
  - No secret that holds a private key, a `.ppk` or a public key line is sent as a password: the
    key is found wherever its `-----BEGIN` line is, or the secret is `KEY_UNREADABLE`.
  - A name on a server is bytes. One that is no UTF-8 text is listed as `caf\xe9.csv`, taken by
    that name or by a pattern, and saved as `caf_xe9.csv`; it no longer fails its whole folder.
    `*`, `?` and `[` are always a pattern (`[*].csv` names a file called `*.csv`).
  - A packet above 256 KiB, a login of more than 100 questions, and more names or attributes than
    an answer has room for are refused by the number they claim.
  - What transfer and httpapi both do is in `toft.dispatch` (`profiles.Profile`,
    `downloads.Downloading`, `would_download`, `shown`, `listed`, `files.onto_disk`), and a file
    already there means the same in both: `FILE_EXISTS` before it is read, or a `skipped` row,
    whose `sha256` is empty since the file was not read. The report has no `downloaded` count:
    main writes the files after the job, and `files` says what became of each.
  - A runtime locks for every variable a package's marker may ask of this Python and system
    (`storage/envdef.py`), not for four of them.
  - CI's Linux job runs `integration and sftp`; without it no CI job loaded the adapter.
  - Left as they are: a pinned RSA key where the server offers another kind first (the message
    says so), and a login of two steps (`LOGIN_NEEDS_MORE`).

**2026-12-23, after the merge:** a step was not always the connection's last when it was late.
paramiko has a limit of its own for each answer, as long as `timeout_s`; when it came first, the
step was `SFTP_TIMEOUT` and the connection stayed in use. It ends now, whichever limit is first
(CI run 51143665884 failed on it, on a branch that has nothing to do with it).
