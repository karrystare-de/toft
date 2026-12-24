"""How an API gives its next page, as a call says it (light: no request is sent).

`Paginate` is the option block of `httpapi.fetch_*`, beside the ones of a file's formats
(`toft.dispatch.files`). It is here for a caller that validates one before the call is made: a
pipeline, as it is saved."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from toft.core.config import Config, at_least
from toft.core.errors import ErrorCategory, HandlerError


class Style(StrEnum):
    """How an API gives its next page (`Paginate`)."""

    LINK_HEADER = "link_header"
    CURSOR = "cursor"
    OFFSET = "offset"
    PAGE = "page"


@dataclass(frozen=True)
class _Style:
    """What a style needs of `Paginate`, what means nothing with it, an example of it, and
    what its `param` counts from (None: it counts nothing)."""

    needs: tuple[str, ...]
    unused: tuple[str, ...]
    example: str
    first: int | None = None


STYLES = {
    Style.LINK_HEADER: _Style((), ("path", "param", "start", "total"), "'style': 'link_header'"),
    Style.CURSOR: _Style(
        ("path", "param"),
        ("start", "total"),
        "'style': 'cursor', 'path': 'meta.next_cursor', 'param': 'cursor'",
    ),
    Style.OFFSET: _Style(("param",), ("path",), "'style': 'offset', 'param': 'offset'", first=0),
    Style.PAGE: _Style(("param",), ("path",), "'style': 'page', 'param': 'page'", first=1),
}


@dataclass(frozen=True, kw_only=True)
class Paginate(Config):
    """How an API gives its next page.

    `link_header`: the address in the answer's `Link` header with rel="next". `cursor`: the
    value at `path` in the answer (`meta.next_cursor`), sent as `param`. `offset`: `param`
    counts the records read so far. `page`: `param` counts the pages. These two end at a page of
    no records, or once as many are read as the answer says there are at `total`
    (`meta.total`); `start` is the first offset (0) or page (1). Any style may send
    `limit_param`, how many records a page holds (`limit`)."""

    style: Style
    path: str | None = None
    param: str | None = None
    limit_param: str | None = None
    limit: int | None = None
    start: int | None = None
    total: str | None = None

    @property
    def first(self) -> int | None:
        """What `param` counts from; None for a style that counts nothing."""
        return STYLES[self.style].first if self.start is None else self.start

    def __post_init__(self) -> None:
        super().__post_init__()
        style = STYLES[self.style]
        if any(not (getattr(self, name) or "").strip(".") for name in style.needs):
            raise _bad_config(
                f"Paginate: style {self.style} needs {' and '.join(f'`{n}`' for n in style.needs)}",
                "`param` is the parameter it is sent as"
                + (
                    ", and `path` the place of the next cursor in the answer"
                    * ("path" in style.needs)
                )
                + f": {{{style.example}}}.",
            )
        for name in style.unused:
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
