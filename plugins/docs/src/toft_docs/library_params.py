"""Params of the library's operations (light: no driver).

A library file's title, its name, where it came from and where it was on disk are the owner's: run
history keeps none of them (`unrecorded`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft_docs.params import LISTED

LIBRARY_FILE = "library_file"  # the artifact type, and the `complete` type: the titles
TRASHED_FILE = "trashed_library_file"  # those that are to be brought back, by their ids
MISSING_FILE = "missing_library_file"  # and those whose file is gone
SOURCE_MAX = 1000
TITLE_HELP = "Its title: one line, that of no other library file here, but for one in the trash."
SOURCE_HELP = "Where it came from: an address, a book, who sent it."

FILE: dict[str, Any] = {
    "help": "A library file: its title in any case, its id, or @last.",
    "positional": True,
    "complete": LIBRARY_FILE,
    "unrecorded": True,
}


def _tags() -> Any:
    return field(
        default=None,
        metadata={
            "help": "Tags, comma-separated or one a flag; nest one with / (oracle/scn).",
            "complete": "tag",
            "unrecorded": True,
        },
    )


def _mode() -> Any:
    return field(
        default="copy",
        metadata={
            "help": "copy leaves the file as it is; move takes it into the library.",
            "asks_first": {"move": "The file is no longer where it was afterwards."},
        },
    )


def _take_over() -> Any:
    return field(
        default=False,
        metadata={
            "help": "Have the documents that show another library file by this title, one in the "
            "trash say, show this one."
        },
    )


def _confirm() -> Any:
    return field(
        default=False,
        metadata={"help": "Copy without asking, however large (a terminal asks above 1 GiB)."},
    )


@dataclass(frozen=True, kw_only=True)
class LibraryParams(Params):
    file: str = field(metadata=FILE)


@dataclass(frozen=True, kw_only=True)
class ReadLibraryParams(LibraryParams):
    file: str = field(
        metadata=FILE
        | {"help": f"{FILE['help']} From a tenant, personal:TITLE is one of personal's."}
    )


@dataclass(frozen=True, kw_only=True)
class DetailsParams(Params):
    """What the owner says of a file as they add it."""

    title: str | None = field(
        default=None,
        metadata={
            "help": f"{TITLE_HELP} Default: the file's name, with a number after it when "
            "another one has that, or documents show one in the trash by it.",
            "unrecorded": True,
        },
    )
    source: str | None = field(
        default=None,
        metadata={"help": f"{SOURCE_HELP} Default: where the file was.", "unrecorded": True},
    )
    tags: list[str] | None = _tags()
    description: str | None = field(
        default=None, metadata={"help": "What it is about.", "unrecorded": True}
    )
    take_over: bool = _take_over()
    unsorted: bool = field(
        default=False,
        metadata={"help": "It waits in the inbox to be sorted.", "internal": True},
    )


@dataclass(frozen=True, kw_only=True)
class LibraryAddParams(DetailsParams):
    file: OutsidePath = field(
        metadata={
            "help": "A file outside toft, of any type. It stays where it is, unless --mode move.",
            "positional": True,
            "unrecorded": True,  # its name is the title
            "outside": Outside(write=True),  # a move takes it away, nothing else changes it
        }
    )
    mode: Literal["copy", "move"] = _mode()
    confirm: bool = _confirm()
    dry_run: bool = field(
        default=False,
        metadata={"help": "Say what would be added, its size and whether it would ask; add none."},
    )


@dataclass(frozen=True, kw_only=True)
class LibraryPutBackParams(LibraryParams):
    file: str = field(metadata=FILE | {"offers": MISSING_FILE})
    path: OutsidePath = field(
        metadata={
            "help": "The same file, outside toft: a copy, under any name. It stays where it is, "
            "unless --mode move.",
            "positional": True,
            "unrecorded": True,
            "outside": Outside(write=True),
        }
    )
    mode: Literal["copy", "move"] = _mode()
    confirm: bool = _confirm()
    dry_run: bool = field(
        default=False, metadata={"help": "Only say whether it is the same file; put none back."}
    )


@dataclass(frozen=True, kw_only=True)
class LibraryPutParams(DetailsParams):
    name: str = field(
        metadata={
            "help": "The name of the file that the bytes are, with its ending.",
            "unrecorded": True,
        }
    )
    bytes: int | None = field(
        default=None, metadata={"help": "How many there are, when the value is read as it comes."}
    )
    confirm: bool = field(
        default=False, metadata={"help": "The owner was asked about a file of this size."}
    )
    file: str | None = field(
        default=None,
        metadata={
            "help": "The library file these are the missing file of. Default: a new one.",
            "unrecorded": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class LibraryLookParams(Params):
    path: OutsidePath = field(
        metadata={"help": "A file outside toft.", "unrecorded": True, "outside": Outside()}
    )


@dataclass(frozen=True, kw_only=True)
class LibraryPlanParams(Params):
    files: list[dict[str, Any]] = field(
        metadata={
            "help": "The files that are to be added: each its `name` and `bytes`, and, if known, "
            "its `sha256` and the `title` it is to have.",
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class LibraryListParams(Params):
    title: str | None = field(
        default=None,
        metadata={
            "help": "Words of the title, in any order and case, with or without their marks.",
            "unrecorded": True,
        },
    )
    kind: Literal["image", "pdf", "text", "other"] | None = field(
        default=None, metadata={"help": "Only images, PDFs, texts, or what is none of them."}
    )
    tags: list[str] | None = field(
        default=None,
        metadata={
            "help": "Only those with each of these tags, or one nested under it.",
            "complete": "tag",
            "unrecorded": True,
        },
    )
    status: Literal["active", "archived", "trashed", "all"] = field(
        default="active",
        metadata={
            "help": "Only this status (default active); all has every one but those in the trash."
        },
    )
    level: Literal["tenant", "personal"] | None = field(
        default=None,
        metadata={"help": "Only this level's. Default: the tenant's and personal's."},
    )
    limit: int = field(default=LISTED, metadata={"help": "At most this many, the newest first."})


@dataclass(frozen=True, kw_only=True)
class LibraryRenameParams(LibraryParams):
    to: str = field(
        metadata={
            "help": "The new title: one line, that of no other library file here, but for one in "
            "the trash.",
            "positional": True,
            "unrecorded": True,
        }
    )
    dry_run: bool = field(
        default=False,
        metadata={"help": "Only list the documents whose text would say the new title."},
    )
    take_over: bool = _take_over()


@dataclass(frozen=True, kw_only=True)
class LibrarySourceParams(LibraryParams):
    source: str = field(
        metadata={
            "help": f"{SOURCE_HELP} Empty takes it off.",
            "positional": True,
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class LibraryRestoreParams(LibraryParams):
    file: str = field(metadata=FILE | {"offers": TRASHED_FILE})
    as_: str | None = field(
        default=None,
        metadata={
            "help": "Bring it back under this title, when another one has its own by now.",
            "unrecorded": True,
        },
    )
    take_over: bool = _take_over()
