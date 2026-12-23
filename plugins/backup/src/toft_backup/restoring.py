"""`backup.restore`: a level put back as a backup has it, or left as it is.

The steps, and what a kill at each one leaves, are in the design ("Settled when it was built
(ticket 79): the restore"); the core module `level_swap` makes the change. The level as it was
is set aside, never deleted."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from toft.contracts import Issue, Status
from toft.core.errors import HandlerError
from toft.core.level_backup import Backup, Holds, Level, read_secrets, read_settings
from toft.core.level_copy import UNREADABLE, Skips, carry_over
from toft.core.sizes import Progress
from toft.dispatch import Outcome, Request
from toft_backup.base import BackupHandler, left_out_issue, line, needed, now, skips_of
from toft_backup.holders import holders, in_use
from toft_backup.params import RestoreParams

SECRETS, SETTINGS = "vault.restore_secrets", "tenant.restore_settings"


class Restore(BackupHandler):
    """Put the level back as a backup has it: its catalogs, files, secrets and settings.

    The level as it is now is kept: toft backup list shows it as `replaced`, and restoring that
    one undoes this. Runtimes are built again from their runtime.toml when they are next used.
    Nobody else may have the level open: another session, a job, JupyterLab."""

    name = "backup.restore"
    asks_first = (
        "The backup takes the place of the level's catalogs, files, secrets and settings. The "
        "level as it is now is kept, and toft backup list shows it as replaced."
    )
    params_cls = RestoreParams
    safety_tier = "S2"
    needs_level_alone = True
    history_keys = ("name", "replaced", "catalogs", "files", "secrets", "size", "dry_run")

    def on_handle(self, request: Request[RestoreParams]) -> Outcome:
        p = request.params
        level = self.level()
        backup = level.get(p.name)
        passphrase = p.passphrase if p.dry_run else needed(p.passphrase, "restore NAME")
        blob = read_secrets(backup)
        if passphrase and blob is not None:  # a wrong one ends it here
            self.context.dispatch(SECRETS, blob, passphrase=passphrase, dry_run=True)
        settings = read_settings(backup)
        would = self.context.dispatch(SETTINGS, settings, name=level.name, dry_run=True).report
        found = holders(self.context, request)
        if found and not p.dry_run:
            raise in_use(found)
        level.room_to_restore(backup)
        report = self.report(backup, level, dry_run=p.dry_run)
        if p.dry_run or passphrase is None:
            busy = (Issue.from_error(in_use(found)),) if found else ()
            gone = _taken_off(would["removed"], None)
            return Outcome(report=report, warnings=(*busy, *self.of_backup(backup), *gone))
        return self.restore(request, level, backup, passphrase, blob, settings, report)

    def report(self, backup: Backup, level: Level, *, dry_run: bool) -> dict[str, Any]:
        m = backup.manifest
        return {
            "dry_run": dry_run,
            **line(backup, level),
            "holds": {
                "catalogs": [c.name for c in m.catalogs],
                "secrets": list(m.with_secret),
                "needs_secret": list(m.needs_secret),
                "settings": dict(m.settings),
            },
            "rebuilt": {
                "runtimes": sorted(m.skips.runtimes),
                "package_stores": sorted(m.skips.stores),
            },
        }

    def of_backup(self, backup: Backup) -> tuple[Issue, ...]:
        """What to know of the backup itself: it lacks a file, or a module that is not here
        kept a catalog in it."""
        m = backup.manifest
        left = (left_out_issue(m.left_out, m.left_out_count),) if not m.whole else ()
        return (*left, *self.unknown([c.name for c in m.catalogs]))

    def classes(self) -> dict[str, Any]:
        return {
            m.name: m.catalog for m in self.context.dispatcher.modules() if m.catalog is not None
        }

    def unknown(self, names: Sequence[str]) -> tuple[Issue, ...]:
        others = sorted(set(names) - set(self.classes()))
        if not others:
            return ()
        return (
            Issue(
                "CATALOG_OF_NO_MODULE",
                f"no module or plugin installed here keeps the catalog(s) {', '.join(others)}, so "
                "each goes back as it is, with what still ran in it when the backup was made",
                "Install the plugin that kept each one to use it: toft backup restore needs "
                "nothing more.",
            ),
        )

    def restore(
        self,
        request: Request,
        level: Level,
        backup: Backup,
        passphrase: str,
        blob: bytes | None,
        settings: bytes,
        report: dict[str, Any],
    ) -> Outcome:
        """Stage the backup, close the level, set aside what it is now, swap, and put the
        settings and secrets back. An error before the swap leaves the level as it was."""
        warnings = [*self.of_backup(backup)]
        classes, progress = self.classes(), Progress(backup.manifest.bytes)
        with level.restoring() as swap:
            left = level.stage(swap, backup, classes, progress.add)
            progress.finish()
            swap.close(backup.name)
            if found := holders(self.context, request):  # again: nobody can come in now
                raise in_use(found)
            holds, noted = self.today(passphrase, backup.manifest.skips)
            report["replaced_level"] = level.set_aside(swap, holds, now())
            unread = carry_over(swap.catalogs, swap.today, classes)
            swap.swap(backup.manifest.skips.stores | holds.skips.stores)
            gone, refused = self.put_settings_back(settings)
            secrets, problems = self.put_secrets_back(blob, passphrase)
            problems = [*refused, *problems]
            if problems:
                swap.stop()
            else:
                swap.finish()
        if left:
            warnings.append(left_out_issue(left, len(left), restoring=True))
        # the words first: the console's notice has the first alone, and they can wait an hour
        warnings = [*gone, *warnings, *noted, *secrets.pop("warnings", ()), *_unread(unread)]
        return Outcome(
            status=Status.PARTIAL if problems or left else Status.SUCCESS,
            report={**report, **secrets},
            warnings=tuple(warnings),
            errors=tuple(problems),
            metrics={"bytes": backup.manifest.bytes, "files": backup.manifest.files},
        )

    def today(self, passphrase: str, skips: Skips) -> tuple[Holds, tuple[Issue, ...]]:
        """What makes the level as it is now a backup too. A catalog that can't be read is no
        reason to stop: it may be why the level is restored."""
        try:
            skips = skips_of(self.scopes())
        except HandlerError as exc:
            if exc.code not in UNREADABLE:
                raise
        try:
            return self.holds(passphrase, skips)
        except HandlerError as exc:
            if exc.code not in UNREADABLE:
                raise
        lost = Issue(
            "SECRETS_NOT_SET_ASIDE",
            "the vault's catalog can't be read, so the level as it was is kept without its secrets",
            "They are still in the OS keyring, under the ids of its profiles.",
        )
        return Holds(secrets=b"", skips=skips, **self.settings()), (lost,)

    def put_settings_back(self, settings: bytes) -> tuple[tuple[Issue, ...], list[Issue]]:
        """The settings as the backup has them: what to know of it, and what failed, which is
        told, not raised, as for the secrets."""
        got = self.context.dispatch(SETTINGS, settings, check=False, name=self.tenant.name)
        if not got.ok:
            return (), [_again(e) for e in got.errors]
        command = f"toft tenant undo-settings {self.tenant.name} {got.report['undo']}"
        return _taken_off(got.report["removed"], command), []

    def put_secrets_back(
        self, blob: bytes | None, passphrase: str
    ) -> tuple[dict[str, Any], list[Issue]]:
        """Each secret under its profile's id: what came of it, and what failed. The level is
        the backup's by now, so a failure is told, not raised."""
        if blob is None:
            return {"secrets": 0}, []
        got = self.context.dispatch(SECRETS, blob, check=False, passphrase=passphrase)
        if not got.ok:
            return {"secrets": 0}, [_again(e) for e in got.errors]
        found = {
            "secrets": len(got.report["restored"]),
            "no_profile": got.report["no_profile"],
            "without_secret": got.report["without_secret"],
            "warnings": got.warnings,
        }
        return found, [_again(e) for e in got.errors]


