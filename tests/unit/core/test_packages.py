"""The rule for a plain package a person names: a requirement from the index, never a path,
a URL, an option or toft itself; a refused one is named by its position, never its value."""

from __future__ import annotations

from importlib import metadata

import pytest

from toft.core.errors import HandlerError
from toft.core.packages import (
    download_command,
    normal,
    package_name,
    plain_packages,
    toft_version,
)


def test_plain_requirements_pass_with_their_spaces_squeezed():
    assert plain_packages(["requests", "requests  >= 2.31", "pytest[x]>=8"], flag="--package") == (
        "requests",
        "requests >= 2.31",
        "pytest[x]>=8",
    )


@pytest.mark.parametrize(
    "spec",
    [
        "git+https://u:UNKNOWN-S3CRET-7@host/r",
        "./local/path",
        r"C:\wheels\x.whl",
        "pkg @ https://host/x.whl",
        "pkg @ file:///C:/store/wheels/x.whl",
        "--index-url=https://host/simple",
        "requests --hash=sha256:00",
        "requests==${VERSION}",
        "requests==$VERSION",
        "requests==%VERSION%",
        "",
        "   ",
    ],
)
def test_a_refused_spec_is_named_by_position_never_by_value(spec):
    with pytest.raises(HandlerError) as caught:
        plain_packages(["requests", spec], flag="PKG")
    e = caught.value
    assert e.code == "INVALID_PARAMS" and e.message.startswith("PKG #2 is ")
    assert "UNKNOWN-S3CRET-7" not in e.message + (e.hint or "")
    assert "requests>=2.31" in (e.hint or "")


@pytest.mark.parametrize("spec", ["toft", "Toft_Db", "toft-dataset>=1", "TOFT.kit"])
def test_toft_itself_is_refused(spec):
    with pytest.raises(HandlerError) as caught:
        plain_packages([spec], flag="--package")
    e = caught.value
    assert e.code == "INVALID_PARAMS" and e.message.startswith("--package #1 is part of toft")
    assert e.hint


def test_normal_is_the_one_comparable_form():
    assert normal("Foo_Bar.baz") == "foo-bar-baz"


@pytest.mark.parametrize(
    ("spec", "name"),
    [
        ("requests", "requests"),
        ("Requests>=2.31", "requests"),
        ("zope.interface[x] ; python_version >= '3.12'", "zope-interface"),
        ("My_Pkg==1", "my-pkg"),
    ],
)
def test_package_name_is_a_specs_comparable_name(spec, name):
    assert package_name(spec) == name


def test_toft_version_is_main_s_installed_version_or_none(monkeypatch):
    assert toft_version() == metadata.version("toft")

    def missing(name):
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(metadata, "version", missing)
    assert toft_version() is None


@pytest.mark.parametrize(
    ("features", "said"),
    [
        (("db", "db[oracle]"), 'toft runtimes download "db[oracle]"'),  # a plan's features
        (("db[oracle]",), 'toft runtimes download "db[oracle]"'),  # a runtime's
        (
            ("dataset", "db[postgres]", "db[oracle]"),
            'toft runtimes download dataset "db[oracle,postgres]"',
        ),
        (("echo", "echo"), "toft runtimes download echo"),
        ((), "toft runtimes download"),
    ],
)
def test_the_download_command_names_each_plugin_once_with_its_extras(features, said):
    """Every hint that says what to download says it alike, whichever list of features it
    has: a plugin's base feature is in each of its extras, so it is named once."""
    assert download_command(features) == said
    assert download_command(features, ["attrs"]) == f'{said} --package "attrs"'
