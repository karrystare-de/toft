"""How each style asks for the next page, where the pages end, and what a server that lies about
its next page gets: its own host only, no loop, and no end past the limit."""

from __future__ import annotations

import pytest

import toft_httpapi
from toft.core.errors import ErrorCategory
from toft.testing import inline_session
from toft_httpapi.configs import HttpApiConfig

from .conftest import SECRET, add_http, failed, ok
from .fakes import answer

LINK = {"style": "link_header"}


def rows(first: int, count: int) -> list[dict[str, int]]:
    return [{"id": first + i} for i in range(count)]


def fetch(s, crm: str, paginate, **params):
    return s.dispatch("httpapi.fetch_all", profile=crm, path="/o", paginate=paginate, **params)


def ids(res) -> list[int]:
    return ok(res).value.column("id").to_pylist()


# -- the styles ----------------------------------------------------------------------------------


def test_link_header_follows_rel_next(s, server, crm):
    server.on(
        "/base/o",
        answer(rows(0, 2), link='<https://api.test/base/o?page=1>; rel="first", '
                                '<https://api.test/base/o?page=2&q=a%2Cb>; rel="next"'),
        answer(rows(2, 2), link="</base/o?page=3>; title=x; rel=next"),
        answer(rows(4, 1), link='<https://API.test:443/base/o?page=1>; rel="prev"'),
    )  # fmt: skip
    assert ids(fetch(s, crm, LINK, params={"q": "a,b"})) == [0, 1, 2, 3, 4]
    assert server.targets == ["/base/o?q=a%2Cb", "/base/o?page=2&q=a%2Cb", "/base/o?page=3"]


def test_offset_counts_the_records_read(s, server, crm):
    server.on("/base/o", answer(rows(0, 3)), answer(rows(3, 3)), answer(rows(6, 1)))
    style = {"style": "offset", "param": "skip", "limit_param": "take", "limit": 3}
    assert ids(fetch(s, crm, style)) == list(range(7))
    assert server.targets == [
        "/base/o?take=3&skip=0", "/base/o?take=3&skip=3", "/base/o?take=3&skip=6",
    ]  # fmt: skip


def test_an_api_that_gives_fewer_than_asked_for_loses_no_record(s, server, crm):
    """Asked for 100, this API gives 2 a page: the first page's own count is the measure."""
    server.on("/base/o", answer(rows(0, 2)), answer(rows(2, 2)), answer(rows(4, 2)), answer([]))
    style = {"style": "offset", "param": "skip", "limit_param": "take"}
    assert ids(fetch(s, crm, style)) == list(range(6))
    assert server.targets[1] == "/base/o?take=100&skip=2"


def test_page_counts_the_pages(s, server, crm):
    server.on("/base/o", answer(rows(0, 2)), answer(rows(2, 2)), answer([]))
    assert ids(fetch(s, crm, {"style": "page", "param": "p", "start": 0})) == [0, 1, 2, 3]
    assert server.targets == ["/base/o?p=0", "/base/o?p=1", "/base/o?p=2"]


def test_a_404_past_the_first_page_is_the_end_and_says_so(s, server, crm):
    server.on("/base/o", answer(rows(0, 2)), answer({"detail": "Invalid page."}, 404))
    res = ok(fetch(s, crm, {"style": "page", "param": "p"}))
    assert ids(res) == [0, 1] and [w.code for w in res.warnings] == ["LAST_PAGE_ASSUMED"]
    server.on("/base/o", answer({"detail": "Invalid page."}, 404))
    failed(fetch(s, crm, {"style": "page", "param": "p"}), "HTTP_NOT_FOUND")


@pytest.mark.parametrize("last", [None, "", False])
def test_a_cursor_ends_when_the_answer_gives_none(s, server, crm, last):
    style = {"style": "cursor", "path": "pages.0.next", "param": "after", "limit_param": "n",
             "limit": 2}  # fmt: skip
    server.on("/base/o", answer({"d": rows(0, 2), "pages": [{"next": 77}]}),
              answer({"d": rows(2, 1), "pages": [{"next": last}]}))  # fmt: skip
    assert ids(fetch(s, crm, style, json={"records": "d"})) == [0, 1, 2]
    assert server.targets == ["/base/o?n=2", "/base/o?n=2&after=77"]


def test_a_first_page_with_nothing_where_the_cursor_should_be_warns(s, server, crm):
    server.on("/base/o", answer({"d": rows(0, 2), "meta": {"nxt": "c1"}}))
    style = {"style": "cursor", "path": "meta.next", "param": "after"}
    res = ok(fetch(s, crm, style, json={"records": "d"}))
    (warning,) = res.warnings
    assert warning.code == "LAST_PAGE_ASSUMED" and "nxt" not in f"{warning.message}{warning.hint}"


def test_the_profile_s_page_size_is_asked_for(s, server):
    add_http(s, "sized", connector={"page_size": 25})
    server.on("/base/o", answer([]))
    for style, target in (
        ({"style": "offset", "param": "skip", "limit_param": "n"}, "/base/o?n=25&skip=0"),
        ({"style": "page", "param": "p", "limit_param": "n", "limit": 9}, "/base/o?n=9&p=1"),
        ({"style": "link_header", "limit_param": "n"}, "/base/o?n=25"),
        ({"style": "link_header"}, "/base/o"),
    ):
        fetch(s, "sized", style)
        assert server.targets[-1] == target


# -- a next page is the server's word ------------------------------------------------------------


