from __future__ import annotations

import shutil
import sys
import zipfile

import pytest

from toft_kit.bundle import build, default_target, git_state, source_sha256
from toft_kit.catalog import KitSource, get_kit
from toft_kit.errors import InvalidInput


def load(path):
    return get_kit(KitSource(path.parent, "override"), path.name)


def test_slim_zip_has_four_files_under_tool_folder(oracle_kit, tmp_path):
    r = build(oracle_kit, out_dir=tmp_path)
    assert r.path == tmp_path / "oracle-slim.zip"
    assert r.files == 4 and r.run_command == "uv run oracle.py"
    assert sorted(zipfile.ZipFile(r.path).namelist()) == [
        "oracle/.env",
        "oracle/README.md",
        "oracle/oracle.py",
        "oracle/pyproject.toml",
    ]


def test_out_dir_is_created_relative_to_cwd(oracle_kit, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = build(oracle_kit)
    assert r.path == tmp_path / "dist" / "oracle-slim.zip"


def test_build_refuses_existing_without_force(oracle_kit, tmp_path):
    build(oracle_kit, out_dir=tmp_path)
    with pytest.raises(InvalidInput) as e:
        build(oracle_kit, out_dir=tmp_path)
    assert e.value.code == "EXISTS"
    build(oracle_kit, out_dir=tmp_path, force=True)


def test_build_refuses_real_values(make_kit, tmp_path):
    kit = load(make_kit(files={".env": "DB_USER=scott\nDB_PASSWORD=tiger\nOK=\n"}))
    with pytest.raises(InvalidInput) as e:
        build(kit, out_dir=tmp_path / "out")
    assert e.value.code == "ENV_NOT_PLACEHOLDER"
    assert "DB_USER" in e.value.message
    assert "tiger" not in e.value.message and "scott" not in e.value.message
    assert not (tmp_path / "out").exists()


def test_zip_comment_records_git_state(oracle_kit, tmp_path):
    r = build(oracle_kit, out_dir=tmp_path)
    comment = zipfile.ZipFile(r.path).comment.decode()
    assert comment.startswith("kit:oracle mode=slim")
    assert f"commit={r.commit or '-'}" in comment
    assert f"dirty={str(r.dirty).lower()}" in comment


def test_dirty_tool_warns(make_kit_in_git_repo, tmp_path):
    kit = make_kit_in_git_repo()
    (kit.path / "demo.py").write_text("# changed\n", encoding="utf-8")
    r = build(kit, out_dir=tmp_path / "out")
    assert r.commit and r.dirty and any("uncommitted" in w for w in r.warnings)


def test_clean_tool_has_commit_and_no_warning(make_kit_in_git_repo, tmp_path):
    kit = make_kit_in_git_repo()
    r = build(kit, out_dir=tmp_path / "out")
    assert r.commit and len(r.commit) == 64 and not r.dirty and r.warnings == ()


def test_git_state_without_git(monkeypatch, tmp_path):
    monkeypatch.setattr("toft_kit.bundle.find_program", lambda _: None)
    assert git_state(tmp_path) == (None, False)


def test_default_target_on_unsupported_os(oracle_kit, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert default_target() is None
    assert build(oracle_kit, out_dir=tmp_path).target is None  # slim needs no target


def test_with_client_requires_package_mode(oracle_kit, tmp_path):
    with pytest.raises(InvalidInput) as e:
        build(oracle_kit, out_dir=tmp_path, with_client=True)
    assert e.value.code == "CLIENT_NOT_ALLOWED"


def test_to_dict_is_json_ready(oracle_kit, tmp_path):
    d = build(oracle_kit, out_dir=tmp_path).to_dict()
    assert d["path"] == str(tmp_path / "oracle-slim.zip") and d["mode"] == "slim"
    assert isinstance(d["warnings"], list)


def test_tests_folder_is_allowed_and_never_bundled(make_kit, tmp_path):
    path = make_kit()
    (path / "tests").mkdir()
    (path / "tests" / "test_demo.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    r = build(load(path), out_dir=tmp_path / "out")
    names = zipfile.ZipFile(r.path).namelist()
    assert names and not [n for n in names if "/tests/" in n or n.endswith("test_demo.py")]


def test_declared_data_file_is_bundled(make_kit, tmp_path):
    path = make_kit(files={"rules.toml": "x = 1\n"}, kit={"data": ["rules.toml"]})
    r = build(load(path), out_dir=tmp_path / "out")
    names = zipfile.ZipFile(r.path).namelist()
    assert any(n.endswith("/rules.toml") or n == "rules.toml" for n in names)


def test_what_a_zip_is_made_from_has_one_hash(make_kit):
    """Two zips of one kit are the same one while nothing that goes into them changed."""
    folder = make_kit(files={"README.md": "# Demo\n"})
    kit = load(folder)
    before = source_sha256(kit)
    assert source_sha256(load(folder)) == before
    for name in (".env", "demo.py", "pyproject.toml", "README.md"):
        whole = (folder / name).read_bytes()
        (folder / name).write_bytes(whole + b"\n# another line\n")
        assert source_sha256(kit) != before, name
        (folder / name).write_bytes(whole)
    assert source_sha256(kit) == before
    other = folder.with_name("other")  # a copy is another kit: its name is all through its zip
    shutil.copytree(folder, other)
    assert source_sha256(load(other)) != before
