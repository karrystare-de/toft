"""`backup.restore`: a level put back as a backup has it, or left as it is.

The steps, and what a kill at each one leaves, are in the design ("Settled when it was built
(ticket 79): the restore"); the core module `level_swap` makes the change. The level as it was
is set aside, never deleted."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError, add_hint
from toft.core.level_backup import SECRETS as EXPORT
from toft.core.level_backup import (
    Backup,
    Holds,
    Level,
    read_catalog,
    read_secrets,
    read_settings,
)
from toft.core.level_copy import UNREADABLE, Shortfall, Skips, carry_over
from toft.core.level_swap import Unfinished
from toft.core.personal import MISSING
from toft.core.sizes import Progress
from toft.dispatch import Outcome, Request
from toft_backup.base import (
    BackupHandler,
    as_typed,
    line,
    needed,
    now,
    refuse_short,
    short_issues,
    skips_of,
    with_short,
    without_them,
)
from toft_backup.holders import holders, in_use
from toft_backup.params import RestoreParams, TakeSecretParams

SECRETS, SETTINGS = "vault.restore_secrets", "tenant.restore_settings"
NO_PROFILE = "SECRET_WITHOUT_PROFILE"
SECRETS_HERE, NOTE_SECRETS = "vault.secrets_here", "vault.note_secrets"


@dataclass(frozen=True)
class Checked:
    """A backup that can be restored: the passphrase that opens its `secrets`, which are None when
    the restore brings none back; its settings, and the tenant's number and colour (`mark`).
    `copies`: `_copies_since` the level was set aside, when it has none of its own."""

    backup: Backup
    passphrase: str | None
    secrets: bytes | None
    settings: bytes
    mark: Mapping[str, Any]
    copies: Mapping[str, str]


class Restore(BackupHandler):
    """Put the level back as a backup has it: its catalogs, files, secrets and settings.

    The level as it is now is kept: toft backup list shows it as `replaced`, and restoring that
    one undoes this. Runtimes are built again from their runtime.toml when they are next used.
    Nobody else may have the level open: another session, a job, JupyterLab. Without the
    passphrase, --without-secrets restores everything but the logins' passwords and keys."""

    name = "backup.restore"
    asks_first = (
        "The backup takes the place of the level as it is now. That one is kept, and toft backup "
        "list shows it as replaced."
    )
    params_cls = RestoreParams
    safety_tier = "S2"
    needs_level_alone = True
    level_may_be_gone = True
    history_keys = (
        "name", "replaced", "replaced_level", "catalogs", "files", "secrets", "without_secrets",
        "size", "dry_run",
    )  # fmt: skip

    def on_handle(self, request: Request[RestoreParams]) -> Outcome:
        p = request.params
        if p.passphrase and p.without_secrets:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "pass a passphrase or without_secrets, not both",
                "Leave --without-secrets out to have the logins' passwords and keys back too, or "
                "--passphrase to restore without them.",
            )
        level = self.level()
        backup = level.get(p.name)
        short = level.lacks(backup)
        if not p.dry_run:
            refuse_short(backup, short, p)
        # of no use to a restore that brings no secret back: it writes over none either
        passphrase, blob = None, None
        other: Mapping[str, Any] = {}
        if not p.without_secrets and backup.manifest.has_secrets:
            with _or_without_them(backup, p):
                blob, passphrase = read_secrets(backup), p.passphrase
                if not p.dry_run:
                    needed(passphrase, as_typed(p, passphrase="-"))
                if passphrase:  # a wrong one ends it here
                    args = {"passphrase": passphrase, "dry_run": True}
                    other = self.context.dispatch(SECRETS, blob, **args).report
        settings = read_settings(backup)
        mark = {"number": backup.manifest.number, "colour": backup.manifest.colour}
        would = self.context.dispatch(SETTINGS, settings, name=level.name, **mark, dry_run=True)
        found = holders(self.context, request)
        if found and not p.dry_run:
            raise in_use(found)
        level.refuse_blocked()
        level.room_to_restore(backup)
        report = self.report(backup, level, dry_run=p.dry_run) | {"without_secrets": blob is None}
        report = with_short(report, backup, short)
        copies = _copies_since(level, backup)
        if p.dry_run:
            busy = (Issue.from_error(in_use(found)),) if found else ()
            gone = (*_taken_off(would.report["removed"], None), *would.warnings)
            known = (*self.of_backup(backup, short), *_unchecked(backup))
            kept = _of_others(other, backup.name, aside=None)
            if blob is None:
                logins, kept = self.logins(backup, restored=False)
                report |= {"secrets": 0, **logins}
                older = _may_be_older(copies, logins)
                kept = (*older, *kept, *self.left_here(restored=False))
            return Outcome(report=report, warnings=(*busy, *known, *gone, *kept))
        checked = Checked(backup, passphrase, blob, settings, mark, copies)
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

    def of_backup(self, backup: Backup, short: Shortfall) -> tuple[Issue, ...]:
        """What to know of the backup itself: what of it does not come back, or that a module that
        is not here kept a catalog in it."""
        names = [c.name for c in backup.manifest.catalogs]
        return (*short_issues(backup, short), *self.unknown(names))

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
        backup, brings = checked.backup, checked.secrets is not None
        classes, skips = self.classes(), self.skips()
        size = backup.manifest.bytes + level.measure(skips).bytes
        progress, unchecked = Progress(size), _unchecked(backup)
        with level.restoring() as swap, level.using(backup):
            if unchecked:
                backup = level.seal(backup)
                refuse_short(backup, Shortfall(), request.params)  # only now it is known
            short = level.stage(swap, backup, classes, progress.add)
            refuse_short(backup, short, request.params)  # what went since, or this disk alone says
            swap.close(backup.name, secrets=brings)
            if found := holders(self.context, request):  # again: nobody can come in now
                raise in_use(found)
            holds, noted = self.today(checked.passphrase, skips)
            aside = level.set_aside(swap, holds, now())
            unread = carry_over(swap.catalogs, swap.today, classes)
            swap.swap(holds.skips.stores)
            gone, refused = self.put_settings_back(checked)
            secrets, problems = self.put_secrets_back(checked, holds.secrets)
            problems = [*refused, *problems]
            if problems:
                swap.stop()
            else:
                swap.finish()
            unread_through = self.read_through(level, aside, progress)
            progress.finish()
        logins: tuple[Issue, ...] = ()
        if not brings:  # last: a keyring that asks its owner something holds nobody up
            found_here, logins = self.logins(backup, restored=True)
            secrets |= found_here
            logins = (*_may_be_older(checked.copies, found_here), *logins)
        # the words first: the console's notice has the first alone, and they can wait an hour
        warnings = [
            *gone, *self.of_backup(backup, short), *unchecked, *logins, *noted,
            *secrets.pop("warnings", ()),
            *_of_others(secrets.pop("others", {}), backup.name, aside=aside),
            *_unread(unread), *unread_through,
        ]  # fmt: skip
        whole = not problems and backup.manifest.whole and short == Shortfall()
        report = with_short(report, backup, short)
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

    def today(self, passphrase: str | None, skips: Skips) -> tuple[Holds, tuple[Issue, ...]]:
        """What makes the level as it is now a backup too. A catalog that can't be read is no
        reason to stop: it may be why the level is restored. Nor is a profile of it that has lost
        its secret one to warn of: the command to set it would write over the restored one's. Of a
        level that is gone there are the settings, which the tenant list has. A restore that brings
        no secrets back has no passphrase to make a copy of today's with, and needs none: they stay
        where they are, and nothing writes over them."""
        if passphrase is not None:
            try:
                return self.holds(passphrase, skips)[0], ()
            except HandlerError as exc:
                if exc.code not in UNREADABLE:
                    raise
        return Holds(secrets=b"", skips=skips, **self.settings()), self.left_here(restored=True)

    def left_here(self, *, restored: bool) -> tuple[Issue, ...]:
        """SECRETS_NOT_SET_ASIDE: the level as it is now is kept without a copy of the secrets that
        its profiles have, and where they are. Nothing of a level that has none, or is gone."""
        try:
            names = self.with_secret()
        except HandlerError as exc:
            if exc.code not in UNREADABLE:
                raise
            if exc.code == MISSING:
                return ()
            why = "the vault's catalog can't be read, so the level as it was is kept without its"
            stay = "Those that are in the OS keyring stay there, under the ids of its profiles: "
            stay += "the restore writes over none that is not the backup's own."
            return (Issue("SECRETS_NOT_SET_ASIDE", f"{why} secrets", stay),)
        if not names:
            return ()
        return (
            Issue(
                "SECRETS_NOT_SET_ASIDE",
                f"the level as it was {'is' if restored else 'would be'} kept without a copy of "
                f"the secrets that {len(names)} of its profile(s) log in with",
                "What this computer's OS keyring has of them stays there: this restore changes "
                "none of it. So here it needs no passphrase to go back to that level (toft backup "
                "list shows it as replaced), until a restore with a passphrase puts other secrets "
                "into the keyring.",
            ),
        )

    def logins(self, backup: Backup, *, restored: bool) -> tuple[dict[str, Any], tuple[Issue, ...]]:
        """What a restore that brings no secret back leaves its profiles with: which have theirs in
        this computer's keyring, and the command that sets each other's. Before the restore the
        backup's own catalog says whose they are, as the level may have others by the same names.
        After it the level's vault notes which have none."""
        none = {"secrets_here": [], "without_secret": [], "set_secret": [], "secrets_untold": []}
        image = None if restored else read_catalog(backup, "vault")
        if image is None and not restored:
            return none, ()
        try:
            op = NOTE_SECRETS if restored else SECRETS_HERE
            got = self.context.dispatch(op, image, check=False)
        except KeyboardInterrupt:
            if not restored:
                raise
            names = list(self.with_secret())  # the level is the backup's by now: say so
            return none | {"secrets_untold": names}, _not_asked(names)
        if not got.ok:  # a damaged catalog: the restore says so, or has said it
            return none, got.errors
        here, lacks, untold = (got.report[key] for key in ("here", "lacks", "untold"))
        found = {
            "secrets_here": here,
            "without_secret": list(lacks),
            "set_secret": [{"profile": n, "command": c} for n, c in lacks.items()],
            "secrets_untold": untold,
        }
        said = tuple(_untold(w, untold) for w in got.warnings)
        return found, (*_to_set(lacks, backup, restored=restored), *said)

    def put_settings_back(self, checked: Checked) -> tuple[tuple[Issue, ...], list[Issue]]:
        """The settings, number and colour as the backup has them: what to know of it, and what
        failed, which is told, not raised, as for the secrets."""
        args = {"name": self.tenant.name, **checked.mark}
        got = self.context.dispatch(SETTINGS, checked.settings, check=False, **args)
        if not got.ok:
            return (), _again(got.errors, checked)
        command = f"toft tenant undo-settings {self.tenant.name} {got.report['undo']}"
        return (*_taken_off(got.report["removed"], command), *got.warnings), []

    def put_secrets_back(
        self, checked: Checked, before: bytes
    ) -> tuple[dict[str, Any], list[Issue]]:
        """Each secret under its profile's id, but over none that isn't in the export of the level
        as it was (`before`): what came of it, and what failed. The level is the backup's by now,
        so a failure is told, not raised."""
        none = {"secrets": 0, "replaced_secrets": [], "kept_secrets": []}
        if checked.secrets is None:
            return none, []
        args = {"passphrase": checked.passphrase}
        got = self.context.dispatch(SECRETS, (checked.secrets, before), check=False, **args)
        if not got.ok:
            return none, _again(got.errors, checked)
        found = {
            "secrets": len(got.report["restored"]),
            "replaced_secrets": got.report["replaced"],
            "kept_secrets": got.report["kept"],
            "no_profile": got.report["no_profile"],
            "without_secret": got.report["without_secret"],
            "warnings": got.warnings,
            "others": got.report,
        }
        return found, _again(got.errors, checked)