@pytest.mark.parametrize(
    "link",
    [
        "https://evil.test/base/o?page=2",
        "//evil.test/base/o",
        "http://api.test/base/o?page=2",  # from https to http
        "https://api.test:8443/base/o",
        "https://api.test@evil.test/o",
        "https://api.test:443@evil.test/o",
        "https://user@api.test/o",
        "https://api.test.evil.test/o",
        "https://[evil/o",
        "ftp://api.test/o",
        "file:///etc/passwd",
        "https://api.test:99999/o",
    ],
)
def test_a_next_page_on_another_host_is_not_followed(s, server, crm, link):
    server.on("/base/o", answer(rows(0, 1), link=f'<{link}>; rel="next"'))
    error = failed(fetch(s, crm, LINK), "OFF_SITE_URL")
    assert "evil" not in f"{error.message}{error.hint}"
    assert server.hosts == {"https://api.test"} and len(server.sent) == 1


@pytest.mark.parametrize(
    ("link", "target"),
    [
        ("https:evil.test/o", "/base/evil.test/o"),
        ("https:\\\\evil.test\\o", "/base/%5C%5Cevil.test%5Co"),
        ("\\\\evil.test\\o", "/base/%5C%5Cevil.test%5Co"),
        ("/o\r\nX-Evil: 1", "/o%0D%0AX-Evil:%201"),
        ("/o?a=b c", "/o?a=b%20c"),
        ("?page=2", "/base/o?page=2"),
        ("/../../x", "/x"),
    ],
)
def test_a_next_page_made_to_mislead_is_only_a_path_on_our_host(s, server, crm, link, target):
    server.on("/base/o", answer(rows(0, 1), link=f'<{link}>; rel="next"'), answer([]))
    fetch(s, crm, LINK)
    assert server.targets[1] == target and server.hosts == {"https://api.test"}


def test_a_next_page_that_leads_back_is_a_loop(s, server, crm):
    server.on("/base/o", answer(rows(0, 1), link='</base/o>; rel="next"'))
    error = failed(fetch(s, crm, LINK), "PAGE_LOOP")
    assert "page 2" in error.message and len(server.sent) == 1
    server.sent.clear()
    server.on("/base/o", answer({"d": rows(0, 1), "next": "same"}))
    style = {"style": "cursor", "path": "next", "param": "after"}
    failed(fetch(s, crm, style, json={"records": "d"}), "PAGE_LOOP")
    assert len(server.sent) == 2


def test_pages_with_no_end_stop_at_the_limit(server):
    def endless(request):
        return answer([], link=f'</base/o?n={len(server.sent)}>; rel="next"')

    server.on("/base/o", endless)
    config = HttpApiConfig(max_pages=20)
    with inline_session(modules=(toft_httpapi.MODULE,), httpapi=config) as s:
        add_http(s, "crm", secret=SECRET, login="bearer")
        error = failed(fetch(s, "crm", LINK), "TOO_MANY_PAGES")
    assert "20 pages" in error.message and len(server.sent) == 20


@pytest.mark.parametrize("cursor", [{"a": 1}, [1], True, 1.5, "x" * 9000])
def test_a_next_cursor_that_is_no_cursor_is_refused(s, server, crm, cursor):
    server.on("/base/o", answer({"d": rows(0, 1), "next": cursor}))
    style = {"style": "cursor", "path": "next", "param": "after"}
    failed(fetch(s, crm, style, json={"records": "d"}), "CURSOR_INVALID")


# -- a page that is no data ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (b"<html>hunter2</html>", "ANSWER_NOT_JSON"),
        (b"", "ANSWER_NOT_JSON"),
        (b'{"a": "hunter2', "ANSWER_NOT_JSON"),
        (b'\xff\xfe"hunter2"', "ANSWER_NOT_JSON"),
        (b"[" * 100_000, "ANSWER_TOO_DEEP"),
        (b'{"hunter2": []}', "NOT_RECORDS"),
        (b'"hunter2"', "NOT_RECORDS"),
        (b'["hunter2"]', "NOT_RECORDS"),
    ],
)
def test_an_answer_that_is_no_list_of_records_names_the_page_not_its_words(
    s, server, crm, body, code
):
    server.on("/base/o", answer(body))
    error = failed(fetch(s, crm, None), code)
    assert "hunter2" not in f"{error.message}{error.hint}" and "'crm'" in error.message


def test_an_answer_too_wide_is_refused(s, server, crm):
    server.on("/base/o", answer([{f"k{i}": 1 for i in range(5000)}]))
    error = failed(fetch(s, crm, None), "JSON_TOO_WIDE")
    assert "flatten" in error.hint and error.category is ErrorCategory.INVALID_INPUT
    assert ok(fetch(s, crm, None, json={"flatten": "none"})).value.num_rows == 1


def test_a_page_of_records_with_no_key_in_common_is_refused(s, server, crm, monkeypatch):
    monkeypatch.setattr("toft_httpapi.handlers.MAX_CELLS", 1000)
    server.on("/base/o", answer([{f"k{i}": 1} for i in range(40)]))
    error = failed(fetch(s, crm, None), "JSON_TOO_WIDE")
    assert "page 1" in error.message and error.category is ErrorCategory.INVALID_INPUT


@pytest.mark.parametrize("body", [b'[{"a": {"b": 1}, "a.b": 2}]', b'[{"a": 1, "a": 2}]'])
def test_what_is_wrong_with_an_answer_is_never_called_a_file_s(s, server, crm, body):
    server.on("/base/o", answer(body))
    res = fetch(s, crm, None)
    (told,) = res.errors or res.warnings
    said = f"{told.message} {told.hint}".split()
    assert told.code.startswith("JSON_") and "file" not in said and "file." not in said
