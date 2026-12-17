"""JupyterLab's token logs in to it, so it never reaches a result, run history or a run's
log: reports carry the URL without it, and the URL that logs in goes only to a terminal's
stderr. Driven through a session, which records every call and keeps its log."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from toft.session import Session

from .conftest import ok


def token_of(lab) -> str:
    return lab.starts[-1]["config"]["IdentityProvider"]["token"]


def everything_kept(home: Path) -> bytes:
    """Every byte the tenant keeps: its catalogs (run history and logs among them) and the
    files beside them, but for the server's own runtime folder, where JupyterLab keeps it."""
    kept = home / "tenants/acme"
    runtime = kept / "temp/notebook"
    return b"".join(
        p.read_bytes() for p in sorted(kept.rglob("*")) if p.is_file() and runtime not in p.parents
    )


def as_terminal(monkeypatch) -> None:
    """stderr is a terminal: pytest's capture, which stands in for it, says it is one. Only
    in the test itself: capsys puts its own stream in place as the test starts."""
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)


@pytest.mark.parametrize("starts", [1, 2], ids=["started", "already-running"])
def test_the_full_url_goes_to_a_terminal_and_nowhere_else(home, lab, capsys, monkeypatch, starts):
    as_terminal(monkeypatch)
    with Session("acme") as s:
        for _ in range(starts):
            result = s.dispatch("notebook.start")
        token = token_of(lab)
        report = ok(result)
        assert report["url"] == "http://127.0.0.1:8888/lab"
        assert token not in json.dumps(result.to_dict(), default=str)
        last = s.dispatch("runs.show", run_id=result.run_id)
        log = s.dispatch("runs.log", run_id=result.run_id)
        assert token not in json.dumps(last.to_dict(), default=str)
        assert token not in json.dumps(log.to_dict(), default=str)
        assert "JupyterLab: http://127.0.0.1:8888/lab?token=" in log.report["log"]  # redacted
        listed = s.dispatch("notebook.list")
        assert token not in json.dumps(listed.to_dict(), default=str)
    printed = capsys.readouterr()
    assert f"JupyterLab: http://127.0.0.1:8888/lab?token={token}" in printed.err
    assert token not in printed.out
    assert token.encode() not in everything_kept(home)


def test_nothing_is_printed_where_stderr_is_no_terminal(home, lab, capsys):
    with Session("acme") as s:
        ok(s.dispatch("notebook.start"))
    printed = capsys.readouterr()
    assert token_of(lab) not in printed.err + printed.out
    assert "JupyterLab:" not in printed.err
