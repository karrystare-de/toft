"""redshift tool tests: the shared DB-API checks and its own settings."""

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
    "env": {"REDSHIFT_HOST": "h", "REDSHIFT_USER": "u", "REDSHIFT_PASSWORD": SECRET},
    "module": "redshift_connector",
    "rules": [
        (
            "{'S': 'FATAL', 'C': '28000', 'M': 'password authentication failed for user'}",
            "AUTH_FAILED",
            3,
        ),
        (
            "{'S': 'FATAL', 'C': '3D000', 'M': 'database \"x\" does not exist'}",
            "NO_DATABASE",
            2,
        ),
        ("InterfaceError: communication error: timed out", "CANNOT_CONNECT", 1),
        ("NoCredentialsError: Unable to locate credentials", "NO_AWS_CREDENTIALS", 2),
        (
            "An error occurred (AccessDenied) when calling the GetClusterCredentials operation: "
            "User is not authorized to perform: redshift:GetClusterCredentials",
            "IAM_DENIED",
            3,
        ),
        (
            "An error occurred (InvalidClientTokenId) when calling the DescribeClusters "
            "operation: The security token included in the request is invalid.",
            "AWS_KEYS_REJECTED",
            3,
        ),
        (
            "An error occurred (ClusterNotFound) when calling the DescribeClusters operation: "
            "Cluster x not found.",
            "NO_CLUSTER",
            2,
        ),
        (
            "{'S': 'FATAL', 'C': '28000', 'M': 'no pg_hba.conf entry for host "
            '"1.2.3.4", user "u", database "d", SSL off\'}',
            "HBA_REJECTED",
            3,
        ),
        (
            "InterfaceError: ('communication error', SSLError(1, '[SSL: "
            "CERTIFICATE_VERIFY_FAILED] certificate verify failed'))",
            "TLS_FAILED",
            2,
        ),
    ],
    "probe": ("svv_user_grants", "permission denied for relation svv_user_grants"),
}
MODULE = load_script("redshift")
tool, rule = tool_fixtures("redshift", SPEC)


def test_redshift_iam_settings(monkeypatch, tmp_path):
    rs = MODULE
    isolate(monkeypatch, rs, tmp_path)
    env = {
        "REDSHIFT_HOST": "h",
        "REDSHIFT_USER": "u",
        "REDSHIFT_AUTH": "iam",
        "REDSHIFT_WORKGROUP": "wg",
        "REDSHIFT_REGION": "eu-west-1",
        "REDSHIFT_SECRET_ACCESS_KEY": SECRET,
        "REDSHIFT_ACCESS_KEY_ID": "AKIA",
    }
    _, kwargs = driver_kwargs(rs, env)
    assert kwargs["iam"] and kwargs["is_serverless"] and kwargs["serverless_work_group"] == "wg"
    assert kwargs["sslmode"] == "verify-full" and "password" not in kwargs
