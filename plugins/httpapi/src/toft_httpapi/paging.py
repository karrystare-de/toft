"""An answer's pages, asked for one at a time (light: the client sends).

`Pages` gives each page's records as they are asked for, so a caller that stops reading stops
the requests. What the server says of its next page is untrusted: a link is followed on the
profile's own host only (`HttpClient.same_site`), an address or a cursor seen before is
PAGE_LOOP, as are the same records twice in a row for `offset` and `page` (an API that takes no
notice of the parameter), and more than `max_pages` pages is TOO_MANY_PAGES, never a short
table.

The end: no `rel="next"` link; no cursor (null, "" or false); for `offset` and `page`, a page
of no records, or as many records read as the answer says there are (`Paginate.total`). A page
shorter than the others is not the end: an API may leave out of a page the records a login may
not see. Some APIs answer a page past the last with a 404: that ends the pages too.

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
from toft.core.errors import HandlerError, add_hint
from toft.dispatch.jsonrows import JsonRows, Record, too_deep
from toft_httpapi import errors
from toft_httpapi.bodies import Body
from toft_httpapi.client import Call, HttpClient
from toft_httpapi.configs import HttpApiConfig, HttpConfig, Paginate, Style
from toft_httpapi.templates import Filled
from toft_httpapi.transport import Answer

DEFAULT_LIMIT = 100  # records a page for `offset` with a limit_param and no limit anywhere
MAX_CURSOR = 8_000  # characters: longer than any address a server takes
MAX_TOTAL_DIGITS = 18  # of an API's own count of its records
_NEXT = re.compile(r"<([^<>]{0,16384})>([^<>]{0,1024})")
_NAME_THE_TOTAL = (
    "Some APIs answer so past their last page: name the answer's own count of records as "
    "paginate's `total` (e.g. meta.total), and no page past it is asked for."
)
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


@dataclass(frozen=True)
class _Next:
    """What a page says of the ones after it: a link's target, a cursor, or how many records
    there are in all."""

    link: str | None = None
    cursor: str | None = None
    total: int | None = None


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
        if limit is None and paging.style is Style.OFFSET:
            limit = DEFAULT_LIMIT
        if limit is not None:
            own.append((paging.limit_param, str(limit)))
    if paging.first is not None:
        own.append((str(paging.param), str(paging.first)))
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
        self.more = False  # whether the last page given leads to another
        self.warnings: list[Issue] = []

    def __iter__(self) -> Iterator[Page]:
        call: Call | None = self._call
        seen: set[bytes] = set()  # the addresses asked for, as digests: a page loop
        counted = (
            _Counted(self._paging) if self._paging and self._paging.first is not None else None
        )
        values: list[Any] = []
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
                page, following = self._ask(call, number)
            except HandlerError as exc:
                if counted is None or number == 1:
                    raise
                if exc.code == "HTTP_NOT_FOUND":
                    self.more = False
                    self._ended(counted, number)
                    return
                if exc.code == "HTTP_ERROR" and self._paging and self._paging.total is None:
                    add_hint(exc, _NAME_THE_TOTAL)
                raise
            # an API that leads on itself (a link, a cursor) may have two pages alike
            if counted is not None and page.values and page.values == values:
                raise self._same_page(number)
            values = page.values
            self.read = number
            call = self._after(call, page, following, counted)
            self.more = call is not None
            yield page

    def _after(
        self, call: Call, page: Page, following: _Next, counted: _Counted | None
    ) -> Call | None:
        """The call for the page after `page`; None at the end."""
        if following.link is not None:
            return dataclasses.replace(call, target=following.link)
        if following.cursor is not None:
            return self._with(call, following.cursor)
        if counted is None:
            return None
        if counted.add(len(page.values), following.total):
            self._warn_uneven(page.number)
        if not page.values:
            self._fewer(counted)
            return None
        return None if counted.whole else self._with(call, str(counted.at))

    def _with(self, call: Call, value: str) -> Call:
        """`call` with the page's parameter set to `value`."""
        assert self._paging is not None and self._paging.param is not None
        name = self._paging.param
        query = [(n, v) for n, v in self._filled.query if n != name]
        target = self._client.target(self._filled.path, (*query, (name, value)))
        return dataclasses.replace(call, target=target)

    def _ask(self, call: Call, number: int) -> tuple[Page, _Next]:
        place = f"page {number}"

        def read(answer: Answer, body: Body) -> tuple[bytes, str | None, int]:
            return body.read(), answer.header("Link"), answer.status

        data, links, status = self._client.exchange(
            call,
            read,
            place=place,
            limit=self._config.max_page_bytes,
            raised_by="max_page_bytes",
        )
        self.bytes += len(data)
        if status == 204:
            return Page(number, []), _Next()
        document = self._document(data, place)
        following = self._following(document, links, call, number)
        # with no `records` a cursor's answer is an object, whose list `records` must name
        return Page(number, self._rows.records(document, self._label(place))), following

    def _following(self, document: Any, links: str | None, call: Call, number: int) -> _Next:
        paging = self._paging
        if paging is None:
            return _Next()
        if paging.style is Style.LINK_HEADER:
            found = _next_link(links)
            if found is None:
                return _Next()
            place = f"page {number}"
            return _Next(self._client.same_site(found, call.target, place, "a next page"))
        if paging.style is Style.CURSOR:
            return _Next(cursor=self._cursor(document, str(paging.path), number))
        return _Next(total=self._total(document, paging.total, number))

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

    def _cursor(self, document: Any, path: str, number: int) -> str | None:
        """The next page's cursor in this one, None at the end."""
        value = _at(document, path)
        if value is _ABSENT and number == 1:
            self._warn(
                "LAST_PAGE_ASSUMED",
                f"{self._label('page 1')} has nothing at paginate's `path`, so it is taken for "
                "the only page",
                "If the API has more records, correct `path`: the place of the next cursor in "
                "the answer, e.g. meta.next_cursor.",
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

    def _total(self, document: Any, path: str | None, number: int) -> int | None:
        """The API's own count of its records, where `paginate` names one."""
        if path is None:
            return None
        value = _at(document, path)
        if isinstance(value, int) and not isinstance(value, bool):
            text = str(value) if 0 <= value < 10**MAX_TOTAL_DIGITS else ""
        else:
            text = value if isinstance(value, str) and len(value) <= MAX_TOTAL_DIGITS else ""
        if not (text.isascii() and text.isdigit()):
            raise errors.outside(
                "TOTAL_INVALID",
                f"{self._label(f'page {number}')} has at paginate's `total` no count of records",
                "Name the place of the count itself (a whole number), e.g. meta.total, or leave "
                "`total` out: the pages then end at one of no records.",
            )
        return int(text)

    def _ended(self, counted: _Counted, number: int) -> None:
        """A 404 past the first page ends the pages: it is some APIs' answer to an offset or a
        page past the last one. Said in a warning where nothing else speaks for the end (the
        page before was no shorter), for it can also be an API that failed."""
        if counted.total is not None:
            self._fewer(counted)
        elif not counted.shorter:
            self._warn(
                "LAST_PAGE_ASSUMED",
                f"{self._label(f'page {number}')} was not found, which is taken for the end",
                "Some APIs answer so past their last page. If records are missing, ask for them "
                "in larger pages (paginate's limit), or name the answer's own count of records "
                "as paginate's `total`: fewer is then said.",
            )

    def _fewer(self, counted: _Counted) -> None:
        if counted.total is not None and counted.short_of_total:
            self._warn(
                "FEWER_THAN_TOTAL",
                f"profile {self._client.profile!r}: the API says it has {counted.total:_} "
                f"records, and its pages ended after {counted.given:_}",
                "The login may not see every record the API counts. If it should, check "
                "`paginate` (its `param`, and `start`: 0 or 1) against the API's documentation.",
            )

    def _warn_uneven(self, number: int) -> None:
        self._warn(
            "PAGES_UNEVEN",
            f"{self._label(f'page {number}')} follows one shorter than the others, so records "
            "may be in two pages",
            "`offset` counts the records given: if the API counts those it left out too, the "
            "next page starts too early. Use style 'page' or 'cursor' if the API has one, or "
            "take each record once by its key.",
        )

    def _warn(self, code: str, message: str, hint: str) -> None:
        """Warn of `code` once, however many pages it is true of."""
        if all(told.code != code for told in self.warnings):
            self.warnings.append(Issue(code, message, hint))

    def _same_page(self, number: int) -> HandlerError:
        return errors.outside(
            "PAGE_LOOP",
            f"{self._label(f'page {number}')} holds the very records of the page before it",
            "The API takes no notice of paginate's `param`, or gives its last page again past "
            "the end. Check the name of `param`; leave `paginate` out if one answer holds every "
            "record; or name the answer's own count of records as `total`, so no page past the "
            "last is asked for.",
        )

    def _loop(self, number: int) -> HandlerError:
        return errors.outside(
            "PAGE_LOOP",
            f"profile {self._client.profile!r}: the API gave as page {number} an address it was "
            "asked before",
            "Its next page leads back to one already read, so the answer never ends: check "
            "`paginate` against the API's documentation.",
        )


class _Counted:
    """How far `offset` or `page` has come: where the next page starts, and how what was given
    compares with what the API says it has."""

    def __init__(self, paging: Paginate) -> None:
        assert paging.first is not None
        self._by_record = paging.style is Style.OFFSET
        self.at = paging.first  # what `param` counts to
        self.total: int | None = None
        # records before the first page asked for: a later `offset` skips as many as it says,
        # and nothing tells how many a later `page` does
        self.given = paging.first if self._by_record else 0
        self._all_asked_for = self._by_record or paging.first <= 1
        self._largest = 0
        self.shorter = False  # whether the last page had fewer records than one before it

    def add(self, count: int, total: int | None) -> bool:
        """Count a page of `count` records. True when it has some though the page before it
        was a short one: the API may then count records that `offset` can't."""
        uneven = self._by_record and self.shorter and count > 0
        self.at += count if self._by_record else 1
        self.given += count
        self.total = total if total is not None else self.total
        self.shorter = count < self._largest
        self._largest = max(self._largest, count)
        return uneven

    @property
    def whole(self) -> bool:
        return self.total is not None and self.given >= self.total

    @property
    def short_of_total(self) -> bool:
        return self._all_asked_for and not self.whole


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
