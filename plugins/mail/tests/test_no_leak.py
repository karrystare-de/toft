"""No client secret, refresh token, access token or word of a server's error reaches a report, an
error, run history, a log or a file (criterion 9). Markers sit in the profiles' secrets, in the
tokens and in what the servers answer; then every result, every run and log row, everything
logged or written to fd 1 and 2, every address asked for and every byte under TOFT_HOME is
searched for each. `test_ews.py` does the same for a password, through the real driver."""

from __future__ import annotations

import json
import logging

import toft_mail
from toft.contracts import ExecutionResult
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import http_answer, http_broken, inline_session

from .conftest import SECRET, add_owa
from .graph_server import NEXT_REFRESH, TOKEN, TOKEN_PATH, refused
from .world import File, Mail

REFRESH = "0.AVYAx-refresh_7f3a/91c4==.\u0111"
WORDS = ("said-by-entra", "said-by-graph", "AADSTS")
MARKERS = {
    form
    for m in (SECRET, TOKEN, REFRESH, NEXT_REFRESH, *WORDS)
    for form in (m, json.dumps(m)[1:-1], json.dumps(m, ensure_ascii=False)[1:-1])
}


def text_of(res: ExecutionResult) -> str:
    issues = " ".join(f"{i.message} {i.hint}" for i in (*res.errors, *res.warnings))
    return json.dumps(res.to_dict(), default=str) + repr(res) + issues


def found(text: str) -> list[str]:
    return [m for m in MARKERS if m in text]


def test_no_operation_writes_a_secret_anywhere(server, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    results: dict[str, ExecutionResult] = {}
    inbox = server.path("mailFolders", "inbox")
    fails = {
        "sign-in": (TOKEN_PATH, refused("invalid_client", 401)),
        "expired": (TOKEN_PATH, refused("invalid_grant")),
        "no-token": (TOKEN_PATH, http_answer({"access_token": f"{TOKEN}\n{SECRET}"})),
        "token-gone": (TOKEN_PATH, http_broken()),
        "denied": (inbox, http_answer({"error": {"message": f"said-by-graph {TOKEN}"}}, 403)),
        "broken": (inbox, http_answer(f"said-by-graph {TOKEN}".encode(), 200)),
        "led-away": (inbox, http_answer(b"", 302, location=f"https://x.test/{TOKEN}")),
    }
    with inline_session(modules=(toft_mail.MODULE,)) as s:
        s.dispatch("storage.create", scope="pub").raise_for_error()
        add_owa(s, "app", connector={"retries": 0})
        add_owa(s, "me", login="oauth_device", secret=REFRESH, connector={"retries": 0})
        for name, secret in (("app", SECRET), ("me", REFRESH)):
            server.granted = secret
            # a server that knows a secret can name a file by it, and a report tells names
            server.world.folder("Inbox").clear()
            files = [File("a.csv", b"id\n1\n"), File(f"{secret}.csv")]
            server.world.add(Mail(f"for {secret} {TOKEN}", files))
            to = {"profile": name, "to_scope": "pub", "to_dir": name}
            results[f"{name}-test"] = s.dispatch("vault.test", name=name)
            results[f"{name}-list"] = s.dispatch("mail.list", profile=name)
            results[f"{name}-download"] = s.dispatch("mail.download", **to)
            results[f"{name}-all"] = s.dispatch("mail.fetch_all", profile=name, attachment="a.csv")
            results[f"{name}-dry"] = s.dispatch("mail.download", dry_run=True, **to)
        worked = [w for w, res in results.items() if res.ok]
        for what, (path, reply) in fails.items():
            server.on(path, reply)
            for name in ("app", "me"):
                results[f"{what}-{name}"] = s.dispatch("mail.list", profile=name)
                results[f"{what}-{name}-test"] = s.dispatch("vault.test", name=name)
            server.on(path)
        with RunCatalog.for_tenant(s.context) as cat:
            rows = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    # it was all used, so there was something to leak
    sent = [body for r in server.sent if (body := r.body)]
    for form in (b"client_secret=Zx8", b"refresh_token=0."):
        assert any(form in body for body in sent)
    for name in ("app", "me"):
        assert "for <redacted> <redacted>" in str(results[f"{name}-list"].report["messages"])
    assert len(worked) >= 8 and all(not res.ok for w, res in results.items() if w not in worked)
    for what, res in results.items():
        assert found(text_of(res)) == [], what
    assert found(json.dumps(rows, default=str, ensure_ascii=False)) == []
    assert found(" ".join(server.targets)) == [], "an address"
    assert found(caplog.text) == []
    out, err = capfd.readouterr()
    assert found(out + err) == []
    written = b"".join(p.read_bytes() for p in sorted(toft_home().rglob("*")) if p.is_file())
    assert [m for m in MARKERS if m.encode() in written] == []
