"""ProjectConfig: what a project is made with, and the names it may not set."""

from __future__ import annotations

import sys

import pytest

from toft.core.errors import HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.storage import projects
from toft.storage.configs import ProjectConfig, ProjectKind
from toft.testing import act_as_looked_up


def test_defaults_make_a_library_on_python_3_12():
    config = ProjectConfig()
    assert (config.python, config.kind, config.dependencies) == ("3.12", ProjectKind.LIBRARY, ())
    assert (dict(config.tasks), dict(config.env), dict(config.secrets)) == ({}, {}, {})


def test_from_json_a_list_is_a_tuple_and_text_a_kind():
    config = ProjectConfig.from_dict(
        {"dependencies": [" polars>=1 "], "kind": "script", "classification": "internal"}
    )
    assert config.dependencies == ("polars>=1",)
    assert config.kind is ProjectKind.SCRIPT and config.classification == "internal"


@pytest.mark.parametrize(
    "bad",
    [
        {"python": "3.12\n"},
        {"python": "312"},
        {"kind": "notebook"},
        {"dependencies": [""]},
        {"tasks": {"t\n": "echo"}},
        {"tasks": {"t": ""}},
        {"tasks": {"t": "python -c 'unclosed"}},
        {"env": {"A\n": "x"}},
        {"env": {"PATH": "/x"}},
        {"env": {"TOFT_HOME": "/x"}},
        {"env": {"toft_tenant": "x"}},
        {"env": {"UV_INDEX_URL": "x"}},
        {"env": {"PYTHONPATH": "/x"}},
        {"env": {"PYTHONHOME": "/x"}},
        {"env": {"LD_PRELOAD": "/x"}},
        {"env": {"DYLD_INSERT_LIBRARIES": "/x"}},
        {"env": {"VIRTUAL_ENV": "/x"}},
        {"env": {"HTTPS_PROXY": "http://x"}},
        {"env": {"ssl_cert_file": "/x"}},
        {"env": {"TEMP": "/x"}},
        {"secrets": {"TOFT": "x"}},
        {"secrets": {"UV": "x"}},
        {"secrets": {"uv": "x"}},
        {"secrets": {"PYTHON": "x"}},
        {"secrets": {"LD": "x"}},
        {"secrets": {"DYLD": "x"}},
        {"secrets": {"LC": "x"}},
        {"secrets": {"TOFT_API": "x"}},
        {"env": {"aws_KEY": "1"}, "secrets": {"AWS": "x"}},
        {"secrets": {"DB": "a", "db_x": "b"}},
        {"purpose": "a\ud800b"},
    ],
)
def test_names_toft_reserves_and_bad_values_are_invalid_config(bad):
    with pytest.raises(HandlerError) as caught:
        ProjectConfig.from_dict(bad)
    assert caught.value.code == "INVALID_CONFIG" and caught.value.hint


def test_names_a_project_may_set():
    config = ProjectConfig(env={"FX_BASE": "EUR"}, secrets={"API": "fx-api"}, tasks={"x-1": "a"})
    assert dict(config.env) == {"FX_BASE": "EUR"} and dict(config.secrets) == {"API": "fx-api"}


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_package_that_goes_as_toft_looks_is_still_in_the_project(tmp_path, monkeypatch, after):
    root = tmp_path / "p"
    (root / "libs/one").mkdir(parents=True)
    (root / "libs/two").mkdir()
    top = ScopedPath(scope="p", folder=root, writable=False)
    package = projects.ProjectFolder(top, root, "libs/one")
    two = root / "libs/two"
    act_as_looked_up(monkeypatch, two, lambda: two.rename(tmp_path / "gone"), after=after)
    assert package.inside("../two") and not two.exists()
    assert not package.inside("../../../gone")
