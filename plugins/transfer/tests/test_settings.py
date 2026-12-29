"""What a profile on sftp must say, refused while planning: its settings, its secret, and every
profile that is no SFTP server's."""

from __future__ import annotations

import pytest

import toft_transfer
from toft.core.config import ConnectorConfig, ModuleConfig
from toft.dispatch import ModuleSpec, connector_schema_handler
from toft.testing import (
    MemorySecrets,
    add_profile,
    failed,
    inline_session,
    ok,
    older_settings,
    plan_of,
)
from toft.vault.configs import VaultConfig
from toft_transfer.configs import SftpConfig
from toft_transfer.settings import KEYS

from .conftest import SECRET, SETTINGS, add_sftp
from .fakes import KEY


@pytest.mark.parametrize(
    ("settings", "says"),
    [
        ({"host": None}, "`host`"),
        ({"host": " "}, "`host`"),
        ({"host": "sftp://sftp.test"}, "`host`"),
        ({"host": "ann@sftp.test"}, "`host`"),
        ({"host": "sftp.test/out"}, "`host`"),
        ({"user": None}, "`user`"),
        ({"port": "ssh"}, "`port`"),
        ({"port": 0}, "`port`"),
        ({"hots": "x"}, "Did you mean `host`?"),
        ({"fingerprint": "MD5:aa:bb"}, "`fingerprint`"),
        ({"fingerprint": "SHA256:short"}, "`fingerprint`"),
        ({"base_dir": "C:/out"}, "`base_dir`"),
        ({"base_dir": 7}, "`base_dir`"),
    ],
)
def test_settings_that_make_no_connection_are_refused_before_one(s, server, settings, says):
    add_sftp(s, "bad")
    older_settings(s, "bad", {**SETTINGS, **settings})
    error = failed(s.dispatch("transfer.list", profile="bad"), "SETTINGS_INVALID")
    assert says in error.message and "toft vault edit bad --settings" in error.hint
    given = [str(v) for v in settings.values() if v not in (None, " ", 0, 7)]
    assert all(v not in error.message for v in given)
    assert server.seen == []


def test_a_fingerprint_is_taken_as_ssh_keygen_and_others_write_it(s, server):
    for text in (KEY.fingerprint, KEY.fingerprint + "=", f"  {KEY.fingerprint} "):
        add_sftp(s, "p", fingerprint=text)
        ok(s.dispatch("vault.test", name="p"))
        ok(s.dispatch("vault.archive", name="p"))


def test_a_profile_with_no_secret_is_refused_while_planning(s, server):
    add_sftp(s, "bare", secret=None)
    error = failed(s.dispatch("transfer.list", profile="bare"), "NO_SECRET")
    assert "toft vault edit bare --secret -" in error.hint and server.seen == []


def test_only_the_probe_reaches_a_server_whose_key_is_not_known(s, server, out):
    """Reading from it needs the key first: refused while planning, before a runtime starts."""
    add_sftp(s, "new", fingerprint=None)
    calls = {
        "transfer.list": {},
        "transfer.download": {"name": "a.csv", "to_scope": out},
        "transfer.fetch_all": {"name": "a.csv"},
    }
    for operation, more in calls.items():
        error = failed(s.dispatch(operation, profile="new", **more), "HOST_KEY_UNKNOWN")
        assert "toft vault test new" in error.hint
    assert server.seen == []


def test_an_http_profile_is_sent_to_httpapi_before_anything_runs(s, server, out):
    base = {"base_url": "https://x.test", "login": "bearer"}
    add_profile(s, "crm", "http", secret=SECRET, settings=base)
    for operation, more in {
        "transfer.probe": {},
        "transfer.list": {},
        "transfer.download": {"name": "a.csv", "to_scope": out},
        "transfer.fetch_all": {"name": "a.csv"},
    }.items():
        for dry in ({}, {"dry_run": True})[: 1 + (operation == "transfer.download")]:
            res = s.dispatch(operation, profile="crm", **more, **dry)
            assert "toft httpapi download crm" in failed(res, "NOT_AN_SFTP_PROFILE").hint
    assert server.seen == []


def test_a_local_profile_is_refused_with_storage_copy_in(server):
    """A `local` profile can't be added to toft as it is; one exists when a plugin that
    provided `local` was there as it was added. Refused while the plugin is there, and after
    it is gone."""
    disk = ModuleSpec(
        "disk",
        ModuleConfig,
        (connector_schema_handler("disk"),),
        connector_configs={"local": ConnectorConfig},
    )
    secrets = MemorySecrets()
    kept = VaultConfig(secret_store=secrets)
    calls = {
        "transfer.probe": {},
        "transfer.list": {},
        "transfer.download": {"name": "a", "to_scope": "x"},
        "transfer.fetch_all": {"name": "a.csv"},
    }
    with inline_session("t", modules=(toft_transfer.MODULE, disk), vault=kept) as s:
        ok(s.dispatch("storage.create", scope="x"))
        add_profile(s, "drop", "local", settings={"root": "/data"})
        for operation, more in calls.items():
            error = failed(s.dispatch(operation, profile="drop", **more), "PLATFORM_REMOVED")
            assert "toft storage copy-in" in error.hint
    with inline_session("t", modules=(toft_transfer.MODULE,), vault=kept) as s:
        for operation, more in calls.items():
            for dry in ({}, {"dry_run": True})[: 1 + (operation == "transfer.download")]:
                error = failed(
                    s.dispatch(operation, profile="drop", **more, **dry), "PLATFORM_REMOVED"
                )
                assert "toft storage copy-in" in error.hint
        failed(s.dispatch("vault.add", name="new", platform="local"), "PLATFORM_REMOVED")
    assert server.seen == []


def test_any_other_profile_is_no_sftp_server(server):
    mail = ModuleSpec(
        "post",
        ModuleConfig,
        (connector_schema_handler("post"),),
        connector_configs={"imap": ConnectorConfig},
    )
    with inline_session(modules=(toft_transfer.MODULE, mail)) as s:
        add_profile(s, "in", "imap", secret=SECRET)
        error = failed(s.dispatch("transfer.list", profile="in"), "NOT_AN_SFTP_PROFILE")
        assert "'imap'" in error.message and "httpapi" not in error.hint


def test_the_connector_s_fields_are_listed_and_tested_in_main(s, server):
    report = ok(s.dispatch("transfer.connector_schema", platform="sftp")).report
    assert [f["name"] for f in report["fields"]] == ["timeout_s"]
    res = s.dispatch(
        "vault.add", name="x", platform="sftp", settings=SETTINGS, connector={"timout_s": 5}
    )
    error = failed(res, "INVALID_CONFIG")
    assert "timeout_s" in error.hint
    for bad in (0, -1, 4000, float("nan")):
        res = s.dispatch("vault.add", name="x", platform="sftp", connector={"timeout_s": bad})
        failed(res, "INVALID_CONFIG")
    add_sftp(s, "slow", connector={"timeout_s": 90})
    plan_of(s, "transfer.list", profile="slow")
    assert server.seen == []


def test_the_console_s_form_asks_for_every_setting_a_profile_takes():
    form = SftpConfig.profile_form()
    asked = [one.name for one in (*form.settings, *form.more)]
    assert sorted(asked) == sorted(KEYS)
    assert all(one.help for one in (*form.settings, *form.more))
