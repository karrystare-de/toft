"""A level's folders replaced whole or not at all (`toft.core.level_swap`), killed at every step."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from toft.core import level_swap
from toft.core.catalog import Catalog
from toft.core.errors import HandlerError
from toft.core.level_backup import Level
from toft.core.level_swap import Restore, Unfinished
from toft.core.locks import try_lock, unlock
from toft.core.tenant import TenantContext
from toft.testing import act_as_looked_up, ctrl_c_at

WINDOWS = sys.platform == "win32"
OLD = {"catalogs/vault.sqlite": "old", "files/raw/a.txt": "old", "files/raw/since.txt": "old"}
NEW = {"catalogs/vault.sqlite": "new", "files/raw/a.txt": "new"}
STORE = {"files/runtimes/store/x.whl": "a wheel"}

# A restore in a process of its own, that ends at its Nth change of the disk, before it makes it
KILLED = r"""
import os, sys
from pathlib import Path
from toft.core import level_swap
root, stop = Path(sys.argv[1]), int(sys.argv[2])
changes = {"os.rename", "os.mkdir", "os.remove", "os.rmdir"}
seen = 0

def audit(event, args):
    global seen
    if event == "open":
        path, _, flags = args
        change = isinstance(path, str) and str(root) in path and flags & (os.O_WRONLY | os.O_RDWR)
    else:
        change = event in changes
    if change:
        seen += 1
        if seen == stop:
            os._exit(9)

def restore():
    with level_swap.Restore.begin(root) as restore:
        (restore.catalogs / "vault.sqlite").write_text("new")
        (restore.files / "raw").mkdir(parents=True)
        (restore.files / "raw/a.txt").write_text("new")
        (restore.files / "runtimes/store").mkdir(parents=True)
        restore.close("acme-1")
        restore.keep("acme-2-replaced", {"secrets.tftvault": b"sealed"})
        restore.swap(["runtimes/store"])
        restore.finish()

sys.addaudithook(audit)
restore() if sys.argv[3] == "restore" else level_swap.settle(root)
"""


def killed(root: Path, stop: int, what: str = "restore") -> bool:
    """Run it, killed at change `stop`; whether it was (False: it had fewer changes)."""
    done = subprocess.run(
        [sys.executable, "-c", KILLED, str(root), str(stop), what], capture_output=True, text=True
    )
    assert done.returncode in (0, 9), done.stderr
    return done.returncode == 9


def fill(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


@pytest.fixture
def level(tmp_path) -> Path:
    root = tmp_path / "home/tenants/acme"
    fill(root, {**OLD, **STORE, "temp/trash/x": "trash"})
    return root


def held(root: Path) -> dict[str, str]:
    """What a call finds in the level, once the way in (`TenantContext`) let it in."""
    tenant = TenantContext("acme", root, None, False)
    tops = (tenant.catalog_path("vault").parent, tenant.files_root)
    found = {p.relative_to(root).as_posix(): p for top in tops for p in top.rglob("*")}
    return {name: p.read_text() for name, p in found.items() if p.is_file()}


def staged(root: Path) -> Restore:
    restore = Restore.begin(root)
    fill(restore.catalogs.parent, NEW)
    (restore.files / "runtimes/store").mkdir(parents=True)  # as a copy leaves a package store
    return restore


# -- the way through ------------------------------------------------------------------------------


def test_the_new_level_is_in_place_and_the_old_one_is_kept(level):
    with staged(level) as restore:
        assert held(level) == {**OLD, **STORE}  # staging changes nothing
        restore.close("acme-1")
        restore.keep("acme-2-replaced", {"secrets.tftvault": b"sealed"})
        restore.swap(["runtimes/store"])
        restore.finish()
    assert held(level) == {**NEW, **STORE}  # the package store moved over
    [aside] = level_swap.replaced(level)
    assert aside.name == "acme-2-replaced"
    kept = {p.relative_to(aside).as_posix() for p in aside.rglob("*") if p.is_file()}
    assert kept == {*OLD, "secrets.tftvault"}
    assert (level / "temp/trash/x").read_text() == "trash"
    assert sorted(p.name for p in (level / "restore").iterdir()) == ["lock"]
    assert level_swap.unfinished(level) is None


class Runs(Catalog):
    NAME = "runs"
    MIGRATIONS = ("CREATE TABLE runs (id TEXT)",)


def test_what_the_restoring_thread_keeps_open_goes_on_in_the_new_level(level):
    """The restore's own run: its history is open from its start to its end."""
    at, aside = "catalogs/runs.sqlite", level / "replaced/acme-2-replaced"
    with Runs(level / at).kept() as history, staged(level) as restore:
        history.execute("INSERT INTO runs VALUES ('began')")
        with Runs(restore.catalogs / "runs.sqlite") as new:
            new.execute("INSERT INTO runs VALUES ('handed over')")
        restore.close("acme-1")
        restore.keep(aside.name, {})
        restore.swap()
        restore.finish()
        history.execute("INSERT INTO runs VALUES ('ended')")
    for root, ids in ((level, ["handed over", "ended"]), (aside, ["began"])):
        with Runs(root / at) as catalog:
            assert [r["id"] for r in catalog.query("SELECT id FROM runs")] == ids


