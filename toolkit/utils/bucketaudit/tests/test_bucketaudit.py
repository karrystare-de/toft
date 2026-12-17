from __future__ import annotations

import json

import pytest

from s3_checks import S3_ENV, SECRET_KEY, exit_for, refusing_client
from s3_fixtures import ENV, put, s3  # noqa: F401 - s3 is a fixture
from tool_harness import load_util, run_util

ba = load_util("bucketaudit")

BLOCK_ALL = {"BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True,
             "RestrictPublicBuckets": True}  # fmt: skip


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(ba, "DEFAULT_ENV", tmp_path / "none")


def audit(capsys, *argv):
    return run_util(ba, list(argv), ENV, capsys)


def checks(result, bucket):
    row = next(r for r in result["result"]["buckets"] if r["bucket"] == bucket)
    return row["verdict"], {c["check"]: (c["level"], c["detail"]) for c in row["checks"]}


def tidy(client, bucket):
    put(client, bucket, {})
    client.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration=BLOCK_ALL)
    client.put_bucket_encryption(Bucket=bucket, ServerSideEncryptionConfiguration={"Rules": [
        {"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms",
                                                "KMSMasterKeyID": "alias/data"}}]})  # fmt: skip
    client.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
    client.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": [
        {"ID": "old", "Status": "Enabled", "Filter": {"Prefix": ""},
         "NoncurrentVersionExpiration": {"NoncurrentDays": 30}}]})  # fmt: skip


def test_tidy_bucket_passes(capsys, s3):  # noqa: F811
    tidy(s3, "good")
    code, result, _ = audit(capsys, "good", "--strict")
    assert code == 0, result
    verdict, found = checks(result, "good")
    assert verdict in ("ok", "info")
    assert found["encryption"] == ("ok", "aws:kms with key alias/data")
    assert found["versioning"][0] == "ok" and found["block public access"][0] == "ok"
    assert found["lifecycle"] == ("ok", "1 rules enabled")


def test_public_policy_fails(capsys, s3):  # noqa: F811
    put(s3, "open", {})
    s3.put_bucket_policy(Bucket="open", Policy=json.dumps({"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
         "Resource": "arn:aws:s3:::open/*"}]}))  # fmt: skip
    code, result, _ = audit(capsys, "open")
    verdict, found = checks(result, "open")
    assert code == 1 and result["error"]["code"] == "PUBLIC" and verdict == "fail"
    assert found["policy"][0] == "fail"


def test_public_acl_fails(capsys, s3):  # noqa: F811
    put(s3, "acl", {})
    s3.put_bucket_acl(Bucket="acl", ACL="public-read")
    code, result, _ = audit(capsys, "acl")
    _, found = checks(result, "acl")
    assert code == 1 and found["acl"] == ("fail", "grants to AllUsers")


def test_bare_bucket_warns_and_strict(capsys, s3):  # noqa: F811
    put(s3, "bare", {})
    code, result, _ = audit(capsys, "bare")
    verdict, found = checks(result, "bare")
    assert code == 0 and verdict == "warn"
    assert found["versioning"] == ("warn", "off")
    assert found["block public access"] == ("warn", "off")
    code, result, _ = audit(capsys, "bare", "--strict")
    assert code == 1 and result["error"]["code"] == "WARNINGS"


def test_versioning_without_old_version_expiry_warns(capsys, s3):  # noqa: F811
    tidy(s3, "keep")
    s3.delete_bucket_lifecycle(Bucket="keep")
    _, result, _ = audit(capsys, "keep")
    _, found = checks(result, "keep")
    assert found["lifecycle"] == ("warn", "0 rules; old versions are kept forever")


def test_every_bucket_and_human_output(capsys, s3):  # noqa: F811
    tidy(s3, "good")
    put(s3, "bare", {})
    code = ba.main(["--all"], ENV)
    out = capsys.readouterr().out
    assert code == 0
    assert "good: " in out and "bare: WARN" in out and "2 buckets: 0 public, 1 with warnings" in out


def test_unknown_when_denied_or_unsupported():
    class Denied(Exception):
        response = {"Error": {"Code": "AccessDenied"}}

    class Unsupported(Exception):
        response = {"Error": {"Code": "NotImplemented"}}

    def raises(exc):
        def call(**kwargs):
            raise exc

        return call

    with pytest.raises(LookupError, match="may not read"):
        ba.read(raises(Denied()), Bucket="b")
    with pytest.raises(LookupError, match="does not support"):
        ba.read(raises(Unsupported()), Bucket="b")


def test_missing_bucket_exit_2(capsys, s3):  # noqa: F811
    code, result, _ = audit(capsys, "nope")
    assert code == 2 and result["error"]["code"] == "NO_BUCKET"


@pytest.mark.parametrize(
    "code",
    [
        "LOGIN_FAILED",
        "NO_BUCKET",
        "WRONG_REGION",
        "DENIED",
        "NO_CREDENTIALS",
        "NO_PROFILE",
        "TLS_FAILED",
        "UNREACHABLE",
    ],
)
def test_refusals_by_s3(code, monkeypatch, capsys):
    """Every bucket, so the first call is ListBuckets: what S3 says decides the code."""
    monkeypatch.setattr(ba, "s3_client", refusing_client(code))
    got, result, err = run_util(ba, ["--all"], S3_ENV, capsys)
    assert (got, result["error"]["code"]) == (exit_for(code), code)
    assert SECRET_KEY not in json.dumps(result) + err


def test_a_ca_file_that_is_not_there(capsys, tmp_path):
    env = {**S3_ENV, "S3_CA": str(tmp_path / "no-such-ca.pem")}
    got, result, err = run_util(ba, ["--all"], env, capsys)
    assert (got, result["error"]["code"]) == (2, "FILE_NOT_FOUND")
    assert SECRET_KEY not in json.dumps(result) + err


def test_refused_credentials_stop_the_audit_of_a_named_bucket(monkeypatch, capsys):
    """A wrong key on a named bucket is a refused login, not an unknown row per check."""

    class Refused(Exception):
        response = {"Error": {"Code": "SignatureDoesNotMatch"}}

        def __str__(self):
            return "An error occurred (SignatureDoesNotMatch) when calling GetBucketPolicy"

    class Client:
        def __getattr__(self, name):
            def call(**kwargs):
                raise Refused()

            return call

    monkeypatch.setattr(ba, "s3_client", lambda env: Client())
    code, result, _ = audit(capsys, "demo")
    assert (code, result["error"]["code"]) == (3, "LOGIN_FAILED")
