from __future__ import annotations

import json
import threading
import time

import pytest
from websockets.sync.server import serve

from ports import closed_port
from tool_harness import load_util, run_util

wp = load_util("wsprobe")

TOKEN = "ws-Token-55aa77"
DIRECT = {"WSPROBE_PROXY": "none", "WSPROBE_TIMEOUT": "2"}


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(wp, "DEFAULT_ENV", tmp_path / "none")


def start(handler, process_request=None):
    server = serve(handler, "127.0.0.1", 0, process_request=process_request)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"ws://127.0.0.1:{server.socket.getsockname()[1]}/ws"


@pytest.fixture
def echo():
    def handler(ws):
        for message in ws:
            ws.send(f"echo: {message}")

    server, url = start(handler)
    yield url
    server.shutdown()


def test_send_and_reply(echo, capsys):
    code, data, err = run_util(wp, [echo, "--send", "hello"], DIRECT, capsys)
    assert code == 0, err
    result = data["result"]
    assert result["reply"] == "echo: hello"
    assert result["handshake_ms"] >= 0 and result["reply_ms"] >= 0


def test_handshake_only(echo, capsys):
    code, data, _ = run_util(wp, [echo], DIRECT, capsys)
    assert code == 0
    assert "reply" not in data["result"]


def test_no_reply_exits_1(capsys):
    def silent(ws):
        time.sleep(3)

    server, url = start(silent)
    try:
        code, data, _ = run_util(
            wp, [url, "--send", "x"], {**DIRECT, "WSPROBE_TIMEOUT": "0.5"}, capsys
        )
    finally:
        server.shutdown()
    assert code == 1
    assert data["error"]["code"] == "NO_REPLY"


def test_upgrade_refused_exits_3_and_token_is_hidden(capsys):
    def deny(connection, request):
        return connection.respond(403, "no\n")

    server, url = start(lambda ws: None, process_request=deny)
    try:
        env = {**DIRECT, "WSPROBE_HEADERS": f"Authorization: Bearer {TOKEN}"}
        code, data, err = run_util(wp, [url, "--send", "x"], env, capsys)
    finally:
        server.shutdown()
    assert code == 3
    assert data["error"]["code"] == "REFUSED"
    assert TOKEN not in str(data) + err


def test_plain_http_endpoint_is_not_websocket(capsys):
    def respond(connection, request):
        return connection.respond(404, "nope\n")

    server, url = start(lambda ws: None, process_request=respond)
    try:
        code, data, _ = run_util(wp, [url], DIRECT, capsys)
    finally:
        server.shutdown()
    assert code == 1
    assert data["error"]["code"] == "NOT_WEBSOCKET"


def test_server_close_is_reported(capsys):
    def closer(ws):
        ws.recv()
        ws.close(4001, "go away")

    server, url = start(closer)
    try:
        code, data, _ = run_util(wp, [url, "--send", "x"], DIRECT, capsys)
    finally:
        server.shutdown()
    assert code == 1
    assert data["error"]["code"] == "CLOSED"
    assert data["result"]["close"] == {"code": 4001, "reason": "go away"}


def test_bad_url_exits_2(capsys):
    code, data, _ = run_util(wp, ["https://x/"], DIRECT, capsys)
    assert code == 2 and data["error"]["code"] == "BAD_URL"


def test_missing_url_exits_2(capsys):
    code, data, _ = run_util(wp, [], DIRECT, capsys)
    assert (code, data["error"]["code"]) == (2, "MISSING_INPUT")


@pytest.mark.parametrize(("env", "code"), [
    ({"WSPROBE_HEADERS": "no colon here"}, "BAD_SETTING"),
    ({"WSPROBE_CA": "no-such-ca.pem"}, "FILE_NOT_FOUND"),
])  # fmt: skip
def test_bad_settings_exit_2(env, code, capsys):
    got, data, _ = run_util(wp, ["wss://example.invalid/"], {**DIRECT, **env}, capsys)
    assert (got, data["error"]["code"]) == (2, code)


def test_a_header_without_a_colon_names_the_setting(capsys):
    env = {**DIRECT, "WSPROBE_HEADERS": "no colon here"}
    code, data, _ = run_util(wp, ["wss://example.invalid/"], env, capsys)
    assert (code, data["error"]["code"]) == (2, "BAD_SETTING")
    assert "WSPROBE_HEADERS" in data["error"]["hint"]


def test_a_closed_port_exits_1(capsys):
    with closed_port() as port:
        code, data, _ = run_util(wp, [f"ws://127.0.0.1:{port}/"], DIRECT, capsys)
    assert (code, data["error"]["code"]) == (1, "CONNECT_FAILED")


def test_a_raw_password_with_at_and_slash_stays_hidden(capsys):
    secret = "p@ss/w0rd x!"
    with closed_port() as port:
        code, data, err = run_util(wp, [f"ws://kit:{secret}@127.0.0.1:{port}/"], DIRECT, capsys)
    assert (code, data["error"]["code"]) == (1, "CONNECT_FAILED")
    assert data["error"]["message"].startswith("127.0.0.1:")
    assert "w0rd" not in json.dumps(data) + err


@pytest.mark.parametrize("login", ["kit", "tokWs9"])
def test_a_url_with_a_user_but_no_password_is_a_bad_url(login, capsys):
    """websockets needs a password with a user; a token as the user belongs in a header."""
    with closed_port() as port:
        code, data, err = run_util(wp, [f"ws://{login}@127.0.0.1:{port}/p"], DIRECT, capsys)
    assert (code, data["error"]["code"]) == (2, "BAD_URL")
    assert "Authorization" in data["error"]["hint"] and "tokWs9" not in json.dumps(data) + err
