"""FTP tool tests."""

from __future__ import annotations

import ftplib
import types

import pytest

from tool_checks import (
    SECRET,
    error_rule_case,
    failed_delete_case,
    items,
    leak_case,
    leaky_errors,
    untried_codes,
    writes_nothing_case,
)
from tool_harness import isolate, load_script, run_json

ftp = load_script("ftp")
FTP_ENV = {"FTP_HOST": "ftp.example", "FTP_USER": "kit", "FTP_PASSWORD": SECRET}


def ftp_driver(login_error=None, mlsd=True, cwd_error=None, delete_error=None):
    calls = []

    class Client:
        def __init__(self, context=None, timeout=None):
            calls.append((type(self).__name__, context is not None))

        def connect(self, host, port):
            calls.append(("connect", host, port))

        def auth(self):
            calls.append("auth")

        def login(self, user, password):
            if login_error:
                raise login_error
            calls.append(("login", user, password))

        def prot_p(self):
            calls.append("prot_p")

        def set_pasv(self, value):
            calls.append(("pasv", value))

        def cwd(self, path):
            if cwd_error:
                raise cwd_error
            calls.append(("cwd", path))

        def pwd(self):
            return "/data"

        def mlsd(self):
            if not mlsd:
                raise ftplib.error_perm("500 Unknown command MLSD")
            return [(".", {"type": "cdir"}), ("in", {"type": "dir"}), ("a.csv", {"type": "file"})]

        def nlst(self):
            return [".", "a.csv", "in"]

        def getwelcome(self):
            return "220 Welcome"

        def sendcmd(self, cmd):
            return {"SYST": "215 UNIX Type: L8", "FEAT": "211-Features:\n MLSD\n UTF8\n211 End"}[
                cmd
            ]

        def storbinary(self, cmd, data):
            calls.append(("stor", cmd))

        def delete(self, name):
            calls.append(("delete", name))
            if delete_error:
                raise delete_error

        def close(self):
            calls.append("close")

    class FTP(Client):
        pass

    class ReusingFTPTLS(Client):
        pass

    class ImplicitFTPTLS(Client):
        pass

    return types.SimpleNamespace(
        FTP=FTP, ReusingFTPTLS=ReusingFTPTLS, ImplicitFTPTLS=ImplicitFTPTLS, calls=calls
    )


def test_ftp_explicit_tls_default(monkeypatch, tmp_path):
    isolate(monkeypatch, ftp, tmp_path)
    driver = ftp_driver()
    env = FTP_ENV | {"FTP_PATH": "data", "FTP_WRITE_TEST": "1"}
    code, data = run_json(ftp, env, driver, "--all")
    assert code == 0, data
    assert driver.calls[0] == ("ReusingFTPTLS", True)
    assert ("connect", "ftp.example", 21) in driver.calls
    assert driver.calls.index("auth") < driver.calls.index(("login", "kit", SECRET))
    assert "prot_p" in driver.calls and ("pasv", True) in driver.calls
    assert items(data, "permissions")["entries"] == ["a.csv", "in/"]
    assert items(data, "info")["features"] == ["MLSD", "UTF8"]
    assert any(c[0] == "delete" for c in driver.calls if isinstance(c, tuple))


def test_ftp_implicit_and_plain(monkeypatch, tmp_path):
    isolate(monkeypatch, ftp, tmp_path)
    driver = ftp_driver()
    code, data = run_json(ftp, FTP_ENV | {"FTP_TLS": "implicit"}, driver)
    assert code == 0 and driver.calls[0] == ("ImplicitFTPTLS", True)
    assert ("connect", "ftp.example", 990) in driver.calls and "auth" not in driver.calls
    driver = ftp_driver(mlsd=False)
    plain = FTP_ENV | {"FTP_TLS": "none", "FTP_PASSIVE": "0"}
    code, data = run_json(ftp, plain, ftp_driver(mlsd=False), "--perms")
    assert code == 2 and data["error"]["code"] == "PLAIN_PASSWORD"
    code, data = run_json(ftp, plain | {"FTP_ALLOW_PLAIN": "1"}, driver, "--perms")
    assert code == 0 and driver.calls[0] == ("FTP", False) and ("pasv", False) in driver.calls
    assert items(data, "permissions")["entries"] == ["a.csv", "in"]
    assert any("unencrypted" in w for w in data["warnings"])


