"""WebHDFS tool tests."""

from __future__ import annotations

import pytest

from tool_checks import (
    SECRET,
    assert_no_part,
    error_rule_case,
    failed_delete_case,
    items,
    leak_case,
    leaky_errors,
    steps,
    straddling,
    untried_codes,
    writes_nothing_case,
)
from tool_harness import FakeRequests, FakeResponse, isolate, load_script, run_json

hdfs = load_script("webhdfs")
HDFS_ENV = {"WEBHDFS_URL": "http://nn1:9870", "WEBHDFS_USER": "kit"}
BASE = "/webhdfs/v1"


def remote(status, exception, message="boom\n\tat java.stack"):
    return FakeResponse(status, {"RemoteException": {"exception": exception, "message": message}})


def hdfs_routes(**extra):
    routes = {
        f"{BASE}/?op=GETHOMEDIRECTORY": FakeResponse(200, {"Path": "/user/kit"}),
        f"{BASE}/user/kit?op=GETFILESTATUS": FakeResponse(
            200,
            {
                "FileStatus": {
                    "type": "DIRECTORY",
                    "owner": "kit",
                    "group": "hdfs",
                    "permission": "750",
                }
            },
        ),
        f"{BASE}/user/kit?op=LISTSTATUS": FakeResponse(
            200,
            {
                "FileStatuses": {
                    "FileStatus": [
                        {"pathSuffix": "in", "type": "DIRECTORY"},
                        {"pathSuffix": "a.csv", "type": "FILE"},
                    ]
                }
            },
        ),
        f"{BASE}/user/kit?op=GETCONTENTSUMMARY": FakeResponse(
            200, {"ContentSummary": {"directoryCount": 2, "fileCount": 1, "length": 9}}
        ),
        f"{BASE}/user/kit?op=CHECKACCESS": FakeResponse(200, None),
    }
    routes.update(extra)
    return routes


def test_webhdfs_ok_all(monkeypatch, tmp_path):
    isolate(monkeypatch, hdfs, tmp_path)
    driver = FakeRequests(hdfs_routes())
    code, data = run_json(hdfs, HDFS_ENV, driver, "--all")
    assert code == 0, data
    assert steps(data)["status"] == "/user/kit: directory kit:hdfs 750"
    perms = items(data, "permissions")
    assert perms["entries"] == ["a.csv", "in/"] and perms["access r--"] == "allowed"
    assert items(data, "info")["content_summary"] == "2 folders, 1 files, 9 bytes"
    assert driver.calls[0][2]["params"]["user.name"] == "kit"


def test_webhdfs_picks_the_active_namenode(monkeypatch, tmp_path):
    isolate(monkeypatch, hdfs, tmp_path)
    routes = hdfs_routes()
    standby = FakeRequests({f"{BASE}/?op=GETHOMEDIRECTORY": remote(403, "StandbyException")})

    class Both(FakeRequests):
        def Session(self):  # noqa: N802
            session = super().Session()
            original = session.request

            def request(method, url, **kw):
                if "nn1" in url:
                    return standby.Session().request(method, url, **kw)
                return original(method, url, **kw)

            session.request = request
            return session

    env = HDFS_ENV | {"WEBHDFS_URL": "http://nn1:9870,http://nn2:9870"}
    code, data = run_json(hdfs, env, Both(routes))
    assert code == 0, data
    assert any("standby" in w for w in data["warnings"])


def test_webhdfs_write_test_and_unreachable_datanode(monkeypatch, tmp_path):
    isolate(monkeypatch, hdfs, tmp_path)
    location = "http://dn1:9864/webhdfs/v1/user/kit/x?op=CREATE"
    routes = hdfs_routes(
        **{
            f"{BASE}/user/kit/.toft-kit-0.tmp?op=CREATE": FakeResponse(200, {"Location": location}),
        }
    )
    monkeypatch.setattr(hdfs.time, "time", lambda: 0)
    routes["/webhdfs/v1/user/kit/x"] = FakeResponse(201, None)
    routes[f"{BASE}/user/kit/.toft-kit-0.tmp?op=DELETE"] = FakeResponse(200, {"boolean": True})
    driver = FakeRequests(routes)
    code, data = run_json(hdfs, HDFS_ENV | {"WEBHDFS_WRITE_TEST": "1"}, driver)
    assert code == 0, data
    assert steps(data)["write test"] == "wrote and deleted /user/kit/.toft-kit-0.tmp"

    class DeadDataNode(FakeRequests):
        def Session(self):  # noqa: N802
            session = super().Session()
            session.put = lambda url, **kw: (_ for _ in ()).throw(ConnectionError("refused"))
            return session

    code, data = run_json(hdfs, HDFS_ENV | {"WEBHDFS_WRITE_TEST": "1"}, DeadDataNode(routes))
    assert (code, data["error"]["code"]) == (1, "DATANODE_UNREACHABLE")
    assert "dn1:9864" in data["error"]["message"]


