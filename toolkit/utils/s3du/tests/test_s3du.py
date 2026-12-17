from __future__ import annotations

import json

import pytest

from s3_checks import S3_ENV, SECRET_KEY, exit_for, refusing_client
from s3_fixtures import ENV, next_clock_tick, put, s3  # noqa: F401 - s3 is a fixture
from tool_harness import load_util, run_util

du = load_util("s3du")


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(du, "DEFAULT_ENV", tmp_path / "none")


def usage(capsys, *argv, env=None):
    return run_util(du, list(argv), ENV if env is None else env, capsys)


@pytest.fixture
def data(s3):  # noqa: F811
    put(s3, "data", {"exports/2026/a.csv": 100, "exports/2026/b.csv": 50, "exports/2025/c.csv": 30,
                     "logs/x.log": 500, "readme.txt": 7})  # fmt: skip
    put(s3, "empty", {})
    return s3


def test_every_bucket(capsys, data):
    code, result, _ = usage(capsys)
    assert code == 0, result
    rows = {r["bucket"]: r for r in result["result"]["targets"]}
    assert (rows["data"]["size"], rows["data"]["objects"]) == (687, 5)
    assert rows["empty"]["objects"] == 0
    assert [f["folder"] for f in rows["data"]["folders"]] == ["logs/", "exports/"]
    assert result["result"]["size"] == 687


def test_prefix_and_depth(capsys, data):
    _, result, _ = usage(capsys, "s3://data/exports", "--depth", "2")
    (row,) = result["result"]["targets"]
    assert (row["size"], row["objects"]) == (180, 3)
    assert [(f["folder"], f["size"]) for f in row["folders"]] == [
        ("exports/2026/", 150),
        ("exports/2025/", 30),
    ]


def test_versions_and_delete_markers(capsys, s3):  # noqa: F811
    s3.create_bucket(Bucket="kept")
    s3.put_bucket_versioning(Bucket="kept", VersioningConfiguration={"Status": "Enabled"})
    put(s3, "kept", {"a.bin": 10})
    put(s3, "kept", {"a.bin": 20})
    next_clock_tick()  # the delete marker must be newer than both versions
    s3.delete_object(Bucket="kept", Key="a.bin")
    _, plain, _ = usage(capsys, "kept")
    assert plain["result"]["targets"][0]["objects"] == 0
    _, result, _ = usage(capsys, "kept", "--versions")
    row = result["result"]["targets"][0]
    assert (row["objects"], row["old_versions"], row["old_size"], row["delete_markers"]) == (
        0,
        2,
        30,
        1,
    )


def test_human_output_and_classes(capsys, data):
    data.put_object(Bucket="data", Key="cold/old.bin", Body=b"y" * 1000, StorageClass="GLACIER")
    code = du.main(["data", "--by-class"], ENV)
    out = capsys.readouterr().out
    assert code == 0
    assert "cold/" in out and "(files directly here)" in out
    assert "class GLACIER" in out and "class STANDARD" in out
    assert ENV["S3_SECRET_ACCESS_KEY"] not in out


def test_max_objects_stops_with_exit_1(capsys, data):
    code, result, _ = usage(capsys, "data", "--max-objects", "2")
    assert code == 1 and result["error"]["code"] == "TOO_BIG"
    assert result["result"]["targets"][0]["stopped"] is True


def test_missing_bucket_exit_2(capsys, data):
    code, result, _ = usage(capsys, "s3://nope")
    assert code == 2 and result["error"]["code"] == "NO_BUCKET"


@pytest.mark.parametrize("env", [
    {**ENV, "S3_ACCESS_KEY_ID": ""},
    {**ENV, "S3_ENDPOINT": "minio:9000"},
])  # fmt: skip
def test_bad_settings_exit_2(capsys, data, env):
    code, _, _ = usage(capsys, env=env)
    assert code == 2


def test_folder_names():
    assert du.folder("a/b/c.txt", "", 1) == "a/"
    assert du.folder("a/b/c.txt", "a", 1) == "a/b/"
    assert du.folder("a/b/c.txt", "a/", 2) == "a/b/"
    assert du.folder("c.txt", "", 1) == ""
    assert du.split_target("s3://bkt/x/y") == ("bkt", "x/y")
    assert du.split_target("bkt") == ("bkt", "")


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
    monkeypatch.setattr(du, "s3_client", refusing_client(code))
    got, result, err = run_util(du, [], S3_ENV, capsys)
    assert (got, result["error"]["code"]) == (exit_for(code), code)
    assert SECRET_KEY not in json.dumps(result) + err


def test_a_ca_file_and_a_target_without_bucket(capsys, tmp_path):
    env = {**S3_ENV, "S3_CA": str(tmp_path / "no-such-ca.pem")}
    got, result, _ = run_util(du, [], env, capsys)
    assert (got, result["error"]["code"]) == (2, "FILE_NOT_FOUND")
    got, result, _ = run_util(du, ["s3://"], S3_ENV, capsys)
    assert (got, result["error"]["code"]) == (2, "BAD_INPUT")


def test_an_endpoint_with_a_login_is_a_bad_setting(capsys):
    """S3 signs each request with the keys; a login in the endpoint is never sent."""
    env = {**S3_ENV, "S3_ENDPOINT": "http://hu:EndpointPw9@s3.test:9000"}
    got, result, err = run_util(du, [], env, capsys)
    assert (got, result["error"]["code"]) == (2, "BAD_SETTING")
    assert "S3_ACCESS_KEY_ID" in result["error"]["hint"]
    assert "EndpointPw9" not in json.dumps(result) + err


def test_a_proxy_that_does_not_answer_is_unreachable(monkeypatch, capsys):
    class ProxyConnectionError(Exception):
        pass

    def client(env, prefix="S3"):
        raise ProxyConnectionError('Failed to connect to proxy URL: "http://proxy.test:3128"')

    monkeypatch.setattr(du, "s3_client", client)
    got, result, _ = run_util(du, [], S3_ENV, capsys)
    assert (got, result["error"]["code"]) == (1, "UNREACHABLE")
