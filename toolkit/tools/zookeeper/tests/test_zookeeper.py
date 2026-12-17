"""ZooKeeper tool tests."""

from __future__ import annotations

import pytest

from tool_checks import (
    NS,
    SECRET,
    assert_warned,
    error_rule_case,
    expect,
    items,
    leak_case,
    leaky_errors,
    run,
    steps,
    untried_codes,
)
from tool_harness import load_script

zookeeper = load_script("zookeeper")
ZK_ENV = {"ZK_HOSTS": "zk1,zk2:2182", "ZK_PATH": "/app"}


def zk_driver(get_error=None, start_error=None, delete_error=None):
    calls = []

    class KazooClient:
        client_id = (0x1234, b"pw")

        def __init__(self, **kwargs):
            calls.append(("client", kwargs))

        def start(self, timeout):
            if start_error:
                raise start_error

        def get(self, path):
            if get_error:
                raise get_error
            return b"data", NS(version=3)

        def get_children(self, path):
            return ["b", "a"]

        def create(self, path, value, ephemeral, sequence):
            calls.append(("create", path, ephemeral))
            return path + "0000000001"

        def delete(self, path):
            calls.append(("delete", path))
            if delete_error:
                raise delete_error

        def server_version(self):
            return (3, 9, 2)

        def command(self, word):
            return "Zookeeper version: 3.9.2\nMode: leader\n"

        def get_acls(self, path):
            acl = NS(perms=31, id=NS(scheme="digest", id="app:HASHEDPW"))
            return [acl, NS(perms=1, id=NS(scheme="world", id="anyone"))], None

        def stop(self):
            calls.append("stop")

        def close(self):
            pass

    return NS(__version__="2.10", KazooClient=KazooClient, calls=calls)


def test_zookeeper_read_write_info_and_acl(monkeypatch, tmp_path):
    driver = zk_driver()
    env = ZK_ENV | {
        "ZK_USER": "app",
        "ZK_PASSWORD": SECRET,
        "ZK_WRITE_TEST": "1",
        "ZK_CHROOT": "/kafka",
    }
    got, data = run(zookeeper, env, driver, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    s = steps(data)
    assert s["read"] == "/app: 4 bytes, 2 children, version 3"
    assert "/app/toft-kit-0000000001" in s["write test"]
    info = items(data, "info")
    assert info["server_version"] == "3.9.2" and info["mode"] == "leader"
    assert info["children"] == ["a", "b"]
    assert items(data, "permissions")["acl"] == [
        "digest:app READ,WRITE,CREATE,DELETE,ADMIN",
        "world:anyone READ",
    ]
    kwargs = driver.calls[0][1]
    assert kwargs["hosts"] == "zk1:2181,zk2:2182/kafka"
    assert kwargs["auth_data"] == [("digest", f"app:{SECRET}")]


@pytest.mark.parametrize(
    ("kwargs", "code", "exit_code"),
    [
        ({"get_error": RuntimeError("NoAuthError")}, "ACCESS_DENIED", 3),
        ({"get_error": RuntimeError("NoNodeError")}, "NO_NODE", 2),
        ({"start_error": RuntimeError("AuthFailedError")}, "AUTH_FAILED", 3),
        (
            {"start_error": RuntimeError("KazooTimeoutError: Connection time-out")},
            "CANNOT_CONNECT",
            1,
        ),
    ],
)
def test_zookeeper_errors(kwargs, code, exit_code, monkeypatch, tmp_path):
    got, data = run(zookeeper, ZK_ENV, zk_driver(**kwargs), monkeypatch, tmp_path)
    expect(got, data, code, exit_code)


@pytest.mark.parametrize("env", [{"ZK_PATH": "app"}, {"ZK_USER": "app"}, {"ZK_SASL": "digest-md5"}])
def test_zookeeper_settings(env, monkeypatch, tmp_path):
    got, data = run(zookeeper, ZK_ENV | env, zk_driver(), monkeypatch, tmp_path)
    assert got == 2, data


DIGEST_ENV = ZK_ENV | {"ZK_USER": "app", "ZK_PASSWORD": SECRET}


def test_zookeeper_writes_nothing_by_default(monkeypatch, tmp_path):
    driver = zk_driver()
    got, data = run(zookeeper, ZK_ENV, driver, monkeypatch, tmp_path, "--all")
    assert got == 0, data
    assert not [c for c in driver.calls if c[0] in ("create", "delete")]


def test_zookeeper_a_failed_delete_names_the_znode_left(monkeypatch, tmp_path):
    driver = zk_driver(delete_error=RuntimeError("NoAuthError"))
    got, data = run(zookeeper, ZK_ENV | {"ZK_WRITE_TEST": "1"}, driver, monkeypatch, tmp_path)
    assert got == 0, data
    znode = "/app/toft-kit-0000000001"
    assert steps(data)["write test"] == f"created ephemeral znode {znode}; could not delete it"
    assert_warned(data, znode, "NoAuthError", "It goes when the session ends.")


def failing(error):
    return zk_driver(start_error=error)


RULE_CASES = [
    ("AuthFailedError", "AUTH_FAILED", 3),
    ("NoAuthError", "ACCESS_DENIED", 3),
    ("NoNodeError", "NO_NODE", 2),
    ("SSLError: [SSL: WRONG_VERSION_NUMBER] wrong version number", "TLS_MISMATCH", 2),
    ("KazooTimeoutError: Connection time-out", "CANNOT_CONNECT", 1),
]


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_zookeeper_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(zookeeper, DIGEST_ENV, failing, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(zookeeper, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    leak_case(zookeeper, DIGEST_ENV, failing, text, monkeypatch, tmp_path)
