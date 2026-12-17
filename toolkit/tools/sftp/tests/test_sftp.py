"""SFTP tool tests."""

from __future__ import annotations

import stat as stat_module
import types
from contextlib import contextmanager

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

sftp = load_script("sftp")
SFTP_ENV = {
    "SFTP_HOST": "files.example",
    "SFTP_USER": "kit",
    "SFTP_PASSWORD": SECRET,
    "SFTP_HOST_KEY_POLICY": "accept-new",
}


class Key:
    def __init__(self, blob=b"server-key"):
        self.blob = blob

    def get_name(self):
        return "ssh-ed25519"

    def asbytes(self):
        return self.blob


class BadAuthenticationType(Exception):
    def __init__(self, allowed):
        super().__init__("Bad authentication type")
        self.allowed_types = allowed


def sftp_driver(
    allowed=("password", "publickey"), known=None, error=None, listing=None, remove_error=None
):
    calls = []

    class Transport:
        remote_version = "SSH-2.0-OpenSSH_9.6"
        remote_cipher = "aes256-gcm@openssh.com"
        remote_mac = "hmac-sha2-256"

        def __init__(self, sock):
            calls.append("transport")

        def start_client(self, timeout):
            pass

        def get_remote_server_key(self):
            return Key()

        def auth_none(self, user):
            raise BadAuthenticationType(list(allowed))

        def auth_password(self, user, password):
            if error:
                raise error
            calls.append(("password", user, password))

        def auth_publickey(self, user, pkey):
            calls.append(("publickey", user, pkey))
            return []

        def auth_interactive(self, user, handler):
            calls.append(("interactive", handler("", "", ["Password: "])))

        def close(self):
            calls.append("close")

    class HostKeys:
        def load(self, path):
            calls.append(("load", path))

        def lookup(self, name):
            calls.append(("lookup", name))
            return known

    attrs = types.SimpleNamespace(st_mode=stat_module.S_IFDIR | 0o755, st_uid=1, st_gid=1)

    class Sftp:
        def get_channel(self):
            return types.SimpleNamespace(settimeout=lambda t: None)

        def normalize(self, path):
            return "/home/kit" if path == "." else f"/home/kit/{path}"

        def listdir_attr(self, path):
            calls.append(("listdir", path))
            return (
                listing
                if listing is not None
                else [
                    types.SimpleNamespace(filename="in", st_mode=stat_module.S_IFDIR),
                    types.SimpleNamespace(filename="a.csv", st_mode=stat_module.S_IFREG),
                ]
            )

        def stat(self, path):
            return attrs

        @contextmanager
        def open(self, name, mode):
            calls.append(("open", name))
            yield types.SimpleNamespace(write=lambda data: None)

        def remove(self, name):
            calls.append(("remove", name))
            if remove_error:
                raise remove_error

        def close(self):
            pass

    return types.SimpleNamespace(
        __version__="3.4",
        Transport=Transport,
        HostKeys=HostKeys,
        BadAuthenticationType=BadAuthenticationType,
        SSHException=RuntimeError,
        PKey=types.SimpleNamespace(from_path=lambda path, passphrase: ("pkey", path, passphrase)),
        SFTPClient=types.SimpleNamespace(from_transport=lambda t: Sftp()),
        calls=calls,
    )


def test_sftp_ok_all_with_write_test(monkeypatch, tmp_path):
    isolate(monkeypatch, sftp, tmp_path)
    driver = sftp_driver()
    env = SFTP_ENV | {"SFTP_PATH": "upload", "SFTP_WRITE_TEST": "1"}
    code, data = run_json(sftp, env, driver, "--all")
    assert code == 0, data
    assert ("password", "kit", SECRET) in driver.calls and "close" in driver.calls
    assert steps(data)["list"] == "upload: 2 entries"
    assert steps(data)["write test"].startswith("wrote and deleted ")
    assert items(data, "permissions")["entries"] == ["a.csv", "in/"]
    assert any(
        c[0] == "remove" and c[1].startswith("upload/.toft-kit-")
        for c in driver.calls
        if isinstance(c, tuple)
    )
    assert any("not in known_hosts" in w for w in data["warnings"])
    assert items(data, "info")["home"] == "/home/kit"


def test_sftp_strict_unknown_key_fails(monkeypatch, tmp_path):
    isolate(monkeypatch, sftp, tmp_path)
    env = SFTP_ENV | {"SFTP_HOST_KEY_POLICY": "strict", "SFTP_KNOWN_HOSTS": str(tmp_path / "kh")}
    code, data = run_json(sftp, env, sftp_driver())
    assert (code, data["error"]["code"]) == (2, "UNKNOWN_HOST_KEY")


