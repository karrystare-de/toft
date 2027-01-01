from __future__ import annotations

import contextlib
import errno
import gzip
import hashlib
import io
import itertools
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

import pytest

from toft_kit.bundle import build
from toft_kit.downloads import (
    UV_VERSION,
    CachedDownloads,
    default_cache_dir,
    fetch_apart,
    run_checked,
)
from toft_kit.errors import ExecutionFailed

NEEDS_SYMLINKS = pytest.mark.skipif(
    sys.platform == "win32", reason="creating symlinks needs extra rights on Windows"
)


def _uv_archive(url: str) -> bytes:
    """The same bytes on every call: no header carries the current time."""
    if url.endswith(".zip"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(zipfile.ZipInfo("uv.exe", date_time=(2020, 1, 1, 0, 0, 0)), b"MZ fake uv")
        return buf.getvalue()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        data = b"#!/bin/sh\necho fake uv\n"
        info = tarfile.TarInfo("uv-x86_64-unknown-linux-gnu/uv")  # mtime 0
        info.size, info.mode = len(data), 0o755
        tar.addfile(info, io.BytesIO(data))
    return gzip.compress(buf.getvalue(), mtime=0)


class FakeFetch:
    def __init__(self, valid: bool = True, payloads: dict[str, bytes] | None = None):
        self.valid = valid
        self.payloads = payloads or {}
        self.calls: list[str] = []

    def __call__(self, url: str, dest: Path) -> None:
        self.calls.append(url)
        if url in self.payloads:
            dest.write_bytes(self.payloads[url])
        elif url.endswith(".sha256"):
            digest = hashlib.sha256(_uv_archive(url[: -len(".sha256")])).hexdigest()
            if not self.valid:
                digest = "0" * 64
            dest.write_text(
                f"{digest}  {url.rsplit('/', 1)[-1][: -len('.sha256')]}\n", encoding="utf-8"
            )
        else:
            dest.write_bytes(_uv_archive(url))


class RecordRun:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str]) -> None:
        self.calls.append([str(c) for c in cmd])
        if "compile" in cmd:
            Path(cmd[cmd.index("-o") + 1]).write_text("oracledb==3.4.0\n", encoding="utf-8")
        if "--install-dir" in cmd:
            d = Path(cmd[cmd.index("--install-dir") + 1]) / "cpython-3.12.13-fake"
            d.mkdir(parents=True, exist_ok=True)
            (d / "python").write_text("fake", encoding="utf-8")
        if "-d" in cmd:
            d = Path(cmd[cmd.index("-d") + 1])
            d.mkdir(parents=True, exist_ok=True)
            (d / "oracledb-3.4.0-cp312-cp312-manylinux2014_x86_64.whl").write_bytes(b"whl")


def no_fetch(url, dest):  # pragma: no cover - must not be called
    raise AssertionError(f"unexpected download: {url}")


def test_cache_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("TOFT_KIT_CACHE", str(tmp_path))
    assert default_cache_dir() == tmp_path


def test_cache_dir_default_on_windows(monkeypatch, tmp_path):
    monkeypatch.delenv("TOFT_KIT_CACHE")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert default_cache_dir() == tmp_path / "Local" / "toft-kit" / "cache"


def test_cache_dir_default_elsewhere(monkeypatch, tmp_path):
    monkeypatch.delenv("TOFT_KIT_CACHE")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    assert default_cache_dir() == tmp_path / "home" / ".cache" / "toft-kit"
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert default_cache_dir() == tmp_path / "xdg" / "toft-kit"


@pytest.mark.parametrize("url", ["uv-x86_64-unknown-linux-gnu.tar.gz", "uv-x86_64.zip"])
def test_the_fake_uv_archive_does_not_depend_on_the_clock(url, monkeypatch):
    """FakeFetch builds the archive once for its .sha256 and again for the download: bytes
    that carry the time (gzip and zip headers) fail the checksum when a second passes between
    the two, as under a loaded xdist worker."""
    before = _uv_archive(url)
    later = time.time() + 3600
    monkeypatch.setattr(time, "time", lambda: later)
    assert _uv_archive(url) == before


