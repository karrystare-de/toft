"""Download and cache what box and package bundles carry: uv, Python, wheels, Instant Client.

Every download is checked against a SHA-256 before it is moved into the cache, and nothing is
downloaded twice, but a part that is no longer what was put there: it runs on another machine, so
its own hash, kept next to it, is compared each time. What is on its way lies in one folder, if
the caller gives one (``part``), for who looks how much of it is there, and for who tidies up after
a killed process. Tests inject ``fetch`` and ``run`` so they never touch the network.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from toft_kit.atomic import move_into_place
from toft_kit.errors import ExecutionFailed
from toft_kit.programs import find_program

if TYPE_CHECKING:
    from toft_kit.bundle import Mode, Target
    from toft_kit.catalog import Kit

UV_VERSION = "0.11.32"
NO_CACHE = Path(os.devnull)  # a cache that has nothing, for who only looks
UV_RELEASES = "https://github.com/astral-sh/uv/releases/download"
# SHA-256 of each uv release archive, pinned here rather than read from the same release.
UV_SHA256: dict[str, str] = {
    "linux": "aab924fd522efd06f1c5f3b93a243864fc453132c94b2dc49f1371b528a4b967",
    "windows": "acfde570451cfdb8689fa159a138ee805ba4e241c466432750302c86254b0984",
}
# The bytes of each, as its release says them: what there is to download.
UV_BYTES: dict[str, int] = {"linux": 26_296_576, "windows": 25_726_255}
PYTHON_VERSION = "3.12"
# The exact CPython build bundled in package mode, so two bundles ship the same interpreter.
PYTHON_PATCH = "3.12.13"
PYTHON_BYTES: dict[str, int] = {"linux": 34_163_738, "windows": 21_962_247}
TRIPLES: dict[str, str] = {
    "linux": "x86_64-unknown-linux-gnu",
    "windows": "x86_64-pc-windows-msvc",
}
PYTHON_KEYS: dict[str, str] = {
    "linux": f"cpython-{PYTHON_PATCH}-linux-x86_64-gnu",
    "windows": f"cpython-{PYTHON_PATCH}-windows-x86_64-none",
}
UV_PYTHON_PLATFORMS: dict[str, str] = {
    "linux": "x86_64-manylinux2014",
    "windows": "x86_64-pc-windows-msvc",
}
WHEEL_PLATFORMS: dict[str, str] = {"linux": "manylinux2014_x86_64", "windows": "win_amd64"}


def kit_platforms(kit: Kit, target: Target) -> tuple[str, list[str]]:
    """(uv --python-platform, pip --platform tags) for a kit. A kit whose native
    dependencies only ship newer Linux wheels sets ``[tool.kit] glibc = "2.28"``."""
    if target == "linux" and kit.glibc:
        tag = "manylinux_" + kit.glibc.replace(".", "_")
        return f"x86_64-{tag}", [f"{tag}_x86_64", WHEEL_PLATFORMS[target]]
    return UV_PYTHON_PLATFORMS[target], [WHEEL_PLATFORMS[target]]


# Oracle Instant Client Basic Light 23.9, pinned with the SHA-256 of each archive.
INSTANT_CLIENT: dict[str, tuple[str, str]] = {
    "linux": (
        "https://download.oracle.com/otn_software/linux/instantclient/2390000/"
        "instantclient-basiclite-linux.x64-23.9.0.25.07.zip",
        "664a88e52f04ca787184a78b90ce09d34b1af919830be6973688219550e079b3",
    ),
    "windows": (
        "https://download.oracle.com/otn_software/nt/instantclient/2390000/"
        "instantclient-basiclite-windows.x64-23.9.0.25.07.zip",
        "d4f055ba2e31b04981d7c4478466db6f205035a9d03d2b136d235c691297c360",
    ),
}
INSTANT_CLIENT_NOTICE = (
    "Oracle Instant Client is distributed under Oracle's own licence (see BASIC_LITE_LICENSE "
    "inside the bundle). By bundling it you accept those terms."
)


class Downloads(Protocol):
    def uv_binary(self, target: Target) -> Path: ...

    def python_dir(self, target: Target) -> Path: ...

    def wheels(self, kit: Kit, target: Target) -> Path: ...

    def instant_client(self, target: Target) -> Path: ...

    def compared(self, part: Path) -> Mapping[str, str]:
        """What was in ``part``, one of the above, when it was last compared: see ``hashes``."""
        ...


def default_cache_dir() -> Path:
    if override := os.environ.get("TOFT_KIT_CACHE"):
        return Path(override)
    if sys.platform == "win32" and (local := os.environ.get("LOCALAPPDATA")):
        return Path(local) / "toft-kit" / "cache"
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "toft-kit"


CLEAN = "Run `kit cache clean` and try again."


def copy_url(url: str, dest: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as response, dest.open("wb") as out:
        shutil.copyfileobj(response, out, 64 * 1024)  # so who looks sees it grow


def _not_downloaded(url: str, why: str) -> ExecutionFailed:
    return ExecutionFailed(
        "DOWNLOAD_FAILED",
        f"could not download {url} ({why})",
        hint="Check the network and the proxy (HTTPS_PROXY); `kit doctor` checks both.",
    )


def http_fetch(url: str, dest: Path) -> None:
    """Download ``url`` to ``dest``. Honours HTTPS_PROXY and friends."""
    try:
        copy_url(url, dest)
    except OSError as exc:
        raise _not_downloaded(url, type(exc).__name__) from None


def fetch_apart(url: str, dest: Path, run: Callable[[list[str]], tuple[int, str]]) -> None:
    """``http_fetch`` in a program of its own (``toft_kit.fetch``), which ``run`` runs to its end
    and may end before. An OSError when the disk is full."""
    code, said = run([sys.executable, "-I", "-m", "toft_kit.fetch", url, str(dest)])
    if not code:
        return
    found = re.fullmatch(r"(\w+) (\d+)\s*", said)
    if found and int(found[2]) == errno.ENOSPC:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(dest))
    raise _not_downloaded(url, found[1] if found else "it ended early")


# A URL's user and password (scheme://user:password@host), up to the last @ before the path.
_URL_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s?#]+@")
# A query parameter that holds a credential (?token=..., &X-Amz-Signature=...).
_SECRET_QUERY = re.compile(
    r"(?i)([?&][\w.-]*(?:password|passwd|secret|token|signature|sig|key)[\w.-]*=)[^&\s#`'\"]+"
)


def redact_urls(text: str) -> str:
    """``text`` with the credentials of every URL in it replaced by ``***``. uv prints index
    URLs in its errors, with the user and password they were given; the kit's shared block
    scrubs known settings, but this is free text from another program."""
    return _SECRET_QUERY.sub(r"\1***", _URL_USERINFO.sub(r"\1***@", text))


def _ran(cmd: list[str]) -> tuple[int, str]:
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return done.returncode, done.stderr or done.stdout


def run_checked(cmd: list[str], run: Callable[[list[str]], tuple[int, str]] = _ran) -> None:
    """``cmd``, run to its end by ``run``, which gives its exit code and what it said."""
    try:
        code, said = run(cmd)
    except FileNotFoundError:
        raise ExecutionFailed(
            "COMMAND_MISSING",
            f"{cmd[0]} is not installed",
            hint=f"Install {Path(cmd[0]).name} and put it on PATH; `kit doctor` checks it.",
        ) from None
    if code:
        tail = redact_urls(said).strip().splitlines()[-3:]
        raise ExecutionFailed(
            "COMMAND_FAILED",
            f"{Path(cmd[0]).name} {cmd[1]} failed: {' | '.join(tail)}",
            hint="The message is the command's own; `kit doctor` checks uv and the network.",
        )


def print_to_stderr(message: str) -> None:
    print(message, file=sys.stderr)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_link(path: Path) -> bool:
    return path.is_symlink() or os.path.isjunction(path)


LINK = "to "  # what ``hashes`` has of a link begins so, and no hash does


def hashes(part: Path) -> dict[str, str]:
    """Each file in the folder ``part`` with its hash, and each link with where it leads (uv's own,
    a junction on Windows, leads nowhere once the folder was moved); of a file, that one."""
    if not part.is_dir():
        return {part.name: _sha256(part)}
    found: dict[str, str] = {}
    for here, folders, files in os.walk(part):
        links = [name for name in folders if _is_link(Path(here) / name)]
        folders[:] = sorted({*folders} - {*links})
        for name in sorted([*files, *links]):
            path = Path(here) / name
            held = f"{LINK}{os.readlink(path)}" if _is_link(path) else _sha256(path)
            found[path.relative_to(part).as_posix()] = held
    return found


def _tree_sha256(held: Mapping[str, str]) -> str:
    """One hash over all of ``hashes``."""
    digest = hashlib.sha256()
    for name, one in held.items():
        digest.update(f"{name}\0{one}\0".encode())
    return digest.hexdigest()


def extract_zip(archive: Path, dest: Path, *, skip_prefixes: tuple[str, ...] = ()) -> None:
    """Extract keeping Unix modes and symlink entries (Python's extractall drops both)."""
    root = dest.resolve()
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.filename.startswith(skip_prefixes):
                continue
            target = (dest / info.filename).resolve()
            if root != target and root not in target.parents:
                raise ExecutionFailed(
                    "UNSAFE_ARCHIVE",
                    f"{archive.name}: entry escapes the folder",
                    hint=f"The download is not what was expected. {CLEAN}",
                )
            mode = info.external_attr >> 16
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if (mode & 0o170000) == 0o120000:
                link = z.read(info).decode()
                if os.path.isabs(link) or ".." in Path(link).parts:
                    raise ExecutionFailed(
                        "UNSAFE_ARCHIVE",
                        f"{archive.name}: link {info.filename} escapes",
                        hint=f"The download is not what was expected. {CLEAN}",
                    )
                target.symlink_to(link)
                continue
            target.write_bytes(z.read(info))
            if mode & 0o777:
                target.chmod(mode & 0o777)


def _has_python(path: Path) -> bool:
    return path.is_dir() and any(
        p.name.startswith("cpython-") and p.is_dir() and not p.is_symlink() for p in path.iterdir()
    )


def _relink_top_level(folder: Path) -> None:
    """uv's minor-version links are absolute; make them relative so the folder can move."""
    for path in folder.iterdir():
        if path.is_symlink():
            target = Path(os.readlink(path))
            if target.is_absolute() and target.parent == folder:
                path.unlink()
                path.symlink_to(target.name)


def _requirement_blocks(path: Path) -> list[tuple[str, str]]:
    """(requirement, its block with --hash lines) from a ``uv pip compile`` output."""
    blocks: list[tuple[str, list[str]]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("--hash") and blocks:
            blocks[-1][1].append(line.rstrip("\\").strip())
        elif not line.startswith("-"):
            blocks.append((line.rstrip("\\").strip(), []))
    return [(req, " \\\n    ".join([req, *hashes]) + "\n") for req, hashes in blocks]


def _requirements(path: Path) -> list[str]:
    """Pinned requirement lines from a ``uv pip compile`` output, without comments."""
    return [req for req, _ in _requirement_blocks(path)]


def _pure(wheel_name: str) -> bool:
    return wheel_name.endswith(("-py3-none-any.whl", "-py2.py3-none-any.whl"))


def _record(part: Path) -> Path:
    """Where the hash of a part of the cache is kept: next to it."""
    return part.with_name(part.name + ".sha256")


def _is_there(part: Path) -> bool:
    """Whether the cache has ``part``, as far as a look tells."""
    return part.exists() and _record(part).is_file()


@dataclass(frozen=True)
class Part:
    """Something a bundle is made from: ``uv``, ``python`` or ``wheels``. ``bytes``: what there is
    to download, or what the cache has of it; None where only the download tells."""

    name: str
    target: Target
    bytes: int | None
    there: bool


class CachedDownloads:
    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        fetch: Callable[[str, Path], None] = http_fetch,
        run: Callable[[list[str]], None] = run_checked,
        notice: Callable[[str], None] = print_to_stderr,
        instant_client_sources: Mapping[str, tuple[str, str]] = INSTANT_CLIENT,
        uv_sha256: Mapping[str, str] = UV_SHA256,
        part: Path | None = None,
        getting: Callable[[str, Target], AbstractContextManager[None]] = lambda *_: nullcontext(),
    ) -> None:
        """``part``: the folder for what is on its way, on the disk of the cache (default: next to
        where it goes, and the computer's temp folder). ``getting`` is told of each part that comes
        from elsewhere: the block that it gives is the download."""
        self.cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
        self._fetch = fetch
        self._run = run
        self._notice = notice
        self._ic_sources = instant_client_sources
        self._uv_sha256 = uv_sha256
        self._part = part
        self._getting = getting
        self._compared: dict[Path, Mapping[str, str]] = {}

    def compared(self, part: Path) -> Mapping[str, str]:
        return self._compared[part]

    # -- helpers -----------------------------------------------------------------------

    def _staging(self, part: Path) -> Path:
        """Where ``part`` is made whole, before it is moved to its place."""
        folder = self._part or part.parent
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{part.name}.part-{os.getpid()}"

    def _scratch(self) -> tempfile.TemporaryDirectory[str]:
        if self._part is not None:
            self._part.mkdir(parents=True, exist_ok=True)
        # what a program that was just ended still holds can't go yet: whoever tidies takes it
        return tempfile.TemporaryDirectory(
            prefix="toft-kit-", dir=self._part, ignore_cleanup_errors=self._part is not None
        )

    def _is_whole(self, folder: Path, what: str) -> bool:
        """Whether ``folder`` is in the cache, as it was downloaded."""
        if not folder.is_dir():
            return False
        record, held = _record(folder), hashes(folder)
        if record.is_file() and record.read_bytes() == _tree_sha256(held).encode("ascii"):
            self._compared[folder] = held
            return True
        self._notice(f"{what} in the cache is not as it came: downloading it again")
        return False

    def _keep(self, staging: Path, folder: Path) -> None:
        """Move ``staging``, which is whole, to ``folder``, and keep its hash. Without one (its
        process was killed just then) it counts as not whole."""
        held = hashes(staging)
        folder.parent.mkdir(parents=True, exist_ok=True)
        _record(folder).unlink(missing_ok=True)
        shutil.rmtree(folder, ignore_errors=True)
        move_into_place(staging, folder)
        _record(folder).write_bytes(_tree_sha256(held).encode("ascii"))
        self._compared[folder] = held

    def _install_atomically(self, source: Path, folder: Path) -> None:
        """Copy ``source`` to ``folder`` through a staging folder renamed into place, so an
        interrupted copy never leaves a half-filled folder that looks complete."""
        staging = self._staging(folder)
        shutil.rmtree(staging, ignore_errors=True)
        try:
            shutil.copytree(source, staging, symlinks=True)
            self._keep(staging, folder)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def _download_verified(self, url: str, sha256: str, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / url.rsplit("/", 1)[-1]
        tmp = dest.with_name(dest.name + ".part")
        try:
            self._fetch(url, tmp)
            if _sha256(tmp) != sha256.lower():
                raise ExecutionFailed(
                    "CHECKSUM_MISMATCH",
                    f"checksum mismatch for {url}",
                    hint="Try again; if it fails again, a proxy or mirror changed the download.",
                )
            move_into_place(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
        return dest

    def on_its_way(self) -> int:
        """The bytes that lie in `part` just now."""
        size = 0
        for here, _, files in os.walk(self._part or NO_CACHE):
            for name in files:
                with suppress(OSError):  # it was moved to its place
                    size += os.stat(os.path.join(here, name)).st_size
        return size

    def needs(self, kit: Kit, mode: Mode, target: Target) -> list[Part]:
        """What a bundle is made from, in the order it is got. A look: it downloads nothing, and
        compares no hash."""
        if mode == "slim":
            return []
        uv = Part("uv", target, UV_BYTES[target], _is_there(self._uv(target)))
        if mode == "box":
            return [uv]
        folder = self._python(target)
        python = Part("python", target, PYTHON_BYTES[target], _is_there(folder))
        folder = self._wheels(kit, target)
        there = _is_there(folder)
        size = sum(p.stat().st_size for p in folder.glob("*.whl")) if there else None
        wheels = Part("wheels", target, size, there)
        found = [uv, python, wheels]
        host = self._host()
        if host not in (None, target) and not (python.there and wheels.there):
            own = _is_there(self._uv(host))
            found.insert(1, Part("uv", host, UV_BYTES[host], own))
        return found

    @staticmethod
    def _host() -> Target | None:
        """The system whose uv this computer lacks: its own. None when it has one."""
        from toft_kit.bundle import default_target

        return None if find_program("uv") else default_target()

    def _host_uv(self) -> str:
        if found := find_program("uv"):
            return found
        host = self._host()
        if host is None:
            raise ExecutionFailed(
                "UV_MISSING",
                "uv is not installed on this machine",
                hint="Install uv: https://docs.astral.sh/uv/getting-started/installation/",
            )
        return str(self.uv_binary(host))

    # -- Downloads ---------------------------------------------------------------------

    def _uv(self, target: Target) -> Path:
        name = "uv.exe" if target == "windows" else "uv"
        return self.cache_dir / "uv" / UV_VERSION / target / name

    def _python(self, target: Target) -> Path:
        return self.cache_dir / "python" / PYTHON_PATCH / target

    def _wheels(self, kit: Kit, target: Target) -> Path:
        key = hashlib.sha256((kit.path / "pyproject.toml").read_bytes()).hexdigest()[:16]
        return self.cache_dir / "wheels" / f"{kit.name}-{key}" / target

    def uv_binary(self, target: Target) -> Path:
        exe, record = self._uv(target), _record(self._uv(target))
        if exe.is_file():
            held = hashes(exe)
            if record.is_file() and record.read_bytes() == held[exe.name].encode("ascii"):
                self._compared[exe] = held
                return exe
            self._notice(f"the uv in the cache for {target} is damaged: downloading it again")
        with self._getting("uv", target):
            return self._get_uv(target, exe)

    def _get_uv(self, target: Target, exe: Path) -> Path:
        ext = "zip" if target == "windows" else "tar.gz"
        url = f"{UV_RELEASES}/{UV_VERSION}/uv-{TRIPLES[target]}.{ext}"
        with self._scratch() as scratch:
            expected = self._uv_sha256.get(target)
            if expected is None:  # a uv version without a pinned checksum
                sums = Path(scratch) / "sha256"
                self._fetch(url + ".sha256", sums)
                expected = sums.read_text(encoding="utf-8").split()[0]
            archive = self._download_verified(url, expected, Path(scratch) / "dl")
            data = self._extract_member(archive, exe.name)
        tmp = self._staging(exe)
        exe.parent.mkdir(parents=True, exist_ok=True)
        try:
            tmp.write_bytes(data)
            tmp.chmod(0o755)
            move_into_place(tmp, exe)
        finally:
            tmp.unlink(missing_ok=True)
        digest = hashlib.sha256(data).hexdigest()
        _record(exe).write_bytes(digest.encode("ascii"))
        self._compared[exe] = {exe.name: digest}
        return exe

    @staticmethod
    def _extract_member(archive: Path, name: str) -> bytes:
        missing = ExecutionFailed("BAD_ARCHIVE", f"{archive.name} has no {name}", hint=CLEAN)
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as z:
                member = next((n for n in z.namelist() if n.rsplit("/", 1)[-1] == name), None)
                if member is None:
                    raise missing
                return z.read(member)
        with tarfile.open(archive) as tar:
            found = next((m for m in tar.getmembers() if m.name.rsplit("/", 1)[-1] == name), None)
            extracted = tar.extractfile(found) if found is not None else None
            if extracted is None:
                raise missing
            return extracted.read()

    def python_dir(self, target: Target) -> Path:
        folder = self._python(target)
        if self._is_whole(folder, f"the Python for {target}"):
            return folder
        with self._getting("python", target):
            return self._get_python(target, folder)

    def _get_python(self, target: Target, folder: Path) -> Path:
        # Install next to the cache entry and move it into place only when uv succeeded, so
        # a failed or interrupted install never looks like a usable Python.
        staging = self._staging(folder)
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir()
        try:
            self._run(
                [
                    self._host_uv(),
                    "python",
                    "install",
                    PYTHON_KEYS[target],
                    "--install-dir",
                    str(staging),
                    # By default uv also links python3.12 into the user's bin folder and
                    # registers it in Windows; both would point into the staging folder.
                    "--no-bin",
                    "--no-registry",
                ]
            )
            if not _has_python(staging):
                raise ExecutionFailed(
                    "PYTHON_MISSING",
                    f"uv installed no Python for {target}",
                    hint="Run `kit cache clean --what python` and try again.",
                )
            _relink_top_level(staging)
            self._keep(staging, folder)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return folder

    def wheels(self, kit: Kit, target: Target) -> Path:
        folder = self._wheels(kit, target)
        if self._is_whole(folder, f"what {kit.name} needs on {target}"):
            return folder
        with self._getting("wheels", target):
            return self._get_wheels(kit, target, folder)

    def _get_wheels(self, kit: Kit, target: Target, folder: Path) -> Path:
        with self._scratch() as scratch:
            reqs = Path(scratch) / "requirements.txt"
            uv = self._host_uv()
            compile_cmd = [
                uv,
                "pip",
                "compile",
                str(kit.path / "pyproject.toml"),
                "--python-platform",
                kit_platforms(kit, target)[0],
                "--python-version",
                PYTHON_VERSION,
                "--generate-hashes",
                "--quiet",
                "-o",
                str(reqs),
            ]
            try:
                # Prefer the newest releases that ship a wheel for the target: some projects
                # dropped manylinux2014 (glibc 2.17) wheels in their latest versions.
                self._run([*compile_cmd, "--only-binary", ":all:"])
            except ExecutionFailed:
                # A dependency publishes only an sdist; resolve freely and build it below.
                self._run(compile_cmd)
            staging = Path(scratch) / "wheels"
            staging.mkdir()
            if _requirements(reqs):  # a kit without dependencies gets an empty folder
                platforms = kit_platforms(kit, target)[1]
                self._download_all(uv, reqs, target, platforms, staging, Path(scratch))
            self._install_atomically(staging, folder)
        return folder

    def _download_all(
        self,
        uv: str,
        reqs: Path,
        target: Target,
        platforms: list[str],
        staging: Path,
        scratch: Path,
    ) -> None:
        try:
            self._run(self._download_cmd(uv, ["-r", str(reqs)], platforms, staging))
        except ExecutionFailed:
            # Some requirement has no binary wheel for the target. Retry one by one and build
            # the missing ones from source, accepting only pure-Python results.
            for req, block in _requirement_blocks(reqs):
                one = scratch / "one.txt"
                one.write_text(block, encoding="utf-8")
                self._one_wheel(uv, req, one, target, platforms, staging, scratch)

    @staticmethod
    def _download_cmd(uv: str, what: list[str], platforms: list[str], dest: Path) -> list[str]:
        platform_args = [arg for tag in platforms for arg in ("--platform", tag)]
        return [
            uv,
            "tool",
            "run",
            "pip",
            "download",
            *what,
            "--only-binary=:all:",
            *platform_args,
            "--python-version",
            PYTHON_VERSION,
            "--implementation",
            "cp",
            "--quiet",
            "-d",
            str(dest),
        ]

    def _one_wheel(
        self,
        uv: str,
        req: str,
        req_file: Path,
        target: Target,
        platforms: list[str],
        dest: Path,
        scratch: Path,
    ) -> None:
        try:
            self._run(self._download_cmd(uv, ["--no-deps", "-r", str(req_file)], platforms, dest))
            return
        except ExecutionFailed:
            pass
        built = scratch / "built"
        shutil.rmtree(built, ignore_errors=True)
        name = re.split(r"[<>=!~;\[ ]", req, maxsplit=1)[0]
        self._run(
            [uv, "tool", "run", "pip", "wheel", "--no-deps", "--quiet", "-w", str(built)]
            + ["-r", str(req_file)]
        )
        wheels = list(built.glob("*.whl")) if built.is_dir() else []
        if not wheels or not all(_pure(w.name) for w in wheels):
            raise ExecutionFailed(
                "NO_WHEEL",
                f"{name} has no wheel for {target} and is not pure Python, so it cannot be bundled",
                hint="Pin a version that publishes a wheel for it, or use --mode slim or box, "
                "which install on the target.",
            )
        dest.mkdir(parents=True, exist_ok=True)
        for wheel in wheels:
            shutil.copy2(wheel, dest / wheel.name)

    def instant_client(self, target: Target) -> Path:
        root = self.cache_dir / "instantclient"
        marker = root / ".licence-shown"
        if not marker.exists():
            self._notice(INSTANT_CLIENT_NOTICE)
            root.mkdir(parents=True, exist_ok=True)
            marker.write_text("shown\n", encoding="utf-8")
        folder = root / target
        if self._is_whole(folder, f"Oracle's client for {target}"):
            return folder
        url, sha256 = self._ic_sources[target]
        with self._getting("instantclient", target), self._scratch() as scratch:
            archive = self._download_verified(url, sha256, Path(scratch))
            staging = Path(scratch) / "out"
            extract_zip(archive, staging, skip_prefixes=("META-INF/",))
            tops = [p for p in staging.iterdir() if p.is_dir()]
            inner = tops[0] if len(tops) == 1 else staging
            self._install_atomically(inner, folder)
        return folder
