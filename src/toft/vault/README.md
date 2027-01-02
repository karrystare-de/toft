# vault: profiles and their secrets

The vault keeps a tenant's **profiles**: a name, the platform that uses it (a plugin provides
each platform, e.g. `oracle` from the db plugin), settings that are no secret, connector
values for the plugin, an environment and a classification. Its secret (a password, a token)
is kept in the OS keyring, never in the vault's catalog, a `.env`, a report, run history or a
log.

A call that takes a profile (`--profile erp`) gets it through the planner: in main, the
planner asks the vault for the profile and its secret and puts both in the call's ticket, so
the runtime that runs the call has neither a vault nor a keyring.

```sh
toft vault add erp          # a terminal asks for the platform, then for what it needs, and the secret, hidden
toft vault add erp --platform oracle --settings host=db1 --settings service=ERP \
    --settings user=reader --tag prod --secret -          # or give it; - types the secret hidden
toft vault platforms oracle # the settings a profile takes there, and which it needs
toft vault list             # platform, environment, classification, has_secret
toft vault show erp         # never the secret: only has_secret
toft vault edit erp --settings host=db2 --settings old_key=null   # null removes one
toft vault edit erp --secret -                                    # a new secret
toft --environment prod vault test erp   # its plugin connects, in a prod session
toft vault copy erp         # its secret on the clipboard for 30 seconds, shown nowhere
toft vault archive erp      # no call can use it; the name is free again. A terminal says what names it, and asks
toft vault doctor           # what is wrong, each with the command that fixes it
```

