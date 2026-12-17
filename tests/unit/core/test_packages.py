"""The rule for a plain package a person names: a requirement from the index, never a path,
a URL, an option or toft itself; a refused one is named by its position, never its value."""

from __future__ import annotations

import pytest

from toft.core.errors import HandlerError
from toft.core.packages import normalized_name, plain_packages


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
    assert normalized_name("Foo_Bar.baz") == "foo-bar-baz"
