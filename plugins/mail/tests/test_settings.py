"""A profile's settings and connector values, refused while a call is planned and never shown, and
`mail.connector_schema`; and what importing the plugin loads."""

from __future__ import annotations

import subprocess
import sys

import pytest

from toft.testing import add_profile, failed, ok, older_settings, plan_of, refused_imports
from toft_mail.configs import EwsConfig, OwaConfig
from toft_mail.settings import EWS_KEYS, OWA_KEYS

from .conftest import OWA, SECRET, add_owa
from .graph_server import TOKEN, GraphServer
from .world import MAILBOX

EWS = {"mailbox": MAILBOX, "server": "exchange.test", "user": "CORP\\ann"}


@pytest.mark.parametrize(
    ("settings", "names"),
    [
        ({"mailbox": None}, "`mailbox`"), ({"mailbox": "ann"}, "`mailbox`"),
        ({"mailbox": "a@b/../c"}, "`mailbox`"), ({"mailbox": "a b@example.com"}, "`mailbox`"),
        ({"tenant_id": None}, "`tenant_id`"), ({"tenant_id": "a/b"}, "`tenant_id`"),
        ({"tenant_id": "common"}, "`tenant_id`"), ({"tenant_id": "a..b"}, "`tenant_id`"),
        ({"client_id": None}, "`client_id`"), ({"client_id": "a&b=c"}, "`client_id`"),
        ({"login": "ntlm"}, "`login`"), ({"login": 7}, "`login`"),
        ({"login_url": "http://login.example.com"}, "`login_url`"),
        ({"graph_url": "http://graph.example.com/v1.0"}, "`graph_url`"),
        ({"graph_url": "graph.example.com"}, "`graph_url`"),
        ({"graph_url": "https://graph.example.com/v1.0?x=1"}, "`graph_url`"),
        ({"server": "exchange.test"}, "`server`"), ({"tennant_id": "x"}, "`tennant_id`"),
    ],
)  # fmt: skip
def test_settings_that_open_no_mailbox_are_refused_before_a_job_starts(s, server, settings, names):
    add_owa(s, "x")
    older_settings(s, "x", {**OWA, **settings})
    error = failed(s.dispatch("vault.test", name="x"), "SETTINGS_INVALID")
    assert names in error.message and "toft vault edit x --settings" in error.hint
    value = next(iter(settings.values()))
    assert value is None or f"`{value}`" not in error.message, "a setting's value is not told"
    assert server.sent == []


def test_another_of_microsoft_s_clouds_is_two_settings(s, server: GraphServer):
    add_owa(s, "gov", login_url="https://login.microsoftonline.us/",
            graph_url="https://graph.microsoft.us/v1.0")  # fmt: skip
    from toft.testing import http_answer

    server.on(f"/{OWA['tenant_id']}/oauth2/v2.0/token", http_answer({"access_token": TOKEN}))
    server.on(server.path("mailFolders", "inbox"), http_answer({"id": "A", "displayName": "In"}))
    ok(s.dispatch("mail.probe", profile="gov"))
    assert server.hosts == {"https://login.microsoftonline.us", "https://graph.microsoft.us"}
    assert server.form()["scope"] == "https://graph.microsoft.us/.default"


@pytest.mark.parametrize(
    ("settings", "names"),
    [
        ({"server": None}, "`server`"), ({"server": "https://exchange.test"}, "`server`"),
        ({"server": "exchange.test/EWS"}, "`server`"), ({"server": "h:0"}, "`server`"),
        ({"server": "h:99999"}, "`server`"), ({"user": None}, "`user`"),
        ({"mailbox": "ann"}, "`mailbox`"), ({"tenant_id": "x"}, "`tenant_id`"),
    ],
)  # fmt: skip
def test_the_settings_of_a_server_of_your_own(s, server, settings, names):
    add_profile(s, "x", "ews", secret=SECRET)
    older_settings(s, "x", {**EWS, **settings})
    error = failed(s.dispatch("vault.test", name="x"), "SETTINGS_INVALID")
    assert names in error.message and "toft vault edit x --settings" in error.hint


@pytest.mark.parametrize("host", ["outlook.office365.com", "OUTLOOK.office.com", "outlook.com"])
def test_exchange_online_is_no_server_of_your_own(s, server, host):
    add_profile(s, "x", "ews", secret=SECRET, settings={**EWS, "server": host})
    error = failed(s.dispatch("vault.test", name="x"), "SETTINGS_INVALID")
    assert "--platform owa" in error.hint and "tenant_id=" in error.hint
    assert "toft vault archive x" in error.hint


def test_a_server_of_your_own_needs_a_password_and_its_driver(s, server):
    add_profile(s, "x", "ews", settings=EWS)
    assert "password" in failed(s.dispatch("mail.probe", profile="x"), "NO_SECRET").message
    ok(s.dispatch("vault.edit", name="x", secret=SECRET))
    assert "mail[ews]" in plan_of(s, "mail.list", profile="x").features
    with refused_imports(["exchangelib"]):
        error = failed(s.dispatch("mail.probe", profile="x"), "DRIVER_MISSING")
    assert "mail[ews]" in error.hint


def test_a_profile_of_another_kind_holds_no_mailbox(s, server):
    add_profile(s, "x", "sftp", secret=SECRET, settings={"host": "h"})
    error = failed(s.dispatch("mail.list", profile="x"), "NOT_A_MAILBOX")
    assert "owa" in error.hint and "ews" in error.hint


@pytest.mark.parametrize(
    ("platform", "fields"), [("owa", {"timeout_s", "retries"}), ("ews", {"timeout_s"})]
)
def test_the_schema_lists_each_platform_s_fields(s, server, platform, fields):
    report = ok(s.dispatch("mail.connector_schema", platform=platform)).report
    assert {f["name"] for f in report["fields"]} == fields and server.sent == []


@pytest.mark.parametrize(
    ("platform", "connector"),
    [
        ("owa", {"timeout_s": 0}), ("owa", {"timeout_s": float("nan")}), ("owa", {"retries": -1}),
        ("owa", {"retries": 11}), ("owa", {"retry": 1}), ("ews", {"timeout_s": 1e9}),
        ("ews", {"retries": 1}),
    ],
)  # fmt: skip
def test_a_connector_value_that_can_t_be_used_is_refused_when_it_is_given(s, platform, connector):
    settings = OWA if platform == "owa" else EWS
    res = s.dispatch("vault.add", name="x", platform=platform, settings=settings,
                     connector=connector)  # fmt: skip
    failed(res, "INVALID_CONFIG")


def test_the_plugin_s_light_part_imports_no_driver_and_no_transport():
    code = (
        "import sys, toft_mail; "
        "bad = [m for m in ('pyarrow', 'urllib.request', 'http.client', 'ssl', 'exchangelib') "
        "if m in sys.modules]; print(bad)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", check=True
    )
    assert done.stdout.strip() == "[]"


@pytest.mark.parametrize(
    ("cls", "takes"),
    [(OwaConfig, OWA_KEYS), (EwsConfig, EWS_KEYS)],
)
def test_the_console_s_form_asks_for_every_setting_a_profile_takes(cls, takes):
    form = cls.profile_form()
    asked = [one.name for one in (*form.settings, *form.more)]
    assert sorted(asked) == sorted(takes)
    assert all(one.help for one in (*form.settings, *form.more))
