"""`backup.restore`: a level put back as a backup has it, or left as it is.

The steps, and what a kill at each one leaves, are in the design ("Settled when it was built
(ticket 79): the restore"); the core module `level_swap` makes the change. The level as it was
is set aside, never deleted."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.level_backup import Backup, Holds, Level, read_secrets, read_settings
from toft.core.level_copy import UNREADABLE, Skips, carry_over
from toft.core.personal import MISSING
from toft.core.sizes import Progress
from toft.dispatch import Outcome, Request
from toft_backup.base import (
    BackupHandler,
    lacking_issue,
    line,
    needed,
    now,
    refuse_lacking,
    skips_of,
)
from toft_backup.holders import holders, in_use
from toft_backup.params import RestoreParams, TakeSecretParams

SECRETS, SETTINGS = "vault.restore_secrets", "tenant.restore_settings"


@dataclass(frozen=True)
class Checked:
    """A backup that can be restored: the passphrase that opens its `secrets` (None without a
    vault), its settings, and the tenant's number and colour (`mark`)."""

    backup: Backup
    passphrase: str
    secrets: bytes | None
    settings: bytes
    mark: Mapping[str, Any]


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
    level_may_be_gone = True
    history_keys = (
        "name", "replaced", "replaced_level", "catalogs", "files", "secrets", "size", "dry_run",
    )  # fmt: skip

    def on_handle(self, request: Request[RestoreParams]) -> Outcome:
        p = request.params
        level = self.level()
        backup = level.get(p.name)
        if not (p.dry_run or p.incomplete):
            refuse_lacking(backup)
        passphrase = p.passphrase if p.dry_run else needed(p.passphrase, "restore NAME")
        blob = read_secrets(backup)
        stay: list[str] = []
        if passphrase and blob is not None:  # a wrong one ends it here
            tried = self.context.dispatch(SECRETS, blob, passphrase=passphrase, dry_run=True)
            stay = tried.report["kept"]
        settings = read_settings(backup)
        mark = {"number": backup.manifest.number, "colour": backup.manifest.colour}
        would = self.context.dispatch(SETTINGS, settings, name=level.name, **mark, dry_run=True)
        found = holders(self.context, request)
        if found and not p.dry_run:
            raise in_use(found)
        level.refuse_blocked()
        level.room_to_restore(backup)
        report = self.report(backup, level, dry_run=p.dry_run)
        if p.dry_run or passphrase is None:
            busy = (Issue.from_error(in_use(found)),) if found else ()
            gone = (*_taken_off(would.report["removed"], None), *would.warnings)
            known = (*self.of_backup(backup), *_unchecked(backup))
            kept = _kept(stay, backup.name, restored=False)
            return Outcome(report=report, warnings=(*busy, *known, *gone, *kept))
        checked = Checked(backup, passphrase, blob, settings, mark)
        return self.restore(request, level, checked, report)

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
        left = () if m.whole else (lacking_issue(backup),)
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
        request: Request[RestoreParams],
        level: Level,
        checked: Checked,
        report: dict[str, Any],
    ) -> Outcome:
        """Stage the backup, close the level, set aside what it is now, swap, put the settings
        and secrets back, and read through what was set aside. An error before the swap leaves
        the level as it was."""
        backup, passphrase = checked.backup, checked.passphrase
        classes, skips = self.classes(), self.skips()
        size = backup.manifest.bytes + level.measure(skips).bytes
        progress, unchecked = Progress(size), _unchecked(backup)
        with level.restoring() as swap, level.using(backup):
            if unchecked:
                backup = level.seal(backup)
                if not request.params.incomplete:
                    refuse_lacking(backup)  # only now it is known
            level.stage(swap, backup, classes, progress.add)
            swap.close(backup.name)
            if found := holders(self.context, request):  # again: nobody can come in now
                raise in_use(found)
            holds, noted = self.today(passphrase, skips)
            aside = level.set_aside(swap, holds, now())
            unread = carry_over(swap.catalogs, swap.today, classes)
            swap.swap(holds.skips.stores)
            gone, refused = self.put_settings_back(checked.settings, checked.mark)
            secrets, problems = self.put_secrets_back(checked.secrets, holds.secrets, passphrase)
            problems = [*refused, *problems]
            if problems:
                swap.stop()
            else:
                swap.finish()
            unread_through = self.read_through(level, aside, progress)
            progress.finish()
        # the words first: the console's notice has the first alone, and they can wait an hour
        warnings = [
            *gone, *self.of_backup(backup), *unchecked, *noted, *secrets.pop("warnings", ()),
            *_kept(secrets["kept_secrets"], backup.name, restored=True),
            *_unread(unread), *unread_through,
        ]  # fmt: skip
        whole = not problems and backup.manifest.whole
        return Outcome(
            status=Status.SUCCESS if whole else Status.PARTIAL,
            report={**report, "replaced_level": aside, **secrets},
            warnings=tuple(warnings),
            errors=tuple(problems),
            metrics={"bytes": backup.manifest.bytes, "files": backup.manifest.files},
        )

    def read_through(self, level: Level, aside: str, progress: Progress) -> tuple[Issue, ...]:
        """Give the level that was set aside the hashes any backup has, now that the level is open
        again. The restore is through: what fails here is told."""
        try:
            backup = level.get(aside)
            with level.using(backup):
                level.seal(backup, progress.add)
        except (HandlerError, OSError) as exc:
            why = exc.code if isinstance(exc, HandlerError) else type(exc).__name__
            return (
                Issue(
                    "BACKUP_UNCHECKED",
                    f"{aside}, the level as it was, could not be read through ({why}), so nothing "
                    "will tell whether a file of it changes",
                    "Nothing of it is lost. Restoring it reads it through first.",
                ),
            )
        return ()

    def skips(self) -> Skips:
        """The scopes of the level as it is now that a copy treats apart: none when its storage
        catalog can't be read, and then all of it is copied, should it be restored one day."""
        try:
            return skips_of(self.scopes())
        except HandlerError as exc:
            if exc.code not in UNREADABLE:
                raise
            return Skips()

    def today(self, passphrase: str, skips: Skips) -> tuple[Holds, tuple[Issue, ...]]:
        """What makes the level as it is now a backup too. A catalog that can't be read is no
        reason to stop: it may be why the level is restored. Nor is a profile of it that has lost
        its secret one to warn of: the command to set it would write over the restored one's. Of a
        level that is gone there are the settings, which the tenant list has."""
        try:
            return self.holds(passphrase, skips)[0], ()
        except HandlerError as exc:
            if exc.code not in UNREADABLE:
                raise
            if exc.code == MISSING:
                return Holds(secrets=b"", skips=skips, **self.settings()), ()
        lost = Issue(
            "SECRETS_NOT_SET_ASIDE",
            "the vault's catalog can't be read, so the level as it was is kept without its secrets",
            "They stay in the OS keyring, under the ids of its profiles: the restore writes over "
            "none that is not the backup's own.",
        )
        return Holds(secrets=b"", skips=skips, **self.settings()), (lost,)

    def put_settings_back(
        self, settings: bytes, mark: Mapping[str, Any]
    ) -> tuple[tuple[Issue, ...], list[Issue]]:
        """The settings, number and colour as the backup has them: what to know of it, and what
        failed, which is told, not raised, as for the secrets."""
        got = self.context.dispatch(SETTINGS, settings, check=False, name=self.tenant.name, **mark)
        if not got.ok:
            return (), [_again(e) for e in got.errors]
        command = f"toft tenant undo-settings {self.tenant.name} {got.report['undo']}"
        return (*_taken_off(got.report["removed"], command), *got.warnings), []

    def put_secrets_back(
        self, blob: bytes | None, before: bytes, passphrase: str
    ) -> tuple[dict[str, Any], list[Issue]]:
        """Each secret under its profile's id, but over none that isn't in the export of the level
        as it was (`before`): what came of it, and what failed. The level is the backup's by now,
        so a failure is told, not raised."""
        none = {"secrets": 0, "kept_secrets": []}
        if blob is None:
            return none, []
        got = self.context.dispatch(SECRETS, (blob, before), check=False, passphrase=passphrase)
        if not got.ok:
            return none, [_again(e) for e in got.errors]
        found = {
            "secrets": len(got.report["restored"]),
            "kept_secrets": got.report["kept"],
            "no_profile": got.report["no_profile"],
            "without_secret": got.report["without_secret"],
            "warnings": got.warnings,
        }
        return found, [_again(e) for e in got.errors]