def test_a_level_with_nothing_yet_gets_the_new_one(tmp_path):
    root = tmp_path / "home/tenants/acme"
    root.mkdir(parents=True)
    with staged(root) as restore:
        restore.close("acme-1")
        restore.keep("acme-2-replaced", {})
        restore.swap(["runtimes/store"])
        restore.finish()
    assert held(root) == NEW


@pytest.mark.parametrize("stage", ["holds files", "is not there"])
def test_a_package_store_moves_only_to_an_empty_folder_of_its_name(level, stage):
    """Nothing that is staged is deleted for it, whatever it is called."""
    with staged(level) as restore:
        if stage == "holds files":
            fill(restore.files, {"runtimes/store/kept.txt": "kept"})
        else:
            (restore.files / "runtimes/store").rmdir()
        restore.close("acme-1")
        restore.keep("acme-2-replaced", {})
        restore.swap(["runtimes/store", "raw", "../../files", "gone"])
        restore.finish()
    kept = {"files/runtimes/store/kept.txt": "kept"} if stage == "holds files" else {}
    assert held(level) == {**NEW, **kept}
    [aside] = level_swap.replaced(level)
    assert (aside / "files/runtimes/store/x.whl").read_text() == "a wheel"


def test_leaving_before_the_swap_leaves_the_level_as_it_was(level):
    with pytest.raises(ZeroDivisionError), staged(level) as restore:
        restore.close("acme-1")
        restore.keep("acme-2-replaced", {"secrets.tftvault": b"sealed"})
        raise ZeroDivisionError
    assert held(level) == {**OLD, **STORE}
    assert level_swap.replaced(level) == []


def test_ctrl_c_as_the_level_is_closed_leaves_it_to_no_later_call(level):
    """Left there, this notebook would take every later restore for its own, and read the level as
    another process changes it."""
    restore = staged(level)
    with ctrl_c_at(lambda: bool(level_swap._inside.get()) and not got.pressed) as got, restore:
        restore.close("acme-1")
    assert got.stopped and level_swap._inside.get() is None
    assert held(level) == {**OLD, **STORE}


def test_leaving_after_the_swap_says_that_the_secrets_are_not_back(level):
    with pytest.raises(ZeroDivisionError), staged(level) as restore:
        restore.close("acme-1")
        restore.keep("acme-2-replaced", {})
        restore.swap()
        raise ZeroDivisionError
    assert held(level) == NEW and level_swap.unfinished(level) == Unfinished("acme-1")
    with staged(level) as restore:  # the next restore that ends clears it
        restore.close("acme-1")
        restore.keep("acme-3-replaced", {})
        restore.swap()
        restore.finish()
    assert level_swap.unfinished(level) is None
    assert [p.name for p in level_swap.replaced(level)] == ["acme-2-replaced", "acme-3-replaced"]


def test_a_restore_that_brings_no_secrets_back_waits_for_its_settings_alone(level):
    """Its owner lost the passphrase, so nobody may tell them to give it. What is still to do is
    done by the same command, with what keeps it from asking."""
    with pytest.raises(ZeroDivisionError), staged(level) as restore:
        restore.close("acme-1", secrets=False)
        restore.keep("acme-2-replaced", {})
        restore.swap()
        raise ZeroDivisionError
    left = level_swap.unfinished(level)
    assert left == Unfinished("acme-1", secrets=False)
    assert left.waits_for == "settings"
    assert left.command == "toft backup restore acme-1 --without-secrets"


