"""Files the toolkit rewrites are written whole or not at all (toft_kit.atomic): the synced
scripts, the generated READMEs and a bundle's .sha256."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from kit_samples import write_sample_toolkit
from toft_kit.atomic import write_text_atomic
from toft_kit.bundle import build
from tool_harness import load_path

REAL_REPLACE = os.replace


def _replace_fails(monkeypatch, suffix: str = "") -> None:
    def replace(src, dst):
        if str(dst).endswith(suffix):
            raise OSError("disk full")
        REAL_REPLACE(src, dst)

    monkeypatch.setattr(os, "replace", replace)


def _files(folder: Path) -> dict[str, bytes]:
    """The folder's files, without Python's bytecode caches: importing a script during the test
    may write those, and they are not what a write is judged by."""
    return {
        str(p.relative_to(folder)): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }


def test_a_write_replaces_the_file_with_lf_line_ends(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("old\n", encoding="utf-8")
    write_text_atomic(path, "new\nline\n")
    assert path.read_bytes() == b"new\nline\n"
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt"]


def test_a_failed_write_keeps_the_old_file_and_leaves_nothing_behind(tmp_path, monkeypatch):
    path = tmp_path / "a.txt"
    path.write_text("old\n", encoding="utf-8")
    _replace_fails(monkeypatch)
    with pytest.raises(OSError, match="disk full"):
        write_text_atomic(path, "new\n")
    assert path.read_text(encoding="utf-8") == "old\n"
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt"]


@pytest.fixture
def toolkit(tmp_path) -> Path:
    return write_sample_toolkit(tmp_path / "toolkit")


def test_sync_common_writes_atomically(toolkit, monkeypatch):
    script = toolkit / "tools" / "demo" / "demo.py"
    text = script.read_text(encoding="utf-8")
    script.write_text(text.replace("def load_env(", "def load_env_edited("), encoding="utf-8")
    before = _files(toolkit)
    sync_common = load_path("atomic_sync_common", toolkit / "template" / "sync_common.py")
    _replace_fails(monkeypatch)
    with pytest.raises(OSError, match="disk full"):
        sync_common.sync(check=False)
    assert _files(toolkit) == before


def test_gen_readmes_writes_atomically(toolkit, monkeypatch):
    readme = toolkit / "tools" / "demo" / "README.md"
    readme.write_text("old\n", encoding="utf-8")
    before = _files(toolkit)
    gen = load_path("atomic_gen_readmes", toolkit / "template" / "gen_readmes.py")
    _replace_fails(monkeypatch)
    with pytest.raises(OSError, match="disk full"):
        gen.sync(check=False)
    assert _files(toolkit) == before


def test_the_checksum_file_is_written_atomically(oracle_kit, tmp_path, monkeypatch):
    out = tmp_path / "dist"
    first = build(oracle_kit, out_dir=out)
    sums = first.path.with_name(first.path.name + ".sha256")
    sums.write_text("old\n", encoding="utf-8")
    _replace_fails(monkeypatch, suffix=".sha256")
    with pytest.raises(OSError, match="disk full"):
        build(oracle_kit, out_dir=out, force=True)
    assert sums.read_text(encoding="utf-8") == "old\n"
    assert sorted(p.name for p in out.iterdir()) == sorted([first.path.name, sums.name])
