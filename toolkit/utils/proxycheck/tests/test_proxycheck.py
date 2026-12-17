from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

import pytest

from ports import closed_port
from tool_harness import load_util, run_util

pc = load_util("proxycheck")

SECRET = "pr0xy-Pass-9"


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(pc, "DEFAULT_ENV", tmp_path / "none")


def serve(body: str, status: int = 200):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            self.server.seen.append(self.path)
            data = body.encode()
            self.send_response(status)
            if status == 407:
                self.send_header("Proxy-Authenticate", 'Basic realm="corp"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.seen = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def site():
    server = serve("203.0.113.5")
    yield server
    server.shutdown()


@pytest.fixture
def proxy():
    server = serve("198.51.100.7")
    yield server
    server.shutdown()


def url(server, path="/"):
    return f"http://127.0.0.1:{server.server_address[1]}{path}"


@pytest.mark.parametrize(
    ("host", "no_proxy", "entry"),
    [
        ("db.corp.local", ".corp.local", ".corp.local"),
        ("db.corp.local", "*.corp.local", "*.corp.local"),
        ("corp.local", "corp.local", "corp.local"),
        ("10.1.2.3", "10.0.0.0/8", "10.0.0.0/8"),
        ("anything", "*", "*"),
        ("api.example.com", "localhost,.corp.local", None),
        ("example.com", "ample.com", None),
    ],
)
def test_no_proxy_matching_names_the_entry(host, no_proxy, entry):
    assert pc.bypass_entry(host, 443, no_proxy) == entry


def test_proxy_comes_from_the_scheme_variable():
    environ = {"HTTPS_PROXY": "http://p1:3128", "http_proxy": "http://p2:8080"}
    assert pc.env_proxy("https", environ) == "http://p1:3128"
    assert pc.env_proxy("http", environ) == "http://p2:8080"


def test_url_goes_through_the_proxy_and_both_paths_are_tried(site, proxy, capsys):
    environ = {
        "HTTP_PROXY": f"http://user:{SECRET}@127.0.0.1:{proxy.server_address[1]}",
        "PROXYCHECK_ECHO_URL": url(site, "/ip"),
    }
    code, data, err = run_util(pc, [url(site, "/health")], environ, capsys)
    assert code == 0, err
    result = data["result"]
    assert result["route"] == "proxy"
    assert result["paths"]["direct"]["status"] == 200
    assert result["paths"]["proxy"]["status"] == 200
    assert result["egress"] == {"direct": "203.0.113.5", "proxy": "198.51.100.7"}
    assert any(p.endswith("/health") and p.startswith("http://") for p in proxy.seen)
    assert SECRET not in str(data) + err


def test_no_proxy_bypass_is_reported(site, proxy, capsys):
    environ = {
        "HTTP_PROXY": f"http://127.0.0.1:{proxy.server_address[1]}",
        "NO_PROXY": "127.0.0.0/8",
    }
    code, data, _ = run_util(pc, [url(site), "--no-egress"], environ, capsys)
    assert code == 0
    assert data["result"]["route"] == "direct"
    assert data["result"]["bypassed_by"] == "127.0.0.0/8"
    assert "egress" not in data["result"]


def test_proxy_auth_refused_exits_3(site, capsys):
    refusing = serve("", status=407)
    try:
        environ = {"HTTP_PROXY": f"http://127.0.0.1:{refusing.server_address[1]}"}
        code, data, _ = run_util(pc, [url(site), "--no-egress"], environ, capsys)
    finally:
        refusing.shutdown()
    assert code == 3
    assert data["error"]["code"] == "PROXY_REFUSED"
    assert "PROXYCHECK_PROXY" in data["error"]["hint"]


def test_route_failing_exits_1(capsys):
    with closed_port() as port:
        code, data, _ = run_util(pc, [f"http://127.0.0.1:{port}/", "--no-egress"], {}, capsys)
    assert code == 1
    assert data["error"]["code"] == "URL_FAILED"
    assert "PROXYCHECK_PROXY" in data["error"]["hint"]


# A token known by its shape, and 16 letters and digits mixed: both read as credentials.
TOKEN_SEGMENT = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
RANDOM_SEGMENT = "x7Kp2Qm9Lr4Tz8Wn"


def test_the_url_and_proxy_show_no_credential_segment_and_no_fragment(capsys):
    """A plain segment (/health) stays; a token-shaped or long random one, and the fragment,
    show as *** in the report and the error."""
    with closed_port() as port, closed_port() as proxy_port:
        target = f"http://127.0.0.1:{port}/{RANDOM_SEGMENT}/health#Fr4gment"
        environ = {"PROXYCHECK_PROXY": f"http://127.0.0.1:{proxy_port}/{TOKEN_SEGMENT}"}
        code, data, err = run_util(pc, [target, "--no-egress"], environ, capsys)
    assert (code, data["error"]["code"]) == (1, "URL_FAILED")
    assert data["result"]["url"] == f"http://127.0.0.1:{port}/***/health#***"
    assert data["result"]["proxy"] == f"http://127.0.0.1:{proxy_port}/***"
    assert data["error"]["message"].startswith(f"http://127.0.0.1:{port}/***/health#*** failed")
    text = json.dumps(data) + err
    assert TOKEN_SEGMENT not in text and RANDOM_SEGMENT not in text and "Fr4gment" not in text


def test_no_proxy_configured_goes_direct(site, capsys):
    code, data, _ = run_util(pc, [url(site), "--no-egress"], {}, capsys)
    assert code == 0
    assert data["result"]["route"] == "direct"
    assert "proxy" not in data["result"]["paths"]
    assert any("No proxy" in w for w in data["warnings"])


def test_bad_url_exits_2(capsys):
    code, data, _ = run_util(pc, ["ftp://x/"], {}, capsys)
    assert code == 2
    assert data["error"]["code"] == "BAD_URL"


@pytest.mark.parametrize(("env", "code"), [
    ({"PROXYCHECK_PROXY": "http://:3128"}, "BAD_SETTING"),
    ({"PROXYCHECK_CA": "no-such-ca.pem"}, "FILE_NOT_FOUND"),
])  # fmt: skip
def test_bad_settings_exit_2(env, code, capsys):
    got, data, _ = run_util(pc, ["https://example.invalid/", "--no-egress"], env, capsys)
    assert (got, data["error"]["code"]) == (2, code)


def test_a_raw_password_in_the_target_stays_hidden(capsys):
    secret = "p@ss/w0rd x!"
    with closed_port() as port:
        env = {"PROXYCHECK_PROXY": f"http://kit:{quote(secret, safe='')}@127.0.0.1:{port}",
               "PROXYCHECK_TIMEOUT": "2"}  # fmt: skip
        target = f"http://kit:{secret}@127.0.0.1:{port}/p"
        code, data, err = run_util(pc, [target, "--no-egress"], env, capsys)
    assert data["result"]["proxy"] == f"http://***@127.0.0.1:{port}"
    assert data["result"]["url"] == f"http://127.0.0.1:{port}/p"
    shown = json.dumps(data) + err
    assert "ss/w0rd" not in shown and "w0rd" not in shown.lower()


def test_a_raw_password_in_the_proxy_setting_is_a_bad_setting(capsys):
    """Typed raw in a setting, the password would end the proxy's host early."""
    env = {"PROXYCHECK_PROXY": "http://kit:p@ss/w0rd x!@proxy.test:3128"}
    code, data, err = run_util(pc, ["http://example.test/", "--no-egress"], env, capsys)
    assert (code, data["error"]["code"]) == (2, "BAD_SETTING")
    assert "PROXYCHECK_PROXY" in data["error"]["hint"] and "w0rd" not in json.dumps(data) + err