@pytest.mark.parametrize("journal", ["its own", "its copy"])
def test_a_killed_restore_says_whether_secrets_were_to_come_back(level, capsys, journal):
    half_moved(level, 2, secrets=False)
    if journal == "its copy":
        (level / "restore/journal.json").write_bytes(b"")
    assert held(level) == {**NEW, **STORE}
    assert level_swap.unfinished(level) == Unfinished("acme-1", secrets=False)
    said = capsys.readouterr().err
    assert "finished but for its settings" in said and "secrets and" not in said
    assert "toft backup restore acme-1 --without-secrets" in said


def test_a_journal_of_an_older_toft_waits_for_its_secrets(level):
    """It says nothing of them: they were always to come back then."""
    half_moved(level, 2)
    journal = level / "restore/journal.json"
    body = json.loads(journal.read_text("utf-8"))
    del body["secrets"]
    journal.write_text(json.dumps(body), "utf-8")
    assert held(level) == {**NEW, **STORE}
    left = level_swap.unfinished(level)
    assert left == Unfinished("acme-1") and left.waits_for == "secrets and settings"
    assert left.command == "toft backup restore acme-1"


# -- killed ---------------------------------------------------------------------------------------


def test_a_restore_killed_at_any_step_leaves_the_old_level_or_the_new_one(tmp_path):
    """Every change of the disk that a restore makes, one after the other."""
    outcomes = []
    for stop in range(1, 200):
        root = fill(tmp_path / str(stop) / "tenants/acme", {**OLD, **STORE})
        if not killed(root, stop):
            break
        found = held(root)
        old = found == {**OLD, **STORE}
        assert old or found == {**NEW, **STORE}, f"killed at change {stop}: {found}"
        assert not (root / "restore/journal.json").exists()
        # as it was: nothing set aside; replaced: all of it is, and it can be told
        assert len(level_swap.replaced(root)) == (0 if old else 1), stop
        done = not old and level_swap.unfinished(root) is None
        outcomes.append("old" if old else "new" if done else "new but its secrets")
        with staged(root) as again:  # and the next restore works
            again.close("acme-1")
            again.keep("acme-9-replaced", {})
            again.swap()
            again.finish()
        assert held(root) == NEW
    else:
        pytest.fail("it never got to its end")
    assert outcomes == sorted(outcomes, key=["old", "new but its secrets", "new"].index)
    assert set(outcomes) >= {"old", "new but its secrets"}


@pytest.mark.parametrize("renamed", [0, 1, 2, 3, 4])
def test_a_settle_killed_at_any_step_is_settled_by_the_next(tmp_path, renamed):
    """The restorer dies after `renamed` of its renames, then whoever settles it dies too."""
    for stop in range(1, 50):
        root = fill(tmp_path / str(stop) / "tenants/acme", {**OLD, **STORE})
        half_moved(root, renamed)
        died = killed(root, stop, "settle")
        assert held(root) == {**NEW, **STORE}, stop
        assert level_swap.unfinished(root) == Unfinished("acme-1")
        if not died:
            return
    pytest.fail("it never got to its end")


def half_moved(root: Path, renamed: int, *, secrets: bool = True) -> None:
    """The level as a restorer that died after `renamed` renames left it."""
    restore = staged(root)
    real, calls = level_swap.rename_folder, []

    def rename(source: Path, target: Path) -> None:
        if len(calls) == renamed:
            raise KeyboardInterrupt
        calls.append(source)
        real(source, target)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(level_swap, "rename_folder", rename)
        restore.close("acme-1", secrets=secrets)
        restore.keep("acme-2-replaced", {})
        with pytest.raises(KeyboardInterrupt):
            restore.swap(["runtimes/store"])
            raise KeyboardInterrupt
    level_swap._inside.set(None)
    unlock(restore._lock)


# -- a program has a file open ---------------------------------------------------------------------


def refusing(monkeypatch, *names: str) -> None:
    """Renames of these (their last two names) are refused, as Windows refuses them."""
    monkeypatch.setattr(level_swap, "RENAME_S", 0.0)
    real = level_swap.os.rename

    def rename(source, target):
        if any(Path(source).as_posix().endswith(n) for n in names):
            raise PermissionError(13, "Access is denied")
        real(source, target)

    monkeypatch.setattr(level_swap.os, "rename", rename)


@pytest.mark.parametrize("refused", ["acme/catalogs", "acme/files", "new/catalogs", "new/files"])
def test_a_refused_rename_undoes_the_ones_before(level, monkeypatch, refused):
    refusing(monkeypatch, refused)
    with pytest.raises(HandlerError) as failed, staged(level) as restore:
        restore.close("acme-1")
        restore.keep("acme-2-replaced", {})
        restore.swap(["runtimes/store"])
    assert failed.value.code == "LEVEL_IN_USE"
    assert held(level) == {**OLD, **STORE} and level_swap.replaced(level) == []