class TakeSecret(BackupHandler):
    """Take one profile's secret from a backup, in place of the one the OS keyring has now.

    A restore writes over no secret that the level as it was had not: it names the profile, and
    this takes the backup's."""

    name = "backup.take_secret"
    asks_first = (
        "The secret that the OS keyring has for the profile now is replaced, and can't be had back."
    )
    params_cls = TakeSecretParams
    safety_tier = "S2"
    history_keys = ("name", "profile")

    def on_handle(self, request: Request[TakeSecretParams]) -> Outcome:
        p = request.params
        backup = self.level().get(p.name)
        passphrase = needed(p.passphrase, "take-secret NAME PROFILE")
        blob = read_secrets(backup)
        if blob is None:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "SECRET_NOT_IN_BACKUP",
                "the backup has no secrets: the level's vault could not be read when it was made",
                "They are in the OS keyring. Take a secret from another backup: toft backup list.",
            )
        self.context.dispatch(SECRETS, blob, passphrase=passphrase, profile=p.profile)
        return Outcome(report={"name": backup.name, "profile": p.profile})


def _kept(names: Sequence[str], backup: str, *, restored: bool) -> tuple[Issue, ...]:
    """SECRET_KEPT: the OS keyring has a secret for these profiles that is not the backup's, and
    that the level as it was knows nothing of."""
    if not names:
        return ()
    did = "keep" if restored else "would keep"
    commands = "; ".join(f"toft backup take-secret {backup} {n}" for n in names[:3])
    return (
        Issue(
            "SECRET_KEPT",
            f"{len(names)} profile(s) {did} the secret that the OS keyring has now, which is not "
            f"the backup's: {', '.join(names)}",
            "It may be newer, or another TOFT_HOME's, and there is no copy of it. To take the "
            f"backup's instead: {commands}" + (" (and so on)" if len(names) > 3 else "") + ".",
        ),
    )


def _unchecked(backup: Backup) -> tuple[Issue, ...]:
    """BACKUP_UNCHECKED: a replaced level that was never read through (its restore was cut short
    right after it): its restore reads it as it is now."""
    if backup.manifest.listing_sha256 is not None:
        return ()
    return (
        Issue(
            "BACKUP_UNCHECKED",
            f"the restore that set {backup.name} aside was cut short before it had read it "
            "through, so nothing tells whether a file of it changed since",
            "Look at the files you need most once it is restored.",
        ),
    )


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
