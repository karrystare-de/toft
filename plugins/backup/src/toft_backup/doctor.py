"""`backup.doctor`, which `toft doctor` runs: what is wrong with the level's backups."""

from __future__ import annotations

from collections.abc import Iterator

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.level_backup import Unreadable
from toft.dispatch import Outcome, Request
from toft_backup.base import BackupHandler
from toft_backup.handlers import not_finished


class Doctor(BackupHandler):
    """List what is wrong with the level's backups, each with its fix.

    A folder that is no place for backups (in a git worktree, say), a restore that ended before
    its secrets and settings were back, a backup that can't be read, and what a backup or a prune
    that was cut short left behind."""

    name = "backup.doctor"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        try:
            level = self.level()
            backups, unreadable = level.found()
            leftovers = level.leftovers()
        except HandlerError as exc:  # its folder: every other operation refuses it too
            return Outcome(report={"backups": 0}, warnings=(Issue.from_error(exc),))
        found = [*not_finished(level), *_unreadable(unreadable), *_leftovers(leftovers)]
        newest = backups[0].manifest.made_at if backups else None
        return Outcome(report={"backups": len(backups), "newest": newest}, warnings=tuple(found))


def _unreadable(found: list[Unreadable]) -> Iterator[Issue]:
    for one in found:
        yield Issue(one.error.code, f"{one.name}: {one.error.message}", one.error.hint)


def _leftovers(names: list[str]) -> Iterator[Issue]:
    if names:
        yield Issue(
            "BACKUP_LEFTOVER",
            f"{len(names)} folder(s) of a backup that was cut short take up room: "
            f"{', '.join(names[:5])}",
            "The next backup removes them, and so does: toft backup prune",
        )
