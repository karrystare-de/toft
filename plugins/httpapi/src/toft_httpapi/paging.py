"""An answer's pages, asked for one at a time (light: the client sends).

`Pages` gives each page's records as they are asked for, so a caller that stops reading stops
the requests. What the server says of its next page is untrusted: a link is followed on the
profile's own host only (`HttpClient.same_site`), an address or a cursor seen before is
PAGE_LOOP, and more than `max_pages` pages is TOO_MANY_PAGES, never a short table.

The end: no `rel="next"` link; no cursor (null, "" or false); for `offset` and `page`, a page
of no records, or of fewer than the first had. The first page's own count is the measure, not
the limit asked for: an API may give fewer than it is asked for, and stopping there would lose
the rest. Some APIs answer a page past the last with a 404: that ends the pages too, with a
warning.

Ported from debox dc3289409f21 (`modules/api/handlers.py`).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.dispatch.jsonrows import JsonRows, Record, too_deep
from toft_httpapi import errors
from toft_httpapi.client import Body, Call, HttpClient
from toft_httpapi.configs import HttpApiConfig, HttpConfig, Paginate
from toft_httpapi.templates import Filled
from toft_httpapi.transport import Answer

DEFAULT_LIMIT = 100  # records a page for `offset` with a limit_param and no limit anywhere
MAX_CURSOR = 8_000  # characters: longer than any address a server takes
_NEXT = re.compile(r"<([^<>]{0,16384})>([^<>]{0,1024})")
_ABSENT = object()  # what `_at` gives for a place the answer does not have
_REL = re.compile(r';\s*rel\s*=\s*(?:"([^"]*)"|([^\s;,"]+))', re.IGNORECASE)


@dataclass(frozen=True)
class Page:
    """One page: its number, from 1, and its records' values."""

    number: int
    values: list[Any]

    def records(self, start: int, stop: int) -> list[Record]:
        """The records from `start` to `stop`, each with its place in words."""
        return [
            Record(0, f"page {self.number}, record {n}", value)
            for n, value in enumerate(self.values[start:stop], start + 1)
        ]


def page_query(filled: Filled, paging: Paginate | None, config: HttpConfig) -> Filled:
    """`filled` with the first page's own parameters."""
    if paging is None:
        return filled
    given = {name for name, _ in filled.query}
    own = _own_params(paging, config)
    if clash := next((n for n in (paging.param, paging.limit_param) if n in given), None):
        kind = "param" if clash == paging.param else "limit_param"
        raise errors.invalid(
            f"params gives the parameter paginate sends as its `{kind}`",
            "Leave it out of params: paginate's `start` says where to begin, and its `limit` how "
            "many records a page holds.",
        )
    return dataclasses.replace(filled, query=(*filled.query, *own))


def _own_params(paging: Paginate, config: HttpConfig) -> list[tuple[str, str]]:
    own = []
    if paging.limit_param is not None:
        limit = paging.limit or config.page_size
        if limit is None and paging.style == "offset":
            limit = DEFAULT_LIMIT
        if limit is not None:
            own.append((paging.limit_param, str(limit)))
    if paging.style in ("offset", "page"):
        first = 0 if paging.style == "offset" else 1
        own.append((str(paging.param), str(first if paging.start is None else paging.start)))
    return own


