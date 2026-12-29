"""Params of the backup operations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.core.params import Params

BACKUP = "backup"  # the `complete` type of a backup's name: `backup.list` lists them
_DRY_RUN = "Only say what it would {}; nothing is written."


def _passphrase(help: str, *, confirm: bool, unless: tuple[str, ...] = ("dry_run",)) -> Any:
    return field(
        default=None,
        metadata={
            "help": help,
            "secret": True,
            "confirm": confirm,
            "ask": True,
            "ask_unless": unless,  # what is there can be listed without it
        },
    )


def _dry_run(what: str) -> Any:
    return field(default=False, metadata={"help": _DRY_RUN.format(what)})


def _name() -> Any:
    return field(
        metadata={
            "help": "The backup's name (toft backup list).",
            "positional": True,
            "complete": BACKUP,
        }
    )


@dataclass(frozen=True, kw_only=True)
class CreateParams(Params):
    passphrase: str | None = _passphrase(
        "Encrypts the vault's secrets in the backup; restoring asks for it, and toft keeps it "
        "nowhere. Needed unless --dry-run.",
        confirm=True,  # a typo in it can't be undone
    )
    dry_run: bool = _dry_run("copy, and its size")


@dataclass(frozen=True, kw_only=True)
class RestoreParams(Params):
    name: str = _name()
    passphrase: str | None = _passphrase(
        "The passphrase the backup was made with. Needed unless --without-secrets, or --dry-run, "
        "which tries it when it is given. A level that was set aside without its secrets has none: "
        "leave it empty.",
        confirm=False,  # a wrong one restores nothing
        unless=("dry_run", "without_secrets"),
    )
    without_secrets: bool = field(
        default=False,
        metadata={
            "help": "Restore everything but the logins' passwords and keys, and ask for no "
            "passphrase, for a backup whose passphrase is lost. A login whose secret is in this "
            "computer's keyring keeps that one, and works if its user is still the backup's (toft "
            "vault test NAME); each of the others needs its secret set again.",
            "asks_first": {
                True: "The logins' passwords and keys do not come back: a login whose secret is "
                "not in this computer's keyring needs it set again."
            },
        },
    )
    incomplete: bool = field(
        default=False,
        metadata={
            "help": "Restore a backup that lacks files too, or has names that this system can't "
            "hold: a dry run says which. What the level has of them now is kept with it."
        },
    )
    dry_run: bool = _dry_run("restore")


@dataclass(frozen=True, kw_only=True)
class TakeSecretParams(Params):
    name: str = _name()
    profile: str | None = field(
        default=None,
        metadata={
            "help": "The profile's name. Without it, every profile whose secret is not in the OS "
            "keyring gets the backup's, and no secret that is there is replaced.",
            "positional": True,
            "complete": "profile",
        },
    )
    passphrase: str | None = field(
        default=None,
        metadata={
            "help": "The passphrase the backup was made with.",
            "secret": True,
            "ask": True,
        },
    )
    dry_run: bool = _dry_run("take, and which secret it would replace")


@dataclass(frozen=True, kw_only=True)
class PruneParams(Params):
    dry_run: bool = _dry_run("delete")


@dataclass(frozen=True, kw_only=True)
class DeleteParams(Params):
    name: str = _name()
    dry_run: bool = _dry_run("delete")
