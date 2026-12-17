"""LDAP tool tests."""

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

ldap = load_script("ldap")
LDAP_ENV = {
    "LDAP_URL": "ldaps://dc1.example.com",
    "LDAP_USER": "cn=svc,dc=example,dc=com",
    "LDAP_PASSWORD": SECRET,
}


def ldap_driver(bind_error=None, member_of=("CN=Readers,DC=example,DC=com",), whoami=None):
    calls = []

    class Entry:
        def __init__(self, dn, attrs):
            self.entry_dn = dn
            self.entry_attributes_as_dict = attrs

    class Connection:
        def __init__(self, pool, **kwargs):
            calls.append(("connection", kwargs.get("authentication"), kwargs.get("read_only")))
            self.server = types.SimpleNamespace(
                host="dc1.example.com",
                info=types.SimpleNamespace(
                    other={"defaultNamingContext": ["DC=example,DC=com"]},
                    naming_contexts=["DC=example,DC=com"],
                    vendor_name=["Example"],
                    vendor_version=["1.0"],
                ),
            )
            self.entries = []
            self.extend = types.SimpleNamespace(
                standard=types.SimpleNamespace(
                    who_am_i=lambda: whoami or "dn:cn=svc,dc=example,dc=com"
                )
            )

        def open(self):
            calls.append("open")

        def start_tls(self):
            calls.append("start_tls")

        def bind(self):
            if bind_error:
                raise bind_error
            calls.append("bind")

        def search(self, base, query, **kwargs):
            calls.append(("search", base, query))
            if "memberOf" in kwargs.get("attributes", []):
                self.entries = [Entry(base, {"memberOf": list(member_of)})]
            else:
                self.entries = [Entry("cn=group1,dc=example,dc=com", {})]

        def unbind(self):
            calls.append("unbind")

    return types.SimpleNamespace(
        __version__="2.9",
        Tls=lambda **kw: kw,
        Server=lambda host, **kw: (host, kw),
        ServerPool=lambda servers, *a, **kw: servers,
        Connection=Connection,
        ALL="ALL",
        FIRST="FIRST",
        BASE="BASE",
        NTLM="NTLM",
        SIMPLE="SIMPLE",
        ANONYMOUS="ANONYMOUS",
        escape=lambda value: value.replace("*", "\\2a"),
        calls=calls,
    )


def test_ldap_simple_bind_info_and_groups(monkeypatch, tmp_path):
    driver = ldap_driver()
    got, data = run(ldap, LDAP_ENV, driver, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    assert steps(data)["who am i"] == "dn:cn=svc,dc=example,dc=com"
    assert items(data, "info")["base_dn"] == "DC=example,DC=com"
    assert items(data, "permissions")["groups"] == ["Readers"]
    assert ("connection", "SIMPLE", True) in driver.calls and "unbind" in driver.calls


def test_ldap_groups_fall_back_to_member_search(monkeypatch, tmp_path):
    driver = ldap_driver(member_of=())
    got, data = run(ldap, LDAP_ENV, driver, monkeypatch, tmp_path, "--perms")
    assert got == 0, data
    assert items(data, "permissions")["groups"] == ["group1"]
    assert any("member=" in c[2] for c in driver.calls if c[0] == "search")


def test_ldap_ntlm_and_starttls(monkeypatch, tmp_path):
    driver = ldap_driver(whoami="u:EXAMPLE\\svc")
    env = LDAP_ENV | {
        "LDAP_URL": "ldap://dc1.example.com",
        "LDAP_BIND": "ntlm",
        "LDAP_USER": "EXAMPLE\\svc",
        "LDAP_TLS": "starttls",
    }
    got, data = run(ldap, env, driver, monkeypatch, tmp_path, "--perms")
    assert got == 0, data
    assert "start_tls" in driver.calls and ("connection", "NTLM", True) in driver.calls
    assert any("sAMAccountName=svc" in c[2] for c in driver.calls if c[0] == "search")


def test_ldap_simple_bind_over_plain_ldap_refused_unless_allowed(monkeypatch, tmp_path):
    env = LDAP_ENV | {"LDAP_URL": "ldap://dc1.example.com"}
    got, data = run(ldap, env, ldap_driver(), monkeypatch, tmp_path)
    assert got == 2 and data["error"]["code"] == "PLAIN_PASSWORD"
    env |= {"LDAP_ALLOW_PLAIN": "1"}
    got, data = run(ldap, env, ldap_driver(), monkeypatch, tmp_path)
    assert got == 0 and any("unencrypted" in w for w in data["warnings"])


@pytest.mark.parametrize(
    ("message", "code"),
    [
        (
            "LDAPInvalidCredentialsResult - 49 - invalidCredentials - AcceptSecurityContext "
            "error, data 52e, v4563",
            "AUTH_FAILED",
        ),
        ("invalidCredentials: AcceptSecurityContext error, data 775, v4563", "ACCOUNT_LOCKED"),
        ("invalidCredentials: AcceptSecurityContext error, data 532, v4563", "PASSWORD_EXPIRED"),
        ("LDAPStrongerAuthRequiredResult - strongerAuthRequired", "TLS_REQUIRED"),
    ],
)
def test_ldap_bind_errors(message, code, monkeypatch, tmp_path):
    got, data = run(ldap, LDAP_ENV, ldap_driver(RuntimeError(message)), monkeypatch, tmp_path)
    assert data["error"]["code"] == code, data


@pytest.mark.parametrize(
    "env",
    [
        {"LDAP_URL": "https://dc1"},
        {"LDAP_BIND": "ntlm"},
        {"LDAP_TLS": "starttls"},
        {"LDAP_PASSWORD": ""},
    ],
)
def test_ldap_settings(env, monkeypatch, tmp_path):
    got, data = run(ldap, LDAP_ENV | env, ldap_driver(), monkeypatch, tmp_path)
    assert got == 2, data


RULE_CASES = [
    ("invalidCredentials: AcceptSecurityContext error, data 775, v4563", "ACCOUNT_LOCKED", 3),
    ("invalidCredentials: AcceptSecurityContext error, data 532, v4563", "PASSWORD_EXPIRED", 3),
    ("invalidCredentials: AcceptSecurityContext error, data 533, v4563", "ACCOUNT_DISABLED", 3),
    ("invalidCredentials: AcceptSecurityContext error, data 530, v4563", "LOGON_RESTRICTED", 3),
    ("LDAPInvalidCredentialsResult - 49 - invalidCredentials", "AUTH_FAILED", 3),
    ("LDAPStrongerAuthRequiredResult - 8 - strongerAuthRequired", "TLS_REQUIRED", 2),
    ("LDAPNoSuchObjectResult - 32 - noSuchObject", "NO_BASE_DN", 2),
    ("LDAPInsufficientAccessRightsResult - 50 - insufficientAccessRights", "ACCESS_DENIED", 3),
    ("LDAPStartTLSError: wrap socket error", "STARTTLS_FAILED", 2),
    ("LDAPSocketOpenError: ssl wrapping error: [SSL: CERTIFICATE_VERIFY_FAILED]",
     "TLS_FAILED", 2),
    ("LDAPSocketOpenError: invalid server address", "CANNOT_CONNECT", 1),
]  # fmt: skip


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_ldap_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(ldap, LDAP_ENV, ldap_driver, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(ldap, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    leak_case(ldap, LDAP_ENV, ldap_driver, text, monkeypatch, tmp_path)