@pytest.mark.parametrize(
    ("response", "code", "exit_code"),
    [
        (remote(404, "FileNotFoundException", "File does not exist: /nope"), "NO_PATH", 2),
        (
            remote(403, "AccessControlException", "Permission denied: user=kit\n\tat x"),
            "ACCESS_DENIED",
            3,
        ),
        (FakeResponse(401, None), "AUTH_FAILED", 3),
        (FakeResponse(404, None), "NOT_WEBHDFS", 2),
    ],
)
def test_webhdfs_errors(response, code, exit_code, monkeypatch, tmp_path):
    isolate(monkeypatch, hdfs, tmp_path)
    routes = hdfs_routes(**{f"{BASE}/user/kit?op=GETFILESTATUS": response})
    got, data = run_json(hdfs, HDFS_ENV, FakeRequests(routes))
    assert (got, data["error"]["code"]) == (exit_code, code)
    assert "\tat" not in data["error"]["message"]


def test_webhdfs_bad_settings(monkeypatch, tmp_path):
    isolate(monkeypatch, hdfs, tmp_path)
    got, data = run_json(hdfs, {"WEBHDFS_URL": "nn1:9870", "WEBHDFS_USER": "u"}, FakeRequests({}))
    assert (got, data["error"]["code"]) == (2, "BAD_SETTING")
    got, data = run_json(hdfs, {"WEBHDFS_URL": "http://nn1"}, FakeRequests({}))
    assert (got, data["error"]["code"]) == (2, "MISSING_SETTING")
    assert (
        hdfs.base_url("https://knox/gateway/default/webhdfs/v1/")
        == "https://knox/gateway/default/webhdfs/v1"
    )


def _write_routes(monkeypatch, delete):
    monkeypatch.setattr(hdfs.time, "time", lambda: 0)
    location = "http://dn1:9864/webhdfs/v1/user/kit/x?op=CREATE"
    routes = hdfs_routes()
    routes[f"{BASE}/user/kit/.toft-kit-0.tmp?op=CREATE"] = FakeResponse(200, {"Location": location})
    routes["/webhdfs/v1/user/kit/x"] = FakeResponse(201, None)
    routes[f"{BASE}/user/kit/.toft-kit-0.tmp?op=DELETE"] = delete
    return routes


@pytest.mark.parametrize(
    ("delete", "reason"),
    [
        (
            remote(403, "AccessControlException", "Permission denied: user=kit, access=WRITE"),
            "Permission denied",
        ),
        (FakeResponse(200, {"boolean": False}), "DELETE removed nothing"),
    ],
)
def test_webhdfs_a_failed_delete_names_the_file_left(delete, reason, monkeypatch, tmp_path):
    driver = FakeRequests(_write_routes(monkeypatch, delete))
    env = HDFS_ENV | {"WEBHDFS_WRITE_TEST": "1"}
    left = "/user/kit/.toft-kit-0.tmp"
    failed_delete_case(hdfs, env, driver, monkeypatch, tmp_path, reason, left=left)


def test_webhdfs_writes_nothing_by_default(monkeypatch, tmp_path):
    driver = FakeRequests(hdfs_routes())
    writes = ("PUT", "POST", "DELETE")
    writes_nothing_case(hdfs, HDFS_ENV, driver, monkeypatch, tmp_path, writes, "WEBHDFS_WRITE_TEST")


BASIC_ENV = HDFS_ENV | {"WEBHDFS_AUTH": "basic", "WEBHDFS_PASSWORD": SECRET}
RULE_CASES = [
    ("SSLError: [SSL: WRONG_VERSION_NUMBER] wrong version number", "TLS_FAILED", 2),
    ("ConnectionError: Max retries exceeded (NewConnectionError)", "CANNOT_CONNECT", 1),
]


def failing(error):
    return FakeRequests(hdfs_routes(), error=error)


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_webhdfs_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(hdfs, BASIC_ENV, failing, text, code, exit_code, monkeypatch, tmp_path)


def test_every_rule_code_is_tried():
    assert untried_codes(hdfs, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    leak_case(hdfs, BASIC_ENV, failing, text, monkeypatch, tmp_path)


def test_a_remote_error_is_scrubbed_before_it_is_cut(monkeypatch, tmp_path):
    denied = remote(403, "AccessControlException", straddling(200) + "\n\tat x")
    fake = FakeRequests({f"{BASE}/?op=GETHOMEDIRECTORY": denied})
    isolate(monkeypatch, hdfs, tmp_path)
    got, data = run_json(hdfs, BASIC_ENV, fake)
    assert got != 0
    assert_no_part(data)


def test_webhdfs_kerberos_without_gssapi_says_how_to_add_it(monkeypatch, tmp_path):
    def missing(name, script):
        raise hdfs.CheckError("DRIVER_MISSING", hdfs.EXIT_DRIVER, "x")

    isolate(monkeypatch, hdfs, tmp_path)
    monkeypatch.setattr(hdfs, "require_driver", missing)
    env = {"WEBHDFS_URL": "http://nn1:9870", "WEBHDFS_AUTH": "kerberos"}
    got, data = run_json(hdfs, env, FakeRequests({}))
    assert got == 4 and "uv run --with requests-gssapi webhdfs.py" in data["error"]["hint"]
