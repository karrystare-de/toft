"""The library's own ground: what a caller in another process's place (toft's plugin) needs of
it, and a zip that was not written by kit bundle."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from toft_kit import api
from toft_kit.bundle import CLIENT_ENV_BLOCK
from toft_kit.errors import KitError

COMMENT = b"kit:csvdoctor mode=slim target=- commit=- dirty=false kit=0.1.0"


def test_the_cache_a_caller_names_is_read_and_emptied(tmp_path, monkeypatch):
    other = tmp_path / "other"
    monkeypatch.setenv("TOFT_KIT_CACHE", str(other))
    for root in (tmp_path / "mine", other):
        (root / "wheels").mkdir(parents=True)
        (root / "wheels" / "a.whl").write_bytes(b"12345")

    info = api.cache_info(tmp_path / "mine")
    assert (info["path"], info["bytes"]) == (str(tmp_path / "mine"), 5)
    assert api.cache_clean("wheels", tmp_path / "mine")["bytes"] == 5
    assert not (tmp_path / "mine" / "wheels").exists() and (other / "wheels").is_dir()
    assert api.cache_info()["path"] == str(other)


def test_the_network_is_tried_on_its_own(monkeypatch):
    asked = []
    monkeypatch.setattr(api, "_reach", lambda url, timeout: asked.append(url) or "ok (200)")
    checks = api.network_checks()
    assert [c["status"] for c in checks] == ["ok"] * len(api.DOCTOR_URLS) and len(asked) == 3


def _zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
        archive.comment = COMMENT
    return path


def test_a_member_too_big_for_a_kit_is_a_problem_never_read(tmp_path, monkeypatch):
    """A few KB can hold gigabytes: only a member the size of the kit's own file is read."""
    path = _zip(tmp_path / "x.zip", {"csvdoctor/csvdoctor.py": b"0" * (32 << 20)})
    read = []
    real = zipfile.ZipFile.read
    monkeypatch.setattr(
        zipfile.ZipFile, "read", lambda self, name, *a: read.append(name) or real(self, name, *a)
    )
    found = api.verify_zip(path)
    assert "csvdoctor.py" in found["changed_files"] and read == []


@pytest.mark.parametrize("env", [b"A=" + b"1" * (2 << 20)])
def test_an_env_too_big_to_be_one_is_no_kit_zip(tmp_path, env):
    with pytest.raises(KitError) as caught:
        api.verify_zip(_zip(tmp_path / "x.zip", {"csvdoctor/.env": env}))
    assert caught.value.code == "BAD_ZIP" and caught.value.hint


@pytest.mark.parametrize(
    ("env", "problem"),
    [
        (b"KEY=<x>\n# KEY=hunter2\n", ".env line 2 has a value in a comment"),
        ("# KEY\nKEY=hunter2\n".encode("utf-16-le"), ".env is not UTF-8 text"),
        (b"KEY=\n" + CLIENT_ENV_BLOCK.encode(), None),  # toft's own words, and no value
    ],
)
def test_a_value_that_another_kit_let_through_is_a_problem(tmp_path, env, problem):
    path = _zip(tmp_path / "x.zip", {"csvdoctor/.env": env})
    found = api.verify_zip(path, kits_dir=tmp_path)["problems"]
    assert found == ([] if problem is None else [problem])


def test_a_torn_member_is_a_bad_zip(tmp_path):
    path = _zip(tmp_path / "x.zip", {"csvdoctor/.env": b"KEY=<value>\n" * 50})
    data = bytearray(path.read_bytes())
    at = data.index(b".env") + 4
    data[at : at + 8] = b"\xff" * 8
    path.write_bytes(bytes(data))
    with pytest.raises(KitError) as caught:
        api.verify_zip(path)
    assert caught.value.code == "BAD_ZIP"


def test_a_checksum_file_of_nothing_does_not_match(tmp_path):
    path = _zip(tmp_path / "x.zip", {"csvdoctor/.env": b""})
    path.with_name("x.zip.sha256").write_bytes(b"\xff\n")
    assert api.verify_zip(path)["checksum_ok"] is False
    path.with_name("x.zip.sha256").write_text("", encoding="utf-8")
    assert api.verify_zip(path)["checksum_ok"] is False
