"""toft-backup: one level backed up, listed, restored and pruned (the design, "Backup"). Each
operation runs in main. What touches a folder is in the core modules `level_backup`,
`level_copy` and `level_swap`; the vault's secrets go through its own operations."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft_backup.configs import BackupConfig
from toft_backup.doctor import Doctor
from toft_backup.handlers import Create, Delete, List, Prune
from toft_backup.params import BACKUP
from toft_backup.restoring import Restore, TakeSecret

MODULE = ModuleSpec(
    "backup",
    BackupConfig,
    (Create, List, Restore, TakeSecret, Prune, Delete, Doctor),
    names={BACKUP: NameSource("backup.list", key="backups")},
)

__all__ = ["MODULE"]
