"""No secret, token, bind, param or word of the server's reaches a report, an error, run
history, a log or a file (criterion 8). Markers sit in the profiles' secrets, in the calls and in
what the server answers; then every result, every run and log row, everything logged or written
to fd 1 and 2, and every byte under TOFT_HOME is searched for each one, and its URL forms."""

from __future__ import annotations

import base64
import json
import logging
from urllib.parse import quote, quote_plus

import toft_httpapi
from toft.contracts import ExecutionResult
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import inline_session
from toft_httpapi.transport import Failure

from .conftest import SECRET, add_http
from .fakes import FakeAnswer, answer, broken

TOKEN = "issued-91c4-token"  # what the API's login gave
BOUND = "bound/4e1c&value"
PARAM = "param-77aa-value"
SAID = "said-20fe-by-the-server"
BASIC = base64.b64encode(f"ann:{SECRET}".encode()).decode()
MARKERS = {
    form
    for m in (SECRET, TOKEN, BOUND, PARAM, SAID, BASIC)
    for form in (m, quote(m, safe=""), quote_plus(m), json.dumps(m)[1:-1])
}


def text_of(res: ExecutionResult) -> str:
    issues = " ".join(f"{i.message} {i.hint}" for i in (*res.errors, *res.warnings))
    return json.dumps(res.to_dict(), default=str) + repr(res) + issues


def every_byte() -> bytes:
    return b"".join(p.read_bytes() for p in sorted(toft_home().rglob("*")) if p.is_file())


def found(text: str) -> list[str]:
    return [m for m in MARKERS if m in text]


CALL = {"path": "/o/{{b}}", "params": {"q": PARAM, "b": "{{b}}"}, "binds": {"b": BOUND}}
LOGINS = {
    "bearer": {"login": "bearer"},
    "basic": {"login": "basic", "user": "ann"},
    "header": {"login": "api_key_header"},
    "query": {"login": "api_key_query"},
    "oauth": {"login": "oauth_client", "client_id": "c", "login_url": "https://api.test/token"},
}
REPLIES = {
    "refused": lambda: answer({"error": f"{SAID} {SECRET} {BOUND}"}, 400, x_said=SAID),
    "login-refused": lambda: answer(SAID.encode(), 401, www_authenticate=SAID),
    "elsewhere": lambda: answer(b"", 302, location=f"https://{SAID}.test/?k={SECRET}"),
    "not-json": lambda: answer(f"<html>{SAID} {SECRET}".encode()),
    "not-records": lambda: answer({SAID: SECRET}),
    "bad-link": lambda: answer([{"id": 1}], link=f'<https://{SAID}.test/>; rel="next"'),
    "cut": lambda: FakeAnswer(200, {"Content-Length": "9999"}, [SAID.encode()]),
    "down": lambda: broken(Failure.UNREACHABLE, "ConnectionRefusedError"),
    "bug": lambda: RuntimeError(f"{SAID} {SECRET} {TOKEN} {BOUND}"),
}


def test_no_operation_writes_a_secret_or_a_value_anywhere(server, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    results: dict[str, ExecutionResult] = {}
    server.on("/token", answer({"access_token": TOKEN, "note": SAID}))
    where = f"/base/o/{quote(BOUND, safe='')}"
    with inline_session(modules=(toft_httpapi.MODULE,)) as s:
        s.dispatch("storage.create", scope="pub").raise_for_error()
        for name, settings in LOGINS.items():
            add_http(s, name, secret=SECRET, **settings)
            server.on("/base", answer(SAID.encode(), 200, server=SAID))
            results[f"{name}-test"] = s.dispatch("vault.test", name=name)
            server.on(where, answer([{"id": 1}, {"id": 2}]))
            results[f"{name}-all"] = s.dispatch("httpapi.fetch_all", profile=name, **CALL)
            # an API that puts what it was sent in the file's name, which the report tells as
            # `source`: the profile's secret, or what the login made of it
            sent_as = {"basic": BASIC, "oauth": TOKEN}.get(name, SECRET.partition("/")[0])
            said = f'attachment; filename="{sent_as}.csv"'
            server.on(where, answer(b"a", content_disposition=said))
            to = {"to_scope": "pub", "to_name": f"{name}.bin"}
            results[f"{name}-download"] = s.dispatch("httpapi.download", profile=name, **CALL, **to)
        # the rest with the key in the address, which more places could repeat
        query = {"profile": "query", **CALL}
        server.on(where, answer(b"id\n1\n"))
        results["csv"] = s.dispatch("httpapi.fetch_all", format="csv", **query)
        results["dry"] = s.dispatch("httpapi.download", dry_run=True, to_scope="pub", **query)
        server.on(where, answer([{"id": 1}, {"id": 2}]))
        results["one"] = s.dispatch("httpapi.fetch_one", **query)
        cur = results["cursor"] = s.dispatch("httpapi.fetch_many", size=1, **query)
        results["next"] = s.next_batch(cur.run_id, 1)
        s.close_cursor(cur.run_id)
        post = {**CALL, "method": "POST", "body": {"a": PARAM, "b": "{{b}}"}}
        server.on(where, answer([{"id": 1}]))
        results["post"] = s.dispatch("httpapi.fetch_all", profile="query", **post)
        worked = set(results)
        for what, reply in REPLIES.items():
            for name in ("query", "oauth"):  # a key in the address, and a token of two requests
                server.on(where, reply())
                results[f"{what}-{name}"] = s.dispatch(
                    "httpapi.fetch_all", profile=name, paginate={"style": "link_header"}, **CALL
                )
            if what not in ("not-json", "not-records", "bad-link"):  # a file may hold anything
                results[f"{what}-download"] = s.dispatch(
                    "httpapi.download", profile="query", to_scope="pub", **CALL
                )
        server.on("/token", answer({"error": f"{SAID} {SECRET}"}, 400))
        results["token-refused"] = s.dispatch("httpapi.fetch_all", profile="oauth", **CALL)
        with RunCatalog.for_tenant(s.context) as cat:
            rows = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    # it was all sent, so there was something to leak
    sent = " ".join(f"{r.target} {r.headers} {r.body!r}" for r in server.sent)
    assert {SECRET, TOKEN, BASIC, PARAM} <= set(found(sent)) and quote(SECRET, safe="") in sent
    refused = {what for what, res in results.items() if not res.ok}
    assert refused == set(results) - worked, {w: results[w].errors for w in refused & worked}
    for what, res in results.items():
        assert found(text_of(res)) == [], what
    assert found(json.dumps(rows, default=str)) == []
    assert found(caplog.text) == []
    out, err = capfd.readouterr()
    assert found(out + err) == []
    written = every_byte()
    assert [m for m in MARKERS if m.encode() in written] == []


def test_what_is_sent_never_shows_itself(server):
    with inline_session(modules=(toft_httpapi.MODULE,)) as s:
        add_http(s, "query", secret=SECRET, login="api_key_query")
        server.on("/base/o", answer([]))
        s.dispatch("httpapi.fetch_all", profile="query", path="/o").raise_for_error()
    assert found(repr(server.sent[0])) == []