class Pages:
    """The pages of one request, asked for as they are iterated."""

    def __init__(
        self,
        client: HttpClient,
        call: Call,
        filled: Filled,
        paging: Paginate | None,
        rows: JsonRows,
        config: HttpApiConfig,
    ) -> None:
        self._client, self._call, self._filled = client, call, filled
        self._paging, self._rows, self._config = paging, rows, config
        self.read = 0  # pages read
        self.bytes = 0
        self.warnings: list[Issue] = []

    def __iter__(self) -> Iterator[Page]:
        call: Call | None = self._call
        seen: set[bytes] = set()  # the addresses asked for, as digests: a page loop
        offset = self._start()
        first_count = 0
        while call is not None:
            number = self.read + 1
            if number > self._config.max_pages:
                raise errors.outside(
                    "TOO_MANY_PAGES",
                    f"profile {self._client.profile!r}: the answer has more than "
                    f"{self._config.max_pages:_} pages",
                    "Ask for less (a filter in params) or for larger pages (paginate's limit), "
                    "or raise the httpapi config's `max_pages`.",
                )
            digest = hashlib.sha256(call.target.encode()).digest()
            if digest in seen:
                raise self._loop(number)
            seen.add(digest)
            try:
                page, link, cursor = self._ask(call, number)
            except HandlerError as exc:
                if self._past_the_end(exc, number):
                    return
                raise
            self.read = number
            count = len(page.values)
            yield page
            first_count = first_count or count
            style = None if self._paging is None else self._paging.style
            if style == "link_header":
                call = None if link is None else dataclasses.replace(call, target=link)
            elif style == "cursor":
                call = None if cursor is None else self._with(call, cursor)
            elif style is None or count == 0 or count < first_count:
                call = None
            else:
                offset += count if style == "offset" else 1
                call = self._with(call, str(offset))

    def _start(self) -> int:
        if self._paging is None or self._paging.style not in ("offset", "page"):
            return 0
        first = 0 if self._paging.style == "offset" else 1
        return first if self._paging.start is None else self._paging.start

    def _with(self, call: Call, value: str) -> Call:
        """`call` with the page's parameter set to `value`."""
        assert self._paging is not None and self._paging.param is not None
        name = self._paging.param
        query = [(n, v) for n, v in self._filled.query if n != name]
        target = self._client.target(self._filled.path, (*query, (name, value)))
        return dataclasses.replace(call, target=target)

    def _ask(self, call: Call, number: int) -> tuple[Page, str | None, str | None]:
        """The page, and what leads to the next: a link's target, or a cursor."""
        place = f"page {number}"

        def read(answer: Answer, body: Body) -> tuple[bytes, str | None, int]:
            return body.read(), answer.header("Link"), answer.status

        data, links, status = self._client.exchange(
            call,
            read,
            place=place,
            limit=self._config.max_page_bytes,
            limit_name="max_page_bytes",
        )
        self.bytes += len(data)
        document = [] if status == 204 else self._document(data, place)
        cursor = self._cursor(document, number)
        # with no `records` a cursor's answer is an object, whose list `records` must name
        values = document if status == 204 else self._rows.records(document, self._label(place))
        link = None
        if self._paging is not None and self._paging.style == "link_header":
            found = _next_link(links)
            if found is not None:
                link = self._client.same_site(found, call.target, place, "a next page")
        return Page(number, values), link, cursor

    def _document(self, data: bytes, place: str) -> Any:
        """A page's JSON."""
        label = self._label(place)
        if (line := too_deep(data)) is not None:
            raise errors.outside(
                "ANSWER_TOO_DEEP",
                f"{label} nests too deep at line {line} for data",
                "Check that `path` is the data's own endpoint.",
            )
        try:
            return self._rows.loads(data.decode("utf-8-sig"), label)
        except UnicodeDecodeError:
            why = "is not UTF-8 text"
        except json.JSONDecodeError as exc:
            why = "is empty" if not data.strip() else f"is not JSON (line {exc.lineno})"
        raise errors.outside(
            "ANSWER_NOT_JSON",
            f"{label} {why}",
            "If the API answers with a file, say its format: format='csv' (or xlsx, parquet, "
            "xml, jsonl); if with a web page, the path or the login is not the API's.",
        )

    def _label(self, place: str) -> str:
        return f"profile {self._client.profile!r}: {place}"

    def _cursor(self, document: Any, number: int) -> str | None:
        """The next page's cursor in this one, None at the end."""
        if self._paging is None or self._paging.style != "cursor":
            return None
        value = _at(document, str(self._paging.path))
        if value is _ABSENT and number == 1:
            self.warnings.append(
                Issue(
                    "LAST_PAGE_ASSUMED",
                    f"{self._label('page 1')} has nothing at paginate's `path`, so it is taken "
                    "for the only page",
                    "If the API has more records, correct `path`: the place of the next cursor "
                    "in the answer, e.g. meta.next_cursor.",
                )
            )
        if value is _ABSENT or value is None or value is False or value == "":
            return None
        if (
            isinstance(value, bool)
            or not isinstance(value, str | int)
            or len(text := str(value)) > MAX_CURSOR
        ):
            raise errors.outside(
                "CURSOR_INVALID",
                f"{self._label(f'page {number}')} has at paginate's `path` what is no cursor",
                "Name the place of the next cursor itself (text or a number): paginate={'style': "
                "'cursor', 'path': 'meta.next_cursor', ...}.",
            )
        return text

    def _past_the_end(self, exc: HandlerError, number: int) -> bool:
        """Whether a 404 ends the pages: the API's answer to an offset or a page past the
        last one. Said in a warning, for it can also be an API that failed."""
        counted = self._paging is not None and self._paging.style in ("offset", "page")
        if exc.code != "HTTP_NOT_FOUND" or not counted or number == 1:
            return False
        self.warnings.append(
            Issue(
                "LAST_PAGE_ASSUMED",
                f"{self._label(f'page {number}')} was not found, which is taken for the end",
                "Some APIs answer so past their last page. If records are missing, ask for them "
                "in larger pages (paginate's limit).",
            )
        )
        return True

    def _loop(self, number: int) -> HandlerError:
        return errors.outside(
            "PAGE_LOOP",
            f"profile {self._client.profile!r}: the API gave as page {number} an address it was "
            "asked before",
            "Its next page leads back to one already read, so the answer never ends: check "
            "`paginate` against the API's documentation.",
        )


def _at(document: Any, path: str) -> Any:
    """The value at a dotted path (`meta.next`, `pages.0.next`); `_ABSENT` when it is not
    there."""
    for key in path.split("."):
        if isinstance(document, dict):
            document = document.get(key, _ABSENT)
        elif isinstance(document, list) and key.isascii() and key.isdigit():
            place = int(key[:9])
            document = document[place] if place < len(document) else _ABSENT
        else:
            return _ABSENT
    return document


def _next_link(header: str | None) -> str | None:
    """The address a `Link` header gives with rel="next"."""
    for link, params in _NEXT.findall(header or ""):
        for quoted, bare in _REL.findall(params):
            if "next" in (quoted or bare).lower().split():
                return link
    return None