def test_uv_binary_downloads_once_and_verifies_checksum(tmp_path):
    fetch = FakeFetch()
    rt = CachedDownloads(tmp_path, fetch=fetch, run=RecordRun(), uv_sha256={})
    p1 = rt.uv_binary("linux")
    p2 = rt.uv_binary("linux")
    assert p1 == p2 and p1.name == "uv" and p1.read_bytes().startswith(b"#!/bin/sh")
    assert len(fetch.calls) == 2  # archive + .sha256, once


@pytest.mark.parametrize("damage", ["exe", "record", "no record"])
def test_uv_that_is_not_what_was_downloaded_is_downloaded_again(tmp_path, damage):
    fetch, said = FakeFetch(), []
    rt = CachedDownloads(
        tmp_path, fetch=fetch, run=RecordRun(), uv_sha256={}, notice=said.append
    )  # fmt: skip
    exe = rt.uv_binary("windows")
    record = exe.with_name("uv.exe.sha256")
    whole = exe.read_bytes()
    if damage == "exe":
        exe.write_bytes(whole[:3])
    elif damage == "record":
        record.write_text("\xff", encoding="latin-1")
    else:  # a cache an older kit made
        record.unlink()
    assert rt.uv_binary("windows").read_bytes() == whole
    assert len(fetch.calls) == 4 and "uv" in said[0]
    assert rt.uv_binary("windows") == exe and len(fetch.calls) == 4


def test_uv_binary_windows_is_exe(tmp_path):
    rt = CachedDownloads(tmp_path, fetch=FakeFetch(), run=RecordRun(), uv_sha256={})
    assert rt.uv_binary("windows").name == "uv.exe"


def test_uv_binary_checksum_mismatch(tmp_path):
    rt = CachedDownloads(tmp_path, fetch=FakeFetch(valid=False), run=RecordRun(), uv_sha256={})
    with pytest.raises(ExecutionFailed) as e:
        rt.uv_binary("windows")
    assert e.value.code == "CHECKSUM_MISMATCH"
    assert not any(tmp_path.rglob("uv.exe"))


def test_python_dir_uses_uv_python_install(tmp_path, monkeypatch):
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: "/usr/bin/uv")
    run = RecordRun()
    rt = CachedDownloads(tmp_path, fetch=no_fetch, run=run)
    d = rt.python_dir("windows")
    assert run.calls[0][1:4] == ["python", "install", "cpython-3.12.13-windows-x86_64-none"]
    assert "--install-dir" in run.calls[0] and any(d.iterdir())
    rt.python_dir("windows")
    assert len(run.calls) == 1  # cached


@pytest.mark.parametrize("target", ["linux", "windows"])
def test_python_dir_leaves_the_users_own_python_alone(tmp_path, monkeypatch, target):
    """Without these flags uv links python3.12 into the user's bin folder and, on Windows,
    registers the interpreter, both pointing into a staging folder that is gone a moment later."""
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: "/usr/bin/uv")
    run = RecordRun()
    CachedDownloads(tmp_path, fetch=no_fetch, run=run).python_dir(target)
    assert {"--no-bin", "--no-registry"} <= set(run.calls[0])


def test_wheels_resolve_for_target_platform(tmp_path, oracle_kit, monkeypatch):
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    run = RecordRun()
    rt = CachedDownloads(tmp_path, fetch=no_fetch, run=run)
    d = rt.wheels(oracle_kit, "linux")
    flat = " ".join(" ".join(c) for c in run.calls)
    assert "--python-platform x86_64-manylinux2014" in flat
    assert "--platform manylinux2014_x86_64" in flat and "--only-binary=:all:" in flat
    assert [p.suffix for p in d.iterdir()] == [".whl"]


def test_wheels_honour_a_tool_glibc_floor(tmp_path, oracle_kit, monkeypatch):
    import dataclasses

    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    run = RecordRun()
    rt = CachedDownloads(tmp_path, fetch=no_fetch, run=run)
    rt.wheels(dataclasses.replace(oracle_kit, glibc="2.28"), "linux")
    flat = " ".join(" ".join(c) for c in run.calls)
    assert "--python-platform x86_64-manylinux_2_28" in flat
    assert "--platform manylinux_2_28_x86_64 --platform manylinux2014_x86_64" in flat


