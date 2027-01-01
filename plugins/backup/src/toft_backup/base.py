"""What the backup operations share: the level's backups (`Level`, which does all that touches
a folder), what the level holds beside its files, and how a backup is reported."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any, cast

from toft.contracts import Issue
from toft.core import ages
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.level_backup import Backup, Holds, Level
from toft.core.level_copy import LeftOut, Shortfall, Skips
from toft.core.paths import FILES
from toft.core.sizes import human_size
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, HandlerContext, ModuleSpec
from toft_backup.configs import BackupConfig
from toft_backup.params import RestoreParams

SHOWN = 20  # how many names a report or a message lists; it counts them all
FEW = 5  # and one that comes with each backup
COPIED = ("folder", "project", "lake")  # the kinds of scope whose files a backup holds


def now() -> datetime:
    return ages.now()


class BackupHandler(Handler):
    module = "backup"
    safety_tier = "S0"

    @property
    def tenant(self) -> TenantContext:
        return cast(TenantContext, self.context.tenant)  # every backup operation needs one

    @property
    def config(self) -> BackupConfig:
        return cast(BackupConfig, self.context.config)  # the Dispatcher checked its class

    def level(self) -> Level:
        """The level's backups; refused when the folder they go to is no place for them."""
        return Level.of(self.tenant, self.config)

    def scopes(self) -> dict[str, list[str]]:
        """The level's scopes by kind, but for the temp ones, whose files are in `temp/`."""
        found: dict[str, list[str]] = {}
        for scope in self.context.read("storage.list").report["scopes"]:
            found.setdefault(scope["kind"], []).append(scope["name"])
        return found

    def in_trash(self) -> int:
        """How many things are in the level's trash, which no backup copies."""
        return len(self.context.read("storage.trash_list").report["trash"])

    def with_secret(self) -> tuple[str, ...]:
        """The names of the profiles that have a secret."""
        profiles = self.context.read("vault.list").report["profiles"]
        return tuple(p["name"] for p in profiles if p["has_secret"])

    def settings(self) -> dict[str, Any]:
        """The level's settings, and a tenant's number and colour, as `Holds` takes them. The
        settings are the call's value, which no run or log keeps."""
        got = self.context.dispatch("tenant.copy_settings", name=self.tenant.name)
        mark = {key: got.report[key] for key in ("number", "colour")}
        return {"settings": got.value, "setting_sizes": got.report["settings"], **mark}

    def waiting(self) -> tuple[LeftOut, ...]:
        """The jobs that have ended and wait for a session of their environment: what each made
        is in its temp scope alone, which no backup copies."""
        return tuple(
            LeftOut(
                f"job {job['run_id']} ({job['operation']})",
                "it has ended, and what it made waits for a session"
                + (f" with environment {job['environment']}" if job["environment"] else ""),
            )
            for job in waiting_jobs(self.context)
        )

    def holds(self, passphrase: str, skips: Skips) -> tuple[Holds, tuple[Issue, ...]]:
        """The vault's secrets, encrypted with `passphrase`, and who has one, with a warning
        for a profile whose secret is gone; the settings; and what no copy has. The export's
        bytes are the call's value, which no run or log keeps."""
        names = self.with_secret()
        got = self.context.dispatch("vault.export", passphrase=passphrase)
        gone = tuple(got.report["needs_secret"])
        holds = Holds(
            secrets=got.value,
            with_secret=tuple(n for n in names if n not in gone),
            needs_secret=gone,
            skips=skips,
            left_out=self.waiting(),
            **self.settings(),
        )
        return holds, got.warnings


def waiting_jobs(context: HandlerContext) -> list[dict[str, Any]]:
    """The level's jobs that have ended with their session gone, and that no session collected
    yet; none when a damaged catalog can't tell."""
    listed = context.read("sessions.waiting_jobs", check=False)
    return listed.report["jobs"] if listed.ok else []


def skips_of(scopes: Mapping[str, Sequence[str]], modules: Iterable[ModuleSpec]) -> Skips:
    """The scopes a copy treats apart, of the level's `scopes` by kind, and what the `modules` make
    again in their own."""
    return Skips(
        runtimes=frozenset(scopes.get("runtime", ())),
        stores=frozenset(scopes.get("store", ())),
        projects=frozenset(scopes.get("project", ())),
        lakes=frozenset(scopes.get("lake", ())),
        made_again=frozenset(f"{m.scope}/{folder}" for m in modules for folder in m.made_again),
    )


def as_typed(p: RestoreParams, **changed: Any) -> str:
    """The restore that `p` asks for as a command, with what is `changed`: a hint that drops a word
    of the call it is about sends its reader to a refusal for that word."""
    p = replace(p, **changed)
    words = {
        "--incomplete": p.incomplete,
        "--without-secrets": p.without_secrets,
        "--passphrase -": p.passphrase,
        "--dry-run": p.dry_run,
    }
    return " ".join(
        ["toft backup restore", p.name, *(word for word, given in words.items() if given)]
    )


def without_them(p: RestoreParams) -> str:
    """The way to restore the backup for who lost its passphrase, and what it costs."""
    return (
        "Without a passphrase, this restores everything but the logins' passwords and keys: "
        f"{as_typed(p, passphrase=None, without_secrets=True)}. A login whose secret is not in "
        "this computer's keyring then needs it set again."
    )


def needed(passphrase: str | None, command: str) -> str:
    """The passphrase, or PASSPHRASE_REQUIRED, whose hint has the `command` that gives it."""
    if passphrase:
        return passphrase
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "PASSPHRASE_REQUIRED",
        "a backup's secrets are encrypted with a passphrase, and none was given",
        f"Give it: {command} asks for it, typed hidden (in Python, the parameter `passphrase`).",
    )


