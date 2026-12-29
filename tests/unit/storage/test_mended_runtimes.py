"""A runtime, or the package store, that something outside toft damaged: its folder deleted by hand,
a package gone from its venv, a plugin gone from the checkout. What changes a runtime makes it good
again, and never fails as a bug. The fake uv is `test_env_ops.py`'s."""

# the fixtures of the tests beside it, and tests that take them
# ruff: noqa: F401, F811

from __future__ import annotations

import shutil
import tomllib
from pathlib import Path

import pytest

from toft.storage import envuv, projects

from .conftest import err, ok
from .test_env_ops import (
    CONFLICT,
    DEV,
    OPS,
    PYARROW,
    d,
    fake_checkout,
    make_envs,
    root,
    rt,
    runs,
    runtime_def,
    site_packages,
    store_root,
    users,
    uv,
)


def filled(d, **given) -> None:
    """Runtime dev, with the echo plugin unless `given` says what else."""
    make_envs(d)
    ok(rt(d, "env_add", **{"scope": DEV, "features": ["echo"], **given}))


# -- a folder deleted by hand ---------------------------------------------------------------


@pytest.mark.parametrize("op", ["env_sync", "env_reset", "env_add"])
def test_a_runtime_whose_folder_is_gone_is_built_again(d, uv, root, op):
    filled(d)
    shutil.rmtree(root)
    ok(rt(d, op, **OPS[op]))
    assert (root / ".venv").is_dir() and (root / "pyproject.toml").is_file()
    assert runtime_def(root).built_at is not None
    assert ok(rt(d, "env_status", scope=DEV))["built"]


@pytest.mark.parametrize("op", ["env_sync", "env_reset", "env_add", "env_remove", "env_download"])
def test_a_store_whose_folder_is_gone_is_filled_again(d, uv, root, store_root, op):
    filled(d, packages=["requests"])
    shutil.rmtree(store_root)
    given = {"packages": ["requests"]} if op == "env_add" else {}
    given = given or ({"scope": DEV, "features": ["echo"]} if op == "env_remove" else OPS[op])
    if op == "env_add":  # nothing new to add: the runtime itself is whole
        shutil.rmtree(root / ".venv")
        given["scope"] = DEV
    ok(rt(d, op, **given))
    assert PYARROW in users(store_root) and (store_root / "wheels" / PYARROW).is_file()


def test_both_folders_gone_are_made_again(d, uv, root, store_root):
    filled(d)
    shutil.rmtree(root.parent)
    ok(rt(d, "env_sync", scope=DEV))
    assert (root / ".venv").is_dir() and (store_root / "wheels" / PYARROW).is_file()


def test_what_only_looks_at_a_folder_that_is_gone_makes_none(d, uv, root, store_root):
    filled(d)
    shutil.rmtree(root.parent)
    seen = ok(rt(d, "env_status", scope=DEV))
    assert seen["built"] is False and seen["features"] == []
    assert ok(rt(d, "env_reset", scope=DEV, dry_run=True))["would_delete"] == []
    assert ok(rt(d, "env_gc_store", dry_run=True))["wheels"] == []
    e = err(rt(d, "env_doctor", scope=DEV), "RUNTIME_NOT_BUILT")
    assert "toft runtimes reset dev" in e.hint
    err(rt(d, "env_remove", scope=DEV, features=["echo"]), "NOT_IN_RUNTIME")
    assert ok(rt(d, "env_gc_store"))["removed"] == 0
    ok(rt(d, "trash", scope=DEV, dry_run=True))
    assert not root.exists()


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_store_whose_folder_is_gone_has_nothing_to_clean(d, uv, root, store_root, dry_run):
    filled(d)
    shutil.rmtree(store_root)
    report = ok(rt(d, "env_gc_store", dry_run=dry_run, keep_days=0))
    assert report["wheels"] == [] and report["dry_run"] is dry_run and report["bytes"] == 0
    assert not store_root.exists()