def _again(error: Issue) -> Issue:
    fix = (
        "The catalogs and files are restored. Once it is fixed, restore again to put the secrets "
        "and settings back too."
    )
    return Issue(error.code, error.message, f"{error.hint or ''} {fix}".strip())


def _taken_off(count: int, undo: str | None) -> tuple[Issue, ...]:
    """PROMOTE_WORDS_TAKEN_OFF: today's promote word list has `count` words that the backup's has
    not. `undo` is the command that has today's list back; None before the restore."""
    if not count:
        return ()
    if undo is None:
        message = (
            f"{count} word(s) of today's promote word list are not in the backup's, so once it is "
            "restored promote looks for them no more"
        )
        hint = "For an hour after it today's list can be had back: the restore gives the command."
    else:
        message = (
            f"{count} word(s) of the promote word list as it was before the restore are not in the "
            "backup's, so promote looks for them no more"
        )
        hint = f"To have that list back, within an hour: {undo}"
    return (Issue("PROMOTE_WORDS_TAKEN_OFF", message, hint),)


def _unread(names: Sequence[str]) -> tuple[Issue, ...]:
    if not names:
        return ()
    return (
        Issue(
            "CATALOG_NOT_CARRIED_OVER",
            f"today's catalog(s) {', '.join(names)} can't be read, so what each knew of the "
            "trash, temp scopes, open sessions and running calls is not in the restored level",
            "toft doctor names what is left over in the level's temp folder.",
        ),
    )