def test_instant_client_licence_notice_shown_once(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("META-INF/MANIFEST.MF", "x")
        z.writestr("instantclient_23_9/libclntsh.so", "lib")
        z.writestr("instantclient_23_9/BASIC_LITE_LICENSE", "licence")
    payload = buf.getvalue()
    url = "https://example.invalid/ic-linux.zip"
    notes: list[str] = []
    rt = CachedDownloads(
        tmp_path,
        fetch=FakeFetch(payloads={url: payload}),
        run=RecordRun(),
        notice=notes.append,
        instant_client_sources={"linux": (url, hashlib.sha256(payload).hexdigest())},
    )
    d1 = rt.instant_client("linux")
    d2 = rt.instant_client("linux")
    assert d1 == d2 and (d1 / "libclntsh.so").is_file() and not (d1 / "META-INF").exists()
    assert len(notes) == 1 and "licen" in notes[0].lower()


@NEEDS_SYMLINKS
def test_instant_client_keeps_symlinks_and_exec_bits(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        real = zipfile.ZipInfo("ic/libclntsh.so.23.1")
        real.external_attr = 0o100755 << 16
        z.writestr(real, "lib")
        link = zipfile.ZipInfo("ic/libclntsh.so")
        link.external_attr = 0o120777 << 16
        z.writestr(link, "libclntsh.so.23.1")
    payload = buf.getvalue()
    url = "https://example.invalid/ic.zip"
    rt = CachedDownloads(
        tmp_path,
        fetch=FakeFetch(payloads={url: payload}),
        run=RecordRun(),
        notice=lambda m: None,
        instant_client_sources={"linux": (url, hashlib.sha256(payload).hexdigest())},
    )
    d = rt.instant_client("linux")
    assert (d / "libclntsh.so").is_symlink() and (d / "libclntsh.so").read_text(
        encoding="utf-8"
    ) == "lib"
    assert (d / "libclntsh.so.23.1").stat().st_mode & 0o111


def test_archive_with_escaping_entry_is_refused(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil.txt", "x")
    payload = buf.getvalue()
    url = "https://example.invalid/bad.zip"
    rt = CachedDownloads(
        tmp_path / "cache",
        fetch=FakeFetch(payloads={url: payload}),
        run=RecordRun(),
        notice=lambda m: None,
        instant_client_sources={"linux": (url, hashlib.sha256(payload).hexdigest())},
    )
    with pytest.raises(ExecutionFailed) as e:
        rt.instant_client("linux")
    assert e.value.code == "UNSAFE_ARCHIVE" and not (tmp_path / "evil.txt").exists()


def test_failed_python_install_does_not_poison_the_cache(tmp_path, monkeypatch):
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: "/usr/bin/uv")

    def failing(cmd):
        d = Path(cmd[cmd.index("--install-dir") + 1])
        d.mkdir(parents=True, exist_ok=True)
        (d / ".lock").write_text("", encoding="utf-8")  # what a failed uv install leaves behind
        (d / ".temp").mkdir()
        raise ExecutionFailed("COMMAND_FAILED", "uv python install failed", hint="-")

    rt = CachedDownloads(tmp_path, fetch=no_fetch, run=failing)
    with pytest.raises(ExecutionFailed):
        rt.python_dir("linux")
    run = RecordRun()
    rt = CachedDownloads(tmp_path, fetch=no_fetch, run=run)
    d = rt.python_dir("linux")
    assert len(run.calls) == 1 and any(p.name.startswith("cpython-") for p in d.iterdir())


class SdistRun:
    """Bulk download fails because ``purepkg`` has no wheel; it builds to ``built_name``."""

    def __init__(self, built_name: str):
        self.built_name = built_name
        self.calls: list[list[str]] = []
        self.built: list[str] = []

    def __call__(self, cmd: list[str]) -> None:
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        if "compile" in cmd:
            out = Path(cmd[cmd.index("-o") + 1])
            out.write_text(
                "# via x\noracledb==3.4.0\npurepkg==1.0  # via oracledb\n", encoding="utf-8"
            )
        elif "download" in cmd:
            reqs = Path(cmd[cmd.index("-r") + 1]).read_text(encoding="utf-8")
            if "--no-deps" not in cmd or "purepkg==1.0" in reqs:
                raise ExecutionFailed("COMMAND_FAILED", "pip download failed", hint="-")
            d = Path(cmd[cmd.index("-d") + 1])
            d.mkdir(parents=True, exist_ok=True)
            (d / "oracledb-3.4.0-cp312-cp312-manylinux2014_x86_64.whl").write_bytes(b"w")
        elif "wheel" in cmd:
            self.built.append(Path(cmd[cmd.index("-r") + 1]).read_text(encoding="utf-8"))
            d = Path(cmd[cmd.index("-w") + 1])
            d.mkdir(parents=True, exist_ok=True)
            (d / self.built_name).write_bytes(b"w")


def test_python_key_pins_a_patch_version():
    from toft_kit.downloads import PYTHON_KEYS

    assert all(key.startswith("cpython-3.12.") for key in PYTHON_KEYS.values())


def test_wheels_build_pure_sdist(tmp_path, oracle_kit, monkeypatch):
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    run = SdistRun("purepkg-1.0-py3-none-any.whl")
    d = CachedDownloads(tmp_path, fetch=no_fetch, run=run).wheels(oracle_kit, "windows")
    assert sorted(p.name for p in d.iterdir()) == [
        "oracledb-3.4.0-cp312-cp312-manylinux2014_x86_64.whl",
        "purepkg-1.0-py3-none-any.whl",
    ]
    assert any("purepkg==1.0" in text for text in run.built)


def test_wheels_reject_native_sdist(tmp_path, oracle_kit, monkeypatch):
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    run = SdistRun("purepkg-1.0-cp312-cp312-linux_x86_64.whl")
    rt = CachedDownloads(tmp_path, fetch=no_fetch, run=run)
    with pytest.raises(ExecutionFailed) as err:
        rt.wheels(oracle_kit, "linux")
    assert err.value.code == "NO_WHEEL" and "purepkg" in err.value.message


def test_wheels_for_a_kit_without_dependencies_is_an_empty_folder(tmp_path, make_kit, monkeypatch):
    from toft_kit.catalog import KitSource, get_kit

    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    kit = get_kit(KitSource(make_kit().parent, "override"), "demo")

    def run(cmd):
        cmd = [str(c) for c in cmd]
        if "compile" in cmd:
            Path(cmd[cmd.index("-o") + 1]).write_text("# no dependencies\n", encoding="utf-8")
        else:
            raise AssertionError(f"unexpected command {cmd}")

    d = CachedDownloads(tmp_path, fetch=no_fetch, run=run).wheels(kit, "linux")
    assert d.is_dir() and not any(d.iterdir())


def test_wheels_fall_back_to_free_resolution_for_sdist_only_dependencies(
    tmp_path, oracle_kit, monkeypatch
):
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    run = SdistRun("purepkg-1.0-py3-none-any.whl")
    compiles = []

    def strict_fails(cmd):
        cmd = [str(c) for c in cmd]
        if "compile" in cmd:
            compiles.append(cmd)
            if "--only-binary" in cmd:
                raise ExecutionFailed("COMMAND_FAILED", "no wheel for purepkg", hint="-")
        run(cmd)

    CachedDownloads(tmp_path, fetch=no_fetch, run=strict_fails).wheels(oracle_kit, "linux")
    assert ["--only-binary" in c for c in compiles] == [True, False]


def test_uv_checksum_is_pinned_not_read_from_the_release(tmp_path):
    fetch = FakeFetch()
    rt = CachedDownloads(tmp_path, fetch=fetch, run=RecordRun())
    with pytest.raises(ExecutionFailed) as err:  # the fake archive is not the real uv
        rt.uv_binary("linux")
    assert err.value.code == "CHECKSUM_MISMATCH"
    assert not any(url.endswith(".sha256") for url in fetch.calls)


def test_requirement_blocks_keep_hashes(tmp_path):
    from toft_kit.downloads import _requirement_blocks

    reqs = tmp_path / "r.txt"
    reqs.write_text(
        "# header\nfoo==1.0 \\\n    --hash=sha256:aa \\\n    --hash=sha256:bb\n"
        "    # via x\nbar==2.0 ; sys_platform == 'win32' \\\n    --hash=sha256:cc\n",
        encoding="utf-8",
    )
    blocks = _requirement_blocks(reqs)
    assert [req for req, _ in blocks] == ["foo==1.0", "bar==2.0 ; sys_platform == 'win32'"]
    assert "--hash=sha256:bb" in blocks[0][1] and "--hash=sha256:cc" in blocks[1][1]


def test_interrupted_wheel_copy_leaves_no_folder(tmp_path, oracle_kit, monkeypatch):
    import shutil

    from toft_kit import downloads

    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")

    def broken_copy(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(downloads.shutil, "copytree", broken_copy)
    rt = CachedDownloads(tmp_path, fetch=no_fetch, run=RecordRun())
    with pytest.raises(KeyboardInterrupt):
        rt.wheels(oracle_kit, "linux")
    monkeypatch.setattr(downloads.shutil, "copytree", shutil.copytree)
    leftovers = list((tmp_path / "wheels").rglob("*"))
    assert not any(p.name == "linux" for p in leftovers)


def test_wheels_are_checked_against_their_resolved_hashes(tmp_path, oracle_kit, monkeypatch):
    """uv resolves the kit's dependencies with a hash for each file, and pip downloads from
    that file: pip refuses any wheel whose hash differs."""
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    run = RecordRun()
    CachedDownloads(tmp_path, fetch=no_fetch, run=run).wheels(oracle_kit, "linux")
    compile_cmd = next(c for c in run.calls if "compile" in c)
    download_cmd = next(c for c in run.calls if "download" in c)
    assert "--generate-hashes" in compile_cmd
    resolved = compile_cmd[compile_cmd.index("-o") + 1]
    assert download_cmd[download_cmd.index("-r") + 1] == resolved


UV_LIKE_FAILURES = [
    "error: Failed to fetch: `https://alice:s3cret@example.com/simple/demo/`",
    "  Caused by: --index-url https://alice:s3cret@example.com/simple returned 401",
    "error: request to https://example.com/simple?token=s3cret failed",
    "error: https://alice:s3cr%40t@example.com/simple: 403",
]


def test_a_failed_command_never_shows_credentials_from_its_output():
    """uv prints index URLs in its errors, with the user and password if they hold them."""
    script = "import sys; sys.stderr.write(sys.argv[1]); sys.exit(2)"
    with pytest.raises(ExecutionFailed) as err:
        run_checked([sys.executable, "-c", script, "\n".join(UV_LIKE_FAILURES[1:])])
    said = f"{err.value.message} {err.value.hint}"
    assert err.value.code == "COMMAND_FAILED"
    assert "s3cret" not in said and "s3cr%40t" not in said and "alice" not in said
    assert "example.com/simple" in said  # the host still says where it failed


@pytest.mark.parametrize("line", UV_LIKE_FAILURES)
def test_each_uv_like_line_loses_its_credentials(line):
    from toft_kit.downloads import redact_urls

    redacted = redact_urls(line)
    assert "s3cret" not in redacted and "s3cr%40t" not in redacted and "alice" not in redacted
    assert "example.com/simple" in redacted


# -- what the cache has, and what is on its way ---------------------------------------------------

CLIENT_URL = "https://example.invalid/ic-linux.zip"


def client_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("instantclient_23_9/libclntsh.so", "lib")
    return buf.getvalue()


@pytest.fixture
def gets(tmp_path, oracle_kit, monkeypatch):
    """A cache, and how often each of its parts came from elsewhere."""
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    run, said = RecordRun(), []
    fetch = FakeFetch(payloads={CLIENT_URL: client_zip()})
    sources = {"linux": (CLIENT_URL, hashlib.sha256(client_zip()).hexdigest())}
    cache = CachedDownloads(
        tmp_path / "cache", fetch=fetch, run=run, notice=said.append, uv_sha256={},
        instant_client_sources=sources,
    )  # fmt: skip
    get = {
        "python": lambda: cache.python_dir("linux"),
        "wheels": lambda: cache.wheels(oracle_kit, "linux"),
        "instantclient": lambda: cache.instant_client("linux"),
    }
    return get, lambda: len(run.calls) + len(fetch.calls), said


@pytest.mark.parametrize("damage", ["torn", "gone", "another", "no record"])
@pytest.mark.parametrize("part", ["python", "wheels", "instantclient"])
def test_a_part_that_is_not_as_it_was_downloaded_is_downloaded_again(gets, part, damage):
    get, times, said = gets
    folder = get[part]()
    first, whole = times(), {p.relative_to(folder): p.read_bytes() for p in files_in(folder)}
    assert get[part]() == folder and times() == first  # it is there
    said.clear()
    one = files_in(folder)[0]
    if damage == "torn":
        one.write_bytes(one.read_bytes()[:1])
    elif damage == "gone":
        one.unlink()
    elif damage == "another":
        one.with_name("another").write_bytes(b"x")
    else:  # a cache an older kit made
        folder.with_name(folder.name + ".sha256").unlink()
    assert get[part]() == folder and times() > first
    assert {p.relative_to(folder): p.read_bytes() for p in files_in(folder)} == whole
    assert len(said) == 1 and "downloading it again" in said[0]
    again = times()
    assert get[part]() == folder and times() == again


def files_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file())


@pytest.mark.parametrize(
    ("part", "change"),
    [("uv", "torn"), *itertools.product(["python", "wheels"], ["torn", "another", "gone"])],
)
def test_what_is_packed_is_what_was_compared(tmp_path, oracle_kit, monkeypatch, part, change):
    """A package takes minutes to get, and its first part is compared at the start of them."""
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    cache = tmp_path / "cache"

    class Meanwhile(CachedDownloads):
        changes = True

        def wheels(self, kit, target):
            folder = super().wheels(kit, target)
            if self.changes:
                one = files_in(next((cache / part).rglob("linux")))[0]
                if change == "torn":
                    one.write_bytes(b"another program")
                elif change == "another":
                    one.with_name("another").write_bytes(b"x")
                else:
                    one.unlink()
            return folder

    gets = Meanwhile(cache, fetch=FakeFetch(), run=RecordRun(), uv_sha256={}, notice=lambda m: None)
    out = tmp_path / "out"

    def package():
        return build(oracle_kit, mode="package", target="linux", out_dir=out, downloads=gets)

    if change != "another":  # one that was not compared is no part of it
        with pytest.raises(ExecutionFailed) as err:
            package()
        assert err.value.code == "PART_CHANGED" and "run it again" in err.value.hint.lower()
        assert not list(out.glob("*"))
        gets.changes = False  # what was changed comes again
    with zipfile.ZipFile(package().path) as z:
        names = [name.removeprefix("oracle/") for name in z.namelist()]
        assert z.read("oracle/uv").endswith(b"echo fake uv\n")
        assert z.read("oracle/python/cpython-3.12.13-fake/python") == b"fake"
    assert [n for n in names if n.startswith("wheels/o")] and "another" not in str(names)


def test_a_python_with_uvs_link_to_it_is_downloaded_once(tmp_path, monkeypatch):
    """uv makes `cpython-3.12-...`, a link (a junction on Windows) to where it put the Python: after
    the folder is moved it leads nowhere there."""
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: "/usr/bin/uv")

    class Run(RecordRun):
        def __call__(self, cmd):
            super().__call__(cmd)
            (real,) = Path(cmd[cmd.index("--install-dir") + 1]).iterdir()
            link = real.with_name("cpython-3.12-fake")
            if sys.platform == "win32":
                import _winapi

                _winapi.CreateJunction(str(real), str(link))
            else:
                link.symlink_to(real)

    run, said = Run(), []
    gets = CachedDownloads(tmp_path / "c", fetch=no_fetch, run=run, notice=said.append)
    folder = gets.python_dir("windows")
    assert gets.python_dir("windows") == folder and len(run.calls) == 1 and said == []
    (folder / "cpython-3.12.13-fake" / "python").write_bytes(b"torn")
    gets.python_dir("windows")
    assert len(run.calls) == 2


def test_a_kit_without_dependencies_is_resolved_once(tmp_path, make_kit, monkeypatch):
    from toft_kit.catalog import KitSource, get_kit

    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    kit, run = get_kit(KitSource(make_kit().parent, "override"), "demo"), EmptyRun()
    cache = CachedDownloads(tmp_path / "cache", fetch=no_fetch, run=run)
    assert cache.wheels(kit, "linux") == cache.wheels(kit, "linux")
    assert run.calls == 1


class EmptyRun:
    """uv, for a kit that needs nothing."""

    calls = 0

    def __call__(self, cmd: list[str]) -> None:
        self.calls += 1
        Path(cmd[cmd.index("-o") + 1]).write_text("", encoding="utf-8")


def test_what_is_on_its_way_lies_in_the_folder_given(tmp_path, oracle_kit, monkeypatch):
    """So whoever holds the cache finds in one place what a killed process left."""
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    cache, part, seen = tmp_path / "cache", tmp_path / "cache" / "part", []

    def look() -> None:
        made = {p for p in cache.rglob("*") if p.is_file() and part not in p.parents}
        seen.append({p.relative_to(cache).as_posix() for p in made})

    class Run(RecordRun):
        def __call__(self, cmd):
            super().__call__(cmd)
            given = [Path(a) for a in cmd if str(tmp_path) in a and "pyproject" not in a]
            assert given and all(part in p.parents for p in given)
            look()

    class Fetch(FakeFetch):
        def __call__(self, url, dest):
            super().__call__(url, dest)
            assert part in dest.parents
            look()

    sources = {"linux": (CLIENT_URL, hashlib.sha256(client_zip()).hexdigest())}
    gets = CachedDownloads(
        cache, fetch=Fetch(payloads={CLIENT_URL: client_zip()}), run=Run(), uv_sha256={},
        notice=lambda m: None, instant_client_sources=sources, part=part,
    )  # fmt: skip
    gets.uv_binary("linux")
    assert seen[-1] == set()
    gets.python_dir("linux")
    gets.wheels(oracle_kit, "linux")
    gets.instant_client("linux")
    assert list(part.iterdir()) == []


@pytest.mark.parametrize("part", ["uv", "python", "wheels"])
def test_a_stop_leaves_nothing_on_its_way(tmp_path, oracle_kit, monkeypatch, part):
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")

    def stopped(what, *more) -> None:
        if more:
            more[0].write_bytes(b"half")
        else:
            RecordRun()(what)
        raise KeyboardInterrupt

    cache = tmp_path / "cache"
    gets = CachedDownloads(cache, fetch=stopped, run=stopped, part=cache / "part")
    get = {
        "uv": lambda: gets.uv_binary("linux"),
        "python": lambda: gets.python_dir("linux"),
        "wheels": lambda: gets.wheels(oracle_kit, "linux"),
    }
    with pytest.raises(KeyboardInterrupt):
        get[part]()
    assert files_in(cache) == []


def test_what_a_bundle_needs_says_what_is_there_and_how_much_is_not(
    tmp_path, oracle_kit, monkeypatch
):
    from toft_kit.downloads import PYTHON_BYTES, UV_BYTES

    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    gets = CachedDownloads(tmp_path / "c", fetch=FakeFetch(), run=RecordRun(), uv_sha256={})

    def needs(mode: str) -> list[tuple]:
        return [(p.name, p.bytes, p.there) for p in gets.needs(oracle_kit, mode, "linux")]

    assert needs("slim") == [] and not (tmp_path / "c").exists()
    assert needs("box") == [("uv", UV_BYTES["linux"], False)]
    python = ("python", PYTHON_BYTES["linux"], False)
    assert needs("package") == [*needs("box"), python, ("wheels", None, False)]
    gets.uv_binary("linux")
    gets.wheels(oracle_kit, "linux")
    had = ("uv", UV_BYTES["linux"], True)
    assert needs("box") == [had]
    assert needs("package") == [had, python, ("wheels", 3, True)]
    (tmp_path / "c" / "uv" / UV_VERSION / "linux" / "uv").unlink()  # its hash is still there
    for folder in (tmp_path / "c" / "wheels").glob("*/linux"):
        shutil.rmtree(folder)
    assert needs("package") == [("uv", UV_BYTES["linux"], False), python, ("wheels", None, False)]


def test_a_computer_without_uv_needs_one_of_its_own_to_get_the_rest(
    tmp_path, oracle_kit, monkeypatch
):
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: None)
    monkeypatch.setattr("toft_kit.bundle.default_target", lambda: "windows")
    gets = CachedDownloads(tmp_path, fetch=FakeFetch(), run=RecordRun(), uv_sha256={})

    def needs(mode: str, target: str) -> list[tuple[str, str]]:
        return [(p.name, p.target) for p in gets.needs(oracle_kit, mode, target)]

    assert needs("box", "linux") == [("uv", "linux")]
    assert needs("package", "windows")[:2] == [("uv", "windows"), ("python", "windows")]
    assert needs("package", "linux")[:2] == [("uv", "linux"), ("uv", "windows")]
    gets.python_dir("linux")  # which that uv got
    there = [p.there for p in gets.needs(oracle_kit, "package", "linux")]
    assert there == [False, True, True, False]
    gets.wheels(oracle_kit, "linux")
    assert [n for n, _ in needs("package", "linux")] == ["uv", "python", "wheels"]


