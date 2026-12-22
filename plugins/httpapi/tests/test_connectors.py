"""The http platform: its feature, its connector config and `httpapi.connector_schema`, answered
in main; and the module's own shape."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

import toft_httpapi
from toft.dispatch import FetchConfig
from toft.testing import failed, ok
from toft_httpapi.configs import HttpApiConfig, HttpConfig

from .conftest import BASE


def test_the_http_feature_needs_the_standard_library_and_pyarrow():
    plugin = tomllib.loads(
        (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )
    extras = {
        name: sorted(Requirement(r).name for r in reqs)
        for name, reqs in plugin["project"]["optional-dependencies"].items()
    }
    assert extras == {"run": ["pyarrow"], "http": []}
    assert set(plugin["tool"]["toft"]["features"]) == set(extras)


def test_the_module_owns_the_http_platform_and_asks_an_api_in_a_runtime_only():
    spec = toft_httpapi.MODULE
    assert dict(spec.connector_configs) == {"http": HttpConfig}
    names = {h.name: h for h in spec.handlers}
    assert set(names) == {
        "httpapi.probe", "httpapi.download", "httpapi.connector_schema", "httpapi.fetch_one",
        "httpapi.fetch_many", "httpapi.fetch_all",
    }  # fmt: skip
    runtime = {n for n, h in names.items() if h.runs_in == "runtime"}
    assert runtime == set(names) - {"httpapi.connector_schema"}
    assert {n for n, h in names.items() if h.safety_tier != "S0"} == {"httpapi.download"}
    assert names["httpapi.download"].safety_tier == "S1"


def test_the_configs_have_the_ticket_s_defaults():
    assert HttpConfig() == HttpConfig(timeout_s=30, retries=2, page_size=None)
    assert issubclass(HttpApiConfig, FetchConfig)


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
