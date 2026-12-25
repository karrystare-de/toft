"""The backup plugin's fixtures: an inline session in tenant t (`s`), its secrets in memory
(`secrets`), and a level with something of everything in it (`filled`)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import toft_echo
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import MemorySecrets, add_profile, inline_session
from toft.vault import portable
from toft.vault.configs import VaultConfig

SECRET = "S3CRET-BACKUP-MARKER-7be1"
PASSPHRASE = "pass-PHRASE-marker-52ce"


def session(tenant: str = "t", secrets: Any = None, **configs: Any) -> Session:
    store = MemorySecrets() if secrets is None else secrets
    vault = VaultConfig(secret_store=store)
    return inline_session(tenant, modules=(toft_echo.MODULE,), vault=vault, **configs)


@pytest.fixture(autouse=True)
def _fast_exports(monkeypatch) -> None:
    """Exports made with scrypt's smallest accepted cost, not the default (over half a second
    for each)."""
    monkeypatch.setattr(portable, "LOG2_N", min(portable.LOG2_N_ACCEPTED))


@pytest.fixture
def secrets() -> MemorySecrets:
    return MemorySecrets()


@pytest.fixture
def s(secrets) -> Iterator[Session]:
    with session(secrets=secrets) as opened:
        yield opened


@pytest.fixture
def filled(s) -> Session:
    """Two files in a folder, a lookup, and a profile with a secret."""
    ok(s.dispatch("storage.create", scope="raw"))
    write("files/raw/one.txt", b"one")
    write("files/raw/deep/two.txt", b"two")
    ok(s.dispatch("lookups.set", name="currency", data="VND"))
    add_profile(s, "erp", "echo", secret=SECRET)
    return s


def level(tenant: str = "t") -> Path:
    return toft_home() / "tenants" / tenant


def place() -> Path:
    return Path(os.environ["TOFT_BACKUP_DIR"])


def write(path: str, data: bytes, tenant: str = "t") -> Path:
    """Write a file of the level by hand, as its owner does."""
    file = level(tenant) / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(data)
    return file


@contextmanager
def held_by_another(path: Path) -> Iterator[None]:
    """`path` for the `with` block as a program holds it that lets nobody else open it (Windows)."""
    import _winapi

    share_nothing = 0
    place = (str(path), _winapi.GENERIC_READ, share_nothing, 0, _winapi.OPEN_EXISTING, 0, 0)
    handle = _winapi.CreateFile(*place)
    try:
        yield
    finally:
        _winapi.CloseHandle(handle)


def ok(result: ExecutionResult) -> dict[str, Any]:
    assert result.status is Status.SUCCESS, (result.errors, result.warnings)
    return dict(result.report)


def failed(result: ExecutionResult, code: str) -> Issue:
    assert result.status is Status.FAILED, result.report
    (error,) = result.errors
    assert error.code == code, (error.code, error.message, error.hint)
    assert error.hint  # every refusal says how to fix it
    return error


def back_up(s: Session, passphrase: str = PASSPHRASE) -> str:
    """Back the level up; the backup's name."""
    return ok(s.dispatch("backup.create", passphrase=passphrase))["name"]


def restore(s: Session, name: str, passphrase: str = PASSPHRASE, **params: Any) -> ExecutionResult:
    return s.dispatch("backup.restore", name=name, passphrase=passphrase, **params)


def tree(root: Path) -> dict[str, bytes]:
    """Every file under `root`, by its path in it."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