@pytest.mark.parametrize("cmd", ["export", "pip compile"])
def test_a_uv_that_ends_well_and_writes_nothing_is_no_bug_of_toft_s(d, uv, root, cmd, monkeypatch):
    """A program of that name that is no uv: `echo`, a wrapper that lost its words."""
    filled(d)
    monkeypatch.setattr(uv, "_" + cmd.replace(" ", "_"), lambda call: (0, ""))
    result = rt(d, "env_download", store=OPS["env_download"]["store"], packages=["requests"])
    e = err(result, "UV_FAILED")
    assert f"uv {cmd}" in e.message and "uv --version" in e.hint


def test_a_runtime_whose_folder_is_gone_can_be_trashed(d, uv, root, store_root):
    filled(d)
    shutil.rmtree(root.parent)
    ok(rt(d, "trash", scope=DEV))
    err(rt(d, "env_status", scope=DEV), "SCOPE_NOT_FOUND")


# -- a plugin that the checkout has no more ---------------------------------------------------


@pytest.fixture
def ck(tmp_path, monkeypatch):
    """A checkout with the plugins echo and db (oracle, mssql)."""
    return fake_checkout(tmp_path, monkeypatch)


def drop_extra(ck, extra: str) -> None:
    path = ck / "plugins/db/pyproject.toml"
    path.write_text(path.read_text("utf-8").replace(f"{extra} = []\n", ""), "utf-8")


GONE = {
    "a plugin": (lambda ck: shutil.rmtree(ck / "plugins/db"), ["echo"], "db[mssql,oracle]"),
    "an extra": (lambda ck: drop_extra(ck, "mssql"), ["db[oracle]", "echo"], "db[mssql]"),
}


@pytest.mark.parametrize("how", GONE)
@pytest.mark.parametrize("op", ["env_sync", "env_reset", "env_remove", "env_add"])
def test_what_the_checkout_has_no_more_is_left_out_and_named(d, uv, root, ck, how, op):
    filled(d, features=["echo", "db[mssql,oracle]"], packages=["requests"])
    goes, stay, gone = GONE[how]
    goes(ck)
    given = {"packages": ["requests"]} if op in ("env_remove", "env_add") else {}
    if op == "env_add":
        given = {"packages": ["editables"]}
    result = rt(d, op, scope=DEV, **given)
    assert ok(result)["features"] == stay
    assert list(runtime_def(root).features) == stay
    (said,) = [w for w in result.warnings if w.code == "FEATURE_GONE"]
    assert gone in said.message and "runtime dev" in said.message
    assert "toft runtimes install dev" in said.hint
    assert ok(rt(d, "env_status", scope=DEV))["stale"] == {}
    assert not rt(d, op, scope=DEV, **given).warnings or op == "env_remove"  # said once


def test_a_reset_s_dry_run_says_what_would_be_left_out(d, uv, root, ck):
    filled(d, features=["echo", "db"])
    shutil.rmtree(ck / "plugins/db")
    result = rt(d, "env_reset", scope=DEV, dry_run=True)
    assert ok(result)["features"] == ["echo"]
    assert [w.code for w in result.warnings] == ["FEATURE_GONE"]
    assert runtime_def(root).features == ("db", "echo")  # still


def test_what_is_gone_can_be_removed_by_its_name(d, uv, root, ck):
    filled(d, features=["echo", "db"])
    shutil.rmtree(ck / "plugins/db")
    result = rt(d, "env_remove", scope=DEV, features=["db"])
    assert ok(result)["removed"] == ["db"] and not result.warnings
    assert runtime_def(root).features == ("echo",)


def test_a_new_feature_that_the_checkout_has_not_is_refused_as_ever(d, uv, root, ck):
    filled(d)
    e = err(rt(d, "env_add", scope=DEV, features=["dba"]), "FEATURE_UNKNOWN")
    assert "Did you mean db?" in e.hint and runtime_def(root).features == ("echo",)


# -- a uv that is too old, and what a failure left as it was --------------------------------------

