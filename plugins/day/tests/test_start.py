"""The part `start` of the day ("Start here"): which of the four things that make a new tenant
ready for work are there, each told by what there is and never by what was pressed."""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts.linked import Copies
from toft.contracts import Status
from toft.core.ages import stamp
from toft.core.level_backup import Level
from toft.core.level_swap import Unfinished
from toft.core.tenant import read_tenants, toft_home
from toft.dispatch import Outcome
from toft.runs.latest import LatestRuns
from toft.storage.browsing import Browse
from toft.storage.handlers import ListScopes
from toft.testing import (
    MemorySecrets,
    add_profile,
    answer_prompts,
    inline_session,
    tenant_command,
)
from toft.vault import VaultConfig, portable
from toft.vault.handlers import Test as ProfileTest
from toft.vault.overview import Overview

from .conftest import MODULES, damage, ok, refused, show

LINES = ["profile", "lake", "personal", "backup"]
PASSPHRASE = "one for the tests"


@pytest.fixture(autouse=True)
def backups(tmp_path, monkeypatch) -> Path:
    """Where the level's backups go: a folder that is not there yet, and that nobody chose."""
    folder = tmp_path / "backups"
    monkeypatch.setattr("toft_backup.configs.DEFAULT_DIR", str(folder))
    monkeypatch.delenv("TOFT_BACKUP_DIR", raising=False)
    monkeypatch.setattr(portable, "LOG2_N", min(portable.LOG2_N_ACCEPTED))  # a quick key
    return folder


def start(s: Any, **params: Any) -> dict[str, Any]:
    return dict(show(s, "start", wide=True, **params)["start"])


def line(s: Any, name: str) -> dict[str, Any]:
    return next(one for one in start(s)["lines"] if one["line"] == name)


def test_an_empty_tenant_lacks_all_four_and_each_says_its_whole_command(s):
    said = start(s)
    assert [(one["line"], one["state"]) for one in said["lines"]] == [
        (name, "missing") for name in LINES
    ]
    assert (said["shows"], said["there"], said["total"]) == (True, 0, 4)
    assert [one["command"] for one in said["lines"]] == [
        "toft --tenant t vault add",
        "toft --tenant t storage create --kind lake",
        "toft --tenant t use",
        "toft --tenant t backup create",
    ]


def test_it_records_nothing_and_makes_no_catalog(s):
    there = lambda: sorted(p.name for p in (toft_home() / "tenants" / "t").rglob("*"))  # noqa: E731
    before = there()
    assert "vault.sqlite" not in before and "storage.sqlite" not in before
    start(s)
    show(s, "start")
    assert there() == before


def test_a_profile_is_there_once_it_was_added_and_says_what_it_lacks(s):
    known = {"host": "db", "service": "x", "user": "reader"}
    add_profile(s, "erp", "oracle", environment="dev", settings=known)
    said = line(s, "profile")
    assert (said["state"], said["names"]) == ("there", ["erp (oracle, dev, no secret yet)"])
    assert said["lacks"] == "erp (no secret yet)"
    ok(s.dispatch("vault.edit", name="erp", secret="not a real one"))
    assert line(s, "profile")["names"] == ["erp (oracle, dev, never tested)"]
    add_profile(s, "bank", "postgres")
    add_profile(s, "crm", "sftp", secret="nor this", settings={"host": "db"})
    said = line(s, "profile")
    lacks = "no host, database, user or secret yet"
    assert said["names"] == [f"bank (postgres, {lacks})", "crm (sftp, no user yet)"]
    assert (said["total"], said["lacks"]) == (3, f"bank ({lacks}), and 2 more")
    assert "not a real one" not in json.dumps(start(s)) + json.dumps(show(s, "start"))


def went_through(s: Any, monkeypatch: Any, *names: str) -> None:
    """A test of each went through: what answers it is a stand-in."""
    monkeypatch.setattr(ProfileTest, "on_handle", lambda self, request: Outcome())
    for name in names:
        ok(s.dispatch("vault.test", name=name))


