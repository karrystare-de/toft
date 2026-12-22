"""Params of the transfer module's operations (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.params import Params
from toft.dispatch.downloads import DownloadInto
from toft.dispatch.files import ReadOptions

PROFILE = {
    "help": "The profile: one on the sftp platform.",
    "positional": True,
    "complete": "profile",
}
DIR = (
    "The folder on the server, e.g. out/daily (default: the profile's base_dir, or the login's "
    "own folder). One that begins with / starts at the server's top."
)


@dataclass(frozen=True, kw_only=True)
class ProbeParams(Params):
    profile: str = field(metadata=PROFILE)


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    profile: str = field(metadata=PROFILE)
    dir: str = field(default="", metadata={"help": DIR, "positional": True})
    name: str | None = field(
        default=None,
        metadata={"help": "Only the names this is or matches: a.csv, orders_*.csv."},
    )


@dataclass(frozen=True, kw_only=True)
class RemoteParams(Params):
    """A file on the server, named as one in a scope is: a folder and a name."""

    profile: str = field(metadata=PROFILE)
    dir: str = field(default="", metadata={"help": DIR})
    name: str = field(
        metadata={
            "help": "The file's name, a pattern (orders_*.csv), or DIR/NAME.",
            "positional": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class SourceParams(ReadOptions, RemoteParams):
    """What the fetch verbs read: one remote file, and how."""


@dataclass(frozen=True, kw_only=True)
class DownloadParams(DownloadInto, RemoteParams):
    """Which remote files, and where they go."""
