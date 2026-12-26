"""Where backups go, how many `prune` keeps, and when Doctor asks for a new one."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from toft.core.config import ModuleConfig, at_least
from toft.core.scoped_paths import Outside, OutsidePath

DIR_VARIABLE = "TOFT_BACKUP_DIR"
DEFAULT_DIR = "~/.toft-backups"


def default_dir() -> str:
    """`dir` when no config names it, as text (the config makes an `OutsidePath` of it):
    `TOFT_BACKUP_DIR`, the one way the CLI has to choose it (toft has no settings file), or a
    folder in the user's own."""
    return os.environ.get(DIR_VARIABLE) or DEFAULT_DIR


@dataclass(frozen=True, kw_only=True)
class BackupConfig(ModuleConfig):
    """Where backups go, how many `prune` keeps, and when Doctor asks for a new one."""

    dir: OutsidePath = field(
        default_factory=default_dir,  # type: ignore[arg-type]
        metadata={
            "help": f"The folder the backups of every level go to, outside TOFT_HOME and any "
            f"git worktree (default: {DIR_VARIABLE}, or {DEFAULT_DIR}).",
            "outside": Outside(folder=True, write=True),
        },
    )
    keep_last: int = field(
        default=10, metadata={"help": "How many of a level's backups prune keeps (default 10)."}
    )
    old_days: int = field(
        default=7,
        metadata={
            "help": "Doctor asks for a backup when no whole one was made in as many days "
            "(default 7)."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        at_least(self, "keep_last", 1)
        at_least(self, "old_days", 1)

    @property
    def is_chosen(self) -> bool:
        """Whether somebody chose `dir`: until the first backup the default may well not be
        there."""
        return bool(os.environ.get(DIR_VARIABLE)) or self.dir != BackupConfig().dir
