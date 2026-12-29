"""`vault export` through the Dispatcher: the encrypted file, its refusals and the child's bytes
(ticket 19, criterion 9; import is test_imports.py)."""

from __future__ import annotations

import base64
import json
import os
import stat
import sys

import pytest

from toft.contracts import Status
from toft.core import scoped_paths
from toft.core.paths import home_hidden
from toft.runs.catalog import RunCatalog
from toft.testing import MemorySecrets, add_profile
from toft.vault import portable

from .conftest import (
    PASSPHRASE,
    SECRET,
    RefusingSecrets,
    ask,
    failed,
    no_leak,
    ok,
    run_rows,
    session,
    three_profiles,
)

pytestmark = pytest.mark.usefixtures("fast_kdf")


def test_export_writes_a_new_encrypted_file_of_the_active_profiles(tmp_path):
    out = tmp_path / "vault.tftvault"
    with session() as s:
        three_profiles(s)
        res = s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(out))
        report = ok(res)
        assert report == {"path": str(out), "profiles": 2, "needs_secret": []}
        ids = {n: ok(s.dispatch("vault.show", name=n))["id"] for n in ("erp", "plain")}
        no_leak(res, s)
        with RunCatalog.for_tenant(s.context) as cat:
            (run,) = cat.query("SELECT * FROM runs WHERE operation = 'vault.export'")
        params = json.loads(run["params_json"])
        assert params["passphrase"] == "<redacted>" and params["path"] == home_hidden(str(out))
        kept = json.loads(run["result_json"])["report"]
        assert kept == {"path": str(out), "profiles": 2}  # run history keeps path and count
    blob = out.read_bytes()
    assert blob.startswith(b"TFTVAULT") and SECRET.encode() not in blob
    assert sorted(p.name for p in tmp_path.iterdir()) == ["toft_home", "vault.tftvault"]
    got = portable.read(blob, PASSPHRASE)
    erp, plain = got.entries  # by name; the archived profile stays out
    assert (erp.id, plain.id) == (ids["erp"], ids["plain"])  # a restore keys secrets by id
    assert (erp.name, erp.secret, erp.environment, erp.settings) == (
        "erp",
        SECRET,
        "dev",
        {"host": "db1", "port": 1521},
    )
    assert (erp.connector, erp.classification) == ({"retries": 2}, "internal")
    assert (plain.name, plain.secret, plain.needs_secret) == ("plain", None, False)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_the_export_is_readable_by_its_owner_only(tmp_path):
    out = tmp_path / "vault.tftvault"
    with session() as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        ok(s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(out)))
    assert stat.S_IMODE(out.stat().st_mode) == 0o600


def test_export_refuses_an_existing_file_and_writes_nothing(tmp_path):
    out = tmp_path / "taken.tftvault"
    out.write_bytes(b"keep me")
    with session() as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        res = s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(out))
        e = failed(res, "FILE_EXISTS")
        assert "`path`" in e.message and "taken" not in e.message and "--path" in e.hint
        no_leak(res, s)
    assert out.read_bytes() == b"keep me"


@pytest.mark.parametrize("git", ["dir", "file"], ids=["repository", "linked worktree"])
def test_export_refuses_a_path_inside_a_git_worktree(tmp_path, git):
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    if git == "dir":
        (repo / ".git").mkdir()
    else:  # a linked worktree's .git is a file naming the real one
        (repo / ".git").write_text("gitdir: /elsewhere/.git/worktrees/repo\n", encoding="utf-8")
    with session() as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        res = s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(repo / "sub" / "v.bin"))
        e = failed(res, "PATH_IN_SOURCE_TREE")
        assert str(repo) not in e.message + e.hint and "outside" in e.hint
    assert not (repo / "sub" / "v.bin").exists()


def test_export_refuses_a_missing_folder(tmp_path):
    with session() as s:
        res = s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(tmp_path / "no" / "v"))
        failed(res, "FOLDER_NOT_FOUND")
    assert not (tmp_path / "no").exists()


@pytest.mark.parametrize("refusal", ["FILE_EXISTS", "PATH_IN_SOURCE_TREE", "FOLDER_NOT_FOUND"])
def test_each_path_refusal_comes_before_any_secret_is_read(tmp_path, refusal):
    secrets = RefusingSecrets()
    path = {
        "FILE_EXISTS": tmp_path / "taken",
        "PATH_IN_SOURCE_TREE": tmp_path / "repo" / "v",
        "FOLDER_NOT_FOUND": tmp_path / "no" / "v",
    }[refusal]
    (tmp_path / "taken").write_bytes(b"x")
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    with session(secrets=secrets) as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        secrets.refuse.add("get")  # a read of any secret would fail the call another way
        failed(s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(path)), refusal)


