"""The http platform: its feature, its connector config and `httpapi.connector_schema`, answered
in main; and what importing the plugin loads."""

from __future__ import annotations

import subprocess
import sys

import pytest

from toft.testing import failed, ok
from toft_httpapi.configs import HttpConfig
from toft_httpapi.settings import _KEYS

from .conftest import BASE


def test_the_schema_lists_each_field(s, server):
    report = ok(s.dispatch("httpapi.connector_schema", platform="http")).report
    fields = {f["name"]: f for f in report["fields"]}
    assert set(fields) == {"timeout_s", "retries", "page_size"}
    assert all(f["help"] for f in fields.values()) and server.sent == []


@pytest.mark.parametrize(
    "connector",
    [
        {"timeout_s": 0}, {"timeout_s": -1}, {"timeout_s": float("inf")}, {"timeout_s": 1e9},
        {"retries": -1}, {"retries": 1000}, {"page_size": 0}, {"retry": 1}, {"timeout_s": "x"},
    ],
)  # fmt: skip
def test_a_connector_value_that_can_t_be_used_is_refused_when_it_is_given(s, connector):
    res = s.dispatch("vault.add", name="x", platform="http", settings={"base_url": BASE},
                     connector=connector)  # fmt: skip
    failed(res, "INVALID_CONFIG")


def test_the_plugin_s_light_part_imports_no_transport():
    code = (
        "import sys, toft_httpapi; "
        "bad = [m for m in ('pyarrow', 'urllib.request', 'http.client', 'ssl') "
        "if m in sys.modules]; print(bad)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", check=True
    )
    assert done.stdout.strip() == "[]"


def test_the_console_s_form_asks_for_every_setting_a_profile_takes():
    form = HttpConfig.profile_form()
    asked = [one.name for one in (*form.settings, *form.more)]
    assert sorted(asked) == sorted((*_KEYS, "header_NAME"))
    assert all(one.help for one in (*form.settings, *form.more))
