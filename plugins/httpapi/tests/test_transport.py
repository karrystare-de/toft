"""The real transport, against Python's own `http.server` on 127.0.0.1 and a free port: the
bytes that go out, and what a server that misbehaves gets. Nothing else touches a network."""

from __future__ import annotations

import datetime
import gzip
import ipaddress
import json
import socket
import ssl
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import toft_httpapi
from toft.core.tenant import toft_home
from toft.testing import inline_session
from toft_httpapi.configs import HttpApiConfig

from .conftest import SECRET, add_http, failed, ok

FAST = {"retries": 0, "timeout_s": 10}


@dataclass
class Local:
    """A server on this computer: `reply(handler)` answers, `got` is what reached it."""

    reply: Callable[[Any], None] | None = None
    got: list[tuple[str, str, dict[str, str], bytes]] = field(default_factory=list)
    port: int = 0

    def json(self, value: Any, status: int = 200, **headers: str) -> None:
        self.raw(json.dumps(value).encode(), status, **headers)

    def raw(self, body: bytes, status: int = 200, **headers: str) -> None:
        def reply(handler) -> None:
            handler.send_response(status)
            named = {k.replace("_", "-"): v for k, v in headers.items()}
            for name, value in {"content-length": str(len(body)), **named}.items():
                handler.send_header(name, value)
            handler.end_headers()
            handler.wfile.write(body)

        self.reply = reply


@contextmanager
def serving(context: ssl.SSLContext | None = None) -> Iterator[Local]:
    local = Local()

    class Handler(BaseHTTPRequestHandler):
        def _any(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            local.got.append(
                (self.command, self.path, dict(self.headers.items()), self.rfile.read(size))
            )
            self.close_connection = True
            assert local.reply is not None
            local.reply(self)

        do_GET = do_POST = _any

        def log_message(self, *args: object) -> None:
            pass

    class Server(ThreadingHTTPServer):
        def handle_error(self, request, client_address) -> None:
            pass  # a client that hangs up is what some of these tests are for

    server = Server(("127.0.0.1", 0), Handler)
    if context is not None:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    local.port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield local
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture(autouse=True)
def _no_proxy(monkeypatch) -> None:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")


@pytest.fixture
def local() -> Iterator[Local]:
    with serving() as server:
        yield server


@pytest.fixture
def s():
    config = HttpApiConfig(max_page_bytes=100_000, max_download_bytes=200_000)
    with inline_session(modules=(toft_httpapi.MODULE,), httpapi=config) as session:
        yield session


def profile(s, port: int, name: str = "here", scheme: str = "http", **more: Any) -> str:
    connector = more.pop("connector", FAST)
    return add_http(
        s, name, secret=SECRET, login="bearer", base_url=f"{scheme}://127.0.0.1:{port}/api",
        connector=connector, **more,
    )  # fmt: skip


def fetch(s, name: str, **params: Any):
    return s.dispatch("httpapi.fetch_all", profile=name, **{"path": "/o", **params})


def test_a_request_goes_out_as_it_was_made(s, local):
    name = profile(s, local.port, header_x_tenant=7)
    local.json([{"id": 1}])
    res = fetch(s, name, path="/a b/{{x}}", params={"q": "1&2"}, binds={"x": "../é"})
    assert ok(res).value.to_pylist() == [{"id": 1}] and res.warnings == ()  # this computer's own
    ((method, path, headers, _),) = local.got
    assert (method, path) == ("GET", "/api/a%20b/..%2F%C3%A9?q=1%262")
    sent = {k.lower(): v for k, v in headers.items()}
    assert sent == {
        "host": f"127.0.0.1:{local.port}", "authorization": f"Bearer {SECRET}", "x-tenant": "7",
        "accept": "application/json", "accept-encoding": "gzip", "user-agent": "toft",
        "connection": "close",
    }  # fmt: skip


@pytest.fixture
def proxy(monkeypatch) -> Iterator[Local]:
    """The proxy this computer is set up with, for every address."""
    with serving() as server:
        server.json([{"id": "by proxy"}])
        monkeypatch.delenv("NO_PROXY")
        monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{server.port}")
        yield server


def test_this_computer_s_own_address_is_never_asked_through_a_proxy(s, local, proxy):
    """It would send the secret, unencrypted, to another machine and back."""
    local.json([{"id": 1}])
    res = ok(fetch(s, profile(s, local.port)))
    assert res.value.to_pylist() == [{"id": 1}] and res.warnings == ()
    assert len(local.got) == 1 and proxy.got == []


def test_a_proxy_is_used_and_plain_http_says_it_sees_the_secret(s, proxy):
    add_http(s, "far", secret=SECRET, login="bearer", base_url="http://api.test/base",
             connector=FAST)  # fmt: skip
    res = ok(fetch(s, "far"))
    assert res.value.to_pylist() == [{"id": "by proxy"}]
    ((_, path, headers, _),) = proxy.got
    assert path == "http://api.test/base/o" and headers["Authorization"] == f"Bearer {SECRET}"
    (warning,) = res.warnings
    assert warning.code == "SECRET_NOT_ENCRYPTED" and "proxy" in warning.message


def test_a_post_carries_its_body(s, local):
    local.json([{"id": 1}])
    ok(fetch(s, profile(s, local.port), method="POST", body={"a": "é"}))
    ((method, _, headers, body),) = local.got
    assert method == "POST" and json.loads(body) == {"a": "é"}
    assert headers["Content-Length"] == str(len(body))


def test_a_redirect_to_another_server_carries_nothing_there(s, local):
    with serving() as other:
        other.json([{"id": 2}])
        local.raw(b"", 302, location=f"http://127.0.0.1:{other.port}/api/o")
        failed(fetch(s, profile(s, local.port)), "OFF_SITE_URL")
        assert len(local.got) == 1 and other.got == []


def endless(handler) -> None:
    handler.send_response(200)
    handler.end_headers()
    while True:
        handler.wfile.write(b" " * 65536)


def test_a_body_with_no_end_is_given_up_at_the_limit(s, local):
    name = profile(s, local.port)
    ok(s.dispatch("storage.create", scope="pub"))
    local.reply = endless
    failed(fetch(s, name), "RESPONSE_TOO_LARGE")
    failed(
        s.dispatch("httpapi.download", profile=name, path="/x", to_scope="pub"),
        "RESPONSE_TOO_LARGE",
    )
    files = toft_home() / "tenants" / "t" / "files" / "pub"
    assert list(files.iterdir()) == []


def test_a_bomb_is_given_up_at_the_limit(s, local):
    local.raw(gzip.compress(b" " * 30_000_000), content_encoding="gzip")
    failed(fetch(s, profile(s, local.port)), "RESPONSE_TOO_LARGE")


def test_a_content_length_that_is_not_true(s, local):
    name = profile(s, local.port)
    local.raw(b'[{"id": 1}]', content_length="5000")
    failed(fetch(s, name), "RESPONSE_INCOMPLETE")
    local.raw(b'[{"id": 1}] and more', content_length="11")
    assert ok(fetch(s, name)).value.num_rows == 1  # what is past its end is not the answer's


def cut_chunks(handler) -> None:
    handler.send_response(200)
    handler.send_header("Transfer-Encoding", "chunked")
    handler.end_headers()
    handler.wfile.write(b'ff\r\n[{"id": 1}')


def no_http(handler) -> None:
    handler.wfile.write(f"{SECRET} is no HTTP\r\n\r\n".encode())


def hangs_up(handler) -> None:
    handler.connection.shutdown(socket.SHUT_RDWR)


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (cut_chunks, "RESPONSE_INCOMPLETE"),
        (no_http, "RESPONSE_INCOMPLETE"),
        (hangs_up, "HTTP_UNREACHABLE"),
    ],
)
def test_an_answer_that_breaks_off_says_how(s, local, reply, code):
    local.reply = reply
    error = failed(fetch(s, profile(s, local.port)), code)
    assert SECRET not in f"{error.message}{error.hint}"


