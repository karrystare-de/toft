# 143: Restore without the passphrase

**What to build:** Whoever lost a backup's passphrase still gets their level back: everything but
the logins' passwords and keys, which they give again.

**Blocked by:** 79 The backup plugin

**Status:** done

**Design:** "Backup", "Settled when it was built (ticket 79): the restore", "The restore path"

**Port from:** Nothing: new in toft. Asked for by the owner on 2026-12-27.

## Acceptance criteria

- [x] `toft backup restore NAME --without-secrets` restores the catalogs, files and settings and asks
      for no passphrase. It is asked for, never a fallback: a missing or wrong passphrase still stops
      the restore with nothing changed, and its hint names this way and what it costs.
- [x] It reads no secret's value and writes or deletes nothing in the OS keyring. The report names the
      profiles that still have their secret on this computer, and those that need it again, each with
      its command.
- [x] The level as it was stays, as a `replaced` one, and going back to it on this computer has every
      login work again.
- [x] Such a restore is finished: no later call or doctor waits for its secrets. A kill at any step
      leaves the level as it was or as the backup has it.
- [x] `--dry-run` says the same beforehand, and the hint says how to get the secrets once the
      passphrase is found.
- [x] The Backups page offers it in the restore's form.
- [x] No sentence in the README, the help, the design or the console still says that a backup can't be
      restored without its passphrase.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-27: the owner decided that only the logins of a backup are encrypted. `backup.restore`
  nevertheless refuses without the passphrase (tried by the builder of ticket 142), so a lost one
  cost the whole way back and not the logins alone.
- 2026-12-27, built. The calls are in the design, "Without the passphrase", under "Settled when it was built
  (ticket 79): the restore". Beyond the criteria: `toft backup take-secret NAME` without a profile takes all the
  secrets that are missing, once the passphrase is found; a restore of a level that was set aside without its
  secrets asks for no passphrase, as it has nothing to open.
