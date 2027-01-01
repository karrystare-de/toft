"""A level that the tenant list has and whose folder is gone (moved away, on a disk that is not
there): every call in it is LEVEL_MISSING, whichever way it is made, and none makes the folder
anew, as that would be an empty level told as if the work in it had never been."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import toft
from toft.contracts import ExecutionResult
from toft.core.catalog import close_kept
from toft.core.errors import HandlerError
from toft.core.level_swap import JOURNAL, RESTORE, State
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session
from toft.testing import failed, folder_link, make_tenants, ok, run_cli

type Cli = Callable[..., tuple[int, str, str]]


@pytest.fixture
def cli(capsys, monkeypatch) -> Cli:
    return lambda *argv: run_cli(argv, capsys, monkeypatch, tty=False)


def level(name: str = "acme") -> Path:
    return toft_home() / "tenants" / name


def there() -> list[str]:
    """What is in the folder of acme, by name; nothing when it is gone."""
    return sorted(p.relative_to(level()).as_posix() for p in level().rglob("*"))


@pytest.fixture
def away(tmp_path) -> Iterator[Path]:
    """Tenants acme, which has one task, and globex; and then acme's folder is moved to where this
    says."""
    make_tenants("acme", "globex")
    with Session("acme") as s:
        ok(s.dispatch("work.add", line="Call the bank"))
    away = tmp_path / "away"
    level().rename(away)
    yield away
    assert not level().exists()  # whatever the test did: nothing made it anew


def says_where(hint: str | None) -> bool:
    """Whether a hint says where the folder goes, and names nothing that would begin a new one."""
    return str(level()) in str(hint) and "toft tenant create" not in str(hint)


# -- each way into the level -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        ("work", "list"),
        ("work", "add", "Buy milk"),
        ("runs", "list"),
        ("storage", "list"),
        ("vault", "list"),
        ("backup", "create", "--passphrase", "x"),
        ("sessions", "list"),
    ],
    ids=" ".join,
)
def test_a_terminal_command_there_is_refused(away, cli, command):
    code, out, err = cli("--tenant", "acme", *command, "--json")
    assert code != 0
    (error,) = json.loads(out)["errors"]
    assert error["code"] == "LEVEL_MISSING" and "acme" in error["message"], err
    assert says_where(error["hint"])


def test_a_script_or_a_notebook_opens_no_session_there(away):
    with pytest.raises(HandlerError) as caught:
        toft.init(tenant="acme")
    assert caught.value.code == "LEVEL_MISSING" and says_where(caught.value.hint)


def test_an_open_session_is_refused_from_the_moment_the_folder_goes(tmp_path):
    """Its catalogs alone here: Windows moves no folder that has the session's lock in it."""
    make_tenants("acme")
    catalogs = level() / "catalogs"
    with Session("acme") as s:
        ok(s.dispatch("work.add", line="Call the bank"))
        close_kept()
        catalogs.rename(tmp_path / "away")
        failed(s.dispatch("work.list"), "LEVEL_MISSING")
        failed(s.dispatch("work.add", line="Buy milk"), "LEVEL_MISSING")
        assert not catalogs.exists()
        (tmp_path / "away").rename(catalogs)
        assert ok(s.dispatch("work.list")).report["total"] == 1  # it goes on once it is back


@pytest.mark.parametrize(
    "gone",
    [
        "catalogs",
        pytest.param(
            "",
            marks=pytest.mark.skipif(
                sys.platform == "win32", reason="Windows keeps a folder with an open file in it"
            ),
        ),
    ],
)
def test_a_session_that_closes_after_the_folder_went_makes_nothing_anew(tmp_path, gone):
    make_tenants("acme")
    with Session("acme") as s:
        ok(s.dispatch("work.add", line="Call the bank"))
        close_kept()
        (level() / gone).rename(tmp_path / "away")
        failed(s.dispatch("work.list"), "LEVEL_MISSING")
    assert not (level() / gone).exists()


