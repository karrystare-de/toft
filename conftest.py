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


@pytest.fixture(autouse=True)
def _toft_env(tmp_path, monkeypatch):
    """Every test gets its own TOFT_HOME and no inherited tenant, so no test reads or writes
    the owner's real home, and no test sees another's state."""
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "toft_home"))
    monkeypatch.delenv("TOFT_TENANT", raising=False)


@pytest.fixture(autouse=True)
def _no_current_session() -> Iterator[None]:
    """Every test starts without a current session (`toft.init()`) and with no tenant fixed
    for the process: the session it opened is closed after it, so no test inherits another's
    tenant or token."""
    yield
    session = sys.modules.get("toft.session")  # never imported: no session was opened
    if session is None:
        return
    current = session.current_session()
    if current is not None:
        current.close()
    session._process_tenant = None  # a test is a process of its own