class TakeSecret(BackupHandler):
    """Take one profile's secret from a backup, or those of all the profiles that have none now.

    A restore writes over no secret that the level as it was had not: it names the profile, and
    this takes the backup's, in place of the one that the OS keyring has. Without a profile it
    replaces none: after a restore --without-secrets it has all that are missing back, once the
    passphrase is found."""

    name = "backup.take_secret"
    asks_first = (
        "The secret that the OS keyring has for the profile now is replaced, and can't be had "
        "back. Without a profile, only those that have none get the backup's."
    )
    deletes_for_good = ("replaced",)
    params_cls = TakeSecretParams
    safety_tier = "S2"
    history_keys = ("name", "profile", "dry_run")

    def on_handle(self, request: Request[TakeSecretParams]) -> Outcome:
        p = request.params
        backup = self.level().get(p.name)
        passphrase = needed(p.passphrase, "toft backup take-secret NAME --passphrase -")
        blob = read_secrets(backup)
        if blob is None:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "SECRET_NOT_IN_BACKUP",
                "the backup has no secrets in it: a restore set that level aside without them",
                "They stayed in the OS keyring of the computer it was on. Take a secret from "
                "another backup: toft backup list.",
            )
        opened = {"passphrase": passphrase, "dry_run": p.dry_run}
        report: dict[str, Any] = {"name": backup.name, "dry_run": p.dry_run}
        if p.profile is not None:
            got = self.context.dispatch(SECRETS, blob, **opened, profile=p.profile)
            return Outcome(
                report={**report, "profile": p.profile, "replaced": got.report["replaced"]}
            )
        # beside no other export: what the keyring has is then newer for all toft knows, and stays
        got = self.context.dispatch(SECRETS, (blob, b""), check=False, **opened)
        if not got.report:
            return Outcome(got.status, report, got.warnings, got.errors)
        taken = [n for n in got.report["restored"] if n not in got.report["had"]]
        kept = got.report["kept"]
        report |= {"restored": taken, "replaced": [], "kept_secrets": kept}
        said = [w for w in got.warnings if w.code != NO_PROFILE]  # its words are a restore's
        said += [*_no_profile(got.report["no_profile"]), *_kept(kept, backup.name, restored=True)]
        return Outcome(got.status, report, tuple(said), got.errors)