def test_a_folder_that_leads_to_a_disk_that_is_not_there_is_missing(tmp_path, cli):
    make_tenants("acme")
    disk = tmp_path / "disk"
    level().rename(disk)
    folder_link(level(), disk)
    code, _, _ = cli("--tenant", "acme", "work", "add", "Call the bank")
    assert code == 0
    close_kept()
    disk.rename(tmp_path / "unplugged")
    code, out, _ = cli("--tenant", "acme", "work", "list", "--json")
    (error,) = json.loads(out)["errors"]
    assert code != 0 and error["code"] == "LEVEL_MISSING"
    assert "disk" in error["hint"] and says_where(error["hint"])
    assert not disk.exists()


# -- what still works, and names it ----------------------------------------------------------------


def test_doctor_runs_and_says_it_once(away, cli):
    code, out, _ = cli("--tenant", "acme", "doctor")
    assert code == 5
    assert out.count("LEVEL_MISSING") == 1 and str(level()) in out
    assert "work.doctor: failed" in out
    assert "notebook.doctor: ok" in out  # it needs no tenant
    code, out, _ = cli("--tenant", "acme", "doctor", "--json")
    said = {d["operation"]: d["errors"] for d in json.loads(out)["doctors"] if d.get("errors")}
    assert code == 5 and [e["code"] for e in said["storage.doctor"]] == ["LEVEL_MISSING"]


def test_the_tenant_list_names_it(away, cli):
    code, out, _ = cli("tenant", "list", "--json")
    said = json.loads(out)
    assert code == 0 and [t["name"] for t in said["report"]["tenants"]] == [
        "personal", "acme", "globex"
    ]  # fmt: skip
    (warning,) = said["warnings"]
    assert warning["code"] == "LEVEL_MISSING" and "acme" in warning["message"]
    assert says_where(warning["hint"])


def test_showing_the_tenant_names_it(away, cli):
    code, out, _ = cli("tenant", "show", "acme", "--json")
    said = json.loads(out)
    assert code == 0 and said["report"]["root"] == str(level())
    assert [w["code"] for w in said["warnings"]] == ["LEVEL_MISSING"]
    code, out, _ = cli("tenant", "show", "globex", "--json")
    assert code == 0 and json.loads(out)["warnings"] == []


@pytest.mark.parametrize(
    "command",
    [
        ("archive", "acme"),
        ("settings", "acme"),
        ("set-colour", "acme", "pink"),
        ("set-promote-words", "acme", "Acme Retail"),
    ],
    ids=lambda command: command[0],
)
def test_a_command_on_the_tenant_keeps_no_run_there(away, cli, command):
    """The tenant list has what each of them reads or changes. Its run would be in the tenant's own
    history: that begins no new level."""
    code, out, err = cli("tenant", *command, "--json")
    assert code == 0, out + err
    assert "RUN_NOT_RECORDED" not in out


def test_another_tenant_has_nothing_to_do_with_it(away, cli):
    code, out, _ = cli("--tenant", "globex", "work", "list", "--json")
    assert code == 0 and json.loads(out)["warnings"] == []


# -- personal, which every tenant reads ------------------------------------------------------------


@pytest.fixture
def without_personal(tmp_path) -> Iterator[Session]:
    """A session in acme, which has a document and a lookup, as personal's folder is gone."""
    make_tenants("acme")
    with Session("acme") as s:
        ok(s.dispatch("docs.new", title="Plan"))
        ok(s.dispatch("lookups.set", name="currency", data="VND"))
        level("personal").rename(tmp_path / "away")
        yield s
        assert not level("personal").exists()


def left_out(result: ExecutionResult) -> dict[str, Any]:
    """`result` succeeded, with one warning: personal is left out, and where its folder goes."""
    (warning,) = ok(result).warnings
    assert warning.code == "LEVEL_MISSING" and "personal" in warning.message
    assert str(level("personal")) in str(warning.hint)
    return dict(result.report)


@pytest.mark.parametrize(
    ("operation", "params", "key"),
    [
        ("artifacts.search", {"text": "plan"}, "artifacts"),
        ("lookups.list", {}, "lookups"),
        ("docs.list", {}, "documents"),
    ],
)
def test_a_list_leaves_personal_out_and_says_so(without_personal, operation, params, key):
    assert len(left_out(without_personal.dispatch(operation, **params))[key]) == 1


