from __future__ import annotations

import pytest

pytest_plugins = ["pytester"]  # the suite's own setup is tested by running a suite inside it


@pytest.fixture(autouse=True)
def _toft_env(tmp_path, monkeypatch):
    """Every test gets its own TOFT_HOME and no inherited tenant, so no test reads or writes
    the owner's real home, and no test sees another's state."""
    monkeypatch.setenv("TOFT_HOME", str(tmp_path / "toft_home"))
    monkeypatch.delenv("TOFT_TENANT", raising=False)
