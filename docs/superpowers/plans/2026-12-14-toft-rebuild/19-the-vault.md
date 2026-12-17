# 19: The vault

**What to build:** The owner keeps every credential in one vault per tenant. A profile names a
platform, its non-secret settings, connector values validated against the owning plugin's
config, an optional environment tag and a classification, and its secret lives in the OS
keyring. A profile resolves only in a session of a matching environment, and modules get its
settings and secret only through child-only answers that never reach any output, run or log.
The owner can test a profile, and move profiles to another tenant or machine as an encrypted
export.

**Blocked by:** 10 Scopes and scoped paths, 13 Artifacts, 18 Grants, stand-ins, effects and the
inline executor

**Status:** ready-for-agent

**Design:** "Vault and connectors (module `vault`, main)", "Settled when it was built (Task
17a)", "Settled when it was built (Task 17b)"

**Port from:** debox plan Task 17 (17a and 17b); debox `src/debox/vault/` (`catalog`,
`configs`, `handlers`, `exports`, `doctor`, `types/keyring/`) and the connector helpers in
`src/debox/dispatch/connectors.py` at 1291f13.

## Acceptance criteria

- [ ] `toft vault add NAME --platform P [--settings KEY=VALUE ...] [--connector KEY=VALUE ...]
      [--tag prod] [--classification LEVEL]` adds a profile: a vault catalog row, a `profile`
      artifact, and its secret in the keyring under service `toft/<tenant>` and the profile's
      id. In a terminal the secret is asked for hidden (Enter: no secret, and the note says
      `toft vault edit NAME --secret -`). If keeping the secret or registering the artifact
      fails, no row, secret or artifact is left.
- [ ] A setting name is letters, digits and `_` with one text, number or true/false; a key that
      names a secret is `SECRET_IN_SETTINGS` (naming the key, never the value), and two names
      differing only in case are `SETTING_NAME_CLASH`. Names are unique among active profiles;
      an archived profile's name can be added again as a new profile with a new id.
- [ ] `vault.add` and `vault.edit` validate connector values by child-dispatching
      `<module>.connector_schema(platform, values)` to the platform's owners, found in the
      registered specs: a bad value is `INVALID_CONFIG` with the close name, an unowned
      platform `PROFILE_PLATFORM_UNOWNED` with the close name and the platforms there are.
      Registering a `ConnectorConfig` field without a default is
      `CONNECTOR_FIELD_WITHOUT_DEFAULT`. The `echo` plugin owns platform `echo` for tests.
- [ ] `edit` keeps what is not given, merges `settings` and `connector` (`KEY=null` removes a
      key), untags with `--tag ''`, never lowers the classification through a new tag, and puts
      the old secret back if the row update fails. `show` and `list` (`--tag`) never show a
      secret. `archive` archives the artifact and deletes the keyring entry (a refused delete is
      a `SECRET_NOT_DELETED` warning, never a lost archive).
- [ ] In a session with environment E a profile tagged E or untagged resolves; with no
      environment only untagged ones do; any other is `PROFILE_WRONG_ENVIRONMENT` with the hint
      `--environment <tag>`. `VaultConfig.classification_by_environment` defaults to
      `{prod: confidential, uat: internal, dev: internal}`, and other tags rate `internal`.
- [ ] `vault.resolve` answers `{platform, settings, connector, classification, environment}`;
      `vault.secret` answers `{secret}` (`None` when there never was one, `SECRET_UNAVAILABLE`
      with the edit hint when the entry is gone); `vault.secret_env(names)` reports variable
      names only, with `<PREFIX>_<SETTING>` and `<PREFIX>_SECRET` as its value, and a clash is
      `SECRET_ENV_CLASH`. All three are hidden, child-only (`CHILD_ONLY` at the top level) and
      keep no report key in run history.
- [ ] Only the vault's keyring engine imports `keyring`, lazily; any keyring failure is
      `KEYRING_UNAVAILABLE` naming its type only. On Windows' backend a secret over 2,560 bytes
      as UTF-16 is `SECRET_TOO_LONG`; a secret that is not text is `SECRET_NOT_TEXT`. Tests
      give a `MemorySecrets` store through `VaultConfig.secret_store`, and the root
      `conftest.py` sets `PYTHON_KEYRING_BACKEND` to keyring's fail backend.
- [ ] `toft vault test NAME` child-dispatches the first owner's `<module>.probe(profile=NAME)`
      as a runtime operation and reports `{name, platform, ok, ...}`; an owner without a probe
      is `PROBE_MISSING`; `echo.probe` reports `has_secret`, never the secret.
- [ ] `toft vault export --path FILE` asks for the passphrase twice and writes the encrypted
      envelope (scrypt, AES-256-GCM, the header as associated data) at mode 0600 by staging and
      `os.replace`. An existing file is `FILE_EXISTS`, a path in a git worktree
      `PATH_IN_SOURCE_TREE` and a missing folder `FOLDER_NOT_FOUND`, each before any secret is
      read; no path at the top level is `EXPORT_PATH_REQUIRED`; a profile whose secret is gone
      goes out with `needs_secret` and a `NEEDS_SECRET` warning.
- [ ] `toft vault import --path FILE` refuses a wrong passphrase or a changed byte with
      `EXPORT_NOT_DECRYPTED`, an unknown version or a header asking for too much memory with
      `EXPORT_UNSUPPORTED`, and a non-export or a file over 10 MiB with `EXPORT_INVALID`. Every
      entry is validated with `add`'s rules before any is written. A name in use without
      `--on-conflict` is `PROFILE_EXISTS` listing the names; `skip`, `rename` (`NAME-2`, ...)
      and `replace` work; `--dry-run` reports added, renamed, replaced, skipped, refused,
      needs_secret and conflicts and writes nothing. An export imported into another tenant
      gives the same profiles and secrets.
- [ ] `vault.doctor` reports `SECRET_STORE_UNUSABLE` (only when an active profile has a
      secret), `SECRET_UNAVAILABLE`, `PROFILE_PLATFORM_UNOWNED`, `PROFILE_CONNECTOR_INVALID`
      and `PROFILE_ARTIFACT_MISSING`, each with its fix, and `toft doctor` on a headless
      machine with no secrets exits 0. A marker secret taken through every vault operation
      appears in no output, error, run, log or file under `TOFT_HOME`.
- [ ] Profile names complete from the artifacts and take `@last`; `--platform` completes from
      the registered platforms; every command takes `--json`; the vault README explains
      profiles, environments, export and import; ticket 19 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 08's review: the CLI completes and prompts names through
  `ModuleSpec.names`, a `NameSource(operation, key, field, where)` whose operation runs with
  no params. Profile names will need params (`artifacts.find` with `type="profile"`, say),
  which `NameSource` cannot pass yet: give it a `params` mapping, passed to that operation,
  when this ticket makes profile names complete (or give the vault a list operation that
  needs none).
- 2026-12-17, from ticket 09's review: a secret the vault resolves is in no param, so run
  history can't know it. `vault.secret`, and anything else here that reads a secret from the
  keyring, must call `self.context.mark_secret(value)` on every secret it resolves, before it
  returns it: the call's log, its runs' errors and the text in their params are then redacted
  of it, so a caller that prints or raises it leaves no trace. Ticket 09's test does this with
  a fake vault child (`tests/unit/dispatch/test_run_history.py`). For SECRET_IN_SETTINGS,
  `toft.core.params.SECRET_KEY` is now `toft.core.redact.SECRET_NAME`, matched whole
  (`is_secret_name`): `PGPASSWORD`, `client_secret`, `sig` and `auth` name secrets too, while
  `token_url` and `keyspace` don't.