@pytest.mark.parametrize("module", ["artifacts", "lookups"])
def test_a_doctor_says_that_personal_is_gone_and_that_it_can_t_put_it_back(
    without_personal, module
):
    (finding,) = left_out(without_personal.dispatch(f"{module}.doctor"))["findings"]
    assert finding["code"] == "LEVEL_MISSING"
    repaired = without_personal.dispatch(f"{module}.doctor", repair=True)
    assert [r["outcome"] for r in repaired.report["repaired"]] == ["failed"]
    assert repaired.errors[0].code == "LEVEL_MISSING"
    assert str(level("personal")) in str(repaired.errors[0].hint)


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("lookups.get", {"name": "personal:currency"}),
        ("docs.show", {"doc": "personal:Plan"}),
    ],
)
def test_what_is_asked_of_personal_by_name_is_refused(without_personal, operation, params):
    error = failed(without_personal.dispatch(operation, **params), "LEVEL_MISSING")
    assert "personal" in error.message


def test_a_call_at_personal_is_refused(without_personal):
    failed(without_personal.personal.dispatch("work.list"), "LEVEL_MISSING")


# -- a level whose folder is there, without its catalogs -------------------------------------------


def test_a_level_without_its_catalogs_folder_is_missing_too(tmp_path, cli):
    """toft makes the folder with the tenant, so it is never gone by itself: what was in it is
    somewhere else, and an empty answer would hide that."""
    make_tenants("acme")
    with Session("acme") as s:
        ok(s.dispatch("work.add", line="Call the bank"))
    catalogs = level() / "catalogs"
    catalogs.rename(tmp_path / "away")
    code, out, _ = cli("--tenant", "acme", "work", "list", "--json")
    (error,) = json.loads(out)["errors"]
    assert code != 0 and error["code"] == "LEVEL_MISSING"
    assert "catalogs" in error["message"] and str(catalogs) in error["hint"]
    with pytest.raises(HandlerError, match="catalogs"):
        toft.init(tenant="acme")
    assert not catalogs.exists()


# -- what is no missing level ----------------------------------------------------------------------


def test_a_new_tenant_has_no_catalog_and_is_not_missing(cli):
    make_tenants("acme")
    assert there() == ["catalogs", "files", "temp"]
    with Session("acme", record=False) as s:
        assert ok(s.dispatch("work.list")).report["total"] == 0
    code, out, _ = cli("tenant", "list", "--json")
    assert code == 0 and json.loads(out)["warnings"] == []


def test_a_catalog_that_is_gone_by_itself_is_one_that_was_never_made(tmp_path):
    make_tenants("acme")
    with Session("acme") as s:
        ok(s.dispatch("lookups.set", name="currency", data="VND"))
        ok(s.dispatch("work.add", line="Call the bank"))
    (level() / "catalogs" / "lookups.sqlite").unlink()
    with Session("acme") as s:
        assert ok(s.dispatch("lookups.list")).report["lookups"] == []
        assert ok(s.dispatch("work.list")).report["total"] == 1


def test_a_restore_that_was_killed_as_it_moved_the_level_is_finished_and_not_missing(tmp_path):
    """For a moment a restore has both folders elsewhere."""
    make_tenants("acme")
    with Session("acme") as s:
        ok(s.dispatch("work.add", line="Call the bank"))
    aside = level() / "replaced" / "before"
    stage = level() / RESTORE / "new"
    aside.mkdir(parents=True)
    stage.mkdir(parents=True)
    moves = [
        *({"source": f, "target": f"replaced/before/{f}"} for f in ("catalogs", "files")),
        *({"source": f"{RESTORE}/new/{f}", "target": f} for f in ("catalogs", "files")),
    ]
    journal: dict[str, Any] = {
        "state": State.MOVING, "backup": "b", "replaced": "before", "moves": moves,
    }  # fmt: skip
    (level() / RESTORE / JOURNAL).write_text(json.dumps(journal), encoding="utf-8")
    for folder in ("catalogs", "files"):
        (level() / folder).rename(stage / folder)
        (aside / folder).mkdir()
    context = TenantContext.at(toft_home(), "acme")
    assert not context.missing  # it is on its way
    with Session("acme", record=False) as s:
        assert ok(s.dispatch("work.list")).report["total"] == 1
