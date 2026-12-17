"""SMTP tool tests."""

from __future__ import annotations

import types

import pytest

from tool_checks import (
    SECRET,
    error_rule_case,
    items,
    leak_case,
    leaky_errors,
    run,
    steps,
    untried_codes,
)
from tool_harness import load_script

smtp = load_script("smtp")
SMTP_ENV = {"SMTP_HOST": "mail.example", "SMTP_USER": "kit@example.com", "SMTP_PASSWORD": SECRET}


def smtp_lib(login_error=None, rcpt=(250, b"OK"), starttls_error=None):
    calls = []

    class Sock:
        def version(self):
            return "TLSv1.3"

        def cipher(self):
            return ("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256)

    class SMTP:
        def __init__(self, host, port, **kwargs):
            calls.append(("connect", type(self).__name__, port))
            self.esmtp_features = {"auth": " PLAIN LOGIN", "size": "36700160"}
            self.ehlo_resp = b"mail.example ESMTP ready"
            self.sock = None

        def ehlo(self):
            calls.append("ehlo")

        def starttls(self, context):
            if starttls_error:
                raise starttls_error
            self.sock = Sock()

        def login(self, user, password):
            calls.append(("login", user))
            if login_error:
                raise login_error

        def auth(self, mechanism, authobject, initial_response_ok=True):
            calls.append(("auth", mechanism, authobject()))

        def mail(self, sender):
            calls.append(("mail", sender))
            return 250, b"OK"

        def rcpt(self, recipient):
            calls.append(("rcpt", recipient))
            return rcpt

        def rset(self):
            calls.append("rset")

        def send_message(self, message):
            calls.append(("send", message["To"]))
            return {}

        def quit(self):
            calls.append("quit")

    class SMTP_SSL(SMTP):  # noqa: N801 - mirrors smtplib
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.sock = Sock()

    return types.SimpleNamespace(SMTP=SMTP, SMTP_SSL=SMTP_SSL, calls=calls)


def test_smtp_starttls_login_and_info(monkeypatch, tmp_path):
    lib = smtp_lib()
    got, data = run(smtp, SMTP_ENV, lib, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    assert steps(data)["hello"].startswith("TLSv1.3")
    assert steps(data)["login"] == "login (PLAIN, LOGIN)"
    info = items(data, "info")
    assert info["max_message_mb"] == 35.0
    assert ("connect", "SMTP", 587) in lib.calls and "quit" in lib.calls


def test_smtp_ssl_port_and_xoauth2(monkeypatch, tmp_path):
    lib = smtp_lib()
    env = SMTP_ENV | {"SMTP_TLS": "ssl", "SMTP_AUTH": "xoauth2", "SMTP_TOKEN": "tok-123"}
    got, data = run(smtp, env, lib, monkeypatch, tmp_path)
    assert got == 0, data
    assert ("connect", "SMTP_SSL", 465) in lib.calls
    auth = next(c for c in lib.calls if c[0] == "auth")
    assert auth[1] == "XOAUTH2" and "auth=Bearer tok-123" in auth[2]


def test_smtp_envelope_test_resets_without_sending(monkeypatch, tmp_path):
    lib = smtp_lib()
    env = SMTP_ENV | {"SMTP_TEST_TO": "you@example.com"}
    got, data = run(smtp, env, lib, monkeypatch, tmp_path)
    assert got == 0, data
    assert "nothing sent" in steps(data)["envelope"]
    assert "rset" in lib.calls and not any(c[0] == "send" for c in lib.calls if type(c) is tuple)


def test_smtp_send_test(monkeypatch, tmp_path):
    lib = smtp_lib()
    env = SMTP_ENV | {"SMTP_TEST_TO": "you@example.com", "SMTP_SEND_TEST": "1"}
    got, data = run(smtp, env, lib, monkeypatch, tmp_path)
    assert got == 0, data
    assert ("send", "you@example.com") in lib.calls
    assert steps(data)["envelope"].endswith("(a sent message cannot be taken back)")


@pytest.mark.parametrize(
    ("kwargs", "code", "exit_code"),
    [
        ({"login_error": RuntimeError("535 5.7.8 Authentication unsuccessful")}, "AUTH_FAILED", 3),
        (
            {"login_error": RuntimeError("535 5.7.139 SmtpClientAuthentication is disabled")},
            "SMTP_AUTH_DISABLED",
            3,
        ),
        ({"rcpt": (554, b"5.7.1 Relay access denied")}, "RELAY_DENIED", 3),
        (
            {
                "starttls_error": RuntimeError(
                    "SMTPNotSupportedError: STARTTLS extension not supported"
                )
            },
            "NO_STARTTLS",
            2,
        ),
    ],
)
def test_smtp_errors(kwargs, code, exit_code, monkeypatch, tmp_path):
    env = SMTP_ENV | {"SMTP_TEST_TO": "you@example.com"}
    got, data = run(smtp, env, smtp_lib(**kwargs), monkeypatch, tmp_path)
    assert (data["error"]["code"], got) == (code, exit_code), data


@pytest.mark.parametrize(
    ("env", "code"),
    [
        ({"SMTP_AUTH": "xoauth2"}, "MISSING_SETTING"),
        ({"SMTP_SEND_TEST": "1"}, "MISSING_SETTING"),
        ({"SMTP_TLS": "maybe"}, "BAD_SETTING"),
    ],
)
def test_smtp_settings(env, code, monkeypatch, tmp_path):
    got, data = run(smtp, SMTP_ENV | env, smtp_lib(), monkeypatch, tmp_path)
    assert (data["error"]["code"], got) == (code, 2), data


def test_smtp_plaintext_refused_unless_allowed(monkeypatch, tmp_path):
    env = SMTP_ENV | {"SMTP_TLS": "none"}
    got, data = run(smtp, env, smtp_lib(), monkeypatch, tmp_path)
    assert got == 2 and data["error"]["code"] == "PLAIN_PASSWORD"
    env |= {"SMTP_ALLOW_PLAIN": "1"}
    got, data = run(smtp, env, smtp_lib(), monkeypatch, tmp_path)
    assert got == 0 and any("unencrypted" in w for w in data["warnings"])


def test_smtp_sends_nothing_by_default(monkeypatch, tmp_path):
    lib = smtp_lib()
    got, data = run(smtp, SMTP_ENV, lib, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    assert not [c for c in lib.calls if type(c) is tuple and c[0] in ("mail", "rcpt", "send")]
    lib = smtp_lib()
    env = SMTP_ENV | {"SMTP_TEST_TO": "you@example.com"}
    got, data = run(smtp, env, lib, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    assert "rset" in lib.calls
    assert not [c for c in lib.calls if type(c) is tuple and c[0] == "send"]


RULE_CASES = [
    ("535 5.7.139 Authentication unsuccessful, SmtpClientAuthentication is disabled",
     "SMTP_AUTH_DISABLED", 3),
    ("534 5.7.9 Application-specific password required", "APP_PASSWORD_REQUIRED", 3),
    ("SMTPAuthenticationError: 535 5.7.8 Authentication unsuccessful", "AUTH_FAILED", 3),
    ("530 5.7.0 Must issue a STARTTLS command first", "TLS_REQUIRED", 2),
    ("SMTPNotSupportedError: SMTP AUTH extension not supported by server.", "NO_AUTH", 2),
    ("SMTPNotSupportedError: STARTTLS extension not supported by server.", "NO_STARTTLS", 2),
    ("554 5.7.1 Relay access denied", "RELAY_DENIED", 3),
    ("550 5.7.60 SMTP; Client does not have permissions to send as this sender",
     "SENDER_REJECTED", 3),
    ("SSLError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed", "TLS_FAILED", 2),
    ("SMTPServerDisconnected: Connection unexpectedly closed", "DISCONNECTED", 1),
]  # fmt: skip


def failing(error):
    return smtp_lib(login_error=error)


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_smtp_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(smtp, SMTP_ENV, failing, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(smtp, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
@pytest.mark.parametrize(
    "env", [SMTP_ENV, SMTP_ENV | {"SMTP_AUTH": "xoauth2", "SMTP_TOKEN": SECRET}]
)
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(env, text, monkeypatch, tmp_path):
    def fails_before_login(error):
        return smtp_lib(starttls_error=error)

    leak_case(smtp, env, fails_before_login, text, monkeypatch, tmp_path)
