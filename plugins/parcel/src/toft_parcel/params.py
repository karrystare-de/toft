"""What the parcel's operations take."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath

LEAST = 12  # characters of a password: the file may lie anywhere
ForWhom = Literal["me", "someone"]


def _dry_run(what: str) -> Any:
    return field(default=False, metadata={"help": what})


@dataclass(frozen=True, kw_only=True)
class PlanParams(Params):
    things: list[str] = field(
        metadata={
            "help": "What goes into it: each an artifact's id or name, or one of personal's as "
            "personal:NAME. What a thing needs comes along.",
            "positional": True,
            "complete": "artifact",
            "unrecorded": True,
        }
    )
    for_whom: ForWhom = field(
        metadata={
            "help": "me: for another computer of yours. someone: for somebody else, so what is "
            "yours alone stays out (where a file came from, what you typed and did not save)."
        }
    )


@dataclass(frozen=True, kw_only=True)
class ExportParams(PlanParams):
    to: OutsidePath = field(
        metadata={
            "help": "The folder to write it to: NAME-DATE.toft, or NAME-DATE.toft.zip without a "
            "password.",
            "unrecorded": True,
            "outside": Outside(folder=True, write=True),
        }
    )
    password: str | None = field(
        default=None,
        metadata={
            "help": f"Encrypt it: at least {LEAST} characters (- types it hidden). toft keeps it "
            "nowhere, and without it nobody opens the parcel again. Left out: anyone who has the "
            "file can read it.",
            "secret": True,
            "confirm": True,
            "ask": True,
            "ask_unless": ("dry_run",),
        },
    )
    name: str | None = field(
        default=None,
        metadata={
            "help": "The NAME of the file. Default: the one thing that you asked for; `parcel` for "
            "several, and for one with a password, as anyone can read a file's name.",
            "unrecorded": True,
        },
    )
    dry_run: bool = _dry_run("Say what would be in it, how large it is and how it is called; write "
                             "nothing.")  # fmt: skip


@dataclass(frozen=True, kw_only=True)
class FileParams(Params):
    file: OutsidePath = field(
        metadata={
            "help": "The parcel: a file that toft parcel export made (.toft, .toft.zip).",
            "positional": True,
            "unrecorded": True,
            "outside": Outside(),
        }
    )
    password: str | None = field(
        default=None,
        metadata={
            "help": "The password that it was made with (- types it hidden); one without needs "
            "none.",
            "secret": True,
            "ask_after": ("PARCEL_PASSWORD_NEEDED",),
        },
    )


@dataclass(frozen=True, kw_only=True)
class TakeParams(FileParams):
    names: dict[str, str] = field(
        default_factory=dict,
        metadata={
            "help": "Other names for things whose name is taken here: ID=NAME, or the name it has "
            "in the parcel and the new one.",
            "unrecorded": True,
        },
    )
    dry_run: bool = _dry_run("Say what would become of each thing, and take none in.")


@dataclass(frozen=True, kw_only=True)
class UndoParams(Params):
    run_id: str = field(
        metadata={
            "help": "The run that took the parcel in (`undo` in what it printed), or @last-run.",
            "positional": True,
            "complete": "run",
            "offers": "parcel_change",
        }
    )
    dry_run: bool = _dry_run("Say what would go into the trash, and leave it.")
