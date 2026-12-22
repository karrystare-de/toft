"""The mail module's config, and the connector configs of its platforms (light: no driver).

- `owa`: Exchange Online (Outlook on the web), read through Microsoft Graph;
- `ews`: Exchange on your own servers, read through Exchange Web Services.

Whose mailbox it is and how toft signs in to it are the profile's settings
(`toft_mail.settings`); what it signs in with is its secret.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.config import ConnectorConfig, at_least
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig

MODULE, OWA, EWS = "mail", "owa", "ews"  # the module's name, and its platforms'
MIB, GIB = 1024**2, 1024**3
MAX_TIMEOUT_S = 3600
MAX_RETRIES = 10


@dataclass(frozen=True, kw_only=True)
class MailConfig(FetchConfig):
    """The fetch verbs' limits (`max_rows`, `fetch_size`, `cursor_idle_s`), and how much a
    mailbox may send: past one the call is refused, before the first attachment where that can
    be known."""

    max_messages: int = field(
        default=20_000,
        metadata={"help": "Messages one call may look through (TOO_MANY_MESSAGES past it)."},
    )
    max_list_s: int = field(
        default=600,
        metadata={"help": "Seconds a call may take to find its messages (LIST_TOO_LONG)."},
    )
    max_page_bytes: int = field(
        default=32 * MIB,
        metadata={"help": "Bytes one answer with messages may hold (RESPONSE_TOO_LARGE past it)."},
    )
    max_files: int = field(
        default=1_000,
        metadata={"help": "Files one download may bring (TOO_MANY_FILES past it)."},
    )
    max_download_bytes: int = field(
        default=10 * GIB,
        metadata={"help": "Bytes one download may bring, all its files (TOO_MUCH_DATA past it)."},
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        for name in ("max_messages", "max_list_s", "max_page_bytes", "max_files",
                     "max_download_bytes"):  # fmt: skip
            at_least(self, name, 1)


@dataclass(frozen=True, kw_only=True)
class OwaConfig(ConnectorConfig):
    """The `owa` platform's knobs."""

    timeout_s: float = field(
        default=30,
        metadata={"help": "Seconds to wait for a connection, and for each part of an answer."},
    )
    retries: int = field(
        default=2,
        metadata={"help": "Times a request is sent again after a 429, a 5xx or a lost connection."},
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        _validate_timeout(self)
        if not 0 <= self.retries <= MAX_RETRIES:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_CONFIG",
                f"OwaConfig.retries must be 0 to {MAX_RETRIES}",
                "Set `retries` to a small number, e.g. 2.",
            )


@dataclass(frozen=True, kw_only=True)
class EwsConfig(ConnectorConfig):
    """The `ews` platform's knobs."""

    timeout_s: float = field(
        default=60,
        metadata={"help": "Seconds to wait for a connection, and for each part of an answer."},
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        _validate_timeout(self)


def _validate_timeout(config: OwaConfig | EwsConfig) -> None:
    if not 0 < config.timeout_s <= MAX_TIMEOUT_S:  # false for a NaN too
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_CONFIG",
            f"{type(config).__name__}.timeout_s must be above 0 and at most {MAX_TIMEOUT_S}",
            "Set `timeout_s` to seconds, e.g. 30.",
        )
