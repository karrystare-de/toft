# 79: The backup plugin

**What to build:** The owner backs up one level (a tenant, or personal) to a folder outside
toft and can restore it: the catalogs are copied safely while open, the secrets come along
encrypted through the vault's export, and runtimes, the package store and temp scopes are left
out because they are rebuilt or thrown away. Backups are made, listed, restored and pruned from
the CLI and from the Storage, Doctor and backups screen (screen 33).

**Blocked by:** 49 The Storage and Doctor screen

**Status:** claimed

**Design:** "Backup (`toft-backup`)", "Settled when it was built (Task 17b)", "`TOFT_HOME`",
"Screens", "Console QoL"

**Port from:** debox plan Task 35. Nothing is built at debox 1291f13, and the old backup
operations the design names as the reference are not at `dc3289409f21` (only a `[backup]`
setting is there).

## Acceptance criteria

- [ ] The `toft-backup` plugin runs everything in main with `BackupConfig(dir="~/.toft-backups",
      keep_last=10)`. The folder is an `OutsidePath`; one inside a git worktree is refused with
      `PATH_IN_SOURCE_TREE` and a hint.
- [ ] `backup.create(passphrase, dry_run=False)` copies the current level's folder: every
      catalog through SQLite's backup API (safe while it is open) and its files, skipping
      runtime scopes, the package store, temp scopes and `temp/`, but keeping each
      `runtime.toml`. `dry_run=True` lists what it would copy and the size, and writes nothing.
- [ ] The secrets come through a child `vault.export` without `path`, and the backup keeps the
      encrypted bytes it returns. The passphrase is a secret param, asked hidden and twice in a
      terminal; neither it nor the bytes reach a run, log or report.
- [ ] `backup.list` shows each backup with its level, when it was made and its size, newest
      first, with `--json`.
- [ ] `backup.restore(name, passphrase, dry_run=False)` copies the catalogs back (the vault's
      and the artifacts' included, so each profile and its artifact keep their ids), then
      passes the export's bytes and the passphrase to a new child-only vault operation. It
      puts each entry's secret back under its id when an active profile has that id, and
      reports the entries with no such profile and the profiles left without a secret.
      `vault.import` is not used.
- [ ] `backup.restore(..., dry_run=True)` reports what it would restore and writes nothing; a
      wrong passphrase is `EXPORT_NOT_DECRYPTED` and restores nothing.
- [ ] A round trip passes: create a backup, change a catalog and delete a secret, restore, and
      the level is as it was, with its secrets back.
- [ ] `backup.prune(dry_run=False)` keeps the newest `keep_last` backups and deletes the rest;
      `dry_run=True` lists what it would delete.
- [ ] Screen 33 lists the backups and creates, restores (a dry run first, then a confirm) and
      prunes them, each a recorded run; the passphrase is typed in the form and never shown
      again or stored.
- [ ] Matches the approved mockup (ticket 45).
- [ ] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-18, from ticket 19's review: `vault.export` without `path` gives the encrypted bytes
  as the call's value (`result.value`), never in its report, and `vault.import` takes them as
  the call's value too (`context.dispatch("vault.import", blob, passphrase=...)`), not as a
  `data` param: a value is never a param, so no run, log or repr holds it, and a value from a
  top-level call is refused. Keep export's value as the backup's bytes, and give the restore's
  child-only vault operation its bytes the same way, as the call's value.
- 2026-12-23, from ticket 106's review: a killed process leaves a catalog's `-wal` and `-shm`
  files beside it, and SQLite reads a `-wal` file into whatever file has the catalog's name
  next. A backup copied over the catalog's place was damaged that way each time it was tried
  (`integrity_check`). So `backup.create` copies a catalog only through SQLite's backup API,
  never as a file (what is still in its `-wal` file would be missing), and `backup.restore`
  removes the catalog's `-wal` and `-shm` files before it puts the backup there. Test the
  restore after a kill in the middle of a write.
- 2026-12-23, for ticket 85 (pipeline runs, not on main yet): a pipeline keeps its runs in an
  index of its own (the pipeline catalog's `runs`), beside the tenant's run history. A backup
  made while one runs has it as `running` in both. A restore ends the one in run history
  (`RunCatalog.carry_over`); nothing ends the one in the pipeline catalog, so it would show as
  running for ever. When both tickets are in, `PipelineCatalog` needs its own
  `carry_over(today)`, which ends each `running` row of the backup as a run cut short (as its
  `ends_with` operation does when a call is), and takes none from `today`: a running job is
  LEVEL_IN_USE, so no pipeline runs while a level is restored. With a test in
  `tests/unit/test_carry_over.py`.