def test_who_gets_a_part_is_told_which_while_it_comes_from_elsewhere(
    tmp_path, oracle_kit, monkeypatch
):
    monkeypatch.setattr("toft_kit.downloads.find_program", lambda name: f"/usr/bin/{name}")
    told: list[str] = []

    @contextlib.contextmanager
    def getting(part, target):
        told.append(f"{part} {target}")
        yield
        told.append("whole")

    gets = CachedDownloads(
        tmp_path, fetch=FakeFetch(), run=RecordRun(), uv_sha256={}, getting=getting
    )
    for _ in range(2):
        gets.uv_binary("windows")
        gets.python_dir("windows")
        gets.wheels(oracle_kit, "windows")
    assert told == ["uv windows", "whole", "python windows", "whole", "wheels windows", "whole"]


def test_another_way_to_run_a_command_has_the_same_words_for_what_went_wrong():
    def missing(cmd):
        raise FileNotFoundError(cmd[0])

    with pytest.raises(ExecutionFailed) as gone:
        run_checked(["uv", "python"], missing)
    with pytest.raises(ExecutionFailed) as bad:
        run_checked(["uv", "python"], lambda cmd: (2, "no\n\nhttps://me:s3cret@h.example/x"))
    run_checked(["uv", "python"], lambda cmd: (0, "fine"))
    assert (gone.value.code, bad.value.code) == ("COMMAND_MISSING", "COMMAND_FAILED")
    assert "https://***@h.example/x" in bad.value.message and "s3cret" not in bad.value.message