@pytest.mark.parametrize(
    ("env", "code"),
    [
        ({}, "MISSING_SETTING"),
        ({"FTP_HOST": "<host>"}, "PLACEHOLDER_SETTING"),
        (FTP_ENV | {"FTP_TLS": "maybe"}, "BAD_SETTING"),
        (FTP_ENV | {"FTP_PORT": "0"}, "BAD_SETTING"),
    ],
)
def test_ftp_bad_or_missing_settings(env, code, monkeypatch, tmp_path):
    isolate(monkeypatch, ftp, tmp_path)
    driver = ftp_driver()
    got, data = run_json(ftp, env, driver)
    assert (got, data["error"]["code"]) == (2, code), data
    assert driver.calls == []


def test_ftp_writes_nothing_by_default(monkeypatch, tmp_path):
    driver = ftp_driver()
    writes_nothing_case(
        ftp, FTP_ENV, driver, monkeypatch, tmp_path, ("stor", "delete"), "FTP_WRITE_TEST"
    )


def test_ftp_a_failed_delete_names_the_file_left(monkeypatch, tmp_path):
    driver = ftp_driver(delete_error=ftplib.error_perm("550 Permission denied."))
    env = FTP_ENV | {"FTP_WRITE_TEST": "1"}
    failed_delete_case(ftp, env, driver, monkeypatch, tmp_path, "550 Permission denied")


def test_ftp_refuses_to_send_a_password_in_plain_text(monkeypatch, tmp_path):
    isolate(monkeypatch, ftp, tmp_path)
    driver = ftp_driver()
    code, data = run_json(ftp, FTP_ENV | {"FTP_TLS": "none"}, driver)
    assert (code, data["error"]["code"]) == (2, "PLAIN_PASSWORD")
    assert "FTP_ALLOW_PLAIN=1" in data["error"]["hint"]
    assert driver.calls == []  # refused before any connection


RULE_CASES = [
    ("530 Non-anonymous sessions must use encryption.", "TLS_REQUIRED", 2),
    ("530 Login incorrect.", "AUTH_FAILED", 3),
    ("500 'AUTH TLS': command not understood", "NO_FTPS", 2),
    ("553 Could not create file.", "ACCESS_DENIED", 3),
    ("550 Failed to change directory.", "NO_PATH", 2),
    ("425 Can't open data connection.", "DATA_CONNECTION_FAILED", 1),
    ("SSLError: [SSL: WRONG_VERSION_NUMBER] wrong version number", "TLS_FAILED", 2),
    ("421 Too many connections (8) from this IP", "SERVER_BUSY", 1),
]


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_ftp_rules(text, code, exit_code, monkeypatch, tmp_path):
    env = FTP_ENV | {"FTP_PATH": "x"}
    driver = lambda e: ftp_driver(cwd_error=e)  # noqa: E731
    error_rule_case(ftp, env, driver, text, code, exit_code, monkeypatch, tmp_path)


def test_ftp_a_login_error_is_classified_too(monkeypatch, tmp_path):
    isolate(monkeypatch, ftp, tmp_path)
    driver = ftp_driver(login_error=ftplib.error_perm("530 Login incorrect."))
    code, data = run_json(ftp, FTP_ENV, driver)
    assert (code, data["error"]["code"]) == (3, "AUTH_FAILED")


def test_every_rule_code_is_tried():
    assert untried_codes(ftp, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    leak_case(ftp, FTP_ENV, lambda e: ftp_driver(login_error=e), text, monkeypatch, tmp_path)
