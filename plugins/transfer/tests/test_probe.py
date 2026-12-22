"""transfer.probe, what `toft vault test NAME` reaches for a profile on sftp: the server's key
is compared first, and nothing of the owner's is sent before it is known."""

from __future__ import annotations

import pytest

from toft.core.errors import ErrorCategory
from toft.testing import failed, ok, plan_of, refused_imports
from toft_transfer.engines import open_ssh as OPEN_SSH
from toft_transfer.server import Trouble

from .conftest import SECRET, add_sftp
from .fakes import KEY, OTHER_KEY


def test_vault_test_reaches_the_probe(s, server, bank):
    for res in (s.dispatch("vault.test", name=bank), s.dispatch("transfer.probe", profile=bank)):
        report = ok(res).report
        shown = ("platform", "ok", "server", "login", "host_key", "folder")
        assert {k: report[k] for k in shown} == {
            "platform": "sftp", "ok": True, "server": "sftp.test:22", "login": "password",
            "host_key": f"ssh-ed25519 {KEY.fingerprint}", "folder": "/home/ann",
        }  # fmt: skip
        assert SECRET not in str(res)
    assert [c.text for c in server.credentials] == [SECRET, SECRET]
    assert server.steps("login") == ["ann", "ann"] and server.open_connections == 0


def test_a_runtime_without_the_driver_says_how_to_get_it(s, bank, monkeypatch):
    monkeypatch.setattr("toft_transfer.engines.open_ssh", OPEN_SSH)
    with refused_imports(["paramiko"]):
        error = failed(s.dispatch("vault.test", name=bank), "DRIVER_MISSING")
    assert "paramiko is not installed" in error.message
    assert "transfer[sftp]" in error.hint and "toft runtimes download" in error.hint


def test_the_probe_is_a_job_of_the_profile_s_feature(s, bank):
    assert plan_of(s, "transfer.probe", profile=bank).features == ("transfer", "transfer[sftp]")


def test_a_key_never_seen_is_shown_and_nothing_is_sent_to_it(s, server):
    add_sftp(s, "new", fingerprint=None)
    error = failed(s.dispatch("vault.test", name="new"), "HOST_KEY_UNKNOWN")
    assert error.category is ErrorCategory.PERMISSION
    assert "ssh-ed25519" in error.message and KEY.fingerprint in error.message
    assert f"toft vault edit new --settings fingerprint={KEY.fingerprint}" in error.hint
    assert "administrator" in error.hint
    assert server.credentials == [] and server.steps("login") == []
    assert server.open_connections == 0
    # it is never added by itself: the next call is refused the same way
    failed(s.dispatch("vault.test", name="new"), "HOST_KEY_UNKNOWN")
    ok(s.dispatch("vault.edit", name="new", settings={"fingerprint": KEY.fingerprint}))
    ok(s.dispatch("vault.test", name="new"))


@pytest.mark.parametrize("given", ["SHA256:short", "MD5:aa:bb", " ", 7])
def test_a_fingerprint_that_is_none_is_answered_with_the_server_s_key(s, server, given):
    """Every other call refuses it, and its hint leads here."""
    add_sftp(s, "typo", fingerprint=given)
    error = failed(s.dispatch("transfer.list", profile="typo"), "SETTINGS_INVALID")
    assert "`fingerprint`" in error.message and "toft vault test typo" in error.hint
    assert server.seen == []
    error = failed(s.dispatch("vault.test", name="typo"), "HOST_KEY_UNKNOWN")
    assert KEY.fingerprint in error.message and "SHA256:short" not in error.message
    assert f"toft vault edit typo --settings fingerprint={KEY.fingerprint}" in error.hint
    assert server.credentials == [] and server.steps("login") == []
    assert server.open_connections == 0


def test_a_key_that_changed_is_refused_before_the_login(s, server, bank):
    server.host_key = OTHER_KEY
    for operation, more in (("probe", {}), ("list", {}), ("download", {"name": "a"})):
        if operation == "download":
            ok(s.dispatch("storage.create", scope="x"))
            more = {**more, "to_scope": "x"}
        error = failed(
            s.dispatch(f"transfer.{operation}", profile=bank, **more), "HOST_KEY_CHANGED"
        )
        assert OTHER_KEY.fingerprint in error.message and KEY.fingerprint in error.message
        assert "administrator" in error.hint and error.category is ErrorCategory.PERMISSION
    assert server.credentials == [] and server.steps("login") == []


@pytest.mark.parametrize(
    ("step", "trouble", "code", "says"),
    [
        ("connect", Trouble.UNREACHABLE, "SFTP_UNREACHABLE", "host"),
        ("connect", Trouble.TIMEOUT, "SFTP_TIMEOUT", "timeout_s"),
        ("connect", Trouble.BROKEN, "SFTP_BROKEN", "port"),
        ("connect", Trouble.INCOMPATIBLE, "SSH_INCOMPATIBLE", "server"),
        ("login", Trouble.LOGIN, "LOGIN_FAILED", "toft vault edit bank --secret -"),
        ("login", Trouble.LOGIN_KIND, "LOGIN_WAY_REFUSED", "private key"),
        ("login", Trouble.SECOND_STEP, "LOGIN_NEEDS_MORE", "second"),
        ("sftp", Trouble.NO_SFTP, "SFTP_NOT_OFFERED", "SFTP"),
        ("folder", Trouble.MISSING, "REMOTE_NOT_FOUND", "base_dir"),
        ("folder", Trouble.TOO_LONG, "SFTP_TIMEOUT", "max_list_s"),
        ("folder", Trouble.DENIED, "REMOTE_DENIED", "ann"),
    ],
)
def test_what_a_server_refuses_is_told_with_how_to_fix_it(
    s, server, bank, step, trouble, code, says
):
    server.fails[step] = trouble
    error = failed(s.dispatch("vault.test", name=bank), code)
    assert says in error.hint + error.message and "bank" in error.message
    assert SECRET not in str(error) + error.hint
    assert server.open_connections == 0  # whatever failed, the connection is closed