CHANGES = ("env_add", "env_remove", "env_sync", "env_reset", "env_download", "env_test")


def changed(result) -> bool:
    """Whether the failed operation says that it changed the runtime."""
    return result.report["changed"]


@pytest.mark.parametrize("op", CHANGES)
@pytest.mark.parametrize("says", ["uv 0.12.24 (b1b8c13 2026-10-08)", "uv 0.9.0"])
def test_a_uv_that_is_too_old_is_said_before_anything_changes(d, uv, root, op, says):
    filled(d)
    before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
    uv.says = says
    uv.exe_changed()
    calls = len(uv.calls)
    given = {"packages": ["requests"]} if op == "env_add" else {}  # what it has needs no uv
    result = rt(d, op, **{**OPS[op], **given})
    e = err(result, "UV_TOO_OLD")
    assert says.split()[1] in e.message and "0.13" in e.message
    assert "uv self update" in e.hint and "winget upgrade" in e.hint
    # a create says then that its runtime is kept, and how to finish it
    assert "run it again" not in e.hint and "nothing" not in e.hint
    assert not changed(result) and len(uv.calls) == calls
    assert {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()} == before


@pytest.mark.parametrize("says", ["uv 0.13.0", "uv 0.14.2 (abc)", "uv 1.0.0", "uv", "", "zebra 3"])
def test_a_uv_that_is_new_enough_or_does_not_say_its_version_goes_on(d, uv, says):
    uv.says = says
    filled(d)


def test_a_uv_is_asked_its_version_once(d, uv, monkeypatch):
    asked = []
    real = uv.__class__.__call__

    def counts(self, argv, **given):
        asked.extend(argv[1:] == ["--version"] and [argv] or [])
        return real(self, argv, **given)

    monkeypatch.setattr(uv.__class__, "__call__", counts)
    filled(d)
    ok(rt(d, "env_sync", scope=DEV))
    assert len(asked) == 1
    uv.exe_changed()  # updated meanwhile
    ok(rt(d, "env_sync", scope=DEV))
    assert len(asked) == 2


@pytest.mark.parametrize("op", ["env_add", "env_remove", "env_sync", "env_reset"])
def test_a_failure_before_the_runtime_is_touched_says_so(d, uv, root, store_root, op, monkeypatch):
    filled(d)
    given = {"packages": ["requests"]} if op == "env_add" else {}
    given = {**OPS[op], **given}
    whl = store_root / "wheels" / PYARROW
    kept = whl.read_bytes()
    whl.write_bytes(kept + b"x")  # something changed it
    result = rt(d, op, **given)
    assert err(result, "HASH_MISMATCH") and not changed(result)
    whl.write_bytes(kept)
    monkeypatch.setattr(projects, "find_uv", lambda: None)
    result = rt(d, op, **given)
    assert err(result, "NOT_INSTALLED") and not changed(result)
    assert (root / ".venv").is_dir()


@pytest.mark.parametrize(
    ("op", "cmd"), [("env_add", "add"), ("env_remove", "remove"), ("env_sync", "sync")]
)
def test_a_uv_that_failed_in_the_runtime_may_have_changed_it(d, uv, root, op, cmd):
    filled(d)
    given = {"packages": ["requests"]} if op == "env_add" else {}
    uv.fail[cmd] = (2, "error: Failed to install: x.whl\n  Caused by: Access is denied")
    result = rt(d, op, **{**OPS[op], **given})
    assert err(result, "UV_FAILED") and changed(result)
    uv.fail[cmd] = (1, CONFLICT)  # uv works out what goes in before it touches the venv
    result = rt(d, op, **{**OPS[op], **given})
    assert err(result, "ENV_CONFLICT") and not changed(result)


def test_a_reset_that_failed_after_its_delete_has_changed_the_runtime(d, uv, root):
    filled(d)
    uv.fail["sync"] = (1, CONFLICT)
    result = rt(d, "env_reset", scope=DEV)
    assert err(result, "ENV_CONFLICT") and changed(result) and not (root / ".venv").exists()