@pytest.mark.skipif(not WINDOWS, reason="only Windows refuses to rename what is open")
def test_a_file_open_in_another_program_is_level_in_use(level, monkeypatch):
    monkeypatch.setattr(level_swap, "RENAME_S", 0.2)
    with (
        open(level / "files/raw/a.txt"),
        pytest.raises(HandlerError) as failed,
        staged(level) as restore,
    ):
        restore.close("acme-1")
        restore.keep("acme-2-replaced", {})
        restore.swap()
    assert failed.value.code == "LEVEL_IN_USE"
    assert held(level) == {**OLD, **STORE}


def test_a_package_store_that_cannot_move_is_made_again(level, monkeypatch):
    refusing(monkeypatch, "runtimes/store")
    with staged(level) as restore:
        restore.close("acme-1")
        restore.keep("acme-2-replaced", {})
        restore.swap(["runtimes/store"])
        restore.finish()
    assert held(level) == NEW and (level / "files/runtimes/store").is_dir()


def test_a_level_that_can_go_neither_way_is_said_and_mixed_by_nobody(level, monkeypatch):
    """Renamed half, and now no rename goes: nothing opens it, until the program is closed."""
    half_moved(level, 1)
    with monkeypatch.context() as blocked:
        refusing(blocked, "acme/files", "acme-2-replaced/catalogs")
        with pytest.raises(HandlerError) as failed:
            held(level)
        assert failed.value.code == "LEVEL_HALF_RESTORED"
        assert not (level / "catalogs").exists()  # and no empty catalog is made
    assert held(level) == {**NEW, **STORE}


@pytest.mark.parametrize(
    "journal",
    [
        "nonsense",
        "{}",
        '{"state": "moving", "backup": "x", "replaced": "y", "moves": [{"source": "../..", '
        '"target": "a"}]}',
        '{"state": "moving", "backup": "x", "replaced": "y", "moves": [{"source": "C:/x", '
        '"target": "a"}]}',
    ],
)
def test_a_journal_toft_did_not_write_moves_nothing(level, journal):
    fill(level, {"restore/journal.json": journal, "../outside/a.txt": "outside"})
    assert held(level) == {**OLD, **STORE}
    assert not (level / "restore/journal.json").exists()
    assert (level / "../outside/a.txt").read_text() == "outside"


# -- a journal a failing disk took -----------------------------------------------------------------

GARBAGE = [b"", b"\0" * 300, b"{half", b'{"state": "verifying", "backup": "x", "moves": []}']


@pytest.mark.parametrize("garbage", GARBAGE)
@pytest.mark.parametrize("renamed", [0, 1, 2, 3, 4])
def test_without_its_journal_a_killed_restore_is_finished_all_the_same(level, renamed, garbage):
    half_moved(level, renamed)
    (level / "restore/journal.json").write_bytes(garbage)
    assert held(level) == {**NEW, **STORE}
    assert level_swap.unfinished(level) == Unfinished("acme-1")
    assert sorted(p.name for p in (level / "restore").iterdir()) == ["lock", "unfinished.json"]
    [aside] = level_swap.replaced(level)
    assert (aside / "files/raw/since.txt").read_text() == "old"


@pytest.mark.parametrize("garbage", GARBAGE)
def test_without_its_journal_a_restore_killed_before_its_renames_is_undone(level, garbage):
    restore = staged(level)
    restore.close("acme-1")
    restore.keep("acme-2-replaced", {"secrets.tftvault": b"sealed"})
    level_swap._inside.set(None)
    unlock(restore._lock)
    (level / "restore/journal.json").write_bytes(garbage)
    assert held(level) == {**OLD, **STORE}
    assert level_swap.replaced(level) == [] and level_swap.unfinished(level) is None


def test_a_refused_restore_is_not_made_after_all_when_its_journal_is_lost(level, monkeypatch):
    """The owner was told that nothing was changed."""
    with monkeypatch.context() as mp:
        refusing(mp, "new/files")
        with pytest.raises(HandlerError) as failed, staged(level) as restore:
            restore.close("acme-1")
            restore.keep("acme-2-replaced", {})
            write, lost = restore._write, []

            def losing(journal) -> None:
                write(journal)
                if journal.state is level_swap.State.CLOSED:
                    (level / "restore/journal.json").write_bytes(b"")
                    lost.append(journal)

            mp.setattr(restore, "_write", losing)
            restore.swap()
    assert failed.value.code == "LEVEL_IN_USE" and lost
    assert held(level) == {**OLD, **STORE}


