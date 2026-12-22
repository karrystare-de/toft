"""Fetching an API's JSON as rows: the request that goes out, the records that come back, and
how many pages are asked for."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import pytest

import toft_httpapi
from toft.contracts import Status
from toft.core.config import ConnectorConfig, ModuleConfig
from toft.core.errors import HandlerError
from toft.dispatch import ModuleSpec, connector_schema_handler
from toft.testing import add_profile, failed, inline_session, ok, plan_of
from toft.testing import http_answer as answer
from toft_httpapi.configs import HttpApiConfig

from .conftest import SECRET, add_http

ORDERS = [
    {"id": 1, "amount": 0.10, "who": {"name": "An", "vip": True}, "tags": ["a"]},
    {"id": 2, "amount": 12.5, "who": {"name": "Bo", "vip": False}, "tags": []},
]


def test_the_records_of_a_json_answer_are_rows(s, server, crm):
    server.on("/base/v1/orders", answer({"data": {"items": ORDERS}}))
    res = ok(s.dispatch("httpapi.fetch_all", profile=crm, path="/v1/orders",
                        json={"records": "data.items"}))  # fmt: skip
    assert res.value.to_pylist() == [
        {"id": 1, "amount": Decimal("0.1"), "who.name": "An", "who.vip": True, "tags": '["a"]'},
        {"id": 2, "amount": Decimal("12.5"), "who.name": "Bo", "who.vip": False, "tags": "[]"},
    ]
    assert res.classification == "internal" and res.warnings == ()
    assert (res.report["profile"], res.report["server"]) == (crm, "api.test")
    assert (res.report["pages"], res.metrics["rows"]) == (1, 2)
    (sent,) = server.sent
    assert (sent.method, sent.site.origin, sent.target) == (
        "GET", "https://api.test", "/base/v1/orders",
    )  # fmt: skip
    assert server.headers()["authorization"] == f"Bearer {SECRET}"
    assert server.headers()["user-agent"] == "toft" and sent.body is None
    assert server.answers[0].closed


@pytest.mark.parametrize(
    ("options", "row"),
    [
        ({"flatten": "none"}, {"json": '{"id": 1, "who": {"name": "An"}}'}),
        ({"flatten": "struct"}, {"id": 1, "who": {"name": "An"}}),
        ({"types": {"id": "string"}}, {"id": "1", "who.name": "An"}),
    ],
)
def test_the_json_options_shape_the_records_as_a_file_s_do(s, server, crm, options, row):
    server.on("/base/o", answer([{"id": 1, "who": {"name": "An"}}]))
    res = ok(s.dispatch("httpapi.fetch_all", profile=crm, path="o", json=options))
    assert res.value.to_pylist() == [row]


def test_the_columns_asked_for_come_in_their_order(s, server, crm):
    server.on("/base/o", answer(ORDERS))
    res = ok(s.dispatch("httpapi.fetch_all", profile=crm, path="o", columns=["who.name", "id"]))
    assert res.value.to_pylist() == [{"who.name": "An", "id": 1}, {"who.name": "Bo", "id": 2}]
    error = failed(
        s.dispatch("httpapi.fetch_all", profile=crm, path="o", columns=["ammount"]),
        "COLUMN_NOT_FOUND",
    )
    assert "`ammount`" in error.message and "amount`" not in error.hint  # the server's word


def test_a_post_sends_its_body_as_json(s, server, crm):
    server.on("/base/search", answer([{"id": 1}]))
    ok(s.dispatch("httpapi.fetch_all", profile=crm, path="search", method="POST",
                  body={"since": "2026-01-01", "ids": [1, 2]}))  # fmt: skip
    (sent,) = server.sent
    assert sent.method == "POST" and sent.body == b'{"since": "2026-01-01", "ids": [1, 2]}'
    assert server.headers()["content-type"] == "application/json"


def test_an_answer_of_no_records_is_no_rows(s, server, crm):
    server.on("/base/o", answer([]), answer(b"", 204))
    for _ in range(2):  # an empty list, then an answer with no body at all
        res = ok(s.dispatch("httpapi.fetch_all", profile=crm, path="o", columns=["id"]))
        assert res.value.num_rows == 0


# -- pages ---------------------------------------------------------------------------------------


def paged(server, *sizes: int) -> None:
    """`/base/items` in pages of `sizes`, by a cursor."""
    first = 0
    pages = []
    for number, size in enumerate(sizes, 1):
        records = [{"id": first + i} for i in range(size)]
        first += size
        following = f"c{number}" if number < len(sizes) else None
        pages.append(answer({"items": records, "meta": {"next": following}}))
    server.on("/base/items", *pages)


CURSOR = {
    "path": "/items",
    "json": {"records": "items"},
    "paginate": {"style": "cursor", "path": "meta.next", "param": "after"},
}


def test_fetch_all_reads_every_page(s, server, crm):
    paged(server, 3, 3, 2)
    res = ok(s.dispatch("httpapi.fetch_all", profile=crm, params={"q": "a b"}, **CURSOR))
    assert res.value.column("id").to_pylist() == list(range(8))
    assert res.report["pages"] == 3
    assert server.targets == [
        "/base/items?q=a+b", "/base/items?q=a+b&after=c1", "/base/items?q=a+b&after=c2",
    ]  # fmt: skip


def test_fetch_one_asks_for_the_first_page_only(s, server, crm):
    paged(server, 3, 3, 3)
    res = ok(s.dispatch("httpapi.fetch_one", profile=crm, **CURSOR))
    assert res.value.to_pylist() == [{"id": 0}] and len(server.sent) == 1


def test_fetch_one_asks_for_one_page_even_when_it_is_empty(s, server, crm):
    paged(server, 0, 3)
    assert ok(s.dispatch("httpapi.fetch_one", profile=crm, **CURSOR)).value.num_rows == 0
    assert len(server.sent) == 1


def test_fetch_many_asks_for_a_page_when_the_cursor_needs_it(s, server, crm):
    paged(server, 5, 5, 5, 5)
    cur = s.httpapi.fetch_many(profile=crm, size=3, **CURSOR)
    asked = [(cur.to_arrow().num_rows, len(server.sent))]
    while not cur.done:
        asked.append((cur.fetch_many().num_rows, len(server.sent)))
    assert asked == [(3, 1), (3, 2), (3, 2), (3, 3), (3, 3), (3, 4), (2, 4)]


@pytest.mark.parametrize(
    ("size", "asked"),
    [
        (5, [(5, 1), (5, 2), (5, 3), (0, 4)]),  # an empty page ends them: the last batch
        (10, [(10, 2), (5, 4)]),
        (4, [(4, 1), (4, 2), (4, 3), (3, 4)]),
    ],
)
def test_a_page_the_api_may_have_is_asked_for_with_the_batch_that_needs_it(
    s, server, crm, size, asked
):
    pages = [answer([{"id": 5 * page + i} for i in range(5)]) for page in range(3)]
    server.on("/base/o", *pages, answer([]))
    style = {"style": "page", "param": "p"}
    cur = s.httpapi.fetch_many(profile=crm, path="o", size=size, paginate=style)
    got = [(cur.to_arrow().num_rows, len(server.sent))]
    while not cur.done:
        got.append((cur.fetch_many().num_rows, len(server.sent)))
    assert got == asked and cur.fetch_many().column_names == ["id"]


def test_a_cursor_over_one_answer_is_done_with_its_last_rows(s, server, crm):
    server.on("/base/o", answer([{"id": i} for i in range(4)]))
    cur = s.httpapi.fetch_many(profile=crm, path="o", size=2)
    assert not cur.done and cur.fetch_many().num_rows == 2 and cur.done


def test_a_cursor_closed_early_asks_for_no_more_pages(s, server, crm):
    paged(server, 5, 5, 5, 5)
    cur = s.httpapi.fetch_many(profile=crm, size=2, **CURSOR)
    asked = len(server.sent)
    cur.close()
    assert asked == len(server.sent) == 1


def test_fetch_all_stops_asking_at_max_rows(s, server, crm):
    paged(server, *[10] * 50)
    res = s.dispatch(
        "httpapi.fetch_all", profile=crm, max_rows=15, **{**CURSOR, "json": {
            "records": "items", "sample_rows": 5}},
    )  # fmt: skip
    assert res.status is Status.PARTIAL and res.value.num_rows == 15
    assert [w.code for w in res.warnings] == ["TRUNCATED"] and len(server.sent) <= 3


def test_the_types_of_a_cursor_come_from_the_whole_first_page(s, server, crm):
    first = [{"id": 1}, {"id": 2, "note": "x"}]
    server.on("/base/o", answer(first))
    cur = s.httpapi.fetch_many(profile=crm, path="o", size=1)
    assert cur.to_arrow().column_names == ["id", "note"]
    cur.close()


def test_a_later_page_that_does_not_fit_says_how_to_read_it(s, server, crm):
    first = answer({"items": [{"id": 1}], "meta": {"next": "c"}})
    server.on("/base/items", first, answer({"items": [{"id": "hunter2"}], "meta": {}}))
    params = {**CURSOR, "json": {"records": "items", "sample_rows": 1}}
    error = failed(s.dispatch("httpapi.fetch_all", profile=crm, **params), "SCHEMA_DRIFT")
    assert "page 2, record 1" in error.message and "hunter2" not in str(error)
    assert "types" in error.hint and "sample_rows" in error.hint


def test_a_later_decimal_never_loses_its_fraction(s, server, crm):
    """pyarrow alone reads 10.75 into a column of whole numbers as 10."""
    prices = [{"price": 10}, {"price": 20}], [{"price": 10.75}, {"price": 99.99}]
    first = answer({"items": prices[0], "meta": {"next": "c"}})
    server.on("/base/items", first, answer({"items": prices[1], "meta": {}}))
    cur = s.httpapi.fetch_many(profile=crm, size=2, **CURSOR)
    assert cur.to_arrow().to_pylist() == prices[0]
    with pytest.raises(HandlerError) as caught:
        cur.fetch_many()
    said = f"{caught.value.message} {caught.value.hint}"
    assert caught.value.code == "SCHEMA_DRIFT" and "page 2, record 1: column 1" in said
    assert "json={'types': {NAME: 'decimal128(38, 2)'}}" in said and "size" in said
    # in one answer, past the records the types come from
    server.on("/base/o", answer([{"price": n} for n in range(10_000)] + [{"price": 0.99}]))
    error = failed(s.dispatch("httpapi.fetch_all", profile=crm, path="o"), "SCHEMA_DRIFT")
    assert "record 10001" in error.message and "0.99" not in str(error)
    typed = {"types": {"price": "decimal128(38, 2)"}}
    res = ok(s.dispatch("httpapi.fetch_all", profile=crm, path="o", json=typed))
    assert res.value.column("price").to_pylist()[-1] == Decimal("0.99")


def test_half_an_emoji_is_read_and_told_as_the_answer_s_fault(s, server, crm):
    server.on("/base/o", answer(rb'[{"id": 1, "text": "hunter2 \ud83d"}]'))
    res = ok(s.dispatch("httpapi.fetch_all", profile=crm, path="o"))
    assert res.value.to_pylist() == [{"id": 1, "text": "hunter2 \ufffd"}]
    (told,) = res.warnings
    assert told.code == "JSON_BROKEN_TEXT" and "page 1" in told.message
    assert "hunter2" not in f"{told.message} {told.hint}"


def test_a_nested_key_first_seen_on_a_later_page_is_never_dropped(s, server, crm):
    first = answer({"items": [{"a": {"b": 1}}], "meta": {"next": "c"}})
    late = answer({"items": [{"a": {"b": 2, "hunter2": 3}}], "meta": {}})
    server.on("/base/items", first, late)
    params = {**CURSOR, "json": {"records": "items", "flatten": "struct", "sample_rows": 1}}
    error = failed(s.dispatch("httpapi.fetch_all", profile=crm, **params), "SCHEMA_DRIFT")
    assert "page 2, record 1: a key is not" in error.message and "hunter2" not in str(error)


# -- the plan ----------------------------------------------------------------------------------


def test_the_plan_adds_the_plugin_and_sends_nothing(s, server, crm):
    plan = plan_of(s, "httpapi.fetch_all", profile=crm, path="/o")
    assert plan.features == ("httpapi", "httpapi[http]") and server.sent == []


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"body": {"a": 1}}, "INVALID_PARAMS"),  # a GET has no body
        ({"repeat_post": True}, "INVALID_PARAMS"),
        ({"method": "DELETE"}, "INVALID_PARAMS"),
        ({"csv": {"delimiter": ";"}}, "INVALID_PARAMS"),  # and no format
        ({"json": {"record": "a"}}, "INVALID_CONFIG"),
        ({"paginate": {"style": "cursor"}}, "INVALID_CONFIG"),
        ({"paginate": {"style": "links"}}, "INVALID_CONFIG"),
        ({"paginate": {"style": "page"}}, "INVALID_CONFIG"),
        ({"paginate": {"style": "page", "param": "p", "path": "x"}}, "INVALID_CONFIG"),
        ({"paginate": {"style": "offset", "param": "o", "limit": 5}}, "INVALID_CONFIG"),
        (
            {"paginate": {"style": "offset", "param": "o", "limit_param": "o"}},
            "INVALID_CONFIG",
        ),
        ({"paginate": {"style": "page", "param": "p"}, "params": {"p": 3}}, "INVALID_PARAMS"),
        ({"paginate": {"style": "link_header"}, "format": "csv"}, "INVALID_PARAMS"),
        ({"max_rows": 0}, "INVALID_PARAMS"),
    ],
)
def test_a_call_that_cannot_work_is_refused_before_a_request(s, server, crm, params, code):
    failed(s.dispatch("httpapi.fetch_all", profile=crm, path="/o", **params), code)
    assert server.sent == []


@dataclass(frozen=True, kw_only=True)
class FtpConfig(ConnectorConfig):
    pass


FTP = ModuleSpec(
    "ftp", ModuleConfig, (connector_schema_handler("ftp"),), connector_configs={"ftp": FtpConfig}
)


def test_a_profile_on_another_platform_is_refused_by_name(server):
    with inline_session(modules=(toft_httpapi.MODULE, FTP)) as s:
        add_profile(s, "files", "ftp", settings={"host": "box"})
        for operation, more in (("fetch_all", {"path": "/o"}), ("probe", {})):
            res = s.dispatch(f"httpapi.{operation}", profile="files", **more)
            assert "'ftp'" in failed(res, "NOT_AN_HTTP_PROFILE").message


def test_the_limits_are_the_module_s_config(server):
    server.on("/base/o", answer([{"id": i} for i in range(5)]))
    config = HttpApiConfig(max_rows=2)
    with inline_session(modules=(toft_httpapi.MODULE,), httpapi=config) as s:
        add_http(s, "open")
        res = s.dispatch("httpapi.fetch_all", profile="open", path="/o")
    assert res.status is Status.PARTIAL and res.value.num_rows == 2