def sized(count: int) -> dict[str, Any]:
    return {"bytes": count, "size": human_size(count)}


def line(backup: Backup, level: Level) -> dict[str, Any]:
    """A backup as `list` shows it."""
    m = backup.manifest
    return {
        "name": backup.name,
        "level": m.level,
        "made_at": m.made_at,
        **sized(m.bytes),
        "catalogs": len(m.catalogs),
        "files": m.files,
        "secrets": len(m.with_secret),
        "whole": backup.whole,
        "left_out": m.left_out_count,
        "gone": ", ".join(backup.gone) or None,
        "replaced": m.replaced,
        "elsewhere": not level.is_from_here(backup),
        "needs_passphrase": m.has_secrets,  # else there is nothing in it to open
        "ahead": m.made_at > stamp(now()),
    }


def left_out_issue(left: Sequence[LeftOut], count: int) -> Issue:
    """BACKUP_LEFT_OUT: what of the level is not in the copy, each with why."""
    return Issue(
        "BACKUP_LEFT_OUT",
        f"{count} file(s) or folder(s) of the level are not in the backup: {_named(left, count)}",
        "Close the programs that use them, replace a link by what it leads to, and open a session "
        "with a waiting job's environment, which puts in place what it made; then back up again: "
        "toft backup create",
    )


def not_everywhere(names: Sequence[LeftOut]) -> tuple[Issue, ...]:
    """NAMES_NOT_HELD_ELSEWHERE: what of a level has a name that some other system can't hold. The
    backup has it all, and here it comes back."""
    if not names:
        return ()
    return (
        Issue(
            "NAMES_NOT_HELD_ELSEWHERE",
            f"{len(names)} name(s) of the level are for this system alone, and another can't hold "
            f"them: {_named(names, len(names), FEW)}",
            "The backup has them, and here they come back. A restore on another system may leave "
            "them out: before you move there, rename them, then back up again.",
        ),
    )


def short_issues(backup: Backup, short: Shortfall) -> tuple[Issue, ...]:
    """What a restore of `backup` does not bring back, each with why: BACKUP_LEFT_OUT for what the
    backup lacks, from the start or since, NAMES_NOT_HELD_HERE for what this system can't name."""
    m, said = backup.manifest, []
    if lost := m.left_out_count + len(short.gone):
        whose = (
            "that level's own folder" if m.replaced else "the level as it was before the restore"
        )
        left = (*m.left_out[:SHOWN], *short.gone[:SHOWN])
        said.append(
            Issue(
                "BACKUP_LEFT_OUT",
                f"{lost} file(s) or folder(s) do not come back, as the backup lacks them: "
                + _named(left, lost),
                f"What there is of them stays in {whose}: toft backup list shows it (replaced).",
            )
        )
    if short.unheld:
        count = len(short.unheld)
        said.append(
            Issue(
                "NAMES_NOT_HELD_HERE",
                f"{count} file(s) or folder(s) do not come back, as this system can't hold their "
                f"names: {_named(short.unheld, count)}",
                "Nothing is wrong with the backup: another system made it. To have them here too, "
                "rename them there, back up again, and restore that one.",
            )
        )
    return tuple(said)


def refuse_short(backup: Backup, short: Shortfall, p: RestoreParams) -> None:
    """The first of `short_issues` as an error that has them all, BACKUP_NOT_WHOLE for what the
    backup lacks, unless the call `p` says that they may stay out."""
    said = short_issues(backup, short)
    if not said or p.incomplete:
        return
    lacks = said[0].code == "BACKUP_LEFT_OUT"
    hints = [f"To restore all else: {as_typed(p, incomplete=True)}."]
    if lacks:
        hints.append("toft backup list shows which backups are whole.")
    if short.unheld:
        hints.append(said[-1].hint or "")
    raise HandlerError(
        ErrorCategory.CONFLICT,
        "BACKUP_NOT_WHOLE" if lacks else said[0].code,
        f"nothing was restored: {'; '.join(one.message for one in said)}",
        " ".join(hints),
    )


def with_short(report: dict[str, Any], backup: Backup, short: Shortfall) -> dict[str, Any]:
    """A backup's `line` as a restore says it: with what files of it are gone too, which `list` does
    not look for, and with each thing that stays out and why (a backup names the first `NAMED` that
    it lacks from the start), as the messages name the first `SHOWN` alone."""
    out = (*backup.manifest.left_out, *short.gone, *short.unheld)
    gone = [*backup.gone, *(f"{FILES}/{one.path}" for one in short.gone)]
    return report | {
        "whole": backup.whole and short == Shortfall(),
        "left_out": backup.manifest.left_out_count + len(short.gone) + len(short.unheld),
        "gone": shortened(gone, len(gone), between=", ") or None,
        "not_restored": [{"path": as_text(one.path), "why": as_text(one.why)} for one in out],
    }


def _named(left: Sequence[LeftOut], count: int, most: int = SHOWN) -> str:
    return shortened([f"{as_text(one.path)}: {as_text(one.why)}" for one in left], count, most)


def as_text(name: str) -> str:
    """A name as text that any output takes: on some system half a character may be in one."""
    return name.encode("utf-8", "replace").decode("utf-8")


def shortened(names: Sequence[str], count: int, most: int = SHOWN, *, between: str = "; ") -> str:
    """`a; b; and 3 more`: the first `most` of `names`, which are `count` in all."""
    rest = f"{between}and {count - most} more" if count > most else ""
    return between.join(names[:most]) + rest
