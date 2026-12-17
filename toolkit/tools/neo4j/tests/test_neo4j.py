"""Neo4j tool tests."""

from __future__ import annotations

import types

import pytest

from tool_checks import SECRET, assert_scrubbed, error_rule_case, leaky_errors, untried_codes
from tool_harness import isolate, load_script, run_json

neo = load_script("neo4j")
NEO_ENV = {"NEO4J_URI": "neo4j://g1:7687", "NEO4J_USER": "neo4j", "NEO4J_PASSWORD": SECRET}


def neo_driver(error=None):
    calls = []
    answers = {
        "RETURN 1": [{"one": 1}],
        "dbms.components": [
            {"name": "Neo4j Kernel", "versions": ["5.26"], "edition": "enterprise"}
        ],
        "SHOW CURRENT USER YIELD roles": [{"roles": ["reader", "PUBLIC"]}],
        "SHOW CURRENT USER": [{"user": "neo4j"}],
        "SHOW HOME DATABASE": [{"name": "neo4j"}],
        "SHOW USER PRIVILEGES": [{"command": "GRANT ACCESS ON DATABASE * TO $role"}],
        "SHOW DATABASES": [{"name": "neo4j"}, {"name": "system"}],
    }

    class Client:
        def verify_connectivity(self):
            if error:
                raise error

        def execute_query(self, cypher, database_=None, routing_=None):
            calls.append((cypher, database_))
            for key, rows in answers.items():
                if key in cypher:
                    return rows, None, None
            return [], None, None

        def close(self):
            calls.append(("close", None))

    def driver(uri, **kw):
        calls.append(("driver", uri, kw))
        return Client()

    return types.SimpleNamespace(
        __version__="5.20",
        GraphDatabase=types.SimpleNamespace(driver=driver),
        basic_auth=lambda u, p: ("basic", u),
        bearer_auth=lambda t: ("bearer",),
        TrustCustomCAs=lambda path: ("ca", path),
        calls=calls,
    )


def test_neo4j_ok_all(monkeypatch, tmp_path):
    isolate(monkeypatch, neo, tmp_path)
    driver = neo_driver()
    code, data = run_json(neo, NEO_ENV, driver, "--all")
    assert code == 0, data
    assert driver.calls[0][2]["auth"] == ("basic", "neo4j")
    info = {i["name"]: i["value"] for i in data["info"]}
    perms = {i["name"]: i["value"] for i in data["permissions"]}
    assert info["Neo4j Kernel"] == "5.26 enterprise" and info["user"] == "neo4j"
    assert perms["roles"] == ["reader", "PUBLIC"] and perms["visible_databases"] == [
        "neo4j",
        "system",
    ]
    assert ("close", None) in driver.calls


def test_neo4j_token_and_ca(monkeypatch, tmp_path):
    isolate(monkeypatch, neo, tmp_path)
    ca = tmp_path / "ca.pem"
    ca.write_text("x")
    driver = neo_driver()
    env = {"NEO4J_URI": "bolt://g1", "NEO4J_TOKEN": SECRET, "NEO4J_CA": str(ca)}
    code, _ = run_json(neo, env, driver)
    kw = driver.calls[0][2]
    assert code == 0 and kw["auth"] == ("bearer",) and kw["trusted_certificates"] == ("ca", str(ca))


@pytest.mark.parametrize(
    ("env", "code"),
    [
        ({"NEO4J_URI": "http://g1:7474"}, "BAD_SETTING"),
        ({"NEO4J_URI": "neo4j://g1", "NEO4J_USER": "u", "NEO4J_TOKEN": "t"}, "BAD_SETTING"),
        ({"NEO4J_URI": "neo4j+s://g1", "NEO4J_CA": "{ca}"}, "BAD_SETTING"),
    ],
)
def test_neo4j_bad_settings(env, code, monkeypatch, tmp_path):
    isolate(monkeypatch, neo, tmp_path)
    (tmp_path / "ca").write_text("x")
    env = {k: v.replace("{ca}", str(tmp_path / "ca")) for k, v in env.items()}
    got, data = run_json(neo, env, neo_driver())
    assert (got, data["error"]["code"]) == (2, code)


RULE_CASES = [
    ("AuthError: {neo4j_code: Neo.ClientError.Security.Unauthorized}", "AUTH_FAILED", 3),
    ("Neo.ClientError.Security.CredentialsExpired", "PASSWORD_EXPIRED", 3),
    ("ServiceUnavailable: Couldn't connect to g1:7687", "CANNOT_CONNECT", 1),
    ("Neo.ClientError.Database.DatabaseNotFound", "NO_DATABASE", 2),
    (
        "{code: Neo.ClientError.Security.AuthenticationRateLimit} {message: The client has "
        "provided incorrect authentication details too many times in a row.}",
        "LOCKED_OUT",
        3,
    ),
    (
        "{code: Neo.ClientError.Security.Forbidden} {message: Read operations are not allowed "
        "for user 'app' with roles [PUBLIC].}",
        "ACCESS_DENIED",
        3,
    ),
    (
        "ServiceUnavailable: Couldn't connect to h:7687: SSLCertVerificationError(1, '[SSL: "
        "CERTIFICATE_VERIFY_FAILED] certificate verify failed')",
        "TLS_FAILED",
        2,
    ),
]


@pytest.mark.parametrize(
    ("text", "code", "exit_code"),
    RULE_CASES,
)
def test_neo4j_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(neo, NEO_ENV, neo_driver, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(neo, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    isolate(monkeypatch, neo, tmp_path)
    got, data = run_json(neo, NEO_ENV, neo_driver(error=RuntimeError(text)))
    assert got != 0
    assert_scrubbed(data)


def test_neo4j_missing_settings_exit_2(monkeypatch, tmp_path):
    isolate(monkeypatch, neo, tmp_path)
    got, data = run_json(neo, {"NEO4J_USER": "neo4j", "NEO4J_PASSWORD": SECRET}, neo_driver())
    assert (got, data["error"]["code"]) == (2, "MISSING_SETTING")
    assert "NEO4J_URI" in data["error"]["message"]
