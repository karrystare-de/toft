"""How a screen of the console was left is kept by level and screen (`toft.artifacts.screens`,
ticket 135): beside the artifacts, in no run, and in no other level."""

from __future__ import annotations

import shutil
import threading

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.artifacts.screens import SCREENS_MAX
from toft.cli.main import main
from toft.core.level_copy import carry_over
from toft.session import Session

from .conftest import MARKER, catalog_bytes, err, ok, reg

KEEP, LEFT = "artifacts.keep_screen", "artifacts.screen"


def keep(s: Session, screen: str = "runs", **changed: str) -> dict[str, str]:
    said = ok(s.dispatch(KEEP, screen=screen, changed=changed))
    assert said["screen"] == screen
    return said["kept"]


def left(s: Session, screen: str = "runs") -> dict[str, str]:
    said = ok(s.dispatch(LEFT, screen=screen))
    assert said["screen"] == screen
    return said["kept"]


def test_a_screen_is_as_it_was_left_in_another_session(s, home):
    assert left(s) == {}
    assert keep(s, status="failed", module="docs") == {"status": "failed", "module": "docs"}
    with Session("acme", opened_by="script") as later:
        assert left(later) == {"status": "failed", "module": "docs"}
        assert left(later, "tasks") == {}
    assert b"failed" in catalog_bytes(home)
    assert b"failed" not in catalog_bytes(home, "beta") + catalog_bytes(home, "personal")


def test_what_is_told_changes_and_the_rest_stays(s):
    keep(s, status="failed", module="docs")
    assert keep(s, status="", runtime="etl") == {"module": "docs", "runtime": "etl"}
    assert keep(s, module="", runtime="", nothing="") == {}
    assert left(s) == {}


def test_a_screen_that_is_at_its_default_leaves_no_row(s, home):
    keep(s, "tasks", show="list")
    keep(s, "tasks", show="")
    s.close()
    with ArtifactCatalog(home / "tenants" / "acme" / "catalogs" / "artifacts.sqlite") as cat:
        assert cat.query("SELECT * FROM screens") == []


def test_no_run_has_it_and_nothing_is_recent(s):
    a = reg(s, "a")
    before = ok(s.dispatch("runs.list", all=True))["runs"]
    recent = ok(s.dispatch("artifacts.recent"))["artifacts"]
    keep(s, initiative=a)
    left(s)
    assert len(ok(s.dispatch("runs.list", all=True))["runs"]) - len(before) <= 2  # list, recent
    runs = ok(s.dispatch("runs.list", all=True))["runs"]
    assert not {run["operation"] for run in runs} & {KEEP, LEFT}
    assert ok(s.dispatch("artifacts.recent"))["artifacts"] == recent
    assert ok(s.dispatch("artifacts.saved"))["recent"] == []


@pytest.mark.parametrize(
    ("given", "code"),
    [
        ({"screen": "../runs"}, "INVALID_PARAMS"),
        ({"screen": ""}, "INVALID_PARAMS"),
        ({"screen": "x" * 61}, "INVALID_PARAMS"),
        ({"changed": {"two\nlines": "x"}}, "INVALID_PARAMS"),
        ({"changed": {"status": "x" * 2001}}, "INVALID_PARAMS"),
        ({"changed": {"status": "two\nlines"}}, "INVALID_PARAMS"),
        ({"changed": {"status": 3}}, "INVALID_PARAMS"),
        ({"changed": {"tags": f"password={MARKER}"}}, "SECRET_IN_TEXT"),
        ({"changed": {f"name {n}": "x" for n in range(41)}}, "INVALID_PARAMS"),
    ],
)
def test_what_no_screen_keeps_is_refused_and_is_in_no_file(s, home, given, code):
    refused = err(s.dispatch(KEEP, **{"screen": "runs", "changed": {"status": "x"}, **given}), code)
    assert MARKER not in str(refused)
    assert MARKER.encode() not in catalog_bytes(home)
    assert MARKER.encode() not in catalog_bytes(home, name="runs")


def test_a_screen_holds_so_many_and_says_so(s):
    keep(s, **{f"n{n}": "x" for n in range(40)})
    err(s.dispatch(KEEP, screen="runs", changed={"another": "x"}), "INVALID_PARAMS")
    assert len(keep(s, n0="", another="x")) == 40


def test_a_level_holds_so_many_screens_and_says_so(s):
    """The console has some thirty: whatever calls with names of its own fills no catalog."""
    names = [f"screen-{chr(97 + n // 26)}{chr(97 + n % 26)}" for n in range(SCREENS_MAX)]
    for name in names:
        keep(s, name, status="x")
    refused = err(s.dispatch(KEEP, screen="another", changed={"status": "x"}), "TOO_MANY_SCREENS")
    assert str(SCREENS_MAX) in str(refused)
    assert keep(s, "another", status="") == {}  # at its default it takes no place
    assert keep(s, names[0], module="docs") == {"status": "x", "module": "docs"}
    keep(s, names[1], status="")
    assert keep(s, "another", status="x") == {"status": "x"}


def test_two_that_change_it_at_once_leave_both_changes(s, monkeypatch):
    """What another process keeps between this one's look and its write is not lost: both are one
    transaction, so the other one waits."""
    began, looked = threading.Event(), ArtifactCatalog.screen

    def other() -> None:
        with Session("acme", opened_by="script") as second:
            began.set()
            keep(second, module="docs")

    def slow(cat: ArtifactCatalog, name: str) -> dict[str, str]:
        found = looked(cat, name)
        if threading.current_thread() is threading.main_thread() and not began.is_set():
            thread.start()
            assert began.wait(20)
            thread.join(0.5)  # it can't be done before this one has written
        return found

    thread = threading.Thread(target=other)
    monkeypatch.setattr(ArtifactCatalog, "screen", slow)
    keep(s, status="failed")
    thread.join(20)
    assert left(s) == {"status": "failed", "module": "docs"}


def test_an_archived_level_says_how_it_was_left_and_keeps_nothing_more(s, home):
    keep(s, status="failed")
    s.close()
    assert main(["tenant", "archive", "acme"]) == 0
    with Session("acme", opened_by="script") as now:
        assert left(now) == {"status": "failed"}
        err(now.dispatch(KEEP, screen="runs", changed={"status": ""}), "TENANT_ARCHIVED")
        assert left(now) == {"status": "failed"}


def test_personal_s_is_kept_in_personal_alone(s):
    with Session("personal", opened_by="script") as p:
        keep(p, status="failed")
    assert left(s) == {}
    refused = s.personal.dispatch(KEEP, screen="runs", changed={"status": "x"})
    err(refused, "PERSONAL_READ_ONLY")


def test_a_backup_has_it_and_a_restore_brings_it_back(s, home, tmp_path):
    keep(s, status="failed")
    catalogs = home / "tenants" / "acme" / "catalogs"
    s.close()
    shutil.copytree(catalogs, tmp_path / "staged")
    with Session("acme", opened_by="script") as now:
        keep(now, status="", module="docs")
    assert carry_over(tmp_path / "staged", catalogs, {"artifacts": ArtifactCatalog}) == []
    with ArtifactCatalog(tmp_path / "staged" / "artifacts.sqlite") as cat:
        assert cat.screen("runs") == {"status": "failed"}


def test_it_is_the_console_s_and_in_no_help(capsys):
    with pytest.raises(SystemExit):
        main(["artifacts", "--help"])
    assert "screen" not in capsys.readouterr().out
