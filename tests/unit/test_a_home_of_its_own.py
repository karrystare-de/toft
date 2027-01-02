"""No helper of `toft.testing` writes into the TOFT_HOME that toft takes when none is set, the
user's own `~/.toft`: a script, and a plugin's tests in a repository of their own, have no
`conftest.py` of toft's that sets another. Here the user is a stand-in, in the test's `tmp_path`."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from jupyter_client.manager import KernelManager

import toft_echo
from toft.core.errors import HandlerError
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.modules import MANAGING
from toft.session import Session
from toft.testing import (
    Made,
    add_profile,
    damage_page,
    finish_dead_sessions,
    finish_left_jobs,
    folder_link,
    inline_commands,
    inline_session,
    killed_in_a_move,
    killed_mid_job,
    make_tenants,
    older_settings,
    read_all,
    run_cli,
    start_kernel,
    tenant_cli,
    tenant_command,
)


def becomes(user: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """From now on `user` is the user's folder, and no TOFT_HOME is set."""
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(user))
    monkeypatch.delenv("TOFT_HOME", raising=False)
    assert toft_home() == user / ".toft"  # never anybody's real one


@pytest.fixture
def user(tmp_path, monkeypatch) -> Path:
    """The folder of a user who has no toft yet."""
    folder = tmp_path / "user"
    folder.mkdir()
    becomes(folder, monkeypatch)
    return folder


def refused(call: Callable[[], Any]) -> None:
    with pytest.raises(HandlerError) as error:
        call()
    assert error.value.code == "THE_USERS_OWN_FOLDER"
    assert "TOFT_HOME" in str(error.value.hint) and "tmp_path" in str(error.value.hint)


def a_move(monkeypatch: pytest.MonkeyPatch) -> None:
    with killed_in_a_move(monkeypatch, before="rename"):
        pass


MAKERS: dict[str, Callable[[Any, Any, Path], Any]] = {
    "inline_session": lambda capsys, patch, tmp: inline_session(specs=MANAGING).close(),
    "make_tenants": lambda capsys, patch, tmp: make_tenants("acme"),
    "run_cli": lambda capsys, patch, tmp: run_cli(
        ("tenant", "create", "acme"), capsys, patch, specs=MANAGING
    ),
    "inline_commands": lambda capsys, patch, tmp: inline_commands(patch),
    "tenant_cli": lambda capsys, patch, tmp: tenant_cli(capsys, patch, specs=MANAGING),
    "tenant_command": lambda capsys, patch, tmp: tenant_command("tenant.create", name="acme"),
    "killed_in_a_move": lambda capsys, patch, tmp: a_move(patch),
    "Made.copy": lambda capsys, patch, tmp: Made(tmp).copy("acme", lambda: make_tenants("acme")),
    "start_kernel": lambda capsys, patch, tmp: start_kernel(cwd=str(tmp)),
}


@pytest.fixture(autouse=True)
def _no_kernel(monkeypatch) -> None:
    def start(*_: Any, **__: Any) -> None:
        raise AssertionError("a kernel was started")

    monkeypatch.setattr(KernelManager, "start_kernel", start)


@pytest.mark.parametrize("helper", MAKERS)
def test_without_a_toft_home_it_makes_nothing(helper, user, capsys, monkeypatch, tmp_path):
    made = tmp_path / "made"
    made.mkdir()
    refused(lambda: MAKERS[helper](capsys, monkeypatch, made))
    assert list(user.iterdir()) == [] == list(made.iterdir())


def test_nor_does_it_start_a_kernel_that_would_take_it(user, monkeypatch, tmp_path):
    """The kernel has the variables it is given, whatever this process has."""
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "own"))
    refused(lambda: start_kernel(env={"PATH": ""}))


