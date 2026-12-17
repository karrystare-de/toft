"""hiveserver2 tool tests: the shared DB-API checks and its own settings."""

from __future__ import annotations

import pytest

from sql_checks import (  # noqa: F401 (pytest collects the shared checks here)
    driver_kwargs,
    test_denied_probe_is_not_visible,
    test_every_rule_code_is_tried,
    test_missing_and_placeholder_settings_exit_2,
    test_missing_driver_exit_4,
    test_ok_with_all_probes,
    test_rules,
    test_secret_in_a_url_or_connection_string_is_scrubbed,
    test_secret_scrubbed_from_driver_errors,
    tool_fixtures,
)
from tool_checks import SECRET
from tool_harness import isolate, load_script

SPEC = {
    "env": {"HIVE_HOST": "h", "HIVE_AUTH": "plain", "HIVE_USER": "u", "HIVE_PASSWORD": SECRET},
    "module": "impala.dbapi",
    "rules": [
        ("Error validating the login", "AUTH_FAILED", 3),
        ("TSocket read 0 bytes", "TRANSPORT_MISMATCH", 2),
        ("Could not connect to any of [('h', 10000)]", "CANNOT_CONNECT", 1),
        ("No module named 'gssapi'", "NO_KERBEROS_LIBS", 4),
        (
            "Major (851968): Unspecified GSS failure. Minor (2529639053): No Kerberos "
            "credentials available",
            "NO_TICKET",
            3,
        ),
        (
            "Error while compiling statement: FAILED: SemanticException [Error 10072]: Database "
            "does not exist: x",
            "NO_DATABASE",
            2,
        ),
        (
            "AuthorizationException: User u does not have privileges for SWITCHDATABASE",
            "NO_PERMISSION",
            3,
        ),
        (
            "ssl.SSLError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed",
            "TLS_FAILED",
            2,
        ),
    ],
    "probe": ("SHOW CURRENT ROLES", "Error: AuthorizationException: not have privileges"),
}
MODULE = load_script("hiveserver2")
tool, rule = tool_fixtures("hiveserver2", SPEC)


@pytest.mark.parametrize(
    ("change", "mechanism", "user"),
    [
        ({"HIVE_AUTH": "", "HIVE_USER": "", "HIVE_PASSWORD": ""}, "PLAIN", "anonymous"),
        ({"HIVE_AUTH": "nosasl", "HIVE_PASSWORD": ""}, "NOSASL", "u"),
        ({"HIVE_AUTH": "ldap"}, "PLAIN", "u"),
    ],
)
def test_hive_auth_mechanisms(change, mechanism, user, monkeypatch, tmp_path):
    hv = MODULE
    isolate(monkeypatch, hv, tmp_path)
    _, kwargs = driver_kwargs(hv, {**SPEC["env"], **change})
    assert (kwargs["auth_mechanism"], kwargs["user"]) == (mechanism, user)