def test_a_profile_lacks_nothing_once_a_test_went_through(s, monkeypatch, clock):
    for name in ("bank", "crm", "erp"):
        add_profile(s, name, "sqlite", settings={"path": "files:x.db"})
    went_through(s, monkeypatch, "bank", "crm")
    said = line(s, "profile")  # what is not ready is named, though it is the last by its name
    assert said["names"] == ["erp (sqlite, never tested)", "bank (sqlite)"]
    assert said["lacks"] == "erp (never tested)"
    went_through(s, monkeypatch, "erp")
    said = line(s, "profile")
    assert (said["names"], said["lacks"]) == (["bank (sqlite)", "crm (sqlite)"], None)
    clock.later(seconds=1)
    ok(s.dispatch("vault.edit", name="erp", settings={"path": "files:y.db"}))
    assert line(s, "profile")["lacks"] == "erp (changed since its last test)"


def test_a_history_that_can_t_be_read_is_not_said_to_have_no_test(s, breaks, monkeypatch):
    add_profile(s, "erp", "sqlite", settings={"path": "files:x.db"})
    went_through(s, monkeypatch, "erp")
    breaks(LatestRuns)
    said = line(s, "profile")
    assert said["state"] == "there"
    assert said["lacks"] == "erp (whether a test went through can't be read)"


def test_a_profile_whose_secret_is_gone_or_whose_test_failed_says_so(clock):
    secrets = MemorySecrets()
    config = VaultConfig(secret_store=secrets)
    with inline_session(modules=MODULES, vault=config) as s:
        at = {"host": "nobody.invalid", "user": "ann"}  # no such place: nothing is connected to
        add_profile(s, "erp", "sftp", secret="not a real one", settings=at)
        assert s.dispatch("vault.test", name="erp").status is Status.FAILED
        assert line(s, "profile")["names"] == ["erp (sftp, its last test failed)"]
        clock.later(seconds=1)
        ok(s.dispatch("vault.edit", name="erp", settings={"user": "bo"}))
        changed = "erp (sftp, changed since its last test)"  # that test was of the one before
        assert line(s, "profile")["names"] == [changed]
        secrets.entries.clear()
        assert s.dispatch("vault.test", name="erp").status is Status.FAILED
        assert line(s, "profile")["names"] == ["erp (sftp, its secret is gone)"]


def test_a_profile_that_is_archived_is_not_there(s):
    add_profile(s, "erp", "oracle", secret="not a real one")
    ok(s.dispatch("vault.archive", name="erp"))
    assert line(s, "profile")["state"] == "missing"


def test_a_lake_is_there_until_it_is_archived_and_says_whether_it_has_tables(s):
    ok(s.dispatch("storage.create", scope="files", kind="folder"))
    assert line(s, "lake")["state"] == "missing"  # a scope that is no lake
    ok(s.dispatch("storage.create", scope="sales", kind="lake"))
    said = line(s, "lake")
    assert (said["state"], said["names"], said["note"]) == ("there", ["sales"], "no tables yet")
    import pyarrow as pa

    ok(s.dispatch("dataset.write", pa.table({"id": [1]}), table="sales.orders"))
    assert line(s, "lake")["note"] is None
    ok(s.dispatch("storage.mark", scope="sales", status="archived"))
    assert line(s, "lake")["state"] == "missing"


def folder_of(s: Any, scope: str) -> Path:
    return Path(ok(s.dispatch("storage.path", scope=scope))["path"])


def test_a_lake_whose_folder_is_gone_is_none_whatever_is_registered_in_it(s):
    import pyarrow as pa

    ok(s.dispatch("storage.create", scope="raw", kind="lake"))
    ok(s.dispatch("dataset.write", pa.table({"id": [1]}), table="raw.orders"))
    shutil.rmtree(folder_of(s, "raw"))
    said = line(s, "lake")
    assert (said["state"], said["names"], said["scope"]) == ("missing", [], "raw")
    assert said["note"] == "the folder of the lake raw is gone"
    assert start(s)["shows"] is True
    ok(s.dispatch("storage.create", scope="sales", kind="lake", alias="s1"))
    said = line(s, "lake")  # one that is there makes the line, and is the one it names
    assert (said["state"], said["names"], said["total"]) == ("there", ["s1"], 1)
    assert said["note"] == "the folder of the lake raw is gone"
    assert said["scope"] is None


