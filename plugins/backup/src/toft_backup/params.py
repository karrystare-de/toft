"""Params of the backup operations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.core.params import Params

BACKUP = "backup"  # the `complete` type of a backup's name: `backup.list` lists them
_DRY_RUN = "Only say what it would {}; nothing is written."


def _passphrase(help: str, *, confirm: bool) -> Any:
    return field(
        default=None,
        metadata={
            "help": help,
            "secret": True,
            "confirm": confirm,
            "ask": True,
            "ask_unless": ("dry_run",),  # what is there can be listed without it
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
        "The passphrase the backup was made with. Needed unless --dry-run, which tries it when "
        "it is given.",
        confirm=False,  # a wrong one restores nothing
    )
    incomplete: bool = field(
        default=False,
        metadata={
            "help": "Restore a backup that lacks files too: a dry run says which. What the level "
            "has of them now is kept with it."
        },
    )
    dry_run: bool = _dry_run("restore")


@dataclass(frozen=True, kw_only=True)
class TakeSecretParams(Params):
    name: str = _name()
    profile: str = field(
        metadata={"help": "The profile's name.", "positional": True, "complete": "profile"}
    )
    passphrase: str | None = field(
        default=None,
        metadata={
            "help": "The passphrase the backup was made with.",
            "secret": True,
            "ask": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class PruneParams(Params):
    dry_run: bool = _dry_run("delete")


@dataclass(frozen=True, kw_only=True)
class DeleteParams(Params):
    name: str = _name()
    dry_run: bool = _dry_run("delete")
