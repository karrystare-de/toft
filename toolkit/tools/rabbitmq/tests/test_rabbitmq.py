"""RabbitMQ tool tests."""

from __future__ import annotations

import pytest

from tool_checks import (
    NS,
    SECRET,
    assert_warned,
    error_rule_case,
    expect,
    items,
    leak_case,
    leaky_errors,
    run,
    steps,
    untried_codes,
)
from tool_harness import FakeRequests, FakeResponse, load_script

rabbitmq = load_script("rabbitmq")
RABBIT_ENV = {"RABBITMQ_HOST": "mq.example", "RABBITMQ_USER": "app", "RABBITMQ_PASSWORD": SECRET}


def rabbit_driver(connect_error=None, declare_error=None, routes=None, delete_error=None):
    calls = []

    class Channel:
        def queue_declare(self, queue, passive=False, exclusive=False, auto_delete=False):
            calls.append(("declare", queue, passive))
            if declare_error:
                raise declare_error
            return NS(method=NS(message_count=4, consumer_count=1, queue=queue or "amq.gen-1"))

        def basic_publish(self, exchange, routing_key, body):
            calls.append(("publish", routing_key))

        def basic_get(self, queue, auto_ack):
            return NS(), None, b"x"

        def queue_delete(self, queue):
            calls.append(("delete", queue))
            if delete_error:
                raise delete_error

    class Connection:
        is_open = True
        _impl = NS(
            server_properties={
                b"product": b"RabbitMQ",
                "version": b"4.0.5",
                "cluster_name": "rabbit@a",
                "capabilities": {"x": True},
            }
        )

        def __init__(self, params):
            calls.append(("connect", params))
            if connect_error:
                raise connect_error

        def channel(self):
            return Channel()

        def close(self):
            calls.append("close")

    return NS(
        __version__="1.3",
        BlockingConnection=Connection,
        PlainCredentials=lambda user, password: ("plain", user),
        credentials=NS(ExternalCredentials=lambda: ("external",)),
        SSLOptions=lambda context, server_hostname: ("ssl", server_hostname),
        ConnectionParameters=lambda **kw: kw,
        requests=FakeRequests(routes or {}),
        calls=calls,
    )


