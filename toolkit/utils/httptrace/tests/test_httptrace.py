from __future__ import annotations

import base64
import json
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

import pytest

from certs_helper import key_pem, make_cert, pem
from loopback import localhost_http_server
from ports import closed_port
from tool_harness import load_util, run_util

ht = load_util("httptrace")


class Handler(BaseHTTPRequestHandler):
    seen: list[dict] = []

    def log_message(self, *args):
        pass

    def do_GET(self):  # noqa: N802
        Handler.seen.append(dict(self.headers))
        if self.path == "/redir":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.end_headers()
            return
        if self.path == "/loop":
            self.send_response(302)
            self.send_header("Location", "/loop")
            self.end_headers()
            return
        status = 500 if self.path == "/fail" else 200
        body = b'{"hello": "world"}'
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Set-Cookie", "session=SECRETCOOKIE; HttpOnly")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def tls_server(tmp_path):
    ca, ca_key = make_cert("Test CA", ca=True, days=90)
    leaf, leaf_key = make_cert("localhost", (ca, ca_key), sans=["localhost", "127.0.0.1"])
    (tmp_path / "leaf.pem").write_bytes(pem(leaf))
    (tmp_path / "leaf.key").write_bytes(key_pem(leaf_key))
    (tmp_path / "ca.pem").write_bytes(pem(ca))
    httpd = localhost_http_server(Handler)  # reached as localhost, the certificate's name
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "leaf.pem", tmp_path / "leaf.key")
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"https://localhost:{httpd.server_address[1]}", tmp_path / "ca.pem"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(ht, "DEFAULT_ENV", tmp_path / "none")
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)


def test_plain_request_with_timings(server, capsys):
    code, data, _ = run_util(ht, [f"{server}/ok"], capsys=capsys)
    assert code == 0
    (hop,) = data["result"]["hops"]
    assert hop["status"] == 200 and hop["body_bytes"] == 18
    timings = hop["timings_ms"]
    assert set(timings) >= {"dns", "connect", "first_byte", "download", "total"}
    assert "tls" not in timings
    assert "SECRETCOOKIE" not in json.dumps(data)
    assert hop["headers"]["set-cookie"] == "session=***"


def test_redirects_are_followed(server, capsys):
    code, data, _ = run_util(ht, [f"{server}/redir"], capsys=capsys)
    assert code == 0
    assert [h["status"] for h in data["result"]["hops"]] == [302, 200]
    assert data["result"]["final_url"].endswith("/ok")
    code, data, _ = run_util(ht, [f"{server}/loop"], {"HTTPTRACE_REDIRECTS": "2"}, capsys=capsys)
    assert code == 1 and data["error"]["code"] == "TOO_MANY_REDIRECTS"


def test_http_error_exit_1(server, capsys):
    code, data, _ = run_util(ht, [f"{server}/fail"], capsys=capsys)
    assert code == 1 and data["error"]["code"] == "HTTP_ERROR"


def test_secret_header_not_printed(server, capsys):
    env = {"HTTPTRACE_HEADERS": "Authorization: Bearer abc.def.ghi|X-Trace: t1"}
    code, data, err = run_util(ht, [f"{server}/ok"], env, capsys=capsys)
    assert code == 0 and Handler.seen[-1]["Authorization"] == "Bearer abc.def.ghi"
    assert "abc.def.ghi" not in json.dumps(data) + err
    assert data["result"]["request_headers"]["authorization"] == "***"


def test_https_with_ca_and_untrusted(tls_server, capsys):
    url, ca = tls_server
    code, data, _ = run_util(ht, [f"{url}/ok"], {"HTTPTRACE_CA": str(ca)}, capsys=capsys)
    assert code == 0, data
    hop = data["result"]["hops"][0]
    assert "tls" in hop["timings_ms"] and hop["tls"]["version"].startswith("TLS")
    code, data, _ = run_util(ht, [f"{url}/ok"], capsys=capsys)
    assert code == 1 and data["error"]["code"] == "TLS_UNTRUSTED"
    code, data, _ = run_util(ht, [f"{url}/ok"], {"HTTPTRACE_VERIFY": "0"}, capsys=capsys)
    assert code == 0 and any("not verified" in w for w in data["warnings"])


def test_proxy_refusing_connect(capsys):
    proxy = socket.socket()
    proxy.bind(("127.0.0.1", 0))
    proxy.listen()
    port = proxy.getsockname()[1]

    def answer():
        conn, _ = proxy.accept()
        conn.recv(4096)
        conn.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n")
        conn.close()

    threading.Thread(target=answer, daemon=True).start()
    env = {"HTTPTRACE_PROXY": f"http://kit:Proxy-S3cret@127.0.0.1:{port}"}
    code, data, err = run_util(ht, ["https://example.invalid/"], env, capsys=capsys)
    proxy.close()
    assert code == 3 and data["error"]["code"] == "PROXY_REFUSED"
    assert "HTTPTRACE_PROXY" in data["error"]["hint"]
    assert "HTTPTRACE_PROXY" in {row[0]: row[3] for row in ht.ERRORS}["PROXY_REFUSED"]
    assert "Proxy-S3cret" not in json.dumps(data) + err


def test_a_header_without_a_colon_names_the_setting(capsys):
    env = {"HTTPTRACE_HEADERS": "no colon here"}
    code, data, _ = run_util(ht, ["https://example.invalid/"], env, capsys=capsys)
    assert (code, data["error"]["code"]) == (2, "BAD_SETTING")
    assert "HTTPTRACE_HEADERS" in data["error"]["hint"]


