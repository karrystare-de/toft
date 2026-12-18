from __future__ import annotations

import sys
from collections.abc import Iterator

import pytest

from toft.core import catalog

pytest_plugins = ["pytester"]  # the suite's own setup is tested by running a suite inside it


@pytest.fixture(autouse=True, scope="session")
def _no_fsync() -> Iterator[None]:
    """Catalogs in the test process skip fsync: no test needs a commit to survive a power
    cut, and the flushes were most of the suite's time. Child processes keep FULL."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(catalog, "SYNCHRONOUS", "OFF")
        yield


@pytest.fixture(autouse=True, scope="session")
def _sweeps_finish() -> Iterator[None]:
    """The sweep when a session opens stops after about a second; on a busy test machine
    that would leave temp scopes for the next sweep at random. So the clock it reads stands
    still here; the test of that limit moves it (`tests/unit/storage/test_temp.py`)."""
    from toft.storage import temp_sweep

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(temp_sweep, "clock", lambda: 0.0)
        yield


@pytest.fixture(autouse=True)
def _toft_env(tmp_path, monkeypatch):
    """Every test gets its own TOFT_HOME and no inherited tenant or environment (a test run
    from a notebook's kernel has both), so no test reads or writes the owner's real home,
    and no test sees another's state; and keyring's fail backend, so none reaches the OS
    keyring."""
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "toft_home"))
    monkeypatch.delenv("TOFT_TENANT", raising=False)
    monkeypatch.delenv("TOFT_ENVIRONMENT", raising=False)
    # keyring's fail backend: a test that reaches the OS keyring by mistake fails, never
    # reading or writing the owner's real secrets (a test gives the vault a MemorySecrets)
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")


@pytest.fixture(autouse=True)
def _no_current_session() -> Iterator[None]:
    """Every test starts without a current session (`toft.init()`) and with no tenant fixed
    for the process: the session it opened is closed after it, so no test inherits another's
    tenant or token."""
    yield
    session = sys.modules.get("toft.session")  # never imported: no session was opened
    if session is not None:
        session.reset_process()  # a test is a process of its own