In Python: `s.vault.add(name="erp", platform="oracle", settings={"host": "db1"},
secret=getpass.getpass(), tag="prod")`, and so on. `getpass` asks for the secret in a box: one typed in
the cell itself stays in the notebook's file and in IPython's history
([what you type in a cell is kept](../notebook/README.md#what-you-type-in-a-cell-is-kept)).
`vault import` is `s.vault.import_(...)` (`import` is a Python keyword). Every command takes `--json`.

## Operations

| Operation | Tier | What it does |
|---|---|---|
| `add NAME --platform P` | S1 | Add a profile. `--settings`, `--connector` take `KEY=VALUE` (repeat the flag); `--secret`, `--tag`, `--classification` are optional. |
| `edit NAME` | S1 | Change settings, connector values (merged; `KEY=null` removes one), the secret, the environment (`--tag`; `''`: none) or the classification. Its report's `changed` names only what changed. |
| `show NAME` | S0 | The profile, with `has_secret` and never the secret. A read: it leaves `@last` alone. |
| `list [--tag T]` | S0 | The active profiles. |
| `archive NAME` | S1 | Archive it, and its artifact, and delete its secret from the keyring. With `--id`, only while it is the profile with that id (`PROFILE_CHANGED` when another one has the name by now). |
| `test NAME` | S0 | Run the platform plugin's `probe` on it, in a runtime (see below). |
| `copy PROFILE` | S1 | Put its secret on the clipboard for 30 seconds, and show it nowhere (see "Copy without showing"). |
| `export --path FILE` | S1 | Write the active profiles, with their secrets, to a new file encrypted with a passphrase. |
| `import --path FILE` | S1 | Read an export back, in this tenant or another. |
| `platforms [PLATFORM]` | S0 | List the platforms a profile may be on, with the settings that each needs and takes; or one's, each with what it is. |
| `doctor` | S0 | List what is wrong with the profiles and the secret store; `toft doctor` runs it with every module's doctor. |

`resolve`, `secret`, `secret_env` and `restore_secrets` are hidden and child-only (`CHILD_ONLY` at the top
level, and through the session's own `session_call` too: only a module's handler asks them),
and run history keeps none of their report: the planner and storage ask them. `resolve`
gives a profile's platform, settings, connector values, classification, environment and
`has_secret` (whether it has a secret, never the secret), so a plan can refuse a profile that
needs one before any runtime starts (db's `NO_SECRET`). A tenant's runs and jobs use only its own
profiles: one named as personal's, `personal:erp`, is `PERSONAL_NOT_COPIED`, whether or not
personal has it, and the hint has the two ways to one here: add it, or bring in an export.
Two more are hidden. `asks` says what a terminal still asks for a new profile, by its platform and what is
given: the settings that it needs, those that are optional, and the secret, if it has one there. What
`add` would refuse of it is refused then, before anything is typed. `copied` tells the console what became of the last secret this process copied at this level:
`on` the clipboard, with the seconds left, `cleared`, `changed` or `unknown`.

Four more hidden reads are what the console's screen 30 is made of. Each changes nothing, leaves no
run and asks the keyring nothing:

- `overview`: every profile, the archived ones too, with its artifact, its settings and those that its
  platform needs and it lacks (`lacks`), how its last test went and whether that was before its last
  change (by the order of their runs, whatever the clock said), and its secret as one word: `set`, `not_set`, `needs_none` (its platform has none), `gone`
  (its last test found none in the keyring) or `deleted` (with an archived profile). `tests_known` is
  false when the run history can't be read: then no profile has a last test.
- `named_by NAME`: the pipelines, presets and projects that name it, and would fail without it.
  Each module tells its own (`<module>.names_profile`). One that can't, and what a module keeps
  but can't read, is a `NAMES_NOT_TOLD` warning that counts it and names the first, never
  "nothing": a pipeline that is damaged, of a newer toft or with a step this one lacks, and a
  preset of a plugin that is gone. A saved query names a platform and no profile, so none is there.
- `forms`: what a form asks for on each platform, in the platform's own words.
- `check_settings`: whether settings that are typed may be kept, by the rule below.

Every profile is an artifact of type `profile`, so a name argument takes `@last` (the profile
added or changed last) and Tab completes the names, and the environments there are. Names are compared without case, as
artifacts compare theirs: with `erp` active, `vault add Erp` is `PROFILE_EXISTS` naming
`erp`, `vault show ERP` shows `erp`, and an import's `ERP` is a conflict.

The flag for a profile's environment is `--tag` (`tag=` in Python), because `--environment`
is the session's own; everywhere else (`vault show`, `vault list`, the export) it is
`environment`. A tag or a name that looks like a token is `SECRET_IN_TEXT`: both are listed and shown.

**Settings are never secrets.** Credentials live only in the profile's secret. A setting
name is letters, digits and `_`, with one text, number or true/false; a name that breaks the
rule is refused without repeating it (it may be a value typed in the wrong place). A setting
is `SECRET_IN_SETTINGS`, by `add`, `edit` and `import` alike, when:

- its name names a credential: one core redacts (`password`, `PGPASSWORD`, `client_secret`,
  `api_key`, `sig`; `toft.core.redact.is_secret_name`), one holding `secret` or `token`
  anywhere (`token_url` too), or one with a word (split at `_` and camelCase) that is `pw`,
  `pwd`, `passcode`, `key`, `apikey`, `userpass` or `credential(s)`, or starts with `pass` or
  `auth`;
- its value holds what core hides from any output (`toft.core.redact.redact`): a URL with a
  login (`postgres://app:...@db1/sales`), an Oracle `user/password@host`, a connection string,
  `password=...`, a bearer token, or a token known by its shape (`ghp_...`, `AKIA...`, a JWT).

The error names the key, never the value, and the hint says to give the credential with
`--secret -` and keep only its plain parts as settings (`host=db1`, `user=app`). `keyspace`,
`service_name` and `keystore_path` are settings. Two names that differ only in case are
`SETTING_NAME_CLASH`. `vault.secret_env` gives a module
each setting as `<PREFIX>_<SETTING>` and the secret as `<PREFIX>_SECRET`: its report names
the variables only, and the values are the call's value, which no run keeps.

**A setting must be one of its platform's.** `add` and `edit` refuse another at once, with the near name
(`SETTINGS_INVALID`: "`username` is no setting of a profile on postgres. Did you mean `user`?"). Tab after
`--settings` completes them once the platform is typed. One that is needed may be left out: `add` says
which (`lacks`), and the profile can't be used until it is given. In a terminal `add` asks for each:

```
> toft vault add wh3 --platform postgres
  it may have --settings dsn=VALUE (host:port/database, instead of the three)
host (The server. E.g. db2.example): db7
database (The database on it. E.g. shop): sales
user (Best a login that may only read. E.g. toft_reader): reader
port (5432 when left out. E.g. 5432) [Enter for none]:
secret (the password) [Enter for none]:
```

With some of them given as `--settings`, it asks only for those that are still needed. On oracle `host` and
`service` together stand for `dsn`, on postgres `dsn` for `host` and `database`: with `host=db1` alone an
oracle profile still lacks its `service` and its `user`. The console's form goes by the same rule. A pipe, a
script and `--json` are asked nothing.

What you type at a question is text, just as it is: a user `1234` or a database `2026` is a name. Only what
the platform says is a number (`port`) is one, a whole number from 0 up, and anything else is asked for again
there. So is what no setting may hold, such as a URL with a login in it: the other answers stay. After
`--settings` it is the same, for `add` as for `edit`, and in the console's form: `--settings user=1234` is the
user "1234", and `--settings port=5433x` is refused (`SETTINGS_INVALID`), naming the setting and not what was
typed. Whether there is such a port is for `toft vault test` to say.

**Connector values** are tested by the plugin that provides the platform
(`<module>.connector_schema`): a wrong key is `INVALID_CONFIG`, with the close field when
there is one and every field, never repeating the key (it may be a value typed in the wrong
place). A platform no installed plugin provides is `PROFILE_PLATFORM_UNOWNED`, with the close
platform and the platforms there are (Tab after `--platform` completes them).

**Run history** keeps the names of `settings` and `connector`, never their values (a refused
call too): a secret typed in the wrong place stays out of it.

## The environment rule

A profile's environment is the one session environment that may use it. A profile with none
works in every session; `--tag prod` works only in a session opened with `--environment prod`
(or `toft.init(environment="prod")`, or `TOFT_ENVIRONMENT=prod`). Anywhere else the call is
refused with `PROFILE_WRONG_ENVIRONMENT` while it is planned, before any runtime starts:
running against prod is a deliberate choice. `vault add` never guesses it: a profile whose name or
settings say prod (`erp-prod`, `erp-prd`, a host `proddb01`) and that has no tag is added as it is, and the
report's `note` says what `--tag prod` would change. A new profile's classification follows its
environment (`VaultConfig.classification_by_environment`: `prod` confidential, `uat` and `dev`
internal, any other internal) unless `--classification` says otherwise; a new environment
never lowers it.

## Secrets and the keyring

Each secret is one keyring entry: service `toft/<tenant>`, user the profile's id. The id
stays the same when a profile is edited; a name added again after an archive is a new
profile with a new id, so an old entry never answers for it. Archive deletes the entry:
nothing reads an archived profile's secret again, so nothing makes that profile, or its artifact
(`ARTIFACT_GONE`), active again: add it anew. If the keyring refuses, the profile is
archived anyway and the warning `SECRET_NOT_DELETED` names the entry to remove with your
keyring's tool.

- The keyring comes with toft's install (`uv sync --all-packages --extra all`); only
  `vault/types/keyring/` imports it, when a secret is first read or kept.
- macOS: Keychain grants access to the Python binary that stored the item. Recreating
  `.venv` changes that binary, so the next read asks for permission once.
- Linux without a desktop needs a Secret Service (for example `gnome-keyring` with a D-Bus
  session) or another backend (`keyring --list-backends`; set `PYTHON_KEYRING_BACKEND`).
  Without one, keyring uses its fail backend: `vault add --secret` fails with
  `KEYRING_UNAVAILABLE`, and `vault doctor` notes the store as unusable in its report. That is
  a finding (`SECRET_STORE_UNUSABLE`, and `toft doctor` exits 5) only once a profile has a
  secret the store should keep, so a machine whose profiles hold no secret stays clean.
- Windows: the keyring is Credential Manager, which keeps at most 2,560 bytes per entry, and
  the secret is stored as UTF-16: 1,280 characters, fewer when some take two code units
  (emoji). A longer secret is refused with `SECRET_TOO_LONG` before anything is kept (also
  when a second keyring backend is installed and keyring chains them); toft never splits a
  secret across entries. An Ed25519 private key fits (some 400 characters); most RSA ones do
  not (some 2,600 at 3,072 bits).
- A private key is a secret like any other, kept as the text of its file. In a terminal,
  `--secret -` takes one pasted whole and then asks for its passphrase; a pipe takes its file
  (`cat id_ed25519 | toft vault edit bank --secret -`), with the passphrase, if it has one, on
  the line after its last. The file itself is never read again: delete it, or keep it safe.
- A secret with half of a character in it (a broken paste) is refused with
  `SECRET_NOT_TEXT` on every system: type or paste it again.
- Any error the keyring raises (a locked keyring, or Credential Manager's own errors) is
  `KEYRING_UNAVAILABLE`, naming the error's type only, and `vault doctor` reports it as one
  finding.
- Tests never touch the real OS keyring: the root `conftest.py` points keyring at its fail
  backend, and `toft.testing.inline_session` gives the vault a `MemorySecrets`
  (`VaultConfig.secret_store`).

## Copy without showing

`toft vault copy erp` puts the profile's secret on this machine's clipboard, for you to paste where
it is asked for, and shows it nowhere: it is in no report, run, log, error or file, and the run
keeps the profile's name and the field (`--field secret`, the only one there is). In the console,
**Copy without showing** (`Alt`+`P`) on a profile's page is this operation, so a page never gets the
secret.

- **It is taken off after 30 seconds**, unless you copied something else meanwhile, which is
  left alone. Copying a second time starts a new 30 seconds.
- **It is marked** to stay out of what keeps or sends a clipboard, before the text itself is there.
  What another program then does with a clipboard that it may read is its own: an open Remote
  Desktop that shares the clipboard, say, may hand it to the other computer.

| System | How it is marked | How toft reaches the clipboard |
|---|---|---|
| Windows | `ExcludeClipboardContentFromMonitorProcessing`, `CanIncludeInClipboardHistory` = 0 and `CanUploadToCloudClipboard` = 0, which keep it out of the history (Win+V) and off your other devices; and `Clipboard Viewer Ignore`, which older clipboard managers know | user32, through `ctypes` |
| macOS | "current host only", which keeps it off your other devices (Universal Clipboard), and nspasteboard.org's `ConcealedType` and `TransientType`, which clipboard managers know | `osascript`, which every Mac has |
| Linux | `x-kde-passwordManagerHint`, which KDE's clipboard history knows, and some others | X11 (XWayland on a Wayland desktop), through Python's own `tkinter`. Not `wl-copy`: it writes what it copies to a file first |

**Who takes it off.** The command has ended by then, so a small program of its own keeps the time:
`types/clipboard/holder.py`, started for each copy with the standard library alone. It gets the
secret over its stdin, never in an argument, a variable or a file, and before that says
whether there is a clipboard to put it on: without one the secret is not even read. It knows that
the text is still its own by a random number beside it (Windows), the pasteboard's change count
(macOS) or by still owning the selection (Linux). If that program is killed within the 30 seconds,
nobody takes the secret off on Windows and macOS: copy something else. On Linux it goes with the
program.

**It goes on when you close the terminal**, but for one case: a launcher or an IDE on Windows may run
its terminal in a job object that ends every program in it when it closes, and lets none out. The copy
then warns with `COPY_ENDS_WITH_MAIN`. Keep that terminal open for the 30 seconds; if it closes
sooner, copy something else, as nothing takes the secret off then.

**It is there, it is not there, or nobody can tell**, and toft says which. When the clipboard says no,
nothing of the secret is there (`CLIPBOARD_BUSY`, `CLIPBOARD_FAILED`). When the program ends or
gives no answer after it got the secret, it may be there: that is `CLIPBOARD_UNSURE`, never "nothing
is there". macOS gives up on `osascript` after ten seconds: the program then takes the text off again
where it finds this copy's own mark (a pasteboard type with a random name), and says `CLIPBOARD_UNSURE`
where it can't tell.

| Code | When | What to do |
|---|---|---|
| `NO_SECRET` | The profile has none. | `toft vault edit NAME --secret -` |
| `SECRET_UNAVAILABLE` | It has one, and the keyring has no entry for it. | `toft vault edit NAME --secret -` |
| `CLIPBOARD_UNAVAILABLE` | Nobody could paste from here: ssh, a service, a container, no X11. | Run it in a terminal of your own desktop. |
| `CLIPBOARD_BUSY` | Another program keeps the clipboard open. | Try again, or close that program. |
| `CLIPBOARD_FAILED` | The clipboard did not take the secret, and nothing of it is there. | Try again. |
| `CLIPBOARD_UNSURE` | What puts it there gave no answer, so nobody can tell whether it is. | Copy something else now, then try again. |
| `COPY_ENDS_WITH_MAIN` (a warning) | What takes it off ends when the terminal closes. | Keep it open for 30 seconds; if it closes sooner, copy something else. |

A production profile is copied without a question: that connects to nothing, so the environment rule
does not hold for it either. Tests never touch the real clipboard: the root `conftest.py` refuses
to start the holder and to make one of its boards in a test's own process without a stand-in, and `toft.testing.inline_session` gives the vault a `MemoryClipboard`
(`VaultConfig.clipboard`).

## Testing a profile

`toft vault test erp` dispatches the `probe` operation of the plugin that provides the
profile's platform, as any call with a profile: planned in main (the environment rule, the
secret in the ticket), run in a runtime. The report is `{name, platform, ok, ...}` plus what
the probe adds (`echo.probe` adds `has_secret`, never the secret); a failed connection is the
probe's own error and hint. A probe's report must say `ok` (true or false); one that does not
is `PROBE_REPORT_INVALID`. A plugin without a probe gives `PROBE_MISSING`: try the profile in
a call instead.

## Export and import

```sh
toft vault export --path ~/acme.tftvault       # asks for a passphrase twice, hidden
toft --tenant other vault import --path ~/acme.tftvault --dry-run
toft --tenant other vault import --path ~/acme.tftvault --on-conflict rename
```

**Export** writes every active profile, with its secret, to a **new** file: it never replaces
a file (`FILE_EXISTS`), refuses a path inside a git worktree (`PATH_IN_SOURCE_TREE`: an
export holds secrets, and git holds source only) and a folder that is not there
(`FOLDER_NOT_FOUND`), each before any secret is read. The file is written beside its place,
then moved there, readable by its owner only on Linux and macOS. A folder that refuses the
write (a protected or synced folder, a file another program holds open) is
`EXPORT_NOT_WRITTEN`, and nothing is left there. A profile whose keyring entry is gone is
exported without its secret, listed in `needs_secret` with a `NEEDS_SECRET` warning. A module
(backup) can call `vault.export` without `path` and gets the encrypted bytes as the call's
value, which no run keeps; a person names a file (`EXPORT_PATH_REQUIRED`). Errors name the
`path` param, never the path.

In a terminal, `vault export` and `vault import` ask for the file when `--path` is left out,
then for the passphrase. Export asks for it twice, as `--passphrase -` typed in a terminal
does: a typo would seal the file with a passphrase nobody knows. After three pairs that differ
it stops with `CONFIRM_MISMATCH` and writes nothing. A passphrase piped in (`--passphrase - <
file`) is read once.

**Import** checks every profile, with `vault add`'s rules, before it writes any:

- A setting that its platform has not, or a `port` that is no number, is a warning (`SETTINGS_INVALID`), not a
  refusal: toft took any until 2026-12-29. The profile comes in with its secret, and the warning says how to
  mend it. A login that was kept as the number 1234 comes in as the text "1234", as `add` keeps it.
- A profile the vault would refuse (a bad name, environment, setting or classification, connector
  values its plugin refuses, a platform no plugin provides) is refused on its own, and the
  call is PARTIAL; the rest import. The report's `refused` lists each name and code, and
  each refusal is a warning with its fix.
- A name that exists here is a conflict. Without `--on-conflict` nothing is written and the
  call fails with `PROFILE_EXISTS`, listing the names. `skip` keeps the profile here;
  `rename` imports it as `NAME-2` (`-3`, ... when that is taken), and what a warning says of it
  names it so; `replace` archives the one
  here and adds the imported one, then deletes the old one's secret from the keyring, as an
  archive does. When the imported one needs a secret the file does not hold, it keeps the
  working secret of the one it replaces; one exported without a secret on purpose replaces
  it with none.
- Each profile goes in as `vault add` adds one (row, secret, artifact); if any step fails,
  that profile is undone, refused, and the others stay. A failed replace brings the old
  profile back.
- A profile exported without the secret it needs (listed in `needs_secret`) keeps saying so:
  `vault show` says `has_secret`, a call that uses it fails with `SECRET_UNAVAILABLE`, and
  `vault doctor` lists it, until you set it: `toft vault edit NAME --secret -`.
- `--dry-run` reports `added`, `renamed`, `replaced`, `skipped`, `refused`, `needs_secret`
  and `conflicts`, and writes nothing.
- A file larger than 10 MiB is refused unread (`EXPORT_INVALID`); a file that can't be read
  (another program holds it open, a protected folder) is `IMPORT_NOT_READ`.
- A module passes the bytes it got from `vault.export` as the call's value instead of a
  path; a value from a top-level call is refused (`INVALID_PARAMS`): a person names a file.

An export from main's old vault (plain JSON, schema version 1, profiles without secrets)
imports without a passphrase: its `params` become settings, and
each profile that had a secret (`rebind_required`) is listed in `needs_secret` (fix: `toft
vault edit NAME --secret -`). A setting that looks like a secret is refused, never dropped
silently; an archived profile is `PROFILE_ARCHIVED`; a `local` profile is `PLATFORM_REMOVED`
(copy its files into a storage scope instead: `toft storage copy-in`).

### The export format

```text
TFTVAULT | version 1 | scrypt log2 N, r, p (one byte each) | salt (16 bytes) | nonce (12 bytes)
| AES-256-GCM ciphertext of the document, with its 16-byte tag
```

The key is scrypt (N = 2^17, r = 8, p = 1) of the passphrase (Unicode NFC, UTF-8) and the
salt. The whole 40-byte header is the cipher's associated data, so a changed header fails
like a changed body. A reader accepts version 1, r 8, p 1 and log2 N from 14 to 20 only, and
refuses anything else before it derives a key (`EXPORT_UNSUPPORTED`). A wrong passphrase and
a damaged file are one error, `EXPORT_NOT_DECRYPTED` (AES-GCM can't tell them apart). A
known-answer test (`tests/unit/vault/test_portable.py`) pins the bytes.

The document is JSON: `format` `toft.vault.profiles`, `schema_version` 2, `exported_at`, and `profiles`,
each with `id`, `name`, `platform`, `environment`, `settings`, `connector`, `classification`, `secret`
(null for none) and `needs_secret`. The `id` is for a backup's restore, which puts each secret back
under the profile's id (`vault.restore_secrets`, for the backup module alone, `NOT_FOR_CALLER` for
another: it reports the entries whose profile is not there, `no_profile`, the profiles left without a
secret, and those whose secret in the store it did not write over, `kept`: one that neither the backup
nor the level as it was has a copy of; `replaced` are those whose other one it did write over, as the
level as it was has it). A restore that leaves the secrets out asks `vault.secrets_here` for its dry
run, of the backup's own vault catalog, and `vault.note_secrets` when it is through, of the level's.
That module alone may ask either. They say which profiles have an entry in the store, by their ids, and
the command that sets each other's. Each entry is read for that, its value is given to nobody, and
nothing is written to the store. `note_secrets` also turns `has_secret` off for the profiles that have
none, unless the store is unusable or would not tell of one: `vault list`, the page and a call that
needs the secret go by it. `vault import` adds new profiles with new ids and ignores it. A reader
ignores fields it does not know and refuses other schema versions. `cryptography` (main's extra) is
imported only when a file is sealed or opened.

## Doctor

`toft vault doctor` reads, never writes, and never shows a secret. Each finding has its fix:

| Code | What | Fix |
|---|---|---|
| `SECRET_STORE_UNUSABLE` | A profile has a secret, and the keyring can keep none: its backend is keyring's fail or null one, or the one `PYTHON_KEYRING_BACKEND` names does not load. | Install or choose a backend (`keyring --list-backends`, `PYTHON_KEYRING_BACKEND`). |
| `SECRET_UNAVAILABLE` | A profile has a secret, and the keyring has no entry for it. | `toft vault edit NAME --secret -` |
| `PROFILE_PLATFORM_UNOWNED` | No installed plugin provides the profile's platform. | Install the plugin that provides it, or `toft vault archive NAME`. |
| `PROFILE_CONNECTOR_INVALID` | The plugin refuses the profile's connector values now (an upgrade). | `toft vault edit NAME --connector KEY=VALUE` (`KEY=null` removes one). |
| `SETTINGS_INVALID` | The profile has settings that its platform has not, all of them named: any were taken until 2026-12-29, and no call can use it as it is. | `toft vault edit NAME --settings KEY=null` for each, or the one that was meant. |
| `SETTINGS_INVALID` | It has settings of another kind than its platform says: a login kept as the number 1234, or a `port` that is no whole number. A call that uses it may fail. | `toft vault edit NAME --settings KEY=VALUE` for each, as it was meant: `user=1234` is kept as a text now. |
| `PROFILE_ARTIFACT_MISSING` | The profile has no artifact, so `@last` and completion miss it. | `toft artifacts doctor` |

A profile that has no secret, on a platform whose form asks for one, is a note (`NO_SECRET`) and no
finding: only the system knows whether it needs one. After a `toft backup restore --without-secrets`
those are the logins to set again.

A keyring that fails to answer (locked) is one finding with its code, not one per profile.
The report's `secret_store` (`usable`, and when it is not, `code`, `why` and `fix`) always
says how the store is, also when no profile has a secret and that is no finding.

## Files

- `handlers.py`: the profile operations, `test`, `platforms` and the child-only answers.
- `overview.py`: `overview`, `named_by`, `forms` and `check_settings`, for a page; and
  `whereabouts`, which artifacts asks.
- `exports.py`: `export` and `import`; `portable.py`: the envelope and the document.
- `restoring.py`: `restore_secrets`, `secrets_here` and `note_secrets`, the vault's part of
  `toft backup restore`.
- `holding.py`: `holds_secret`, which query alone may ask: whether a text that was typed holds one of
  this level's secrets. It answers yes or no, never which one, and the text goes nowhere.
- `doctor.py`: `vault.doctor`.
- `profiles.py`: the rules of a profile (name, settings, environment, variables).
- `catalog.py`: `Profile`, the one type of a profile; `catalogs/vault.sqlite`, one row per
  profile, never a secret.
- `store.py`: the `SecretStore` protocol; `types/keyring/store.py`: the OS keyring.
- `clipboard.py`: the `Clipboard` protocol, and what became of the last copy;
  `types/clipboard/system.py`: this machine's; `types/clipboard/holder.py`: the program that
  keeps the secret there and takes it off.