def test_a_proxy_password_typed_raw_is_a_bad_setting(capsys):
    """Typed raw, a password holding @ or / would end the proxy's host early (it was looked
    up, and named in DNS_FAILED): the run stops before anything connects."""
    env = {"HTTPTRACE_PROXY": "http://kit:p@S3cret/ x!%@proxy.test:3128"}
    code, data, err = run_util(ht, ["https://example.invalid/"], env, capsys=capsys)
    assert (code, data["error"]["code"]) == (2, "BAD_SETTING")
    assert "HTTPTRACE_PROXY" in data["error"]["hint"] and "S3cret" not in json.dumps(data) + err


def test_a_proxy_password_holding_at_and_slash_is_the_password(capsys):
    """Percent-encoded, a password holding @ or / reaches the proxy as typed."""
    proxy = socket.socket()
    proxy.bind(("127.0.0.1", 0))
    proxy.listen()
    port = proxy.getsockname()[1]
    seen = []

    def answer():
        conn, _ = proxy.accept()
        seen.append(conn.recv(4096))
        conn.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n")
        conn.close()

    threading.Thread(target=answer, daemon=True).start()
    env = {"HTTPTRACE_PROXY": f"http://kit:{quote('p@S3cret/ x!%', safe='')}@127.0.0.1:{port}"}
    code, data, err = run_util(ht, ["https://example.invalid/"], env, capsys=capsys)
    proxy.close()
    assert (code, data["error"]["code"]) == (3, "PROXY_REFUSED")
    assert b"Proxy-Authorization: Basic " + base64.b64encode(b"kit:p@S3cret/ x!%") in seen[0]
    assert "S3cret" not in json.dumps(data) + err


def test_a_url_login_is_not_the_host(server, capsys):
    url = server.replace("http://", "http://hu:p@S3cret/ x@") + "/ok"
    code, data, err = run_util(ht, [url], capsys=capsys)
    assert code == 0, data["error"]
    assert data["result"]["hops"][0]["status"] == 200
    assert "S3cret" not in json.dumps(data) + err


def test_network_errors(capsys):
    code, data, _ = run_util(ht, ["http://nothing.invalid/"], capsys=capsys)
    assert code == 1 and data["error"]["code"] == "DNS_FAILED"
    with closed_port() as port:
        code, data, _ = run_util(ht, [f"http://127.0.0.1:{port}/"], capsys=capsys)
    assert code == 1 and data["error"]["code"] == "CONNECT_FAILED"


@pytest.mark.parametrize(("argv", "error"), [([], "MISSING_INPUT"), (["ftp://x/"], "BAD_URL")])
def test_input_errors(argv, error, capsys):
    code, data, _ = run_util(ht, argv, capsys=capsys)
    assert code == 2 and data["error"]["code"] == error


def test_tries_every_address_of_a_name(server, capsys, monkeypatch):
    # Some hosts resolve localhost to ::1 first while the server listens on 127.0.0.1 only.
    port = int(server.rsplit(":", 1)[1])
    real = socket.getaddrinfo

    def both(host, *args, **kwargs):
        if host == "dual.test":
            v6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", port, 0, 0))
            return [v6, *real("127.0.0.1", *args, **kwargs)]
        return real(host, *args, **kwargs)

    monkeypatch.setattr(ht.socket, "getaddrinfo", both)
    code, data, _ = run_util(ht, [f"http://dual.test:{port}/ok"], capsys=capsys)
    assert code == 0, data
    assert data["result"]["hops"][0]["address"] == "127.0.0.1"


def test_proxy_failing_connect(capsys):
    proxy = socket.socket()
    proxy.bind(("127.0.0.1", 0))
    proxy.listen()
    port = proxy.getsockname()[1]

    def answer():
        conn, _ = proxy.accept()
        conn.recv(4096)
        conn.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
        conn.close()

    threading.Thread(target=answer, daemon=True).start()
    env = {"HTTPTRACE_PROXY": f"http://127.0.0.1:{port}"}
    code, data, _ = run_util(ht, ["https://example.invalid/"], env, capsys=capsys)
    proxy.close()
    assert (code, data["error"]["code"]) == (1, "PROXY_FAILED")


def test_https_to_a_plain_http_port_fails_the_handshake(server, capsys):
    code, data, _ = run_util(ht, [server.replace("http://", "https://") + "/ok"], capsys=capsys)
    assert (code, data["error"]["code"]) == (1, "TLS_FAILED")


def test_a_server_that_never_answers_times_out(capsys):
    silent = socket.socket()  # accepts the connection (backlog), never reads or answers
    silent.bind(("127.0.0.1", 0))
    silent.listen()
    try:
        url = f"http://127.0.0.1:{silent.getsockname()[1]}/"
        code, data, _ = run_util(ht, [url], {"HTTPTRACE_TIMEOUT": "0.5"}, capsys=capsys)
    finally:
        silent.close()
    assert (code, data["error"]["code"]) == (1, "TIMEOUT")


def test_a_ca_file_that_is_not_there(capsys, tmp_path):
    env = {"HTTPTRACE_CA": str(tmp_path / "ca.pem")}
    code, data, _ = run_util(ht, ["https://example.invalid/"], env, capsys=capsys)
    assert (code, data["error"]["code"]) == (2, "FILE_NOT_FOUND")
