"""What a call's path, params, body and binds make: values filled as values, never as text of
the request, and a path that never says where the request goes."""

from __future__ import annotations

import json

import pytest

import toft_httpapi
from toft import modules
from toft.testing import failed, inline_session, ok, plan_of
from toft.testing import http_answer as answer

from .conftest import add_http

EVIL = "../admin?x=1&y=2#z"
LINES = "a\r\nX-Evil: 1\r\n\r\nGET /other HTTP/1.1"


def fetched(s, server, crm: str, **params):
    """The one request a fetch with `params` sends."""
    server.sent.clear()
    server._replies = _Any()
    ok(s.dispatch("httpapi.fetch_all", profile=crm, **params))
    (sent,) = server.sent
    return sent


class _Any(dict):
    """Every path answers with one record."""

    def get(self, key, default=None):
        return [answer([{"id": 1}])]


# -- the path never leaves the profile's host or its base ----------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "//evil.test/x",
        "https://evil.test/x",
        "http://evil.test",
        "HTTPS://evil.test/x",
        "\\\\evil.test\\x",
        "/a\\..\\b",
        "/v1/../../admin",
        "..",
        "/./x",
        "/a//b",
        "/orders?since=1",
        "/orders#top",
        "/orders\r\nX-Evil: 1",
        "/orders\n",
        "/orders\x00",
        "file:///etc/passwd",
        "C:/Program Files/Git/evil",  # what Git Bash makes of /evil
    ],
)
def test_a_path_that_is_no_plain_path_is_refused_before_a_request(s, server, crm, path):
    for operation, more in (("fetch_all", {}), ("download", {"to_scope": "pub"})):
        s.dispatch("storage.create", scope="pub")
        error = failed(
            s.dispatch(f"httpapi.{operation}", profile=crm, path=path, **more), "INVALID_PATH"
        )
        assert "evil" not in f"{error.message}{error.hint}"
    assert server.sent == []


@pytest.mark.parametrize(
    ("path", "target"),
    [
        ("v1/orders", "/base/v1/orders"),
        ("/v1/orders/", "/base/v1/orders/"),
        ("", "/base"),
        ("/", "/base"),
        ("@evil.test/x", "/base/@evil.test/x"),
        ("/users/@me", "/base/users/@me"),
        ("evil.test:443/x", "/base/evil.test:443/x"),
        ("/%2e%2e/%2f%2fevil.test", "/base/%252e%252e/%252f%252fevil.test"),
        ("/a b/é", "/base/a%20b/%C3%A9"),
        ("/...", "/base/..."),
    ],
)
def test_a_path_goes_under_the_profile_s_base_encoded(s, server, crm, path, target):
    sent = fetched(s, server, crm, path=path)
    assert sent.target == target and sent.site.origin == "https://api.test"


# -- binds ---------------------------------------------------------------------------------------


def test_a_bind_is_filled_as_a_value_wherever_it_stands(s, server, crm):
    sent = fetched(
        s, server, crm, path="/acct/{{acct}}/items", method="POST",
        params={"q": "{{q}}", "note": "from {{ q }}!", "n": "{{n}}", "ids": ["{{n}}", 2]},
        body={"n": "{{n}}", "list": ["{{q}}", {"deep": "{{none}}"}], "text": "n={{n}}, {{yes}}"},
        binds={"acct": EVIL, "q": "a&b=c {{n}}", "n": 7, "none": None, "yes": True},
    )  # fmt: skip
    assert sent.target.partition("?")[0] == "/base/acct/..%2Fadmin%3Fx%3D1%26y%3D2%23z/items"
    assert server.query() == [
        ("q", "a&b=c {{n}}"),  # a value is never read for {{...}} again
        ("note", "from a&b=c {{n}}!"),
        ("n", "7"),
        ("ids", "7"),
        ("ids", "2"),
    ]
    assert json.loads(sent.body) == {
        "n": 7,  # a value alone keeps its type
        "list": ["a&b=c {{n}}", {"deep": None}],
        "text": "n=7, true",
    }


@pytest.mark.parametrize(
    ("body", "sent"),
    [
        ([{"id": 1}, {"id": "{{n}}"}], [{"id": 1}, {"id": 7}]),
        ([], []),
        ({}, {}),
        ((1, "{{n}}"), [1, 7]),
    ],
)
def test_a_body_is_a_list_or_an_object(s, server, crm, body, sent):
    binds = {"n": 7} if "{{n}}" in str(body) else {}
    got = fetched(s, server, crm, path="/o", method="POST", body=body, binds=binds)
    assert json.loads(got.body) == sent


