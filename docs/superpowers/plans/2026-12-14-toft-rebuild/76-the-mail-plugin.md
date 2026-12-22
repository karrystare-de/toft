# 76: The mail plugin

**What to build:** The owner lists messages in a mailbox and downloads their attachments into a
storage scope, or reads one attachment straight into Arrow with the `fetch_*` shortcut. The
mailbox is only read. `mail` covers OWA over HTTP; `mail[ews]` adds exchangelib for
on-premises Exchange, installed only in runtimes.

**Blocked by:** 19 The vault, 21 File sources and targets, 23 Worker cursors, 27 Selection, auto
install, expiry, locks and the runtime executor, 35 Reading files into Arrow

**Status:** ready-for-agent

**Design:** "mail (`toft-mail`)", "The same verbs for every module that connects to
something", "Shortcuts: the flows, combined", "Writing files (`FileTarget`)", "The download
verb"

**Port from:** debox plan Task 31; the old transfer `owa` type at
`git show dc3289409f21:src/debox/modules/transfer/types/owa.py`.

## Acceptance criteria

- [ ] The `toft-mail` plugin has the features `mail` (OWA over HTTP, no driver) and
      `mail[ews]` (exchangelib); `connector_schema` runs in main, and `probe(profile)`
      (runtime, S0) is what `toft vault test NAME` reaches. A failed sign-in gives the old
      module's codes (`AUTH_FAILED`, `SIGN_IN_REQUIRED`, ...), each with a hint.
- [ ] A job never asks for input: a profile without a usable sign-in fails with a hint that
      says how to sign in, and no prompt opens inside the runtime.
- [ ] `mail.list(profile, folder="Inbox", since=None, query=None)` (runtime, S0) returns the
      messages as a report (subject, sender, received time, attachment names), not data.
- [ ] `mail.download(profile, messages=(), query=None, attachment=None, +FileTarget)`
      (runtime, S1) downloads attachments, filtered by the `attachment` name pattern;
      `to_name` defaults to the attachment's name; every file moves into place through
      storage, and the report lists each with its size and SHA-256.
- [ ] Attachment names are untrusted: only the last segment is kept, characters Windows
      forbids are replaced, and an empty, reserved or too-long name is `INVALID_NAME`.
- [ ] `mail.fetch_*(profile, messages=(), query=None, attachment=None, format=None, ...)`
      (runtime, S0) reads one attachment with `FileSource`'s read options, planned as
      `download` into the temp scope, then `files.fetch_*`; more than one match is
      `MULTIPLE_FILES`, listing them, with the hint to `download`, then read with a pattern.
- [ ] Nothing in the mailbox is marked read, moved or deleted.
- [ ] `if_exists` and `dry_run=True` work as for every download.
- [ ] No password, client secret or token appears in a report, error, run history, log or
      temp file; unit tests use fakes and no network.
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 75 (the transfer plugin), whose `engines.py` and `handlers.py` are the
  closest example. What `mail` needs of a download is in `toft.dispatch` already; use it, don't
  copy it:
  - `profiles`: `Profile` (its settings, its connector config and its level), `planned_profile`
    (reads it while planning), `job_profile` and `job_secret` (in the job);
  - `downloads`: `Delivery` and `Downloading` (one file after another: what it may refuse before
    the first byte, the caps over all of them, one that fails, what `skip` keeps, the report),
    `would_download` for a dry run, and `shown` and `listed` for a name in a message;
  - `files.onto_disk`, which keeps nothing of a file that fails and says `DISK_FULL`.
- `already_there` knows a file by the name its source gives it, and nothing else. A server's
  folder holds a name once; a mailbox doesn't: two messages can each hold `invoice.pdf`. As they
  are, a call that matches both is refused (two files of one name), and `if_exists="skip"` takes
  the second for the first, already there, and never brings it. So an attachment needs a name of
  its own before it gets there: a label of its message, or its position. `sources=` then carries
  what a person reads, such as the subject and the name.