def test_sftp_known_hosts_match_and_change(monkeypatch, tmp_path):
    isolate(monkeypatch, sftp, tmp_path)
    kh = tmp_path / "kh"
    kh.write_text("x")
    env = SFTP_ENV | {
        "SFTP_HOST_KEY_POLICY": "strict",
        "SFTP_KNOWN_HOSTS": str(kh),
        "SFTP_PORT": "2222",
    }
    driver = sftp_driver(known={"ssh-ed25519": Key()})
    code, data = run_json(sftp, env, driver)
    assert code == 0 and "matches known_hosts" in steps(data)["host key"]
    assert ("lookup", "[files.example]:2222") in driver.calls
    code, data = run_json(sftp, env, sftp_driver(known={"ssh-ed25519": Key(b"other")}))
    assert (code, data["error"]["code"]) == (2, "HOST_KEY_CHANGED")


def test_sftp_fingerprint(monkeypatch, tmp_path):
    isolate(monkeypatch, sftp, tmp_path)
    good = sftp.fingerprint_of(Key())
    code, data = run_json(sftp, SFTP_ENV | {"SFTP_FINGERPRINT": good}, sftp_driver())
    assert code == 0 and "matches SFTP_FINGERPRINT" in steps(data)["host key"]
    code, data = run_json(sftp, SFTP_ENV | {"SFTP_FINGERPRINT": "SHA256:nope"}, sftp_driver())
    assert (code, data["error"]["code"]) == (2, "HOST_KEY_MISMATCH")


def test_sftp_key_file_and_interactive(monkeypatch, tmp_path):
    isolate(monkeypatch, sftp, tmp_path)
    key = tmp_path / "id"
    key.write_text("k")
    env = SFTP_ENV | {"SFTP_PASSWORD": "", "SFTP_KEY": str(key), "SFTP_KEY_PASSPHRASE": "pp"}
    driver = sftp_driver()
    code, data = run_json(sftp, env, driver)
    assert code == 0 and ("publickey", "kit", ("pkey", str(key), b"pp")) in driver.calls
    driver = sftp_driver(allowed=("keyboard-interactive",))
    code, data = run_json(sftp, SFTP_ENV, driver)
    assert code == 0 and ("interactive", [SECRET]) in driver.calls
    code, data = run_json(sftp, SFTP_ENV, sftp_driver(allowed=("publickey",)))
    assert (code, data["error"]["code"]) == (3, "AUTH_METHOD")


def test_sftp_needs_a_secret(monkeypatch, tmp_path):
    isolate(monkeypatch, sftp, tmp_path)
    code, data = run_json(sftp, {"SFTP_HOST": "h", "SFTP_USER": "u"}, sftp_driver())
    assert (code, data["error"]["code"]) == (2, "MISSING_SETTING")


def test_sftp_writes_nothing_by_default(monkeypatch, tmp_path):
    isolate(monkeypatch, sftp, tmp_path)
    driver = sftp_driver()
    code, data = run_json(sftp, SFTP_ENV, driver, "--all")
    assert code == 0, data
    assert [c for c in driver.calls if c[0] in ("open", "remove")] == []
    assert items(data, "permissions")["write_test"] == "skipped (set SFTP_WRITE_TEST=1)"


def test_sftp_a_failed_delete_names_the_file_left(monkeypatch, tmp_path):
    isolate(monkeypatch, sftp, tmp_path)
    driver = sftp_driver(remove_error=PermissionError("Permission denied"))
    code, data = run_json(sftp, SFTP_ENV | {"SFTP_WRITE_TEST": "1"}, driver)
    assert code == 0, data
    left = next(c[1] for c in driver.calls if c[0] == "remove")
    assert steps(data)["write test"] == f"wrote {left}, could not delete it"
    assert any(left in w and "remove the file by hand" in w for w in data["warnings"])


RULE_CASES = [
    ("SSHException: Error reading SSH protocol banner", "NOT_SSH", 2),
    ("PasswordRequiredException: private key file is encrypted", "KEY_PASSPHRASE", 2),
    ("ValueError: q must be exactly 160, 224, or 256 bits long", "BAD_KEY", 2),
    ("AuthenticationException: Authentication failed.", "AUTH_FAILED", 3),
    ("FileNotFoundError: [Errno 2] No such file", "NO_PATH", 2),
    ("PermissionError: [Errno 13] Permission denied", "ACCESS_DENIED", 3),
    ("SSHException: subsystem request failed", "NO_SFTP", 3),
]


@pytest.mark.parametrize(("text", "code", "exit_code"), RULE_CASES)
def test_sftp_rules(text, code, exit_code, monkeypatch, tmp_path):
    error_rule_case(
        sftp, SFTP_ENV, lambda e: sftp_driver(error=e), text, code, exit_code, monkeypatch, tmp_path
    )


def test_every_rule_code_is_tried():
    assert untried_codes(sftp, RULE_CASES) == []


@pytest.mark.parametrize("text", leaky_errors())
def test_a_secret_in_a_url_or_connection_string_is_scrubbed(text, monkeypatch, tmp_path):
    leak_case(sftp, SFTP_ENV, lambda e: sftp_driver(error=e), text, monkeypatch, tmp_path)
