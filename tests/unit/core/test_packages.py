"""The rule for a plain package a person names: a requirement from the index, never a path,
a URL, an option or toft itself; a refused one is named by its position, never its value."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Iterator
from importlib import metadata
from importlib.machinery import EXTENSION_SUFFIXES
from pathlib import Path

import pytest

from toft.core import packages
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


# -- an installed package that does not load ---------------------------------------------------


@pytest.fixture
def installed(tmp_path, monkeypatch) -> Iterator[Path]:
    """A folder of installed packages: `boxes`, with a part of its own beside it (`_boxes`) and one
    in it, which needs `lids`; both whole."""
    top = tmp_path / "site-packages"
    files = {
        "boxes/__init__.py": "from boxes.inner import size\nimport _boxes\nimport lids\n",
        "boxes/inner.py": "size = 1\n",
        "boxes/more.py": "import glue\n",  # what only its extra brings
        "boxes/said.py": "raise ImportError('Missing optional dependency: install glue')\n",
        "_boxes/__init__.py": "",
        "lids/__init__.py": "",
    }
    for rel, text in files.items():
        (top / rel).parent.mkdir(parents=True, exist_ok=True)
        (top / rel).write_text(text, encoding="utf-8")
    for name, own, needs_ in (
        (
            "boxes",
            ("boxes/", "_boxes/"),
            "Requires-Dist: Lids>=1\nRequires-Dist: glue; extra == 'x'\n",
        ),
        ("lids", ("lids/",), ""),
    ):
        info = top / f"{name}-1.0.dist-info"
        info.mkdir()
        head = f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n{needs_}"
        (info / "METADATA").write_text(head, encoding="utf-8")
        listed = "".join(f"{rel},,\n" for rel in files if rel.startswith(own))
        (info / "RECORD").write_text(listed, encoding="utf-8")
    monkeypatch.syspath_prepend(str(top))
    before = set(sys.modules)
    yield top
    for name in set(sys.modules) - before:
        del sys.modules[name]


def failed(statement: str) -> ImportError:
    with pytest.raises(ImportError) as caught:
        exec(statement, {})  # as a plugin's lazy import
    return caught.value


@pytest.mark.parametrize(
    ("gone", "statement", "package"),
    [
        ("boxes/inner.py", "import boxes", "boxes"),
        ("_boxes", "import boxes", "boxes"),
        ("lids", "import boxes", "boxes"),
        ("boxes/__init__.py", "from boxes import size", "boxes"),
    ],
)
def test_an_installed_package_with_a_file_gone_is_damaged_and_no_bug(
    installed, monkeypatch, gone, statement, package
):
    at = installed / gone
    shutil.rmtree(at) if at.is_dir() else at.unlink()
    told = packages.damaged(failed(statement))
    assert told is not None and told.code == "PACKAGE_DAMAGED" and package in told.message
    assert "uv sync" in told.hint and f"--reinstall-package {package}" in told.hint
    with monkeypatch.context() as patched:
        patched.setattr(sys, "prefix", str(runtime_venv(installed.parent)))
        told = packages.damaged(failed(statement))
    assert "toft runtimes reset dev" in told.hint and "uv sync" not in told.hint


def runtime_venv(folder: Path) -> Path:
    at = folder / "runtimes" / "dev"
    at.mkdir(parents=True)
    (at / "runtime.toml").write_text("", encoding="utf-8")
    return at / ".venv"


def test_a_package_whose_first_file_is_gone_is_damaged(installed):
    """Python then takes the folder for a namespace: the import works, and what it holds is gone."""
    import boxes

    with pytest.raises(AttributeError) as caught:
        boxes.no_such_thing  # noqa: B018
    assert packages.damaged(caught.value) is None  # a whole one: whoever asked was wrong
    for name in ("boxes", "boxes.inner"):
        del sys.modules[name]
    (installed / "boxes" / "__init__.py").unlink()
    import boxes

    with pytest.raises(AttributeError) as caught:
        boxes.size  # noqa: B018
    told = packages.damaged(caught.value)
    assert told is not None and told.code == "PACKAGE_DAMAGED" and "boxes" in told.message


def test_a_failed_import_is_found_below_the_error_that_it_was_wrapped_in(installed):
    (installed / "boxes" / "inner.py").unlink()
    wrapped = RuntimeError("the table could not be written")
    wrapped.__cause__ = OSError("no writer")
    wrapped.__cause__.__cause__ = failed("import boxes")
    told = packages.damaged(wrapped)
    assert told is not None and told.code == "PACKAGE_DAMAGED" and "boxes" in told.message


def test_errors_that_name_each_other_as_their_cause_end():
    """A step that failed, was put back and raised again may name what came after it."""
    first, second = OSError(5, "refused"), ValueError("put back")
    first.__cause__, second.__cause__ = second, first
    assert packages.damaged(first) is None


def test_a_part_in_machine_code_that_does_not_load_is_damaged(installed):
    (installed / "boxes" / "inner.py").unlink()
    (installed / "boxes" / f"inner{EXTENSION_SUFFIXES[0]}").write_bytes(b"cut off")
    told = packages.damaged(failed("import boxes"))
    assert told is not None and told.code == "PACKAGE_DAMAGED" and "boxes" in told.message


@pytest.mark.parametrize(
    "statement",
    [
        "import boxes.more",  # what it needs only with an extra: whoever imports it forgot that
        "import boxes.said",
        "import no_such_module",
        "from toft.core import no_such_thing",
        "import toft.no_such_module",
    ],
)
def test_what_no_installed_package_lacks_stays_a_bug(installed, statement):
    assert packages.damaged(failed(statement)) is None
    assert packages.damaged(ValueError("boxes")) is None


def test_a_module_of_toft_s_own_that_is_not_there_stays_a_bug(installed):
    """In a runtime toft and its plugins are installed packages like any other: a module that one
    of them asks for and nobody wrote is toft's mistake, and no `uv sync` brings it."""
    info = installed / "toft_quux-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: toft-quux\nVersion: 1.0\n")
    (info / "RECORD").write_text("toft_quux/__init__.py,,\n")
    (installed / "toft_quux").mkdir()
    (installed / "toft_quux/__init__.py").write_text("")
    assert metadata.packages_distributions()["toft_quux"] == ["toft-quux"]
    assert packages.damaged(failed("import toft_quux.no_such_module")) is None


def test_a_package_that_is_gone_from_a_runtime_names_the_reset(installed, monkeypatch):
    def needed() -> HandlerError:
        with (
            pytest.raises(HandlerError) as caught,
            packages.needs("glue", "no box closes", "Get it"),
        ):
            import glue  # noqa: F401
        assert caught.value.code == "NOT_INSTALLED" and "no box closes" in caught.value.message
        return caught.value

    assert needed().hint == "Get it"
    monkeypatch.setattr(sys, "prefix", str(runtime_venv(installed.parent)))
    assert "toft runtimes reset dev" in needed().hint and "Get it" not in needed().hint