def test_a_server_that_says_nothing_times_out(s, local):
    done = threading.Event()
    local.reply = lambda handler: done.wait(30)
    try:
        name = profile(s, local.port, connector={"retries": 0, "timeout_s": 0.2})
        assert "timeout_s" in failed(fetch(s, name), "HTTP_TIMEOUT").hint
    finally:
        done.set()


def test_a_port_nobody_answers_is_unreachable(s):
    with socket.socket() as once:  # closed by the call: macOS says nothing for a bound one
        once.bind(("127.0.0.1", 0))
        port = once.getsockname()[1]
    error = failed(fetch(s, profile(s, port)), "HTTP_UNREACHABLE")
    assert "ConnectionRefusedError" in error.message


def test_a_proxy_of_this_computer_s_settings_is_used(s, local, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{local.port}")
    add_http(s, "away", base_url="http://api.test", connector=FAST)
    local.json([{"id": 1}])
    ok(fetch(s, "away"))
    assert local.got[0][1] == "http://api.test/o"


# -- TLS -----------------------------------------------------------------------------------------


def certificate(folder: Path, name: str, ip: str) -> tuple[Path, ssl.SSLContext]:
    """A certificate for `ip` that signs itself: its file, and a server's context with it."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.UTC)
    names = x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))])
    made = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(names, critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    cert_file, key_file = folder / f"{name}.pem", folder / f"{name}.key"
    cert_file.write_bytes(made.public_bytes(pem))
    key_file.write_bytes(
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    return cert_file, context


def test_a_certificate_nobody_vouches_for_gets_no_request(s, tmp_path):
    _, context = certificate(tmp_path, "self", "127.0.0.1")
    with serving(context) as local:
        local.json([{"id": 1}])
        error = failed(fetch(s, profile(s, local.port, scheme="https")), "TLS_FAILED")
    assert "SSLCertVerificationError" in error.message and local.got == []


def test_a_certificate_the_computer_trusts_is_verified_by_name_too(s, tmp_path, monkeypatch):
    ours, context = certificate(tmp_path, "ours", "127.0.0.1")
    other, wrong = certificate(tmp_path, "other", "127.0.0.9")
    both = tmp_path / "both.pem"
    both.write_bytes(ours.read_bytes() + other.read_bytes())
    monkeypatch.setenv("SSL_CERT_FILE", str(both))
    with serving(context) as local, serving(wrong) as misnamed:
        local.json([{"id": 1}])
        misnamed.json([{"id": 1}])
        assert ok(fetch(s, profile(s, local.port, "a", "https"))).value.num_rows == 1
        failed(fetch(s, profile(s, misnamed.port, "b", "https")), "TLS_FAILED")
        assert misnamed.got == []