def test_a_lake_that_nobody_may_look_into_is_neither_there_nor_missing(s, breaks):
    ok(s.dispatch("storage.create", scope="raw", kind="lake"))
    breaks(Browse, code="FOLDER_UNREADABLE")
    said = s.dispatch("day.show", parts=["start"], wide=True).report["start"]["lines"][1]
    assert said["state"] == "not_known"


def test_what_came_from_personal_is_told_by_its_copies(s, personal):
    ok(personal.dispatch("query.save", name="holidays", sql="SELECT 1", engine="sqlite"))
    ok(s.dispatch("query.save", name="mine", sql="SELECT 1", engine="sqlite"))
    assert line(s, "personal")["state"] == "missing"  # one of its own is none that was brought
    copy = ok(s.dispatch("tenant.use_here", name="personal:holidays"))
    said = line(s, "personal")
    assert (said["state"], said["names"], said["total"]) == ("there", ["holidays"], 1)
    assert said["type"] == "query"  # which screen has it
    ok(s.dispatch("artifacts.set_status", id=copy["id"], status="archived"))
    assert line(s, "personal")["state"] == "missing"


# -- the first backup ------------------------------------------------------------------------------


def back_up(s: Any) -> str:
    return str(ok(s.dispatch("backup.create", passphrase=PASSPHRASE))["name"])


def changed(folder: Path, name: str, **changes: Any) -> None:
    manifest = folder / name / "backup.json"
    body = json.loads(manifest.read_bytes()) | changes
    manifest.write_text(json.dumps(body), encoding="utf-8")


def test_the_first_backup_is_there_once_it_went_through(s, backups):
    back_up(s)
    said = line(s, "backup")
    assert (said["state"], said["note"]) == ("there", None)
    assert said["at"] <= stamp(datetime.now(UTC)) and said["size"]
    what = str(show(s, "start")["start"]["lines"][3]["what"])
    assert re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d, ", what), what


def test_a_backup_that_failed_is_none(s, backups):
    assert s.dispatch("backup.create", passphrase="").status is Status.FAILED
    assert line(s, "backup")["state"] == "missing"


def test_a_backup_that_lacks_something_does_not_count_and_says_so(s, backups):
    name = back_up(s)
    left = [{"path": "files/big.bin", "why": "x"}]
    changed(backups, name, left_out=left, left_out_count=1)
    note = line(s, "backup")["note"]
    assert note == "the last one is not whole: 1 file or folder is not in it"
    changed(backups, name, left_out=left, left_out_count=3)
    said = line(s, "backup")
    assert said["state"] == "missing"
    assert said["note"] == "the last one is not whole: 3 files or folders are not in it"
    whole = back_up(s)
    assert line(s, "backup")["state"] == "there", whole


@pytest.mark.parametrize("part", ["files.jsonl", "secrets.tftvault"])
def test_a_backup_that_lost_a_part_does_not_count(s, backups, part):
    """Nor one that lost its secrets alone: it brings back every login without its password."""
    (backups / back_up(s) / part).unlink()
    said = line(s, "backup")
    assert said["state"] == "missing"
    assert said["note"] == f"the last one is not whole: {part} is gone from its folder"


def test_a_backup_dated_later_than_now_does_not_count(s, backups):
    changed(backups, back_up(s), made_at="2999-01-01T00:00:00.000+00:00")
    said = line(s, "backup")
    assert said["state"] == "missing"
    assert said["note"] == "the last one is dated later than now, as a clock was wrong"
    assert "BACKUP_OLD" in [one.code for one in s.dispatch("backup.doctor").warnings]  # as doctor
    back_up(s)
    assert line(s, "backup")["at"] < "2999"


def test_a_backup_from_before_the_tenant_was_made_is_not_its_first(s, backups):
    changed(backups, back_up(s), made_at="2020-01-01T00:00:00.000+00:00")
    said = line(s, "backup")  # TOFT_HOME was begun again at the same place, say
    assert said["state"] == "missing"
    assert said["note"] == "the last one is from before this tenant was made"


def test_what_a_restore_set_aside_is_no_backup(s, backups):
    name = back_up(s)
    ok(s.dispatch("backup.restore", name=name, passphrase=PASSPHRASE))
    assert line(s, "backup")["state"] == "there"
    shutil.rmtree(backups / name)
    (kept,) = ok(s.dispatch("backup.list"))["backups"]
    assert kept["replaced"] is True
    assert line(s, "backup")["state"] == "missing"


