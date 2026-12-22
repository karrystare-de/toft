"""httpapi on the command line: a call as a person types it, profile names completing, a missing
param asked for in a terminal, and `--json`."""

from __future__ import annotations

import builtins
import json

import pytest

from .conftest import BASE, SECRET
from .fakes import answer


@pytest.fixture
def crm(cli, server) -> str:
    code, out, err = cli("vault", "add", "crm", "--platform", "http", "--settings",
                         f"base_url={BASE}", "--settings", "login=bearer", "--settings",
                         "header_x_tenant=7", "--secret", SECRET)  # fmt: skip
    assert code == 0, out + err
    return "crm"


def test_a_call_as_it_is_typed(cli, server, crm):
    server.on("/base/b/HN/o", answer({"items": [{"id": 1, "name": "An"}], "next": None}))
    code, out, err = cli(
        "httpapi", "fetch-all", crm, "/b/{{branch}}/o", "--params", "since=2026-01-01",
        "--params", "limit={{n}}", "--binds", "branch=HN", "--binds", "n=5",
        "--json-opts", '{"records": "items"}',
        "--paginate", '{"style": "cursor", "path": "next", "param": "after"}',
    )  # fmt: skip
    assert code == 0, out + err
    assert "An" in out and server.query() == [("since", "2026-01-01"), ("limit", "5")]
    assert server.headers()["x-tenant"] == "7"


def test_a_post_s_body_is_typed_as_json(cli, server, crm):
    server.on("/base/find", answer([{"id": 1}]))
    code, out, err = cli("httpapi", "fetch-one", crm, "/find", "--method", "POST", "--body",
                         '{"ids": [1, 2], "deep": {"a": true}}')  # fmt: skip
    assert code == 0, out + err
    assert json.loads(server.sent[-1].body) == {"ids": [1, 2], "deep": {"a": True}}


def test_a_body_is_typed_as_a_list_or_as_its_keys(cli, server, crm):
    server.on("/base/find", answer([{"id": 1}]))
    post = ("httpapi", "fetch-one", crm, "/find", "--method", "POST")
    for words, sent in (
        (['[{"id": 1}]'], [{"id": 1}]),
        (["since=2026-01-01", "limit=5"], {"since": "2026-01-01", "limit": 5}),
    ):
        flags = [part for word in words for part in ("--body", word)]
        code, out, err = cli(*post, *flags)
        assert code == 0, out + err
        assert json.loads(server.sent[-1].body) == sent
    code, out, err = cli(*post, "--body", '[{"id": 1}')  # a slip is no text of its own
    assert code != 0 and "INVALID_PARAMS" in err and len(server.sent) == 2


def test_json_prints_the_result_contract(cli, server, crm):
    code, out, err = cli("--json", "httpapi", "fetch-all", crm, "/none")
    result = json.loads(out)
    assert code != 0 and result["errors"][0]["code"] == "HTTP_NOT_FOUND"
    code, out, err = cli("storage", "create", "pub")
    server.on("/base/f.csv", answer(b"a\n"))
    code, out, err = cli("--json", "httpapi", "download", "@last", "/f.csv", "--to-scope", "pub")
    assert code == 0, out + err
    assert json.loads(out)["report"]["files"][0]["to_name"] == "f.csv"


def test_profiles_complete_and_the_hidden_operation_is_not_listed(cli, crm):
    assert cli("_complete", "httpapi", "probe", "")[1].split() == ["crm", "@last"]
    assert "connector_schema" not in cli("_complete", "httpapi", "")[1]


def test_a_missing_param_is_asked_for_in_a_terminal(cli, server, crm, monkeypatch):
    server.on("/base/o", answer([{"id": 1}]))
    asked: list[str] = []
    typed = iter(["crm", "/o"])
    monkeypatch.setattr(builtins, "input", lambda prompt="": asked.append(prompt) or next(typed))
    code, out, err = cli("httpapi", "fetch-all", tty=True)
    assert code == 0, out + err
    assert [p.split(" ")[0] for p in asked] == ["profile", "path"]


def test_vault_test_on_the_command_line(cli, server, crm):
    server.on("/base", answer({}))
    code, out, err = cli("vault", "test", crm)
    assert code == 0 and "api.test" in out and SECRET not in out + err
