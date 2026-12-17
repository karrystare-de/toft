"""GCS tool tests."""

from __future__ import annotations

import types
from urllib.parse import quote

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

gcs = load_script("gcs")


class Blobs(list):
    prefixes = {"in/"}


def gcs_driver(error=None, delete_error=None):
    calls = []

    class Bucket:
        location, storage_class, requester_pays = "EU", "STANDARD", False

        def __init__(self, name):
            self.name = name

        def reload(self, timeout):
            pass

        def test_iam_permissions(self, permissions, timeout):
            return ["storage.objects.list", "storage.objects.get"]

        def blob(self, name):
            return types.SimpleNamespace(
                upload_from_string=lambda data, timeout: calls.append(("upload", name)),
                delete=lambda timeout: delete(name),
            )

    def delete(name):
        calls.append(("delete", name))
        if delete_error:
            raise delete_error

    class Client:
        def __init__(self, project=None, credentials=None, client_options=None):
            calls.append(("client", project, credentials, client_options))

        def bucket(self, name):
            return Bucket(name)

        def list_blobs(self, name, **kw):
            calls.append(("list", name, kw["prefix"]))
            if error:
                raise error
            return Blobs([types.SimpleNamespace(name="a.csv")])

        def list_buckets(self, max_results, timeout):
            return [types.SimpleNamespace(name="data")]

        def close(self):
            pass

    sa = types.SimpleNamespace(
        Credentials=types.SimpleNamespace(from_service_account_file=lambda path: ("sa", path))
    )
    return types.SimpleNamespace(
        __version__="2.14",
        storage=types.SimpleNamespace(Client=Client),
        service_account=sa,
        auth=types.SimpleNamespace(
            default=lambda: (types.SimpleNamespace(service_account_email="vm@p"), "p")
        ),
        credentials=types.SimpleNamespace(AnonymousCredentials=lambda: "anon"),
        calls=calls,
    )


def key_file(tmp_path):
    path = tmp_path / "key.json"
    path.write_text('{"type": "service_account", "project_id": "p1", "client_email": "kit@p1.iam"}')
    return str(path)


def test_gcs_bucket_ok_all(monkeypatch, tmp_path):
    isolate(monkeypatch, gcs, tmp_path)
    driver = gcs_driver()
    env = {
        "GCS_BUCKET": "gs://data",
        "GCS_PREFIX": "in/",
        "GCS_KEY_FILE": key_file(tmp_path),
        "GCS_WRITE_TEST": "1",
    }
    code, data = run_json(gcs, env, driver, "--all")
    assert code == 0, data
    assert driver.calls[0][1:3] == ("p1", ("sa", env["GCS_KEY_FILE"]))
    assert steps(data)["list"] == "gs://data/in/: 2 entries"
    info, perms = items(data, "info"), items(data, "permissions")
    assert info["identity"] == "kit@p1.iam" and info["bucket"] == "EU STANDARD"
    assert perms["entries"] == ["in/", "a.csv"]
    assert perms["object_permissions"] == ["storage.objects.list", "storage.objects.get"]
    assert any(c[0] == "delete" for c in driver.calls)


def test_gcs_adc_lists_buckets(monkeypatch, tmp_path):
    isolate(monkeypatch, gcs, tmp_path)
    code, data = run_json(gcs, {"GCS_PROJECT": "p"}, gcs_driver(), "--perms")
    assert code == 0 and items(data, "permissions")["visible_buckets"] == ["data"]
    assert "vm@p" in steps(data)["login"]


@pytest.mark.parametrize(
    ("env", "code"),
    [
        ({}, "MISSING_SETTING"),
        ({"GCS_BUCKET": "data/x"}, "BAD_SETTING"),
        ({"GCS_BUCKET": "b", "GCS_KEY_FILE": "{bad}"}, "BAD_KEY_FILE"),
    ],
)
def test_gcs_bad_settings(env, code, monkeypatch, tmp_path):
    isolate(monkeypatch, gcs, tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text('{"type": "authorized_user"}')
    env = {k: v.replace("{bad}", str(bad)) for k, v in env.items()}
    got, data = run_json(gcs, env, gcs_driver())
    assert (got, data["error"]["code"]) == (2, code)


def test_gcs_writes_nothing_by_default(monkeypatch, tmp_path):
    isolate(monkeypatch, gcs, tmp_path)
    driver = gcs_driver()
    env = {"GCS_BUCKET": "data", "GCS_KEY_FILE": key_file(tmp_path)}
    code, data = run_json(gcs, env, driver, "--all")
    assert code == 0, data
    assert [c for c in driver.calls if c[0] in ("upload", "delete")] == []
    assert items(data, "permissions")["write_test"] == "skipped (set GCS_WRITE_TEST=1)"


def test_gcs_a_failed_delete_names_the_object_left(monkeypatch, tmp_path):
    isolate(monkeypatch, gcs, tmp_path)
    driver = gcs_driver(delete_error=RuntimeError("403 DELETE: does not have storage.objects"))
    env = {"GCS_BUCKET": "data", "GCS_KEY_FILE": key_file(tmp_path), "GCS_WRITE_TEST": "1"}
    code, data = run_json(gcs, env, driver)
    assert code == 0, data
    left = next(c[1] for c in driver.calls if c[0] == "delete")
    assert steps(data)["write test"] == f"wrote {left}, could not delete it"
    assert any(left in w for w in data["warnings"])


RULE_CASES = [
    ("MalformedError: No key could be detected.", "BAD_KEY_FILE", 2),
    (
        "DefaultCredentialsError: Could not automatically determine credentials.",
        "NO_CREDENTIALS",
        2,
    ),
    ("RefreshError: invalid_grant: Invalid JWT Signature.", "AUTH_FAILED", 3),
    ("NotFound: 404 GET .../b/data/o: The specified bucket does not exist.", "NO_BUCKET", 2),
    ("403 GET ...: kit@p1.iam does not have storage.objects.list access", "ACCESS_DENIED", 3),
    ("400 GET ...: Bucket is a requester pays bucket but no user project", "REQUESTER_PAYS", 2),
    ("ConnectionError: HTTPSConnectionPool: Max retries exceeded", "CANNOT_CONNECT", 1),
]


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_gcs_rules(text, code, exit_code, monkeypatch, tmp_path):
    env = {"GCS_BUCKET": "data", "GCS_KEY_FILE": key_file(tmp_path)}
    error_rule_case(gcs, env, gcs_driver, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(gcs, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_password_inside_the_endpoint_url_is_scrubbed(text, monkeypatch, tmp_path):
    env = {"GCS_BUCKET": "data", "GCS_ENDPOINT": f"http://kit:{quote(SECRET, safe='')}@gcs:4443"}
    leak_case(gcs, env, gcs_driver, text, monkeypatch, tmp_path)