def test_rabbitmq_login_queue_write_and_management(monkeypatch, tmp_path):
    routes = {
        "/api/overview": FakeResponse(
            200, {"cluster_name": "c1", "rabbitmq_version": "4.0.5", "erlang_version": "27"}
        ),
        "/api/whoami": FakeResponse(200, {"name": "app", "tags": ["monitoring"]}),
        "/api/permissions/%2F/app": FakeResponse(
            200, {"configure": "", "write": ".*", "read": ".*"}
        ),
        "/api/topic-permissions/%2F/app": FakeResponse(404, {}),
    }
    driver = rabbit_driver(routes=routes)
    env = RABBIT_ENV | {
        "RABBITMQ_QUEUE": "orders",
        "RABBITMQ_WRITE_TEST": "1",
        "RABBITMQ_MANAGEMENT_URL": "http://mq.example:15672",
    }
    got, data = run(rabbitmq, env, driver, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    s = steps(data)
    assert s["login"].startswith("RabbitMQ 4.0.5")
    assert s["queue"] == "orders: 4 messages, 1 consumers (read-only)"
    assert "amq.gen-1" in s["write test"]
    assert ("declare", "orders", True) in driver.calls and ("delete", "amq.gen-1") in driver.calls
    perms = items(data, "permissions")
    assert perms["tags"] == ["monitoring"]
    assert perms["vhost_permissions"] == ["configure: ''", "write: '.*'", "read: '.*'"]
    assert perms["topic_permissions"] == "(none: all topics allowed)"
    assert items(data, "info")["cluster"] == "c1, RabbitMQ 4.0.5, Erlang 27"


def test_rabbitmq_external_login_with_certificate(monkeypatch, tmp_path):
    for name in ("c.pem", "k.pem"):
        (tmp_path / name).write_text("x")
    driver = rabbit_driver()
    made = []
    monkeypatch.setattr(rabbitmq, "tls_context", lambda *args: made.append(args) or "ctx")
    env = {
        "RABBITMQ_HOST": "mq.example",
        "RABBITMQ_CLIENT_CERT": str(tmp_path / "c.pem"),
        "RABBITMQ_CLIENT_KEY": str(tmp_path / "k.pem"),
    }
    got, data = run(rabbitmq, env, driver, monkeypatch, tmp_path)
    assert got == 0, data
    params = driver.calls[0][1][0]
    assert params["credentials"] == ("external",) and params["port"] == 5671
    assert made == [(None, True, str(tmp_path / "c.pem"), str(tmp_path / "k.pem"))]


@pytest.mark.parametrize(
    ("kwargs", "code", "exit_code"),
    [
        (
            {
                "connect_error": RuntimeError(
                    "ProbableAuthenticationError: (403) 'ACCESS_REFUSED - Login was refused'"
                )
            },
            "AUTH_FAILED",
            3,
        ),
        (
            {
                "connect_error": RuntimeError(
                    "ProbableAccessDeniedError: (530) 'NOT_ALLOWED - vhost x not found'"
                )
            },
            "VHOST_DENIED",
            3,
        ),
        (
            {"declare_error": RuntimeError("(404, \"NOT_FOUND - no queue 'orders'\")")},
            "NO_QUEUE",
            2,
        ),
        (
            {"declare_error": RuntimeError("(403, 'ACCESS_REFUSED - access to queue refused')")},
            "ACCESS_DENIED",
            3,
        ),
    ],
)
def test_rabbitmq_errors(kwargs, code, exit_code, monkeypatch, tmp_path):
    env = RABBIT_ENV | {"RABBITMQ_QUEUE": "orders"}
    got, data = run(rabbitmq, env, rabbit_driver(**kwargs), monkeypatch, tmp_path)
    expect(got, data, code, exit_code)


@pytest.mark.parametrize(
    "env",
    [
        {"RABBITMQ_PASSWORD": ""},
        {"RABBITMQ_MANAGEMENT_URL": "mq:15672"},
        {"RABBITMQ_CLIENT_CERT": "/etc/hosts"},
    ],
)
def test_rabbitmq_settings(env, monkeypatch, tmp_path):
    got, data = run(rabbitmq, RABBIT_ENV | env, rabbit_driver(), monkeypatch, tmp_path)
    assert got == 2, data


def test_rabbitmq_writes_nothing_by_default(monkeypatch, tmp_path):
    driver = rabbit_driver()
    env = RABBIT_ENV | {"RABBITMQ_QUEUE": "orders"}
    got, data = run(rabbitmq, env, driver, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    assert not [c for c in driver.calls if c[0] in ("publish", "delete")]
    assert [c for c in driver.calls if c[0] == "declare"] == [("declare", "orders", True)]


def test_rabbitmq_a_failed_delete_names_the_queue_left(monkeypatch, tmp_path):
    driver = rabbit_driver(delete_error=RuntimeError("ACCESS_REFUSED - configure access"))
    env = RABBIT_ENV | {"RABBITMQ_WRITE_TEST": "1"}
    got, data = run(rabbitmq, env, driver, monkeypatch, tmp_path)
    assert got == 0, data
    assert steps(data)["write test"].endswith("queue amq.gen-1; could not delete it")
    assert_warned(data, "queue amq.gen-1", "ACCESS_REFUSED", "drops it when the connection closes")


RULE_CASES = [
    ("ProbableAuthenticationError: ACCESS_REFUSED - Login was refused", "AUTH_FAILED", 3),
    ("ProbableAccessDeniedError: NOT_ALLOWED - vhost x not found", "VHOST_DENIED", 3),
    ("(404, \"NOT_FOUND - no queue 'orders'\")", "NO_QUEUE", 2),
    ("(403, 'ACCESS_REFUSED - access to queue refused')", "ACCESS_DENIED", 3),
    ("IncompatibleProtocolError: StreamLostError: EOF occurred", "TLS_MISMATCH", 2),
    ("AMQPConnectionError: ConnectionClosed", "CANNOT_CONNECT", 1),
]


def failing(error):
    return rabbit_driver(connect_error=error)


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_rabbitmq_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(rabbitmq, RABBIT_ENV, failing, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(rabbitmq, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    leak_case(rabbitmq, RABBIT_ENV, failing, text, monkeypatch, tmp_path)