@contextmanager
def _or_without_them(backup: Backup, p: RestoreParams) -> Iterator[None]:
    """A refusal over the backup's secrets says how to restore the rest without them, where the
    rest is there."""
    try:
        yield
    except HandlerError as exc:
        if not {*backup.gone} - {EXPORT}:
            add_hint(exc, without_them(p))
        raise


def _no_profile(names: Sequence[str]) -> tuple[Issue, ...]:
    """SECRET_WITHOUT_PROFILE: the secrets that no profile of the level is there for any more."""
    if not names:
        return ()
    return (
        Issue(
            NO_PROFILE,
            f"the level has no longer the profile(s) that {len(names)} secret(s) of the backup "
            f"belong to: {', '.join(names)}",
            "To use such a login again, add its profile with toft vault add, and give it its "
            "secret. One of the same name that was added since has a secret of its own.",
        ),
    )


def _to_set(lacks: Mapping[str, str], backup: Backup, *, restored: bool) -> tuple[Issue, ...]:
    """NEEDS_SECRET: the profiles whose secret is not on this computer, by the command that sets
    each."""
    if not lacks:
        return ()
    commands = _commands(lacks.values())
    found = (
        f". Once the passphrase is found, this takes all that are missing: toft backup "
        f"take-secret {backup.name}"
    )
    return (
        Issue(
            "NEEDS_SECRET",
            f"{len(lacks)} profile(s) {'are' if restored else 'would be'} left without the secret "
            f"they need: {', '.join(lacks)}",
            f"Set each one's secret: {commands}{found if backup.manifest.has_secrets else ''}",
        ),
    )


