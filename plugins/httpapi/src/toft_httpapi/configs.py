"""The httpapi module's config and the `http` platform's connector config (light: no request is
sent). How an answer is paged is `toft.dispatch.paging`'s.

A profile's `connector` values are tuning knobs, each with a default: where the API is and how
it logs in are the profile's settings (`toft_httpapi.settings`), and the key, token or password
is its secret. No knob turns TLS verification off.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from toft.core.config import ConnectorConfig, ProfileForm, ProfileSetting, at_least, up_to
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig

HTTP = "http"
MIB = 1024 * 1024
MAX_TIMEOUT_S = 3600
MAX_RETRIES = 10


@dataclass(frozen=True, kw_only=True)
class HttpApiConfig(FetchConfig):
    """The fetch verbs' limits (`max_rows`, `fetch_size`, `cursor_idle_s`), and how much a
    server may send: past one, the call fails, and no short table is ever given for a whole."""

    max_pages: int = field(
        default=10_000, metadata={"help": "Pages one fetch may ask for (TOO_MANY_PAGES past it)."}
    )
    max_page_bytes: int = field(
        default=32 * MIB,  # read, a page takes some 20 to 50 times its bytes in memory
        metadata={"help": "Bytes one JSON page may hold, unpacked (RESPONSE_TOO_LARGE past it)."},
    )
    max_download_bytes: int = field(
        default=10 * 1024 * MIB,
        metadata={"help": "Bytes one file may hold, unpacked (RESPONSE_TOO_LARGE past it)."},
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        for name in ("max_pages", "max_page_bytes", "max_download_bytes"):
            at_least(self, name, 1)


@dataclass(frozen=True, kw_only=True)
class HttpConfig(ConnectorConfig):
    """The `http` platform's knobs."""

    timeout_s: float = field(
        default=30,
        metadata={"help": "Seconds to wait for a connection, and for each read of an answer."},
    )
    retries: int = field(
        default=2,
        metadata={
            "help": "Times a request that is safe to repeat is sent again after a 429, a 5xx or "
            "a dropped connection (0: never)."
        },
    )
    page_size: int | None = field(
        default=None,
        metadata={
            "help": "Records to ask for in each page, for a paginate with a limit_param and no "
            "limit of its own (null: 100 for offset, else the API's own)."
        },
    )

    @classmethod
    def profile_settings(cls) -> Mapping[str, str]:
        return cls.profile_form().helps()

    @classmethod
    def profile_form(cls) -> ProfileForm:
        login = "How the secret is sent: none, bearer, basic, api_key_header or oauth_client."
        return ProfileForm(
            settings=(
                ProfileSetting(
                    "base_url",
                    "What every call's path is added to.",
                    "https://api.example/v2",
                    required=True,
                ),
                ProfileSetting("login", login, "bearer"),
            ),
            more=(
                ProfileSetting("user", "Who logs in, for login basic."),
                ProfileSetting("login_header", "The key's header, for login api_key_header."),
                ProfileSetting("client_id", "The app, for login oauth_client."),
                ProfileSetting("login_url", "Where it asks for a token, for login oauth_client."),
                ProfileSetting("scope", "What it asks for, for login oauth_client."),
                ProfileSetting("header_NAME", "One more header for each request, NAME its name."),
            ),
            secret="the key, token or password",
        )

    def __post_init__(self) -> None:
        super().__post_init__()
        up_to(self, "timeout_s", MAX_TIMEOUT_S)
        at_least(self, "retries", 0)
        if self.retries > MAX_RETRIES:
            raise _bad_config(
                f"HttpConfig.retries must be {MAX_RETRIES} or less",
                f"Set `retries` to 0 to {MAX_RETRIES} (default: 2).",
            )
        if self.page_size is not None:
            at_least(self, "page_size", 1)


def _bad_config(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_CONFIG", message, hint)
