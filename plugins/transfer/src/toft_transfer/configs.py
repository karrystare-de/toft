"""The transfer module's config and the `sftp` platform's connector config (light: no driver).

Where a server is, who logs in and which key is the server's are the profile's settings
(`toft_transfer.settings`); the password or the private key is its secret. No knob turns the
test of the server's key off.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from toft.core.config import ConnectorConfig, ProfileForm, ProfileSetting, at_least, up_to
from toft.dispatch import FetchConfig

MODULE, SFTP = "transfer", "sftp"  # the module's name, and its platform's
GIB = 1024**3
MAX_TIMEOUT_S = 3600


@dataclass(frozen=True, kw_only=True)
class TransferConfig(FetchConfig):
    """The fetch verbs' limits (`max_rows`, `fetch_size`, `cursor_idle_s`), and how much a
    server may send: past one the call is refused, before the first file where that can be
    known."""

    max_names: int = field(
        default=200_000, metadata={"help": "Names one folder may list (TOO_MANY_NAMES past it)."}
    )
    max_list_s: int = field(
        default=600, metadata={"help": "Seconds one folder's listing may take (SFTP_TIMEOUT)."}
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
        for name in ("max_names", "max_list_s", "max_files", "max_download_bytes"):
            at_least(self, name, 1)


@dataclass(frozen=True, kw_only=True)
class SftpConfig(ConnectorConfig):
    """The `sftp` platform's knobs."""

    timeout_s: float = field(
        default=30,
        metadata={
            "help": "Seconds to wait for the connection, for the login, and for each answer "
            "(a file's next 64 KiB)."
        },
    )

    @classmethod
    def profile_settings(cls) -> Mapping[str, str]:
        return cls.profile_form().helps()

    @classmethod
    def profile_form(cls) -> ProfileForm:
        key = "The server's key. Leave it out: the first test shows it, to compare and set."
        return ProfileForm(
            settings=(
                ProfileSetting("host", "The server.", "sftp.example", required=True),
                ProfileSetting("user", "Who logs in.", "reports", required=True),
                ProfileSetting("fingerprint", key, "SHA256:…"),
                ProfileSetting("port", "22 when left out.", "22", number=True),
            ),
            more=(
                ProfileSetting("base_dir", "The folder paths start from, if not the login's own."),
            ),
            secret="the password or a private key",
        )

    def __post_init__(self) -> None:
        super().__post_init__()
        up_to(self, "timeout_s", MAX_TIMEOUT_S)