def test_a_line_break_in_a_param_or_a_bind_starts_no_header(s, server, crm):
    sent = fetched(s, server, crm, path="/o", params={"a": LINES, "b": "{{x}}"}, binds={"x": LINES})
    assert "\r" not in sent.target and "\n" not in sent.target and " " not in sent.target
    assert server.query() == [("a", LINES), ("b", LINES)]


@pytest.mark.parametrize("value", [LINES, "..", ".", "", None, "a\nb"])
def test_a_bind_the_path_can_t_take_is_refused(s, server, crm, value):
    error = failed(
        s.dispatch("httpapi.fetch_all", profile=crm, path="/o/{{x}}", binds={"x": value}),
        "INVALID_PATH",
    )
    assert "part 2" in error.message and server.sent == []


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"path": "/o/{{x}}"}, "BIND_MISMATCH"),
        ({"path": "/o", "binds": {"x": 1}}, "BIND_MISMATCH"),
        ({"path": "/o", "params": {"a": "{{ x-y }}"}}, "INVALID_TEMPLATE"),
        ({"path": "/o", "params": {"a": "{{x"}}, "INVALID_TEMPLATE"),
        ({"path": "/o", "params": {"a": "{{}}"}}, "INVALID_TEMPLATE"),
        ({"path": "/o", "params": {"{{x}}": 1}, "binds": {"x": 1}}, "INVALID_TEMPLATE"),
        ({"path": "/o", "params": {"": 1}}, "INVALID_TEMPLATE"),
        ({"path": "/o", "params": {"a": {"b": 1}}}, "INVALID_PARAMS"),
        ({"path": "/o", "params": {"a": "\ud800"}}, "INVALID_PARAMS"),
        ({"path": "/o/{{x}}", "binds": {"x": [1]}}, "INVALID_PARAMS"),
        ({"path": "/o", "binds": {"x y": 1}}, "INVALID_PARAMS"),
        (
            {"path": "/o", "method": "POST", "body": {"{{x}}": 1}, "binds": {"x": 1}},
            "INVALID_TEMPLATE",
        ),
        ({"path": "/o", "method": "POST", "body": {"a": float("nan")}}, "INVALID_PARAMS"),
    ],
)
def test_a_request_that_can_t_be_made_is_refused_before_it_is_sent(s, server, crm, params, code):
    failed(s.dispatch("httpapi.fetch_all", profile=crm, **params), code)
    assert server.sent == []


@pytest.mark.parametrize(
    "more",
    [
        {"path": "/{{regoin}}"},
        {"path": "/o", "params": {"at": "in {{ regoin }}"}},
        {"path": "/o", "method": "POST", "body": ["{{regoin}}"]},
    ],
)
def test_a_misspelt_hole_is_named_with_the_bind_close_to_it(s, server, crm, more):
    given = {"region": "hunter2", "day": 1}
    error = failed(
        s.dispatch("httpapi.fetch_all", profile=crm, binds=given, **more), "BIND_MISMATCH"
    )
    assert "{{regoin}}, which no bind fills" in error.message
    assert error.hint.startswith("Did you mean `region`?") and "hunter2" not in error.hint


def test_a_hole_that_may_be_a_value_is_not_named(s, server, crm):
    token = "ghp_" + "a" * 36
    call = {"profile": crm, "path": f"/{{{{{token}}}}}", "binds": {token[:-1]: 1}}
    error = failed(s.dispatch("httpapi.fetch_all", **call), "BIND_MISMATCH")
    assert "ghp_" not in f"{error.message}{error.hint}"


SECRET_NAMES = ["api_key", "token", "access_token", "Password", "sig", "auth"]


@pytest.mark.parametrize("value", ["x", "{{b}}", ["x"]])
def test_a_secret_is_not_taken_as_a_param(s, server, crm, value):
    """An address is kept by the logs of every server and proxy on its way."""
    call = {"profile": crm, "path": "o", "binds": {"b": "x"} if value == "{{b}}" else {}}
    for name in SECRET_NAMES:
        params = {"a": 1, name: value}
        error = failed(s.dispatch("httpapi.fetch_all", params=params, **call), "SECRET_IN_ADDRESS")
        assert f"`{name}`" in error.message and server.sent == []
        assert "toft vault edit crm --settings login=api_key_header --secret -" in error.hint
        res = s.dispatch("httpapi.download", params=params, to_scope="pub", **call)
        failed(res, "SECRET_IN_ADDRESS")


def test_a_value_that_can_only_be_a_secret_is_not_taken_in_an_address(s, server, crm):
    token = "ghp_" + "aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hI6"
    for call in (
        {"path": "o", "params": {"q": token}},
        {"path": "o", "params": {"q": "{{b}}"}, "binds": {"b": token}},
        {"path": f"o/{token}"},
        {"path": "o/{{b}}", "binds": {"b": token}},
    ):
        error = failed(s.dispatch("httpapi.fetch_all", profile=crm, **call), "SECRET_IN_ADDRESS")
        assert token not in f"{error.message} {error.hint}" and server.sent == []