def test_a_backup_of_another_level_of_that_name_is_not_this_one_s(s, backups):
    changed(backups, back_up(s), origin="another computer's")
    (listed,) = ok(s.dispatch("backup.list"))["backups"]
    assert listed["elsewhere"] is True
    assert line(s, "backup")["state"] == "missing"


def test_personal_s_backup_is_not_the_tenant_s(s, personal, backups):
    back_up(personal)
    assert line(s, "backup")["state"] == "missing"


# -- what can't be told ----------------------------------------------------------------------------


def test_a_folder_of_backups_that_is_not_there_is_no_sign_that_there_are_none(
    s, tmp_path, monkeypatch
):
    monkeypatch.setenv("TOFT_BACKUP_DIR", str(tmp_path / "unplugged"))
    result = s.dispatch("day.show", parts=["start"], wide=True)
    assert result.status is Status.PARTIAL and result.report["not_whole"] == ["start"]
    assert [one.code for one in result.warnings] == ["BACKUPS_NOT_THERE"]
    said = result.report["start"]["lines"][3]
    assert said["state"] == "not_known"
    assert said["why"].startswith(  # it was never there: nobody took a drive away
        "the folder that backups go to is not there yet. The first backup makes it: "
    )


def test_a_backup_that_can_t_be_read_is_neither_there_nor_missing(s, backups):
    (backups / back_up(s) / "backup.json").write_text("{", encoding="utf-8")
    result = s.dispatch("day.show", parts=["start"], wide=True)
    assert result.report["start"]["lines"][3]["state"] == "not_known"
    back_up(s)  # one that can be read settles it, and the other is told of beside it
    result = s.dispatch("day.show", parts=["start"], wide=True)
    said = result.report["start"]["lines"][3]
    assert said["state"] == "there" and "backup.json can't be read" in said["note"]
    assert result.status is Status.SUCCESS


def test_a_restore_that_is_not_finished_is_no_word_on_the_backup(s, backups, monkeypatch):
    ok(s.dispatch("backup.restore", name=back_up(s), passphrase=PASSPHRASE))
    monkeypatch.setattr(Level, "unfinished", lambda self: Unfinished("t-2026-12-01T0805"))
    assert [one.code for one in s.dispatch("backup.list").warnings] == ["RESTORE_UNFINISHED"]
    said = line(s, "backup")
    assert (said["state"], said["note"]) == ("there", None)


def test_the_newest_of_several_is_the_one_whose_day_is_said(s, backups):
    name = back_up(s)
    newest = line(s, "backup")["at"]
    made = next(one.created_at for one in read_tenants(toft_home()) if one.name == "t")
    shutil.copytree(backups / name, backups / "t-2026-01-01T0805")
    changed(backups, "t-2026-01-01T0805", made_at=made)  # the oldest that still counts
    said = line(s, "backup")
    assert (said["at"], said["total"]) == (newest, 2) and made < newest


@pytest.mark.parametrize(
    ("name", "handler"), [("profile", Overview), ("lake", ListScopes), ("personal", Copies)]
)
def test_a_line_that_can_t_be_read_says_so_and_the_others_stand(s, breaks, name, handler):
    breaks(handler)
    result = s.dispatch("day.show", parts=["start"], wide=True)
    assert result.status is Status.PARTIAL and result.report["not_whole"] == ["start"]
    lines = {one["line"]: one for one in result.report["start"]["lines"]}
    assert lines[name]["state"] == "not_known"
    assert lines[name]["why"] == "it can't be read. Mend it: toft doctor"
    assert [one["state"] for key, one in lines.items() if key != name] == ["missing"] * 3
    assert result.report["start"]["shows"] is True
    (told,) = result.warnings
    assert told.code == "BROKEN" and str(told.hint).startswith("Mend it: toft doctor")


def test_why_begins_with_a_name_as_it_is_written(s, backups):
    name = back_up(s)
    (backups / name / "backup.json").write_text("{", encoding="utf-8")
    said = s.dispatch("day.show", parts=["start"], wide=True).report["start"]["lines"][3]
    assert said["why"].startswith(f"{name}: ")


def test_a_vault_that_is_damaged_is_not_an_empty_one(s):
    add_profile(s, "erp", "oracle", secret="not a real one")
    damage("vault")
    result = s.dispatch("day.show", parts=["start"], wide=True)
    assert result.report["start"]["lines"][0]["state"] == "not_known"