def _not_asked(names: Sequence[str]) -> tuple[Issue, ...]:
    """KEYRING_NOT_ASKED: the restore was through when its last look was stopped."""
    why = "the look into the OS keyring was stopped"
    asked = Issue("KEYRING_NOT_ASKED", why, "The restore itself was through by then.")
    return (_untold(asked, names),) if names else ()


def _untold(warning: Issue, names: Sequence[str]) -> Issue:
    """The keyring's own refusal, with the profiles that it leaves in doubt."""
    if not names:
        return warning
    return Issue(
        warning.code,
        f"{warning.message}, so toft can't tell whether {len(names)} profile(s) have their secret "
        f"on this computer: {', '.join(names)}",
        f"{warning.hint} Then toft vault doctor names those that need it set again.",
    )


def _copies_since(level: Level, backup: Backup) -> dict[str, str]:
    """For a level that was set aside without a copy of its secrets: the profiles that a level which
    was set aside later has one of, each with the first such level. The restore that set that one
    aside put a backup's secrets into the keyring, and it has those from before them all."""
    copies: dict[str, str] = {}
    if backup.manifest.has_secrets:
        return copies
    for one in reversed(level.found()[0]):  # the oldest first
        m = one.manifest
        if m.replaced and m.made_at > backup.manifest.made_at:
            for name in m.with_secret:
                copies.setdefault(name, one.name)
    return copies