@pytest.fixture
def s(tmp_path, monkeypatch) -> Iterator[Session]:
    """A session in the user's own TOFT_HOME, as `toft.init()` opens one."""
    folder = tmp_path / "user"
    monkeypatch.setenv("TOFT_HOME", str(folder / ".toft"))  # of another user till it is open
    with inline_session("acme", specs=MANAGING, modules=(toft_echo.MODULE,)) as opened:
        add_profile(opened, "erp", "echo")
        becomes(folder, monkeypatch)
        yield opened


CHANGERS: dict[str, Callable[[Session], Any]] = {
    "add_profile": lambda s: add_profile(s, "crm", "echo"),
    "older_settings": lambda s: older_settings(s, "erp", {"n": 1}),
    "finish_dead_sessions": finish_dead_sessions,
    "finish_dead_sessions of a Dispatcher": lambda s: finish_dead_sessions(
        Dispatcher(s.context, {}, NullRunStore())
    ),
    "killed_mid_job": lambda s: killed_mid_job(s, "echo.say", text="hi"),
    "finish_left_jobs": finish_left_jobs,
    "damage_page": lambda s: damage_page(s.context.catalog_path("vault"), "profiles"),
}


@pytest.mark.parametrize("helper", CHANGERS)
@pytest.mark.parametrize("now_set", [False, True], ids=["none is set", "another is set by now"])
def test_nor_does_it_change_what_a_session_there_has(helper, now_set, s, monkeypatch, tmp_path):
    there = s.context.root.parents[1]
    assert there == toft_home()
    if now_set:
        monkeypatch.setenv("TOFT_HOME", str(tmp_path / "another"))
    before = read_all(there)
    refused(lambda: CHANGERS[helper](s))
    assert read_all(there) == before


def test_nor_does_it_open_a_tenant_that_is_there(s):
    """No tenant is to be made first, and a session keeps itself in the tenant's catalogs."""
    before = read_all(toft_home())
    refused(lambda: inline_session(s.context.name, specs=MANAGING).close())
    assert read_all(toft_home()) == before


def linked(at: Path, target: Path) -> Path:
    target.mkdir(exist_ok=True)
    folder_link(at, target)
    return at


SPELLED: dict[str, Callable[[Path, Path], str | Path]] = {
    "as it is": lambda user, tmp: user / ".toft",
    "with dots": lambda user, tmp: f"{user}/docs/../.toft/.",
    "from the working folder": lambda user, tmp: ".toft",
    "a link to it": lambda user, tmp: linked(tmp / "link", user / ".toft"),
    "by a link to the user's folder": lambda user, tmp: linked(tmp / "link", user) / ".toft",
    "a folder in it": lambda user, tmp: user / ".toft" / "tests",
}
if sys.platform in ("win32", "darwin"):  # where a name in another case is the same
    SPELLED["in capitals"] = lambda user, tmp: user / ".TOFT"
if sys.platform == "win32":
    SPELLED["in the long form"] = lambda user, tmp: f"\\\\?\\{user}\\.toft"


@pytest.mark.parametrize("spelled", SPELLED)
def test_nor_when_toft_home_is_that_folder_by_another_name(spelled, user, monkeypatch, tmp_path):
    monkeypatch.chdir(user)
    monkeypatch.setenv("TOFT_HOME", str(SPELLED[spelled](user, tmp_path)))
    refused(lambda: inline_session(specs=MANAGING).close())
    assert [path for path in user.rglob("*") if path != user / ".toft"] == []


@pytest.mark.parametrize("name", ["of my own", "user/.toft-tests"])
def test_in_one_of_its_own_it_works_as_ever(name, user, monkeypatch, tmp_path):
    own = tmp_path / name
    monkeypatch.setenv("TOFT_HOME", str(own))
    with inline_session(specs=MANAGING) as s:
        assert s.dispatch("vault.list").ok
    assert (own / "tenants" / "t").is_dir() and not (user / ".toft").exists()


def test_so_it_does_for_a_program_that_has_no_user(monkeypatch):
    """A container may have none, and a program started with few variables."""

    def nobody() -> Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", nobody)
    make_tenants("acme")
    assert (toft_home() / "tenants" / "acme").is_dir()
