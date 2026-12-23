"""toft-backup: back up one level (its catalogs, its scopes' files and its secrets,
encrypted), list the backups, restore one and prune the old ones. Everything runs in main."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_backup.configs import BackupConfig

MODULE = ModuleSpec("backup", BackupConfig, ())

__all__ = ["MODULE"]
