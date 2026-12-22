"""The httpapi module's config, the `http` platform's connector config and how an answer is
paged (light: no request is sent).

A profile's `connector` values are tuning knobs, each with a default: where the API is and how
it logs in are the profile's settings (`toft_httpapi.settings`), and the key, token or password
is its secret. No knob turns TLS verification off.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from toft.core.config import Config, ConnectorConfig, at_least
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import FetchConfig

HTTP = "http"
MIB = 1024 * 1024
MAX_TIMEOUT_S = 3600
MAX_RETRIES = 10

Style = Literal["link_header", "cursor", "offset", "page"]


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

    def __post_init__(self) -> None:
        super().__post_init__()
        if not 0 < self.timeout_s <= MAX_TIMEOUT_S:  # false for a NaN too
            raise _bad_config(
                f"HttpConfig.timeout_s must be above 0 and at most {MAX_TIMEOUT_S}",
                "Set `timeout_s` to seconds, e.g. 30.",
            )
        at_least(self, "retries", 0)
        if self.retries > MAX_RETRIES:
            raise _bad_config(
                f"HttpConfig.retries must be {MAX_RETRIES} or less",
                f"Set `retries` to 0 to {MAX_RETRIES} (default: 2).",
            )
        if self.page_size is not None:
            at_least(self, "page_size", 1)


@dataclass(frozen=True, kw_only=True)
class Paginate(Config):
    """How an API gives its next page.

    `link_header`: the address in the answer's `Link` header with rel="next". `cursor`: the
    value at `path` in the answer (`meta.next_cursor`), sent as `param`. `offset`: `param`
    counts the records read so far. `page`: `param` counts the pages. Any style may send
    `limit_param`, how many records a page holds (`limit`); `start` is the first offset (0) or
    page (1)."""

    style: Style
    path: str | None = None
    param: str | None = None
    limit_param: str | None = None
    limit: int | None = None
    start: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.style == "cursor" and not (self.path and self.path.strip(".") and self.param):
            raise _bad_config(
                "Paginate: style cursor needs `path` and `param`",
                "Give the place of the next cursor in the answer and the parameter it is sent "
                "as: {'style': 'cursor', 'path': 'meta.next_cursor', 'param': 'cursor'}.",
            )
        if self.style in ("offset", "page") and not self.param:
            raise _bad_config(
                f"Paginate: style {self.style} needs `param`",
                f"Name the parameter it is sent as: {{'style': '{self.style}', 'param': "
                f"'{self.style}'}}.",
            )
        unused = {
            "link_header": ("path", "param", "start"),
            "cursor": ("start",),
            "offset": ("path",),
            "page": ("path",),
        }[self.style]
        for name in unused:
            if getattr(self, name) is not None:
                raise _bad_config(
                    f"Paginate.{name} means nothing with style {self.style}",
                    f"Remove `{name}`, or choose the style it belongs to.",
                )
        if self.limit is not None:
            at_least(self, "limit", 1)
            if self.limit_param is None:
                raise _bad_config(
                    "Paginate.limit is given without `limit_param`",
                    "Name the parameter it is sent as: {'limit_param': 'limit', 'limit': 100}.",
                )
        if self.start is not None:
            at_least(self, "start", 0)
        if self.limit_param is not None and self.limit_param == self.param:
            raise _bad_config(
                "Paginate.param and limit_param are the same parameter",
                "Name each as the API does, e.g. param='offset', limit_param='limit'.",
            )


def _bad_config(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_CONFIG", message, hint)