def test_with_the_copy_lost_too_the_hint_says_what_to_do_by_hand(level):
    half_moved(level, 1)
    for journal in ("restore/journal.json", "restore/new/journal.json"):
        (level / journal).write_bytes(b"")
    with pytest.raises(HandlerError) as failed:
        held(level)
    error = failed.value
    assert error.code == "LEVEL_HALF_RESTORED" and not (level / "catalogs").exists()
    for named in ("replaced", "restore/new", "restore/journal.json"):
        assert str(level / named) in error.hint
    (level / "replaced/acme-2-replaced/catalogs").rename(level / "catalogs")  # as it says
    (level / "restore/journal.json").unlink()
    assert held(level) == {**OLD, **STORE}


def test_with_the_copy_lost_too_but_nothing_renamed_the_level_opens(level):
    half_moved(level, 0)
    for journal in ("restore/journal.json", "restore/new/journal.json"):
        (level / journal).write_bytes(b"")
    assert held(level) == {**OLD, **STORE}


@pytest.mark.parametrize("name", ["acme-0-replaced", "../files", "..", "."])
def test_a_journal_deletes_no_level_that_was_set_aside(level, name):
    """Nor anything else, whatever it says the restore had made."""
    fill(level, {"replaced/acme-0-replaced/catalogs/vault.sqlite": "older"})
    journal = {"state": "closed", "backup": "acme-1", "replaced": name, "moves": []}
    fill(level, {"restore/journal.json": json.dumps(journal)})
    assert held(level) == {**OLD, **STORE}
    kept = level / "replaced/acme-0-replaced/catalogs/vault.sqlite"
    assert kept.read_text() == "older"


# -- who else is there ----------------------------------------------------------------------------


def test_a_closed_level_is_waited_for_then_refused(level, monkeypatch):
    monkeypatch.setattr(level_swap, "WAIT_S", 0.2)
    refused: list[str] = []

    def other() -> None:  # another thread's call: another request of the console, say
        with pytest.raises(HandlerError) as failed:
            held(level)
        refused.append(failed.value.code)

    with staged(level) as restore:
        restore.close("acme-1")
        assert held(level) == {**OLD, **STORE}  # the restorer's own calls go in
        call = threading.Thread(target=other)
        call.start()
        call.join()
    assert refused == ["LEVEL_BEING_RESTORED"]


def test_a_call_that_waited_finds_the_new_level(level):
    found: list[dict[str, str]] = []
    with staged(level) as restore:
        restore.close("acme-1")
        call = threading.Thread(target=lambda: found.append(held(level)))
        call.start()
        time.sleep(0.2)
        assert found == []
        restore.keep("acme-2-replaced", {})
        restore.swap()
        restore.finish()
        call.join()
    assert found == [NEW]


def test_one_restore_of_a_level_runs_at_a_time(level):
    with staged(level), pytest.raises(HandlerError) as failed:
        Restore.begin(level)
    assert failed.value.code == "RESTORE_RUNNING"
    lock = try_lock(level / "restore/lock")
    assert lock is not None  # let go of with the block
    unlock(lock)


def test_the_journal_is_read_as_it_was_written(level):
    with staged(level) as restore:
        restore.close("personal-2026-12-20T0805-2")
        restore.keep("personal-2026-12-20T0806-replaced", {})
        written = json.loads((level / "restore/journal.json").read_bytes())
        assert written["state"] == "closed"
        assert level_swap.Journal.read(level / "restore/journal.json") == restore._journal


@pytest.mark.skipif(sys.platform != "win32", reason="how Windows says where a file is")
@pytest.mark.parametrize("after", [False, True], ids=["as it is asked", "right after"])
def test_a_level_that_goes_as_toft_looks_keeps_its_key_and_its_origin(tmp_path, monkeypatch, after):
    """The key tells a restore its own level; the origin tells a backup whose it is."""
    root, gone = tmp_path / "acme", tmp_path / "gone"
    root.mkdir()
    for of in (level_swap._key, lambda root: Level("acme", root, tmp_path).origin):
        was = of(root)
        with monkeypatch.context() as m:
            act_as_looked_up(m, root, lambda: root.rename(gone), after=after)
            assert of(root) == was and gone.exists()
        gone.rename(root)
