"""Params of the mail module's operations (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.params import Params
from toft.dispatch.downloads import DownloadInto
from toft.dispatch.files import ReadOptions
from toft_mail.folders import INBOX

PROFILE = {
    "help": "The profile: one on the owa or the ews platform.",
    "positional": True,
    "complete": "profile",
}


@dataclass(frozen=True, kw_only=True)
class ProbeParams(Params):
    profile: str = field(metadata=PROFILE)


@dataclass(frozen=True, kw_only=True)
class MessageParams(Params):
    """Which messages of a mailbox."""

    profile: str = field(metadata=PROFILE)
    folder: str = field(
        default=INBOX,
        metadata={
            "help": "The folder, by its name or its path: Inbox, 'Sent Items', Inbox/Invoices. "
            "The folders in it are not looked into."
        },
    )
    since: str | None = field(
        default=None,
        metadata={
            "help": "Only messages that came since then: an age (7d, 12h) or an ISO time, in "
            "local time when it names no zone (2026-12-01, 2026-12-01T09:30+01:00)."
        },
    )
    query: str | None = field(
        default=None,
        metadata={
            "help": "Only messages with these words in the subject or the sender, in any case: "
            "'invoice acme', 'subject:\"march 2026\" from:acme'."
        },
    )


@dataclass(frozen=True, kw_only=True)
class AttachmentParams(MessageParams):
    """Which attachments of which messages."""

    messages: tuple[str, ...] = field(
        default=(),
        metadata={
            "help": "The messages themselves, as toft mail list's `message` column names them "
            "(20261204-3fa9c1d2); then without since and query."
        },
    )
    attachment: str | None = field(
        default=None,
        metadata={
            "help": "Only attachments whose name this is or matches, in any case: invoice.pdf, "
            "'*.csv'. Without it, every file but the pictures in the messages' text."
        },
    )


@dataclass(frozen=True, kw_only=True)
class SourceParams(ReadOptions, AttachmentParams):
    """What the fetch verbs read: one attachment, and how."""


@dataclass(frozen=True, kw_only=True)
class DownloadParams(DownloadInto, AttachmentParams):
    """Which attachments, and where they go."""