# -- a package gone from the venv -----------------------------------------------------------------


def take_away(root: Path, dist: str, how: str) -> Path:
    """Something outside toft takes `dist` away from the venv. Gives its folder there."""
    packages = site_packages(root)
    (info,) = packages.glob(f"{dist}-*.dist-info")
    if how == "a file":
        (packages / dist / "__init__.py").unlink()
    elif how == "a file cut off":
        (packages / dist / "__init__.py").write_text("x", encoding="utf-8")
    else:
        shutil.rmtree(packages / dist)
    if how == "all of it":
        shutil.rmtree(info)
    return packages / dist / "__init__.py"


HOWS = ("a file", "a file cut off", "its folder", "all of it")


@pytest.mark.parametrize("how", HOWS)
def test_an_install_of_what_the_runtime_has_puts_back_what_is_gone_of_it(d, uv, root, how):
    uv.own = {"toft-echo": ["pyarrow"]}
    filled(d, packages=["requests"])
    for asked, dist in (
        ({"features": ["echo"]}, "pyarrow"),
        ({"packages": ["requests"]}, "requests"),
    ):
        gone = take_away(root, dist, how)
        report = ok(rt(d, "env_add", scope=DEV, **asked))
        assert gone.read_text("utf-8") == "x = 1\n"
        assert (
            report["added"] == []
            and dist in report["note"]
            and "nothing to add" not in report["note"]
        )
        calls = len(uv.calls)
        assert "nothing to add" in ok(rt(d, "env_add", scope=DEV, **asked))["note"]
        assert len(uv.calls) == calls


def test_an_install_looks_only_at_what_is_asked_for(d, uv, root):
    uv.own = {"toft-echo": ["hatchling"], "toft-db": ["pyarrow"]}
    filled(d, features=["echo", "db"], packages=["requests"])
    take_away(root, "pyarrow", "its folder")
    calls = len(uv.calls)
    for asked in ({"features": ["echo"]}, {"packages": ["requests"]}, {"expires_after_days": 3}):
        assert "nothing to add" in ok(rt(d, "env_add", scope=DEV, **asked))["note"]
    assert len(uv.calls) == calls
    assert "pyarrow" in ok(rt(d, "env_add", scope=DEV, features=["db"]))["note"]


@pytest.mark.parametrize("op", ["env_sync", "env_add", "env_remove"])
@pytest.mark.parametrize("how", HOWS)
def test_a_change_of_the_runtime_puts_back_what_is_gone(d, uv, root, op, how):
    filled(d, packages=["requests"])
    gone = take_away(root, "pyarrow", how)
    given = {"env_add": {"packages": ["pytest"]}, "env_remove": {"packages": ["requests"]}}
    ok(rt(d, op, scope=DEV, **given.get(op, {})))
    assert gone.read_text("utf-8") == "x = 1\n"


def test_a_look_inside_names_what_is_not_whole(d, uv, root):
    filled(d, packages=["requests"])
    assert ok(rt(d, "env_status", scope=DEV))["damaged"] is None  # not looked: it takes longer
    assert ok(rt(d, "env_status", scope=DEV, look_inside=True))["damaged"] == []
    take_away(root, "pyarrow", "a file")
    take_away(root, "requests", "all of it")
    looked = ok(rt(d, "env_status", scope=DEV, look_inside=True))
    assert looked["damaged"] == ["pyarrow", "requests"]
    shutil.rmtree(root / ".venv")
    looked = ok(rt(d, "env_status", scope=DEV, look_inside=True))
    assert not looked["built"] and looked["damaged"] is None  # that it is not built says it


def test_the_checkout_asks_for_the_uv_that_a_runtime_needs():
    """uv says it by itself then, at the `uv sync` that installs toft."""
    meta = tomllib.loads((Path(__file__).parents[3] / "pyproject.toml").read_text("utf-8"))
    needed = ".".join(map(str, envuv.NEEDED))
    assert meta["tool"]["uv"]["required-version"] == f">={needed}"
