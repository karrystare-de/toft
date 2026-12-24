# 79: The backup plugin

**What to build:** The owner backs up one level (a tenant, or personal) to a folder outside
toft and can restore it: the catalogs are copied safely while open, the secrets come along
encrypted through the vault's export, and runtimes, the package store and temp scopes are left
out because they are rebuilt or thrown away. Backups are made, listed, restored and pruned from
the CLI and from the Storage, Doctor and backups screen (screen 33).

**Blocked by:** 49 The Storage and Doctor screen

**Status:** done

**Design:** "Backup (`toft-backup`)", "Settled when it was built (Task 17b)", "`TOFT_HOME`",
"Screens", "Console QoL"

**Port from:** debox plan Task 35. Nothing is built at debox 1291f13, and the old backup
operations the design names as the reference are not at `dc3289409f21` (only a `[backup]`
setting is there).

## Acceptance criteria

- [x] The `toft-backup` plugin runs everything in main with `BackupConfig(dir="~/.toft-backups",
      keep_last=10)`. The folder is an `OutsidePath`; one inside a git worktree is refused with
      `PATH_IN_SOURCE_TREE` and a hint.
- [x] `backup.create(passphrase, dry_run=False)` copies the current level's folder: every
      catalog through SQLite's backup API (safe while it is open) and its files, skipping
      runtime scopes, the package store, temp scopes and `temp/`, but keeping each
      `runtime.toml`. `dry_run=True` lists what it would copy and the size, and writes nothing.
- [x] The secrets come through a child `vault.export` without `path`, and the backup keeps the
      encrypted bytes it returns. The passphrase is a secret param, asked hidden and twice in a
      terminal; neither it nor the bytes reach a run, log or report.
- [x] `backup.list` shows each backup with its level, when it was made and its size, newest
      first, with `--json`.
- [x] `backup.restore(name, passphrase, dry_run=False)` copies the catalogs back (the vault's
      and the artifacts' included, so each profile and its artifact keep their ids), then
      passes the export's bytes and the passphrase to a new child-only vault operation. It
      puts each entry's secret back under its id when an active profile has that id, and
      reports the entries with no such profile and the profiles left without a secret.
      `vault.import` is not used.
- [x] `backup.restore(..., dry_run=True)` reports what it would restore and writes nothing; a
      wrong passphrase is `EXPORT_NOT_DECRYPTED` and restores nothing.
- [x] A round trip passes: create a backup, change a catalog and delete a secret, restore, and
      the level is as it was, with its secrets back.
- [x] `backup.prune(dry_run=False)` keeps the newest `keep_last` backups and deletes the rest;
      `dry_run=True` lists what it would delete.
- [x] Screen 33 lists the backups and creates, restores (a dry run first, then a confirm) and
      prunes them, each a recorded run; the passphrase is typed in the form and never shown
      again or stored.
- [x] Matches the approved mockup (ticket 45).
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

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
- 2026-12-23, as built: a restore deletes nothing. The level as it was is set aside as a
  backup like another (`replaced`), so `backup.delete` came with it: prune never touches one.
  The restore also takes over today's trash, temp scopes and sessions, whose files are in
  `temp/`, which it leaves alone.
- 2026-12-23, with ticket 85 (pipeline runs): a run a backup caught `running` is ended as
  `interrupted` by the restore, in run history (`RunCatalog.carry_over`) and in the pipelines'
  own index (`PipelineCatalog.carry_over`). A module that keeps rows about what runs, or about
  `temp/`, needs a `carry_over` of its own (`Catalog.carry_over`, core's README).
- 2026-12-24, with ticket 94 (tenant settings): a backup has the tenant's own settings, and a
  restore puts them back (`tenant.copy_settings` and `tenant.restore_settings`, for the backup
  module only). Both take every setting there is, as long as it is a list of words; one of
  another shape needs a change in `toft.tenants.settings`. A job that has ended and waits for a
  session is named in the backup as left out, and stops a restore (`LEVEL_IN_USE`).
- 2026-12-24, after both reviews: a secret that the level can't account for is kept, not written
  over (`SECRET_KEPT`), so `backup.take_secret` came with it; a backup that lacks files is
  restored only with `incomplete` (`BACKUP_NOT_WHOLE`).
- 2026-12-24, with ticket 100 (Queries): a call that has a level to itself closes the console's
  cursors that wait there (`Cursors.give_way`). Whatever else opens sessions of its own in the
  console needs an answer to that call too (`Console._held`).
- 2026-12-24, after a fault on main: a backup could hold the first of two saves of a file with the
  same size within one tick of the disk's clock, and call itself whole, as `Copying` compared size
  and time only. A file that was not at rest is read again now (`toft.core.paths.seen`). The move
  from outside across disks and `files.pack` had the same mistake and follow the same rule. A round
  now also counts a file that went since it was listed as moved.