@pytest.mark.parametrize("name", ["pageToken", "page_token", "nextPageToken", "next_token",
                                  "continuation-token", "sync_token", "key", "tokens"])  # fmt: skip
def test_a_param_that_says_where_a_page_begins_is_no_secret(s, server, crm, name):
    server.on("/base/o", answer([{"id": 1}]))
    ok(s.dispatch("httpapi.fetch_all", profile=crm, path="o", params={name: "x"}))
    # and `paginate` may send its cursor as any name an API gives it
    by_token = {"style": "cursor", "path": "next", "param": "token"}
    options = {"paginate": by_token, "json": {"records": "d"}}
    server.on("/base/o", answer({"d": [{"id": 1}], "next": "n"}), answer({"d": []}))
    ok(s.dispatch("httpapi.fetch_all", profile=crm, path="o", **options))
    assert server.query() == [("token", "n")]


def test_a_name_that_may_be_a_value_is_told_by_its_place(s, server, crm):
    error = failed(
        s.dispatch("httpapi.fetch_all", profile=crm, path="/o", params={"a": 1, "4417 1234": {}}),
        "INVALID_PARAMS",
    )
    assert "param 2" in error.message and "4417" not in f"{error.message}{error.hint}"


# -- lookups -------------------------------------------------------------------------------------


@pytest.fixture
def with_lookups(server):
    with inline_session(modules=(toft_httpapi.MODULE,)) as s:
        add_http(s, "crm")
        s.dispatch("lookups.set", name="crm.branches", data=["HN", "SG"]).raise_for_error()
        s.dispatch("lookups.set", name="crm.region", data="north/east").raise_for_error()
        yield s


TEMPLATE = {
    "path": "/r/{{lookup:crm.region}}",
    "params": {"branch": "{{ lookup:crm.branches }}", "region": "{{lookup:crm.region}}"},
}


def test_a_lookup_is_asked_for_while_planning(with_lookups, server):
    plan = plan_of(with_lookups, "httpapi.fetch_all", profile="crm", **TEMPLATE)
    asked = [a.call.params["name"] for a in plan.answers if a.call.operation == "lookups.get"]
    assert sorted(asked) == ["crm.branches", "crm.region"]  # each once
    assert server.sent == []


def test_the_job_fills_a_lookup_from_its_ticket(with_lookups, server):
    server.on("/base/r/north%2Feast", answer([{"id": 1}]))
    ok(with_lookups.dispatch("httpapi.fetch_all", profile="crm", **TEMPLATE))
    assert server.query() == [("branch", "HN"), ("branch", "SG"), ("region", "north/east")]
    server.on("/base/find", answer([{"id": 1}]))
    ok(with_lookups.dispatch("httpapi.fetch_all", profile="crm", path="/find", method="POST",
                             body={"in": "{{lookup:crm.branches}}"}))  # fmt: skip
    assert json.loads(server.sent[-1].body) == {"in": ["HN", "SG"]}


def test_a_lookup_that_is_not_there_is_refused_before_a_request(with_lookups, server):
    error = failed(
        with_lookups.dispatch("httpapi.fetch_all", profile="crm", path="/{{lookup:crm.regio}}"),
        "LOOKUP_NOT_FOUND",
    )
    assert "crm.region" in error.hint and server.sent == []
    failed(  # a list has no text of its own
        with_lookups.dispatch("httpapi.fetch_all", profile="crm", path="/{{lookup:crm.branches}}"),
        "INVALID_PARAMS",
    )


def test_a_lookup_without_the_lookups_plugin_says_what_it_needs(server, monkeypatch):
    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)  # no plugin but ours
    with inline_session(modules=(toft_httpapi.MODULE,)) as s:
        add_http(s, "crm")
        res = s.dispatch("httpapi.fetch_all", profile="crm", path="/{{lookup:x}}")
    assert "binds" in failed(res, "NEEDS_LOOKUPS").hint and server.sent == []


# -- run history ---------------------------------------------------------------------------------


def test_run_history_keeps_no_value_of_a_request(s, server, crm):
    server.on("/base/o", answer([{"id": 1}]))
    res = ok(s.dispatch(
        "httpapi.fetch_all", profile=crm, path="/o", method="POST",
        params={"key": "value-one"}, body={"pin": "value-two", "n": "{{x}}"},
        binds={"x": "value-three"},
    ))  # fmt: skip
    kept = s.dispatch("runs.show", run_id=res.run_id).raise_for_error().report
    assert "'key'" in str(kept) and "value-" not in str(kept)
