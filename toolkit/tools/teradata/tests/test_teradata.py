"""teradata tool tests: the shared DB-API checks and its own settings."""

from __future__ import annotations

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
    "env": {"TERADATA_HOST": "h", "TERADATA_USER": "u", "TERADATA_PASSWORD": SECRET},
    "module": "teradatasql",
    "rules": [
        ("[Error 8017] The UserId, Password or Account is invalid.", "AUTH_FAILED", 3),
        ("[Error 3802] Database 'x' does not exist.", "NO_DATABASE", 2),
        (
            "Failed to connect to h:1025: dial tcp: connect: connection refused",
            "CANNOT_CONNECT",
            1,
        ),
        ("[Teradata Database] [Error 3032] User 'u' is locked.", "ACCOUNT_LOCKED", 3),
        (
            "[Teradata Database] [Error 3004] Logons are only enabled for user DBC.",
            "LOGONS_DISABLED",
            1,
        ),
        ("[Teradata Database] [Error 3010] The password has expired.", "PASSWORD_EXPIRED", 3),
        ("[Teradata SQL Driver] Logon mechanism KRB5 is not supported", "BAD_LOGMECH", 2),
        ("[Teradata SQL Driver] x509: certificate signed by unknown authority", "TLS_FAILED", 2),
    ],
    "probe": ("RoleMembersV", "[Error 3523] The user does not have SELECT access"),
}
MODULE = load_script("teradata")
tool, rule = tool_fixtures("teradata", SPEC)


def test_teradata_settings_are_strings(monkeypatch, tmp_path):
    td = MODULE
    isolate(monkeypatch, td, tmp_path)
    _, kwargs = driver_kwargs(td, {**SPEC["env"], "TERADATA_LOGMECH": "ldap"})
    assert kwargs["logmech"] == "LDAP" and kwargs["dbs_port"] == "1025"
    assert all(isinstance(v, str) for v in kwargs.values())
