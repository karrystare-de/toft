"""Bundles in trouble: what is already there, a cache that something is wrong with, and what a
box is built from."""

from __future__ import annotations

import hashlib
import io
import shutil
import sys
import zipfile
from pathlib import Path

import pytest
from toft_kit.downloads import UV_VERSION

from toft.testing import inline_session, scope_not_registered

from .toolkit_helpers import error, folder, history, ok, put, temp_scopes

UV = b"MZ uv as it was released"


@pytest.fixture
def s():
    with inline_session() as session:
        ok(session.dispatch("storage.create", scope="work"))
        yield session


@pytest.fixture
def releases(monkeypatch) -> list[str]:
    """GitHub, with one archive of uv; which addresses were asked for."""
    asked: list[str] = []
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("uv.exe", UV)
    pinned = {"windows": hashlib.sha256(archive.getvalue()).hexdigest()}

    def fetch(url: str, dest: Path) -> None:
        asked.append(url)
        dest.write_bytes(archive.getvalue())

    from toft_kit import downloads

    real = downloads.CachedDownloads
    monkeypatch.setattr(
        downloads,
        "CachedDownloads",
        lambda cache, **more: real(cache, fetch=fetch, uv_sha256=pinned, **more),
    )
    return asked


BOX = {"names": ["sqlite"], "mode": "box", "target": "windows"}


def in_the_zip(s, name: str = "sqlite-box-windows.zip") -> bytes:
    with zipfile.ZipFile(folder(s, "toolkit") / "dist" / name) as z:
        (uv,) = [n for n in z.namelist() if n.endswith("uv.exe")]
        return z.read(uv)


@pytest.mark.parametrize("to", [{}, {"to_scope": "work"}], ids=["own scope", "another"])
def test_a_dry_run_says_what_the_real_call_would(s, to):
    asked = {"names": ["sqlite"], **to}
    dry = ok(s.dispatch("toolkit.bundle", **asked, dry_run=True)).report
    ok(s.dispatch("toolkit.bundle", **asked))
    for more in ({"dry_run": True}, {}):
        assert (
            "sqlite" in error(s.dispatch("toolkit.bundle", **asked, **more), "FILE_EXISTS").message
        )
    again = s.dispatch("toolkit.bundle", **asked, dry_run=True, if_exists="overwrite")
    assert ok(again).report["would_write"] == dry["would_write"]


def test_the_first_use_tells_that_the_folders_scope_has_no_artifact(s, monkeypatch):
    told = scope_not_registered(monkeypatch)
    told(ok(s.dispatch("toolkit.bundle", names=["sqlite"])), "toolkit")
    assert ok(s.dispatch("toolkit.cache")).warnings == ()  # its folder is there by now


@pytest.mark.parametrize("asked", [{}, {"clean": "all"}, {"clean": "uv", "dry_run": True}])
def test_a_look_into_a_cache_that_is_not_there_makes_nothing(s, asked):
    report = ok(s.dispatch("toolkit.cache", **asked)).report
    assert report["bytes"] == 0 and report["folder"] == "toolkit:cache"
    assert [(p["name"], p["entries"]) for p in report["parts"]] == [
        (name, []) for name in ("uv", "python", "wheels", "instantclient")
    ]
    assert "toolkit" not in [r["name"] for r in ok(s.dispatch("storage.list")).report["scopes"]]


def test_a_dry_run_makes_no_scope(s):
    ok(s.dispatch("toolkit.bundle", names=["sqlite"], dry_run=True))
    assert "toolkit" not in [r["name"] for r in ok(s.dispatch("storage.list")).report["scopes"]]


def test_a_damaged_uv_in_the_cache_goes_into_no_bundle(s, releases):
    ok(s.dispatch("toolkit.bundle", **BOX))
    assert in_the_zip(s) == UV and len(releases) == 1
    ok(s.dispatch("toolkit.bundle", **BOX, if_exists="overwrite"))
    assert len(releases) == 1  # downloaded once
    (uv,) = (folder(s, "toolkit") / "cache").rglob("uv.exe")
    uv.write_bytes(UV[:7])
    ok(s.dispatch("toolkit.bundle", **BOX, if_exists="overwrite"))
    assert in_the_zip(s) == UV and len(releases) == 2


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows locks a file that is open")
def test_a_cached_uv_that_another_program_holds_is_busy(s, releases):
    ok(s.dispatch("toolkit.bundle", **BOX))
    (uv,) = (folder(s, "toolkit") / "cache").rglob("uv.exe")
    import _winapi

    share_none = 0
    held = _winapi.CreateFile(
        str(uv), _winapi.GENERIC_READ, share_none, 0, _winapi.OPEN_EXISTING, 0, 0
    )
    try:
        e = error(s.dispatch("toolkit.bundle", **BOX, if_exists="overwrite"), "RESOURCE_BUSY")
    finally:
        _winapi.CloseHandle(held)
    assert "toolkit:cache/uv/" in e.message and "uv.exe" in e.message and e.hint
    assert str(uv.parent) not in history(s) and temp_scopes(s) == []
    ok(s.dispatch("toolkit.bundle", **BOX, if_exists="overwrite"))


def lay(s, relative: str) -> None:
    """A file at `relative` of the toolkit's own scope, which its first bundle makes."""
    ok(s.dispatch("toolkit.bundle", names=["sqlite"]))
    shutil.rmtree(folder(s, "toolkit") / relative, ignore_errors=True)
    put(s, relative, b"mine", scope="toolkit")


@pytest.mark.parametrize(
    ("lies", "operation", "given"),
    [
        ("cache", "bundle", BOX),
        ("cache", "cache", {}),
        ("cache", "cache", {"clean": "all"}),
        ("dist", "bundle", {"names": ["sqlite"]}),
        ("dist", "bundle", {"names": ["sqlite"], "dry_run": True}),
    ],
)
def test_a_file_where_the_toolkits_own_folder_belongs(s, releases, lies, operation, given):
    lay(s, lies)
    e = error(s.dispatch(f"toolkit.{operation}", **given), "NOT_A_FOLDER")
    assert lies in e.message and e.hint
    assert (folder(s, "toolkit") / lies).read_bytes() == b"mine" and releases == []


@pytest.mark.parametrize("lies", ["cache/uv", f"cache/uv/{UV_VERSION}/windows"])
def test_a_file_where_a_folder_in_the_cache_belongs(s, releases, lies):
    lay(s, lies)
    e = error(s.dispatch("toolkit.bundle", **BOX), "CACHE_NOT_USABLE")
    assert "toolkit:cache/uv" in e.message and "toft toolkit cache --clean all" in e.hint
    ok(s.dispatch("toolkit.cache", clean="all"))  # as the hint says
    ok(s.dispatch("toolkit.bundle", **BOX))
    assert in_the_zip(s) == UV