def test_export_at_the_top_level_needs_a_path(s):
    add_profile(s, "erp", "echo", secret=SECRET)
    res = s.dispatch("vault.export", passphrase=PASSPHRASE)
    e = failed(res, "EXPORT_PATH_REQUIRED")
    assert "toft vault export --path FILE" in e.hint
    no_leak(res, s)


def test_an_empty_passphrase_is_refused(tmp_path, s):
    res = s.dispatch("vault.export", passphrase="", path=str(tmp_path / "v"))
    e = failed(res, "INVALID_PARAMS")
    assert "--passphrase -" in e.hint
    assert not (tmp_path / "v").exists()


def test_export_refuses_a_path_in_toft_home(s):
    from toft.core.tenant import toft_home

    res = s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(toft_home() / "v"))
    failed(res, "INSIDE_TOFT_HOME")
    assert not (toft_home() / "v").exists()


def test_a_child_export_returns_the_bytes_and_no_run_keeps_them(s):
    """Backup is export's child: it gets the encrypted bytes as the call's value, which the
    Dispatcher never records."""
    three_profiles(s)
    res = ask(s, "vault.export", passphrase=PASSPHRASE)
    assert ok(res) == {"path": None, "profiles": 2, "needs_secret": []}
    blob = res.value
    assert isinstance(blob, bytes) and blob.startswith(b"TFTVAULT")
    assert [e.name for e in portable.read(blob, PASSPHRASE).entries] == ["erp", "plain"]
    rows = run_rows(s)
    assert '"vault.export"' in rows
    assert blob.hex()[:32] not in rows and repr(blob)[:40] not in rows
    assert base64.b64encode(blob).decode()[:32] not in rows  # nor as JSON would carry it
    no_leak(res, s)


def _staged(name: str) -> bool:
    base = os.path.basename(name)
    return base.startswith(".") and base.endswith(".tmp")


@pytest.mark.parametrize("step", ["stage", "move"])
def test_a_write_that_fails_leaves_neither_the_file_nor_its_stage(tmp_path, monkeypatch, step):
    """The export stages beside the target, then moves it. A folder that refuses either (a
    protected or synced folder, a file another program holds) is EXPORT_NOT_WRITTEN, naming
    the param and the error's type, and leaves nothing behind."""
    folder = tmp_path / "out"
    folder.mkdir()
    target = folder / "v.tftvault"
    real_replace, real_open = os.replace, os.open

    def refuse_move(src, dst, **kwargs):
        if os.path.basename(dst) == target.name:
            raise PermissionError(13, f"denied {SECRET}")
        return real_replace(src, dst, **kwargs)

    def refuse_stage(path, flags, mode=0o777, **kwargs):
        if _staged(os.fspath(path)):
            raise PermissionError(13, f"denied {SECRET}")
        return real_open(path, flags, mode, **kwargs)

    with session() as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        if step == "move":
            monkeypatch.setattr(scoped_paths.os, "replace", refuse_move)
        else:
            monkeypatch.setattr(scoped_paths.os, "open", refuse_stage)
        res = s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(target))
        monkeypatch.undo()
        e = failed(res, "EXPORT_NOT_WRITTEN")
        assert "`path`" in e.message and str(folder) not in e.message
        assert "PermissionError" in e.message and "a folder you can write to" in e.hint
        no_leak(res, s)
    assert list(folder.iterdir()) == []  # no target, no staged .<id>.tmp


def test_a_profile_whose_secret_is_gone_is_exported_as_needs_secret(tmp_path):
    secrets = MemorySecrets()
    with session(secrets=secrets) as s:
        added = add_profile(s, "erp", "echo", secret=SECRET)
        del secrets.entries[("toft/t", added["id"])]
        res = s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(tmp_path / "v"))
        assert ok(res)["needs_secret"] == ["erp"]
        (w,) = res.warnings
        assert w.code == "NEEDS_SECRET" and "toft vault edit erp --secret -" in w.hint
        # run history kept "Set each one's secret: <redacted> vault edit erp ..."
        assert w.hint in run_rows(s)
    (erp,) = portable.read((tmp_path / "v").read_bytes(), PASSPHRASE).entries
    assert (erp.secret, erp.needs_secret) == (None, True)


def test_a_store_that_cannot_read_fails_the_export_and_writes_nothing(tmp_path):
    secrets = RefusingSecrets()
    with session(secrets=secrets) as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        secrets.refuse.add("get")
        res = s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(tmp_path / "v"))
        failed(res, "KEYRING_UNAVAILABLE")
        no_leak(res, s)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["toft_home"]


def test_the_facade_exports_too(tmp_path, s):
    add_profile(s, "erp", "echo", secret=SECRET)
    item = s.vault.export(passphrase=PASSPHRASE, path=str(tmp_path / "v"))
    assert item["profiles"] == 1 and item.result.status is Status.SUCCESS
    assert (tmp_path / "v").read_bytes().startswith(b"TFTVAULT")
