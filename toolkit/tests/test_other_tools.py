"""The tools besides the databases in this checkout: `kit list` finds each one under its tag,
and every tool that talks HTTP(S) goes through HTTPS_PROXY unless NO_PROXY names its host.

The proxy runs use no network: every TCP connection is refused, so the report says which
address the tool tried to reach first."""

from __future__ import annotations

import json

import pytest

from toft_kit.cli import main
from tool_harness import TOOLKIT_DIR, load_script, run_json

OTHER_TOOLS = {
    "files": {"sftp", "ftp", "smb", "s3", "azureblob", "gcs", "webhdfs"},
    "mail": {"smtp", "imap", "exchange"},
    "directory": {"ldap"},
    "api": {"httpapi", "grpc"},
    "messaging": {"kafka", "rabbitmq", "activemq", "mqtt", "nats", "pulsar"},
    "cache": {"redis", "memcached"},
    "coordination": {"zookeeper"},
    "compute": {"spark", "sparkconnect", "flink"},
}
HOST = "svc.example"
PROXY = "proxy.example:3128"
# Just enough settings for each HTTP tool to reach its network step at HOST.
HTTP_TOOLS = {
    "s3": {"S3_BUCKET": "data", "S3_ENDPOINT": f"https://{HOST}"},
    "azureblob": {"AZBLOB_ACCOUNT_URL": f"https://{HOST}", "AZBLOB_SAS": "sv=1&sig=x"},
    "gcs": {"GCS_PROJECT": "p", "GCS_ENDPOINT": f"https://{HOST}"},
    "webhdfs": {"WEBHDFS_URL": f"https://{HOST}:9871", "WEBHDFS_USER": "kit"},
    "exchange": {
        "EXCHANGE_MAILBOX": "kit@example.com",
        "EXCHANGE_USER": "EXAMPLE\\kit",
        "EXCHANGE_PASSWORD": "pw",
        "EXCHANGE_SERVER": HOST,
    },
    "httpapi": {"API_URL": f"https://{HOST}/health"},
    "spark": {"SPARK_URL": f"https://{HOST}:8080"},
    "flink": {"FLINK_URL": f"https://{HOST}:8081"},
}


@pytest.mark.parametrize("tag", sorted(OTHER_TOOLS))
def test_kit_list_finds_each_tool_under_its_tag(tag, capsys, monkeypatch):
    monkeypatch.chdir(TOOLKIT_DIR)
    assert main(["--json", "list", "--tag", tag]) == 0
    kits = json.loads(capsys.readouterr().out)["kits"]
    assert {kit["name"] for kit in kits if kit["kind"] == "tool"} == OTHER_TOOLS[tag]


def _refused(monkeypatch, module) -> list[tuple[str, int]]:
    """Refuse every TCP connection of ``module``; return the addresses it tried."""
    tried: list[tuple[str, int]] = []

    def connect(address, timeout=None):
        tried.append(address)
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(module.socket, "create_connection", connect)
    return tried


def _proxy_environment(monkeypatch, **values: str) -> None:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize("tool", sorted(HTTP_TOOLS))
def test_an_http_tool_goes_through_https_proxy(tool, monkeypatch, tmp_path):
    module = load_script(tool)
    monkeypatch.setattr(module, "DEFAULT_ENV", tmp_path / "none")
    _proxy_environment(monkeypatch, HTTPS_PROXY=f"http://{PROXY}")
    tried = _refused(monkeypatch, module)
    got, data = run_json(module, HTTP_TOOLS[tool], object())
    assert (got, data["error"]["code"]) == (1, "PROXY_UNREACHABLE"), data
    assert tried == [("proxy.example", 3128)]


@pytest.mark.parametrize("tool", sorted(HTTP_TOOLS))
def test_an_http_tool_goes_direct_for_a_host_in_no_proxy(tool, monkeypatch, tmp_path):
    module = load_script(tool)
    monkeypatch.setattr(module, "DEFAULT_ENV", tmp_path / "none")
    _proxy_environment(monkeypatch, HTTPS_PROXY=f"http://{PROXY}", NO_PROXY=HOST)
    tried = _refused(monkeypatch, module)
    got, data = run_json(module, HTTP_TOOLS[tool], object())
    assert (got, data["error"]["code"]) == (1, "TCP_FAILED"), data
    assert {host for host, _ in tried} == {HOST}
