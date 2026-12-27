"""`backup.doctor`, which `toft doctor` runs: what is wrong with the level's backups."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.level_backup import Backup, Level, Unreadable
from toft.core.tenant import read_tenants, toft_home
from toft.dispatch import Outcome, Request
from toft_backup.base import BackupHandler, now
from toft_backup.handlers import not_finished, not_there


class Doctor(BackupHandler):
    """List what is wrong with the level's backups, each with its fix.

    A folder that is no place for backups (in a git worktree, say) or is not there, a restore that
    ended before its secrets and settings were back, a backup that can't be read, what a backup
    or a prune that was cut short left behind, no whole backup of the last days, and backups on the
    disk that the level itself is on."""

    name = "backup.doctor"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        try:
            level = self.level()
            backups, unreadable = level.found()
            leftovers = level.leftovers()
        except HandlerError as exc:  # its folder: every other operation refuses it too
            return Outcome(report={"backups": 0}, warnings=(Issue.from_error(exc),))
        gone = not_there(level, self.config) if self.missed(level) else ()
        found = [*gone, *not_finished(level), *_unreadable(unreadable), *_leftovers(leftovers)]
        if not gone:  # of a folder that is not there nobody can tell what is in it
            if not any(one.error.code == "BACKUP_IN_USE" for one in unreadable):  # it may be new
                found += self.old(level, backups)
            found += _same_disk(level)
        newest = backups[0].manifest.made_at if backups else None
        return Outcome(report={"backups": len(backups), "newest": newest}, warnings=tuple(found))

    def missed(self, level: Level) -> bool:
        """Whether the folder that backups go to should be there: its drive is gone, or the level
        was backed up. The first backup makes it, so until then nothing is wrong."""
        if not level.has_drive():
            return True
        made = self.context.read(
            "runs.list", check=False, operation="backup.create", status="success", limit=1
        )
        return made.ok and bool(made.report["runs"])

    def old(self, level: Level, backups: Sequence[Backup]) -> Iterator[Issue]:
        """BACKUP_OLD: no whole backup that this level made in the last `old_days` would bring it
        back. In an archived tenant nothing changes any more, so its days end with its archiving:
        one backup of then is enough for good."""
        archived = self.archived_at()
        until = archived or now()
        mine = level.made_here(backups, now())
        whole = next((b for b in mine if b.whole), None)
        if whole is not None and _age(whole, until) <= timedelta(days=self.config.old_days):
            return
        lacking = mine[: mine.index(whole)] if whole is not None else mine
        name = level.name
        if whole is None:
            said = f"{name} is archived, and has" if archived else f"{name} has"
            said += " no whole backup" if lacking else " no backup"
        elif archived:
            days = _age(whole, until).days
            said = f"{name} was archived {days} days after its newest whole backup, {whole.name}"
        else:
            days = _age(whole, until).days
            said = f"the newest whole backup of {name} is {days} days old: {whole.name}"
        yield Issue("BACKUP_OLD", said + _lacks(lacking, whole), self.fix(bool(lacking)))

    def archived_at(self) -> datetime | None:
        """When the tenant was archived; None for one that is not."""
        if not self.tenant.archived:
            return None
        at = next(r.archived_at for r in read_tenants(toft_home()) if r.name == self.tenant.name)
        return None if at is None else datetime.fromisoformat(at)

    def fix(self, lacking: bool) -> str:
        """What makes a whole one: after what the last ones left out is set right."""
        name = self.tenant.name
        make = f"toft --tenant {name} backup create"
        first = "Set right what it left out, or the next one lacks it too. " if lacking else ""
        if not self.tenant.archived:
            return f"{first}Make one: {make}"
        return (
            f"{first}toft backs up no archived tenant, so bring it back for that: toft tenant "
            f"unarchive {name}, then {make}, then toft tenant archive {name}. It is asked for "
            "this once."
        )


def _age(backup: Backup, until: datetime) -> timedelta:
    return until - datetime.fromisoformat(backup.manifest.made_at)


def _lacks(lacking: Sequence[Backup], whole: Backup | None) -> str:
    """The backups after the newest `whole` one, and the first thing that the newest left out, or
    that is gone from it."""
    if not lacking:
        return ""
    one = len(lacking) == 1
    made = "1 was made that lacks" if one else f"{len(lacking)} were made that lack"
    left = lacking[0].manifest.left_out
    named = f": {lacking[0].name} left out {left[0].path} ({left[0].why})" if left else ""
    if lacking[0].gone:
        named = f": {lacking[0].gone[0]} is gone from {lacking[0].name}"
    return f"; {'since then ' if whole is not None else ''}{made} something{named}"


def _same_disk(level: Level) -> Iterator[Issue]:
    if level.shares_its_disk():
        yield Issue(
            "BACKUP_SAME_DISK",
            f"the backups of {level.name} go to the disk that the level itself is on: when it "
            "fails, both are gone",
            "Set TOFT_BACKUP_DIR to a folder on another disk, for every program that starts toft, "
            "and move the backups there that you want to keep.",
        )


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