def _may_be_older(copies: Mapping[str, str], logins: Mapping[str, Any]) -> tuple[Issue, ...]:
    """SECRET_MAY_BE_OLDER: a restore since the level was set aside put a backup's secrets into the
    keyring, which its logins use too. Nothing of a secret is kept that could tell whether they are
    others than before."""
    names = {*logins["secrets_here"], *logins["without_secret"], *logins["secrets_untold"]}
    has = {name: copies[name] for name in names if name in copies}
    if not has:
        return ()
    commands = _commands(f"toft backup take-secret {has[name]} {name}" for name in sorted(has))
    return (
        Issue(
            "SECRET_MAY_BE_OLDER",
            f"a restore since this level was set aside put a backup's secrets into the OS keyring, "
            f"so {len(has)} of its profile(s) may log in with an older one: "
            f"{', '.join(sorted(has))}",
            f"toft vault test NAME says whether a login works. If not, the secret from before that "
            f"restore is in the level it set aside: {commands}.",
        ),
    )


def _commands(commands: Iterable[str]) -> str:
    """The first three of them."""
    every = list(commands)
    return "; ".join(every[:3]) + (" (and so on)" if len(every) > 3 else "")


def _of_others(report: Mapping[str, Any], backup: str, *, aside: str | None) -> tuple[Issue, ...]:
    """What `vault.restore_secrets` says of the profiles that had another secret than the
    backup's. `aside`: the level as it was before; None before the restore."""
    replaced, kept = report.get("replaced", ()), report.get("kept", ())
    return (*_replaced(replaced, aside), *_kept(kept, backup, restored=aside is not None))


def _replaced(names: Sequence[str], aside: str | None) -> tuple[Issue, ...]:
    """SECRET_REPLACED: the backup's secret took the place of another one, which may be the newer,
    and which is in the level that the restore set aside."""
    if not names:
        return ()
    if aside is None:
        message = f"{len(names)} profile(s) would get the backup's secret in place of another one"
        there = "goes into the level that the restore sets aside"
    else:
        message = f"{len(names)} profile(s) have the backup's secret now, in place of another one"
        there = f"is in {aside}, the level that this restore set aside"
    commands = _commands(f"toft backup take-secret {aside or 'NAME'} {n}" for n in names)
    return (
        Issue(
            "SECRET_REPLACED",
            f"{message}: {', '.join(names)}",
            f"The one from before {there}, under the same passphrase. toft vault test says whether "
            f"a login works; if it needs the one from before: {commands}.",
        ),
    )


def _kept(names: Sequence[str], backup: str, *, restored: bool) -> tuple[Issue, ...]:
    """SECRET_KEPT: the OS keyring has a secret for these profiles that is not the backup's, and
    that the level as it was knows nothing of."""
    if not names:
        return ()
    did = "keep" if restored else "would keep"
    commands = _commands(f"toft backup take-secret {backup} {n}" for n in names)
    return (
        Issue(
            "SECRET_KEPT",
            f"{len(names)} profile(s) {did} the secret that the OS keyring has now, which is not "
            f"the backup's: {', '.join(names)}",
            "It may be newer, or another TOFT_HOME's, and there is no copy of it. To take the "
            f"backup's instead: {commands}.",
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


def _again(errors: Sequence[Issue], checked: Checked) -> list[Issue]:
    left = Unfinished(checked.backup.name, checked.secrets is not None)
    fix = (
        "The catalogs and files are restored. Once it is fixed, restore again to put the "
        f"{left.waits_for} back too: {left.command}"
    )
    return [Issue(e.code, e.message, f"{e.hint or ''} {fix}".strip()) for e in errors]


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