def test_tables_that_can_t_be_counted_are_not_said_to_be_none(s, breaks):
    ok(s.dispatch("storage.create", scope="sales", kind="lake"))
    breaks("toft_dataset.manage.Tables")
    said = line(s, "lake")
    assert (said["state"], said["note"]) == ("there", None)


def test_a_toft_without_a_module_leaves_its_line_out(without):
    said = start(without("backup"))
    assert [one["line"] for one in said["lines"]] == LINES[:3] and said["total"] == 3


# -- when it shows ---------------------------------------------------------------------------------


def everything(s: Any, personal: Any) -> None:
    add_profile(s, "erp", "oracle", secret="not a real one")
    ok(s.dispatch("storage.create", scope="sales", kind="lake"))
    ok(personal.dispatch("query.save", name="holidays", sql="SELECT 1", engine="sqlite"))
    ok(s.dispatch("tenant.use_here", name="personal:holidays"))
    back_up(s)


def test_it_goes_when_all_four_are_there(s, personal, backups):
    everything(s, personal)
    said = start(s)
    assert (said["shows"], said["there"], said["total"]) == (False, 4, 4)
    shutil.rmtree(backups)
    assert start(s)["shows"] is True


def test_it_shows_while_something_is_missing_and_not_for_what_can_t_be_told(
    s, personal, backups, breaks
):
    everything(s, personal)
    breaks(ListScopes)
    said = dict(s.dispatch("day.show", parts=["start"], wide=True).report["start"])
    assert (said["shows"], said["there"], said["total"]) == (False, 3, 4)
    shutil.rmtree(backups)
    said = dict(s.dispatch("day.show", parts=["start"], wide=True).report["start"])
    assert (said["shows"], said["there"]) == (True, 2)


def test_all_of_it_there_says_what_one_of_them_still_needs(s, personal, backups, monkeypatch):
    everything(s, personal)
    ok(s.dispatch("vault.archive", name="erp"))
    add_profile(s, "crm", "sqlite", settings={"path": "files:x.db"})
    said = "All of it is there. Still to do: crm (never tested)"
    assert show(s, "start")["start"]["hint"] == said
    went_through(s, monkeypatch, "crm")
    assert show(s, "start")["start"]["hint"] == "All of it is there."


def test_personal_has_none(personal):
    issue = refused(personal.dispatch("day.show", parts=["start"]), "START_IN_TENANT")
    assert "toft --tenant NAME today start" in str(issue.hint)


def test_an_archived_tenant_shows_none(s):
    tenant_command("tenant.create", name="old")
    tenant_command("tenant.archive", name="old")
    with inline_session("old", modules=MODULES) as old:
        said = start(old)
    assert said["shows"] is False and said["there"] == 0


def test_the_day_has_it_only_when_it_is_asked_for(s):
    assert "start" not in show(s) and "start" not in show(s, "tasks")


def test_in_a_terminal_it_says_what_is_there_and_what_to_type(cli):
    code, out, _ = cli("storage", "create", "sales", "--kind", "lake")
    assert code == 0
    code, out, _ = cli("today", "start")
    assert code == 0
    for said in (
        "there: 1", "sales, no tables yet", "missing",
        "\n    toft --tenant acme vault add\n", "\n    toft --tenant acme use\n",
        "\n    toft --tenant acme backup create\n",
    ):  # fmt: skip
        assert said in out, (said, out)
    assert "storage create" not in out and "{" not in out


@pytest.mark.parametrize(
    ("typed", "asked"),
    [
        ("vault add", ["name", "platform"]),
        ("storage create --kind lake", ["scope"]),
        ("use", ["name"]),
    ],
)
def test_what_it_shows_asks_for_a_name_and_makes_nothing_without_one(
    cli, monkeypatch, typed, asked
):
    """What is copied from the card is pasted as it is."""
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "")  # the profile's secret
    prompts = answer_prompts(monkeypatch)
    code, _, err = cli(*typed.split(), tty=True)
    assert code != 0 and [one.split(" (")[0] for one in prompts] == asked, (prompts, err)
    _, out, _ = cli("today", "start")
    assert "there: 0" in out