# -- a download in a program of its own ------------------------------------------------------------


@pytest.fixture
def server(request):
    """A server on this computer: `/whole` answers, `/gone` is not there."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    class Answers(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/whole" else 404)
            self.send_header("Content-Length", "5")
            self.end_headers()
            self.wfile.write(b"bytes")

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Answers) as up:
        Thread(target=up.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{up.server_port}"
        up.shutdown()


def test_a_download_can_be_a_program_that_its_caller_runs(server, tmp_path):
    ran: list[list[str]] = []

    def run(cmd):
        ran.append(cmd)
        done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        return done.returncode, done.stderr

    fetch_apart(f"{server}/whole", tmp_path / "a", run)
    assert (tmp_path / "a").read_bytes() == b"bytes" and ran[0][0] == sys.executable
    with pytest.raises(ExecutionFailed) as e:
        fetch_apart(f"{server}/gone", tmp_path / "b", run)
    assert e.value.code == "DOWNLOAD_FAILED"
    assert e.value.message == f"could not download {server}/gone (HTTPError)"


def test_a_download_onto_a_full_disk_says_so(tmp_path):
    full = (1, f"OSError {errno.ENOSPC}\n")
    with pytest.raises(OSError) as e:
        fetch_apart("http://127.0.0.1/x", tmp_path / "a", lambda cmd: full)
    assert e.value.errno == errno.ENOSPC
    with pytest.raises(ExecutionFailed) as other:  # it was ended, or broke: none of its words
        fetch_apart("http://127.0.0.1/x", tmp_path / "a", lambda cmd: (3, "me:s3cret@ x"))
    assert "s3cret" not in other.value.message
