"""`create`, `list`, `prune` and `delete`: a level's backups made, shown and deleted."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict

from toft.contracts import Issue, Status
from toft.core.errors import HandlerError
from toft.core.level_backup import Backup, Level, Spared
from toft.core.sizes import Progress
from toft.dispatch import HandlerContext, Outcome, Request
from toft_backup.base import (
    COPIED,
    SHOWN,
    BackupHandler,
    left_out_issue,
    line,
    needed,
    not_everywhere,
    now,
    shortened,
    sized,
    skips_of,
)
from toft_backup.configs import BackupConfig
from toft_backup.params import CreateParams, DeleteParams, PruneParams

LIST = "toft backup list"


class Create(BackupHandler):
    """Back up the level: its catalogs, its files and its secrets. Only the secrets are encrypted.

    The passphrase encrypts them, and toft keeps it nowhere. Whoever can read the backup's folder
    can read the rest: the files, each query's SQL, and the hosts and users of the profiles.
    Its settings (the promote word list) are in it too. What toft or a project's own tools make
    again is skipped: runtimes (but for their runtime.toml), the package store, temp scopes, the
    toolkit's zips and cache, .venv, node_modules and __pycache__. So are the folders, files and
    lake tables in the trash; a document in the trash is in the backup, with its text."""

    name = "backup.create"
    params_cls = CreateParams
    safety_tier = "S1"
    history_keys = ("name", "catalogs", "files", "secrets", "size", "whole", "dry_run")

    def on_handle(self, request: Request[CreateParams]) -> Outcome:
        p = request.params
        level, scopes = self.level(), self.scopes()
        skips = skips_of(scopes, self.context.dispatcher.modules())
        measured = level.measure(skips, opened=p.dry_run)
        report = {
            "level": level.name,
            "dry_run": p.dry_run,
            "dir": str(self.config.dir),
            "catalogs": len(measured.catalogs),
            "files": measured.files.files,
            **sized(measured.bytes),
            "holds": {
                "catalogs": list(measured.catalogs),
                "scopes": [name for kind in COPIED for name in scopes.get(kind, ())],
            },
            "skips": {
                "runtimes": sorted(skips.runtimes),
                "package_stores": sorted(skips.stores),
                "rebuilt": measured.files.skipped[:SHOWN],
                "trash": self.in_trash(),
            },
        }
        if p.dry_run:
            names = self.with_secret()
            report["secrets"], report["holds"]["secrets"] = len(names), list(names)
            report["holds"]["settings"] = self.settings()["setting_sizes"]
            left = [*self.waiting(), *measured.files.left_out]
            warnings = (left_out_issue(left, len(left)),) if left else ()
            warnings += not_everywhere(measured.files.only_here)
            return Outcome(report={"name": None, **report, "whole": not left}, warnings=warnings)
        passphrase = needed(p.passphrase, "toft backup create --passphrase -")
        level.clear_leftovers()
        holds, warnings = self.holds(passphrase, skips)
        progress = Progress(measured.bytes)
        backup = level.make(holds, now(), progress.add)
        progress.finish()
        m = backup.manifest
        report |= {
            "catalogs": len(m.catalogs),
            "files": m.files,
            **sized(m.bytes),
            "secrets": len(m.with_secret),
            "whole": m.whole,
        }
        report["holds"] |= {
            "catalogs": [c.name for c in m.catalogs],
            "secrets": list(m.with_secret),
            "settings": m.settings,
        }
        if not m.whole:
            warnings = (*warnings, left_out_issue(m.left_out, m.left_out_count))
        warnings = (*warnings, *not_everywhere(backup.only_here))
        return Outcome(
            status=Status.SUCCESS if m.whole else Status.PARTIAL,
            report={"name": backup.name, **report},
            warnings=warnings,
            metrics={"bytes": m.bytes, "files": m.files},
        )


class List(BackupHandler):
    """List the level's backups, newest first: when each was made, its size and what it holds.

    One marked `replaced` is the level as it was before a restore. One that is not `whole` lacks
    a file the backup could not copy (`left_out`), or its folder no more has all that was put into
    it (`gone`). `ahead`: it is dated later than now, so a clock was wrong."""

    name = "backup.list"
    reads_only = True
    level_may_be_gone = True
    tables = {
        "backups": {
            "name": str,
            "level": str,
            "made_at": str,
            "bytes": int,
            "size": str,
            "catalogs": int,
            "files": int,
            "secrets": int,
            "whole": bool,
            "left_out": int,
            "gone": str,
            "replaced": bool,
            "elsewhere": bool,
            "needs_passphrase": bool,
            "ahead": bool,
        }
    }

    def on_handle(self, request: Request) -> Outcome:
        level = self.level()
        backups, unreadable = level.found()
        report = {
            "backups": [line(b, level) for b in backups],
            "dir": str(self.config.dir),
            "keep_last": self.config.keep_last,
        }
        warnings = [Issue(u.error.code, f"{u.name}: {u.error.message}", u.error.hint)
                    for u in unreadable]  # fmt: skip
        return Outcome(
            report=report,
            warnings=(
                *warnings,
                *not_there(level, self.config, self.context),
                *not_finished(level),
            ),
            metrics={"backups": len(backups)},
        )


def missed(level: Level, context: HandlerContext) -> bool:
    """Whether the folder that backups go to should be there: its drive is gone, or the level was
    backed up. The first backup makes it, so until then nothing is wrong."""
    if not level.has_drive():
        return True
    made = context.read(
        "runs.list", check=False, operation="backup.create", status="success", limit=1
    )
    return made.ok and bool(made.report["runs"])


def not_there(level: Level, config: BackupConfig, context: HandlerContext) -> tuple[Issue, ...]:
    """BACKUPS_NOT_THERE: the folder that was chosen for the backups is not there, which is no
    sign that there are none."""
    if level.is_there() or not config.is_chosen:
        return ()
    if not missed(level, context):
        return (
            Issue(
                "BACKUPS_NOT_THERE",
                "the folder that backups go to is not there yet",
                "The first backup makes it: toft backup create. If there should be backups in it "
                "already, connect its drive, or choose another folder with TOFT_BACKUP_DIR.",
            ),
        )
    return (
        Issue(
            "BACKUPS_NOT_THERE",
            "the folder that backups go to is not there, so none in it can be seen",
            "Connect its drive, or choose another folder with TOFT_BACKUP_DIR. When it is to begin "
            "anew, the next backup makes it: toft backup create",
        ),
    )


def not_finished(level: Level) -> tuple[Issue, ...]:
    """RESTORE_UNFINISHED: a restore ended before every secret and setting was back that was to
    come back: one that left the secrets out waits for its settings alone."""
    left = level.unfinished()
    if left is None:
        return ()
    if level.has(left.backup):
        fix = f"Run it again, which puts them back: {left.command}"
    else:
        look = "toft vault doctor names each profile whose secret is missing, and how to set it"
        if not left.secrets:
            look = f"toft tenant settings {level.name} shows the settings as they are"
        fix = (
            f"Its backup is gone. {look}. A restore of any other backup (toft backup list) that "
            "ends well ends this too."
        )
    return (
        Issue(
            "RESTORE_UNFINISHED",
            f"the last restore ended before the level's {left.waits_for} were all back",
            fix,
        ),
    )


class Prune(BackupHandler):
    """Delete the level's oldest backups, and keep the newest ones (`keep_last`, 10).

    When none of those is whole, the newest whole one is kept too. The levels that restores
    replaced are never pruned, nor are backups made in another TOFT_HOME or on another
    machine: toft backup delete NAME deletes one. One that a restore still needs, one that is
    being made, and one dated in the future (the clock was wrong) are spared, and named."""

    name = "backup.prune"
    asks_first = "The backups it deletes can't be brought back."
    deletes_for_good = ("backups", "leftovers")
    params_cls = PruneParams
    safety_tier = "S2"
    history_keys = ("deleted", "size", "dry_run")

    def on_handle(self, request: Request[PruneParams]) -> Outcome:
        p = request.params
        level = self.level()
        pruning = level.to_prune(self.config.keep_last, now())
        gone: list[Backup] = []
        errors: list[Issue] = []
        for backup in pruning.old:
            try:
                if not p.dry_run:
                    level.delete(backup)
                gone.append(backup)
            except HandlerError as exc:
                errors.append(Issue(exc.code, f"{backup.name}: {exc.message}", exc.hint))
        leftovers = level.leftovers() if p.dry_run else level.clear_leftovers()
        report = {
            "dry_run": p.dry_run,
            "keep_last": self.config.keep_last,
            "kept": [b.name for b in pruning.keep],
            "spared": [asdict(one) for one in pruning.spared],
            "deleted": len(gone),
            "backups": [line(b, level) for b in gone],
            **sized(sum(b.manifest.bytes for b in gone)),
            "leftovers": leftovers,
        }
        return Outcome(
            status=Status.PARTIAL if errors else Status.SUCCESS,
            report=report,
            warnings=(*not_there(level, self.config, self.context), *_spared(pruning.spared)),
            errors=tuple(errors),
        )


def _spared(spared: Sequence[Spared]) -> tuple[Issue, ...]:
    if not spared:
        return ()
    named = shortened([f"{one.name}: {one.why}" for one in spared], len(spared))
    return (
        Issue(
            "BACKUP_SPARED",
            f"{len(spared)} backup(s) are neither counted nor deleted: {named}",
            "Run a restore that has not ended again, and set the computer's clock right. To delete "
            "one that you need no more: toft backup delete NAME",
        ),
    )


class Delete(BackupHandler):
    """Delete one backup of the level, or the level as it was before a restore."""

    name = "backup.delete"
    asks_first = "The backup is deleted, and can't be brought back."
    deletes_for_good = ()
    params_cls = DeleteParams
    safety_tier = "S2"
    history_keys = ("name", "size", "dry_run")

    def on_handle(self, request: Request[DeleteParams]) -> Outcome:
        p = request.params
        level = self.level()
        backup = level.get(p.name)
        level.refuse_needed(backup)
        if not p.dry_run:
            level.delete(backup)
        return Outcome(report={"dry_run": p.dry_run, **line(backup, level)})
