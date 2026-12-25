# 130: Doctor warns of old backups, and the trash can be looked into

**What to build:** Doctor says when a level has no backup of the last seven days, and the trash
is a list from which things are restored.

**Blocked by:** 112 Mockups: what the screen review adds

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Backup", "Storage", "Doctor"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 6, 8.

## Acceptance criteria

- [ ] `BACKUP_OLD` for a level with no whole backup in seven days (a config field), or none at
      all, with the command that makes one; an archived tenant is asked for once after its
      archiving only.
- [ ] `BACKUP_SAME_DISK` when the folder is on the same physical disk as `TOFT_HOME`, on
      Windows, Linux and macOS; where it can't be told, nothing is said.
- [ ] The trash lists its entries by name, kind, size and age, a page at a time, with Restore on
      each; the question before it is emptied names them.
- [ ] A name that was taken meanwhile is refused with a way to restore under another.
- [ ] `toft storage trash` lists the same with `--json`. Looking records no run. Matches the
      approved mockup (ticket 112).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `plugins/backup/src/toft_backup/doctor.py` has `newest` in the report only.
  `UsagePage.vue` counts the entries; `console/screens/storage.py` has the list already.
