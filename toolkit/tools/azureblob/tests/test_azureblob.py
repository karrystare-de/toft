"""Azure Blob tool tests."""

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

azb = load_script("azureblob")
AZ_URL = "https://acct.blob.core.windows.net"
KEY_ENV = {"AZBLOB_ACCOUNT_URL": AZ_URL, "AZBLOB_KEY": SECRET, "AZBLOB_CONTAINER": "data"}


def azb_driver(error=None, delete_error=None):
    calls = []

    class Container:
        def get_container_properties(self):
            if error:
                raise error
            return types.SimpleNamespace(
                public_access=None, lease=types.SimpleNamespace(state="available")
            )

        def walk_blobs(self, name_starts_with, delimiter):
            calls.append(("walk", name_starts_with))
            return [types.SimpleNamespace(name="in/"), types.SimpleNamespace(name="a.csv")]

    class Blob:
        def __init__(self, container, name):
            self.name = name

        def upload_blob(self, data, overwrite):
            calls.append(("upload", self.name))

        def delete_blob(self):
            calls.append(("delete", self.name))
            if delete_error:
                raise delete_error

    class Service:
        def __init__(self, url, credential=None, **kw):
            calls.append(("service", url, credential))

        @classmethod
        def from_connection_string(cls, conn, **kw):
            calls.append(("conn", conn))
            return cls("conn")

        def get_container_client(self, name):
            return Container()

        def get_blob_client(self, container, name):
            return Blob(container, name)

        def list_containers(self, results_per_page):
            if error:
                raise error
            return [types.SimpleNamespace(name="data")]

        def get_account_information(self):
            return {"account_kind": "StorageV2", "sku_name": "Standard_LRS", "is_hns_enabled": True}

        def close(self):
            calls.append(("close",))

    identity = types.SimpleNamespace(
        ClientSecretCredential=lambda t, c, s: ("sp", t, c),
        DefaultAzureCredential=lambda **kw: ("default",),
    )
    return types.SimpleNamespace(
        __version__="12.19", BlobServiceClient=Service, identity=lambda: identity, calls=calls
    )


def test_azureblob_key_container_ok_all(monkeypatch, tmp_path):
    isolate(monkeypatch, azb, tmp_path)
    driver = azb_driver()
    env = {
        "AZBLOB_ACCOUNT_URL": AZ_URL,
        "AZBLOB_KEY": SECRET,
        "AZBLOB_CONTAINER": "data",
        "AZBLOB_PREFIX": "in/",
        "AZBLOB_WRITE_TEST": "1",
    }
    code, data = run_json(azb, env, driver, "--all")
    assert code == 0, data
    assert driver.calls[0] == ("service", AZ_URL, {"account_name": "acct", "account_key": SECRET})
    assert ("walk", "in/") in driver.calls
    assert items(data, "info")["account_info"] == "StorageV2 Standard_LRS (Data Lake Gen2)"
    assert items(data, "permissions")["entries"] == ["in/", "a.csv"]
    assert any(c[0] == "delete" for c in driver.calls)


def test_azureblob_connection_string_and_sas(monkeypatch, tmp_path):
    isolate(monkeypatch, azb, tmp_path)
    driver = azb_driver()
    conn = (
        f"DefaultEndpointsProtocol=https;AccountName=acct;AccountKey={SECRET};"
        "EndpointSuffix=core.windows.net"
    )
    code, data = run_json(azb, {"AZBLOB_CONNECTION_STRING": conn}, driver, "--perms")
    assert code == 0 and driver.calls[0] == ("conn", conn)
    assert steps(data)["settings"] == f"connection-string @ {AZ_URL}"
    assert items(data, "permissions")["visible_containers"] == ["data"]
    driver = azb_driver()
    code, _ = run_json(azb, {"AZBLOB_ACCOUNT_URL": AZ_URL, "AZBLOB_SAS": "?sv=1&sig=x"}, driver)
    assert code == 0 and driver.calls[0][2] == "sv=1&sig=x"


