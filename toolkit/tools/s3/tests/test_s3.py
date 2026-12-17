"""S3 tool tests."""

from __future__ import annotations

import types

import pytest

from tool_checks import (
    SECRET,
    error_rule_case,
    items,
    leak_case,
    leaky_errors,
    steps,
    untried_codes,
)
from tool_harness import isolate, load_script, run_json

s3 = load_script("s3")
S3_ENV = {"S3_BUCKET": "data", "S3_ACCESS_KEY_ID": "AKIA1", "S3_SECRET_ACCESS_KEY": SECRET}


def s3_driver(head_error=None, list_error=None, delete_error=None):
    calls = []

    class Client:
        def __init__(self, name, kw):
            calls.append(("client", name, kw))

        def head_bucket(self, Bucket):  # noqa: N803 - boto3 names
            calls.append(("head", Bucket))
            if head_error:
                raise head_error

        def list_objects_v2(self, **kw):
            calls.append(("list", kw))
            if list_error:
                raise list_error
            return {"CommonPrefixes": [{"Prefix": "in/"}], "Contents": [{"Key": "a.csv"}]}

        def list_buckets(self):
            return {"Buckets": [{"Name": "data"}, {"Name": "logs"}]}

        def get_bucket_location(self, Bucket):  # noqa: N803
            return {"LocationConstraint": None}

        def get_bucket_versioning(self, Bucket):  # noqa: N803
            return {"Status": "Enabled"}

        def get_caller_identity(self):
            return {"Arn": "arn:aws:iam::1:user/kit"}

        def put_object(self, **kw):
            calls.append(("put", kw["Key"]))

        def delete_object(self, **kw):
            calls.append(("delete", kw["Key"]))
            if delete_error:
                raise delete_error

        def close(self):
            pass

    class Session:
        def __init__(self, **kw):
            calls.append(("session", kw))

        def client(self, name, **kw):
            return Client(name, kw)

    config = types.SimpleNamespace(Config=lambda **kw: ("config", kw["s3"]["addressing_style"]))
    return types.SimpleNamespace(__version__="1.34", Session=Session, config=config, calls=calls)


def test_s3_bucket_ok_all_with_write(monkeypatch, tmp_path):
    isolate(monkeypatch, s3, tmp_path)
    driver = s3_driver()
    env = S3_ENV | {"S3_PREFIX": "exports/", "S3_WRITE_TEST": "1", "S3_REGION": "eu-west-1"}
    code, data = run_json(s3, env, driver, "--all")
    assert code == 0, data
    assert steps(data)["network"] == "s3.eu-west-1.amazonaws.com:443 reachable"
    assert steps(data)["list"] == "data/exports/: 1 folders, 1 objects"
    info, perms = items(data, "info"), items(data, "permissions")
    assert info["bucket_region"] == "us-east-1" and info["identity"] == "arn:aws:iam::1:user/kit"
    assert perms["entries"] == ["in/", "a.csv"] and perms["visible_buckets"] == ["data", "logs"]
    puts = [c[1] for c in driver.calls if c[0] == "put"]
    assert puts and puts[0].startswith("exports/.toft-kit-")
    assert ("delete", puts[0]) in driver.calls


def test_s3_endpoint_lists_buckets_path_style(monkeypatch, tmp_path):
    isolate(monkeypatch, s3, tmp_path)
    driver = s3_driver()
    env = {
        "S3_ENDPOINT": "http://minio:9000",
        "S3_ACCESS_KEY_ID": "a",
        "S3_SECRET_ACCESS_KEY": SECRET,
    }
    code, data = run_json(s3, env, driver, "--perms")
    assert code == 0 and steps(data)["list buckets"] == "2 visible"
    client_kw = next(c[2] for c in driver.calls if c[0] == "client")
    assert client_kw["endpoint_url"] == "http://minio:9000" and client_kw["config"] == (
        "config",
        "path",
    )


def test_s3_bare_403_asks_again_for_the_reason(monkeypatch, tmp_path):
    isolate(monkeypatch, s3, tmp_path)
    driver = s3_driver(
        head_error=RuntimeError("An error occurred (403) when calling the HeadBucket operation"),
        list_error=RuntimeError("An error occurred (SignatureDoesNotMatch) when calling ..."),
    )
    code, data = run_json(s3, S3_ENV, driver)
    assert (code, data["error"]["code"]) == (3, "BAD_SECRET")


@pytest.mark.parametrize(
    ("env", "code"),
    [
        ({"S3_BUCKET": "data/x"}, "BAD_SETTING"),
        ({"S3_ACCESS_KEY_ID": "a"}, "MISSING_SETTING"),
        ({"S3_WRITE_TEST": "1"}, "MISSING_SETTING"),
        ({"S3_ENDPOINT": "minio:9000"}, "BAD_SETTING"),
    ],
)
def test_s3_bad_settings(env, code, monkeypatch, tmp_path):
    isolate(monkeypatch, s3, tmp_path)
    got, data = run_json(s3, env, s3_driver())
    assert (got, data["error"]["code"]) == (2, code)


def test_s3_writes_nothing_by_default(monkeypatch, tmp_path):
    isolate(monkeypatch, s3, tmp_path)
    driver = s3_driver()
    code, data = run_json(s3, S3_ENV, driver, "--all")
    assert code == 0, data
    assert [c for c in driver.calls if c[0] in ("put", "delete")] == []
    assert items(data, "permissions")["write_test"] == "skipped (set S3_WRITE_TEST=1)"


def test_s3_a_failed_delete_names_the_object_left(monkeypatch, tmp_path):
    isolate(monkeypatch, s3, tmp_path)
    driver = s3_driver(delete_error=RuntimeError("An error occurred (AccessDenied)"))
    code, data = run_json(s3, S3_ENV | {"S3_WRITE_TEST": "1"}, driver)
    assert code == 0, data
    left = next(c[1] for c in driver.calls if c[0] == "delete")
    assert steps(data)["write test"] == f"wrote {left}, could not delete it"
    assert any(left in w for w in data["warnings"])


RULE_CASES = [
    ("An error occurred (InvalidAccessKeyId) when calling", "AUTH_FAILED", 3),
    ("An error occurred (SignatureDoesNotMatch) when calling", "BAD_SECRET", 3),
    ("An error occurred (ExpiredToken): The provided token has expired.", "TOKEN_EXPIRED", 3),
    ("An error occurred (PermanentRedirect) when calling", "WRONG_REGION", 2),
    ("An error occurred (404) when calling the HeadBucket operation: Not Found", "NO_BUCKET", 2),
    (
        "An error occurred (AccessDenied) when calling the ListObjectsV2 operation",
        "ACCESS_DENIED",
        3,
    ),
    ("NoCredentialsError: Unable to locate credentials", "NO_CREDENTIALS", 2),
    ("ProfileNotFound: The config profile (kit) could not be found", "NO_PROFILE", 2),
    ("SSLError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed", "TLS_FAILED", 2),
    ("EndpointConnectionError: Could not connect to the endpoint URL", "CANNOT_CONNECT", 1),
]


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_s3_rules(text, code, exit_code, monkeypatch, tmp_path):
    driver = lambda e: s3_driver(head_error=e)  # noqa: E731
    error_rule_case(s3, S3_ENV, driver, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(s3, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    leak_case(s3, S3_ENV, lambda e: s3_driver(head_error=e), text, monkeypatch, tmp_path)
