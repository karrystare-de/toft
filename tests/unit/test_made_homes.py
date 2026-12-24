"""Homes made once for a test worker (`toft.testing.Made`): each test that asks for one gets a copy
of its own, as if it had made it."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

import toft
from toft.core.tenant import toft_home
from toft.session import NoSessionError
from toft.testing import Made, make_tenants


@pytest.fixture
def made(tmp_path: Path) -> Made:
    """This test's own, so the next test makes its homes again."""
    root = tmp_path / "made"
    root.mkdir()
    return Made(root)


@pytest.fixture
def next_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Path]:
    """`next_test(name)`: the TOFT_HOME of another test, not made yet, set as the root conftest.py
    sets it."""

    def begin(name: str) -> Path:
        monkeypatch.setenv("TOFT_HOME", str(tmp_path / name / "toft_home"))
        return toft_home()

    return begin


def test_a_home_is_made_once_and_no_test_sees_another_s_changes(made, next_test):
    places: list[Path] = []

    def make() -> None:
        places.append(toft_home())
        make_tenants("acme")

    first = next_test("first")
    assert made.copy("acme", make) == first == toft_home()
    (first / "tenants/acme/files/mine.txt").write_text("the first test's", encoding="utf-8")
    make_tenants("beta")
    second = next_test("second")
    assert made.copy("acme", make) == second
    assert len(places) == 1 and places[0] not in (first, second)
    assert (second / "tenants/acme").is_dir() and not (second / "tenants/beta").exists()
    assert not (second / "tenants/acme/files/mine.txt").exists()
    assert not (places[0] / "tenants/beta").exists()


def test_a_file_that_names_the_home_names_the_copy_instead(made, next_test):
    def make() -> None:
        toft_home().mkdir(parents=True)
        (toft_home() / "plain.txt").write_text(f"in {toft_home()}", encoding="utf-8")
        (toft_home() / "tasks.json").write_text(json.dumps(str(toft_home())), encoding="utf-8")

    for name in ("first", "second"):
        home = next_test(name)
        made.copy("named", make)
        assert (home / "plain.txt").read_text(encoding="utf-8") == f"in {home}"
        assert json.loads((home / "tasks.json").read_text(encoding="utf-8")) == str(home)


def test_a_catalog_that_names_its_home_is_refused(made, next_test):
    """Its bytes can't be rewritten, so its copies would name a home that is not theirs."""

    def make() -> None:
        toft_home().mkdir(parents=True)
        (toft_home() / "tenants.sqlite").write_bytes(str(toft_home()).encode())

    next_test("first")
    with pytest.raises(AssertionError, match=r"tenants\.sqlite"):
        made.copy("named", make)


def test_making_a_home_leaves_no_session_even_when_it_fails(made, next_test):
    fails = [True, False]

    def make() -> None:
        make_tenants("acme")
        toft.init(tenant="acme")
        if fails.pop(0):
            raise RuntimeError("half made")

    home = next_test("first")
    with pytest.raises(RuntimeError, match="half made"):
        made.copy("acme", make)
    assert toft_home() == home and not home.exists()
    made.copy("acme", make)  # made again, in a new folder
    assert not fails and (home / "tenants/acme").is_dir()
    with pytest.raises(NoSessionError):
        toft.current()