def test_azureblob_entra(monkeypatch, tmp_path):
    isolate(monkeypatch, azb, tmp_path)
    driver = azb_driver()
    env = {
        "AZBLOB_ACCOUNT_URL": AZ_URL,
        "AZBLOB_TENANT_ID": "t",
        "AZBLOB_CLIENT_ID": "c",
        "AZBLOB_CLIENT_SECRET": SECRET,
    }
    code, _ = run_json(azb, env, driver)
    assert code == 0 and driver.calls[0][2] == ("sp", "t", "c")


@pytest.mark.parametrize(
    ("env", "code"),
    [
        ({"AZBLOB_ACCOUNT_URL": "acct.blob.core.windows.net"}, "BAD_SETTING"),
        ({"AZBLOB_ACCOUNT_URL": AZ_URL + "?sv=1"}, "BAD_SETTING"),
        ({"AZBLOB_ACCOUNT_URL": AZ_URL, "AZBLOB_WRITE_TEST": "1"}, "MISSING_SETTING"),
        ({"AZBLOB_CONNECTION_STRING": "junk"}, "BAD_SETTING"),
    ],
)
def test_azureblob_bad_settings(env, code, monkeypatch, tmp_path):
    isolate(monkeypatch, azb, tmp_path)
    got, data = run_json(azb, env, azb_driver())
    assert (got, data["error"]["code"]) == (2, code)


def test_azureblob_writes_nothing_by_default(monkeypatch, tmp_path):
    isolate(monkeypatch, azb, tmp_path)
    driver = azb_driver()
    code, data = run_json(azb, KEY_ENV, driver, "--all")
    assert code == 0, data
    assert [c for c in driver.calls if c[0] in ("upload", "delete")] == []
    assert items(data, "permissions")["write_test"] == "skipped (set AZBLOB_WRITE_TEST=1)"


def test_azureblob_a_failed_delete_names_the_blob_left(monkeypatch, tmp_path):
    isolate(monkeypatch, azb, tmp_path)
    driver = azb_driver(delete_error=RuntimeError("ErrorCode:AuthorizationPermissionMismatch"))
    code, data = run_json(azb, KEY_ENV | {"AZBLOB_WRITE_TEST": "1"}, driver)
    assert code == 0, data
    left = next(c[1] for c in driver.calls if c[0] == "delete")
    assert steps(data)["write test"] == f"wrote {left}, could not delete it"
    assert any(left in w for w in data["warnings"])


RULE_CASES = [
    ("ClientAuthenticationError: AADSTS7000215: Invalid client secret", "ENTRA_LOGIN_FAILED", 3),
    ("Server failed to authenticate the request. ErrorCode:AuthenticationFailed", "AUTH_FAILED", 3),
    ("ErrorCode:AuthorizationPermissionMismatch", "ACCESS_DENIED", 3),
    ("ErrorCode:ContainerNotFound", "NO_CONTAINER", 2),
    ("ErrorCode:AccountIsDisabled", "NO_ACCOUNT", 2),
    ("ValueError: Connection string is either blank or malformed.", "BAD_CONNECTION_STRING", 2),
    (
        "ServiceRequestError: Failed to establish a new connection: [Errno 111]",
        "CANNOT_CONNECT",
        1,
    ),
]


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_azureblob_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(azb, KEY_ENV, azb_driver, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(azb, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    leak_case(azb, KEY_ENV, azb_driver, text, monkeypatch, tmp_path)


def test_an_account_key_inside_the_connection_string_is_scrubbed(monkeypatch, tmp_path):
    conn = f"AccountName=acct;AccountKey={SECRET};EndpointSuffix=core.windows.net"
    error = f"ValueError: bad connection string {conn}"
    leak_case(azb, {"AZBLOB_CONNECTION_STRING": conn}, azb_driver, error, monkeypatch, tmp_path)
