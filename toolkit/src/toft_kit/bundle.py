"""Build a kit's zip for a mode and target.

* ``slim``: the kit's files.
* ``box``: plus the uv binary for the target and ``run.sh`` / ``run.cmd``. uv downloads its own
  Python and the packages on first run.
* ``package``: plus a uv-managed standalone Python and the dependency wheels, with uv set to
  offline. The venv is created on first run from those files, without network. Optionally
  Oracle Instant Client for thick mode.

Symlinks inside the bundled Python and client: Linux bundles keep links that point inside the
tree, as relative links (``unzip`` restores them). Windows bundles store the linked file
instead. Links that lead out of the tree and broken links are dropped.

Everything is validated before anything is written, and the zip is written to a temporary
file and moved into place, so a failed build never leaves a half-written zip behind.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import zipfile
import zlib
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, get_args

from toft_kit import __version__
from toft_kit.atomic import move_into_place, write_text_atomic
from toft_kit.catalog import Kit
from toft_kit.downloads import LINK, PYTHON_PATCH, PYTHON_VERSION, UV_VERSION
from toft_kit.envfile import decode_env, parse_env
from toft_kit.errors import ExecutionFailed, InvalidInput, check_choice
from toft_kit.programs import find_program

if TYPE_CHECKING:
    from toft_kit.downloads import Downloads

Mode = Literal["slim", "box", "package"]
Target = Literal["linux", "windows"]
MODES: tuple[str, ...] = get_args(Mode)
TARGETS: tuple[str, ...] = get_args(Target)

FILE_MODE = 0o644
EXEC_MODE = 0o755
LINK_MODE = 0o120777
# uv bookkeeping in a managed-Python folder that must not travel.
PYTHON_SKIP = frozenset({".lock", ".temp", ".gitignore"})
# Files that are zips themselves; the bundle stores them as they are.
ALREADY_COMPRESSED = (".whl", ".zip")
PACKAGE_UV_SETTINGS = (
    ("offline", "true"),
    ("no-index", "true"),
    ("find-links", '["wheels"]'),
    ("python-downloads", '"never"'),
)
CLIENT_ENV_BLOCK = (
    "\n# Bundled Oracle Instant Client (thick mode). Uncomment both lines to use it:\n"
    "# ORACLE_MODE=thick\n"
    "# ORACLE_CLIENT_LIB_DIR=./instantclient\n"
)


@dataclass(frozen=True)
class BuildResult:
    path: Path
    kit: str
    mode: Mode
    target: Target | None
    files: int
    bytes: int
    commit: str | None
    dirty: bool
    warnings: tuple[str, ...]
    run_command: str
    sha256: str = ""

    def to_dict(self) -> dict:
        data = asdict(self)
        data["path"] = str(self.path)
        data["warnings"] = list(self.warnings)
        return data


def default_target() -> Target | None:
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform in ("win32", "cygwin"):
        return "windows"
    return None


def zip_name(kit: str, mode: Mode, target: Target | None) -> str:
    return f"{kit}-slim.zip" if mode == "slim" else f"{kit}-{mode}-{target}.zip"


def run_command(kit: Kit, mode: Mode, target: Target | None) -> str:
    """What starts it, typed in its folder. PowerShell runs no program of that folder by its name
    alone, so ``run.cmd`` has the folder before it, which cmd takes too."""
    if mode == "slim":
        return f"uv run {kit.script}"
    return r".\run.cmd" if target == "windows" else "./run.sh"


def git_state(path: Path) -> tuple[str | None, bool]:
    """The commit checked out around ``path`` and whether ``path`` has uncommitted changes."""
    git = find_program("git")
    if git is None:
        return None, False
    try:
        head = subprocess.run(
            [git, "-C", str(path), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
            encoding="utf-8",
            errors="replace",
        ).stdout.strip()
        status = subprocess.run(
            [git, "-C", str(path), "status", "--porcelain", "--", "."],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
            encoding="utf-8",
            errors="replace",
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None, False
    return head or None, bool(status)


class _ZipWriter:
    """Adds files under one top folder and counts them. ``added`` is told the size of each."""

    def __init__(
        self,
        archive: zipfile.ZipFile,
        root: str,
        added: Callable[[int], None] = lambda size: None,
    ) -> None:
        self.archive = archive
        self.root = root
        self.added = added
        self.files = 0

    def add_bytes(self, rel: str, data: bytes, *, executable: bool = False) -> None:
        info = zipfile.ZipInfo(f"{self.root}/{rel}", date_time=(1980, 1, 1, 0, 0, 0))
        # A wheel is a zip already: deflating it again costs time and saves about 1%.
        stored = rel.endswith(ALREADY_COMPRESSED)
        info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
        info.create_system = 3  # Unix, so unzip honours the mode bits
        info.external_attr = ((EXEC_MODE if executable else FILE_MODE) | 0o100000) << 16
        self.archive.writestr(info, data)
        self.files += 1
        self.added(len(data))

    def add_file(self, rel: str, source: Path) -> None:
        self.add_bytes(rel, source.read_bytes())

    def add_dir(self, rel: str) -> None:
        info = zipfile.ZipInfo(f"{self.root}/{rel}/", date_time=(1980, 1, 1, 0, 0, 0))
        info.create_system = 3
        info.external_attr = (0o40755 << 16) | 0x10  # Unix directory, plus the MS-DOS flag
        self.archive.writestr(info, b"")

    def add_link(self, rel: str, target: str) -> None:
        info = zipfile.ZipInfo(f"{self.root}/{rel}", date_time=(1980, 1, 1, 0, 0, 0))
        info.create_system = 3  # Unix, so unzip honours the mode bits
        info.external_attr = LINK_MODE << 16
        self.archive.writestr(info, target)
        self.files += 1

    def add_part(self, rel: str, source: Path, sha256: str, *, executable: bool = False) -> None:
        """A file of what was downloaded: the bytes that were compared, and no others. Getting the
        rest can have taken minutes since."""
        try:
            data, mode = source.read_bytes(), source.stat().st_mode
        except FileNotFoundError:
            raise _changed(rel) from None
        if hashlib.sha256(data).hexdigest() != sha256:
            raise _changed(rel)
        self.add_bytes(rel, data, executable=executable or bool(mode & 0o111))

    def add_tree(
        self,
        rel: str,
        source: Path,
        compared: Mapping[str, str],
        *,
        keep_links: bool,
        skip: frozenset[str] = frozenset(),
    ) -> None:
        """Add a directory tree: what was ``compared`` of it, and nothing that came there later. See
        the module docstring for how symlinks are handled."""
        for inner, held in compared.items():
            if inner.split("/", 1)[0] in skip:
                continue
            if held.startswith(LINK):
                self._add_symlink(rel, source, inner, compared, keep_links)
            else:
                self.add_part(f"{rel}/{inner}", source / inner, held)

    def _add_symlink(
        self, rel: str, source: Path, inner: str, compared: Mapping[str, str], keep: bool
    ) -> None:
        name, path, top = f"{rel}/{inner}", source / inner, source.resolve()
        if not path.is_symlink():  # a junction that uv made: its folder is there by itself
            return
        if LINK + os.readlink(path) != compared[inner]:
            raise _changed(name)
        resolved = path.resolve()
        if not resolved.exists() or not (resolved == top or top in resolved.parents):
            return
        if keep:
            self.add_link(name, Path(os.path.relpath(resolved, path.parent.resolve())).as_posix())
        elif resolved.is_file():
            self.add_part(name, resolved, compared[resolved.relative_to(top).as_posix()])


def _changed(name: str) -> ExecutionFailed:
    return ExecutionFailed(
        "PART_CHANGED",
        f"{name} was changed in the cache while the zip was made",
        hint="Run it again: what was changed is downloaded again.",
    )


# uv resolves a project for every platform unless told otherwise, and the bundled wheels cover
# only the target, so a dependency with a platform marker (tzdata on Windows) would not resolve.
TARGET_ENVIRONMENTS: dict[str, str] = {
    "linux": "sys_platform == 'linux'",
    "windows": "sys_platform == 'win32'",
}


def package_pyproject(text: str, target: str | None = None) -> str:
    """The kit's pyproject with uv told to install offline from ``wheels/`` only."""
    lines = text.splitlines()
    header = next((i for i, line in enumerate(lines) if line.strip() == "[tool.uv]"), None)
    if header is None:
        lines += ["", "[tool.uv]"]
        header = len(lines) - 1
    end = next(
        (i for i in range(header + 1, len(lines)) if lines[i].lstrip().startswith("[")),
        len(lines),
    )
    present = {lines[i].split("=", 1)[0].strip() for i in range(header + 1, end) if "=" in lines[i]}
    added = [f"{key} = {value}" for key, value in PACKAGE_UV_SETTINGS if key not in present]
    if target is not None and "environments" not in present:
        added.append(f'environments = ["{TARGET_ENVIRONMENTS[target]}"]')
    insert_at = end
    while insert_at > header + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines[insert_at:insert_at] = added
    return "\n".join(lines) + "\n"


def _sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def wrapper_sh(
    script: str, mode: Mode, dependencies: tuple[str, ...] = (), kit: str = "kit"
) -> str:
    """run.sh: checks that uv can start, then runs the script with uv. In a read-only folder
    uv's state goes to the user's cache and the script runs without a project (no uv.lock)."""
    package = mode == "package"
    python_dir = "python" if package else ".python"
    offline = "export UV_PYTHON_DOWNLOADS=never UV_OFFLINE=1\n" if package else ""
    with_args = " ".join(f"--with {_sh_quote(d)}" for d in dependencies)
    ro_python = '"$here/python"' if package else '"$state/.python"'
    ro_index = 'export UV_NO_INDEX=1 UV_FIND_LINKS="$here/wheels"\n' if package else ""
    return (
        "#!/bin/sh\n"
        "# Runs the kit with the uv bundled next to this file. See README.md.\n"
        "set -e\n"
        'here="$(cd "$(dirname "$0")" && pwd)"\n'
        'uv="$here/uv"\n'
        '[ -x "$uv" ] || chmod +x "$uv" 2>/dev/null || true\n'
        'if ! "$uv" --version >/dev/null 2>&1; then\n'
        '  echo "run.sh: cannot start $uv." >&2\n'
        '  echo "run.sh: the folder may be on a noexec mount (often /tmp), or the zip was" >&2\n'
        '  echo "run.sh: lost its file modes. Unzip it with unzip into your home folder." >&2\n'
        "  exit 4\n"
        "fi\n"
        f"export UV_PYTHON_PREFERENCE=only-managed UV_PYTHON={PYTHON_VERSION}\n"
        f"{offline}"
        'if [ -d "$here/instantclient" ]; then\n'
        '  export LD_LIBRARY_PATH="$here/instantclient${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\n'
        "fi\n"
        'if [ -w "$here" ]; then\n'
        f'  export UV_PYTHON_INSTALL_DIR="$here/{python_dir}"\n'
        '  export UV_CACHE_DIR="$here/.uv-cache"\n'
        f'  exec "$uv" run --project "$here" "$here/{script}" "$@"\n'
        "fi\n"
        "# Read-only folder: keep uv's state in the user's cache.\n"
        f'state="${{XDG_CACHE_HOME:-$HOME/.cache}}/toft-kit-run/{kit}-'
        "$(printf '%s' \"$here\" | cksum | cut -d' ' -f1)\"\n"
        'mkdir -p "$state"\n'
        'echo "run.sh: $here is read-only; uv keeps its files in $state" >&2\n'
        f"export UV_PYTHON_INSTALL_DIR={ro_python}\n"
        'export UV_CACHE_DIR="$state/.uv-cache"\n'
        f"{ro_index}"
        f'exec "$uv" run --no-project {with_args} "$here/{script}" "$@"\n'
    )


def wrapper_cmd(
    script: str, mode: Mode, dependencies: tuple[str, ...] = (), kit: str = "kit"
) -> str:
    """run.cmd: the Windows twin of run.sh. Works from a network share (no cd into it)."""
    package = mode == "package"
    python_dir = "python" if package else ".python"
    with_args = " ".join(f'--with "{d}"' for d in dependencies)
    lines = [
        "@echo off",
        "rem Runs the kit with the uv bundled next to this file. See README.md.",
        "setlocal",
        'set "HERE=%~dp0"',
        '"%HERE%uv.exe" --version >nul 2>&1',
        "if errorlevel 1 goto nouv",
        'set "UV_PYTHON_PREFERENCE=only-managed"',
        f'set "UV_PYTHON={PYTHON_VERSION}"',
    ]
    if package:
        lines += ['set "UV_PYTHON_DOWNLOADS=never"', 'set "UV_OFFLINE=1"']
    lines += [
        'copy /y nul "%HERE%.kit-write-test" >nul 2>&1 || goto readonly',
        'del "%HERE%.kit-write-test" >nul 2>&1',
        f'set "UV_PYTHON_INSTALL_DIR=%HERE%{python_dir}"',
        'set "UV_CACHE_DIR=%HERE%.uv-cache"',
        # "%HERE%." because a quoted path ending in a backslash escapes the closing quote.
        f'"%HERE%uv.exe" run --project "%HERE%." "%HERE%{script}" %*',
        "exit /b %ERRORLEVEL%",
        ":readonly",
        f'set "STATE=%LOCALAPPDATA%\\toft-kit-run\\{kit}"',
        'if not exist "%STATE%" mkdir "%STATE%"',
        "echo run.cmd: %HERE% is read-only; uv keeps its files in %STATE% 1>&2",
        (
            'set "UV_PYTHON_INSTALL_DIR=%HERE%python"'
            if package
            else 'set "UV_PYTHON_INSTALL_DIR=%STATE%\\.python"'
        ),
        'set "UV_CACHE_DIR=%STATE%\\.uv-cache"',
    ]
    if package:
        lines += ['set "UV_NO_INDEX=1"', 'set "UV_FIND_LINKS=%HERE%wheels"']
    lines += [
        f'"%HERE%uv.exe" run --no-project {with_args} "%HERE%{script}" %*',
        "exit /b %ERRORLEVEL%",
        ":nouv",
        "echo run.cmd: cannot start uv.exe. If Windows blocked the download, right-click the 1>&2",
        "echo run.cmd: zip, Properties, tick Unblock, then unzip it again. 1>&2",
        "exit /b 4",
    ]
    return "\r\n".join(lines) + "\r\n"


def _validate(
    kit: Kit, mode: str, target: str | None, with_client: bool
) -> tuple[Mode, Target | None]:
    check_choice("BAD_MODE", "mode", mode, MODES)
    if target is not None:
        check_choice("BAD_TARGET", "target", target, TARGETS)
    if with_client and (mode != "package" or kit.client != "oracle-instantclient"):
        raise InvalidInput(
            "CLIENT_NOT_ALLOWED",
            "--with-client works only with --mode package and a kit that declares a client",
            hint="Drop --with-client, or bundle a kit with client = "
            '"oracle-instantclient" in [tool.kit] with --mode package.',
        )
    if mode == "slim":
        return "slim", None
    resolved = target or default_target()
    if resolved is None:
        raise InvalidInput(
            "TARGET_REQUIRED",
            f"{mode} bundles need a target on this system",
            hint="Add --target linux or --target windows.",
        )
    return mode, resolved  # type: ignore[return-value]


def stamp_pyproject(text: str, build: dict[str, str]) -> str:
    """Add ``[tool.kit.build]`` so the unzipped script can say where it came from
    (``<kit>.py --version``, and ``build`` in its JSON)."""
    lines = [text.rstrip("\n"), "", "[tool.kit.build]"]
    lines += [f'{key} = "{value}"' for key, value in build.items()]
    return "\n".join(lines) + "\n"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _own_files(kit: Kit) -> tuple[str, ...]:
    return ".env", kit.script, "pyproject.toml", *kit.other_files


def packed_size(kit: Kit) -> int:
    """About how large the kit's own files are in a zip."""
    return sum(len(zlib.compress((kit.path / name).read_bytes())) for name in _own_files(kit))


def source_sha256(kit: Kit) -> str:
    """One hash over what a zip of ``kit`` is made from: its name, which its folder gives it, its
    files as they are now, and which uv and Python go with them."""
    digest = hashlib.sha256(f"{kit.name}\0{__version__} {UV_VERSION} {PYTHON_PATCH}\0".encode())
    for name in _own_files(kit):
        digest.update(f"{name}\0{sha256_file(kit.path / name)}\0".encode())
    return digest.hexdigest()


def _placeholders(kit: Kit) -> bytes:
    """The kit's .env, which may hold no real value: the very bytes that were looked over."""
    data = (kit.path / ".env").read_bytes()
    env = parse_env(decode_env(data, f"{kit.name}/.env"))
    if unreadable := env.not_understood:
        raise InvalidInput(
            "ENV_NOT_UNDERSTOOD",
            f"{kit.name}/.env lines {', '.join(map(str, unreadable))} are not KEY=VALUE or a "
            "comment",
            hint="Write each line as KEY=VALUE, or start it with # to make it a comment, so the "
            "placeholder check can read every value.",
        )
    if filled := env.filled:
        raise InvalidInput(
            "ENV_NOT_PLACEHOLDER",
            f"{kit.name}/.env has real values for {', '.join(filled)}; only empty values or "
            "<placeholders> may ship",
            hint="Empty them in the source .env, and test in an unzipped copy instead.",
        )
    if lines := env.in_comments:
        raise InvalidInput(
            "ENV_NOT_PLACEHOLDER",
            f"{kit.name}/.env has a value in a comment, in line {', '.join(map(str, lines))}",
            hint="A comment goes into the zip too. Take the value out, or write a <placeholder>; "
            "a comment that is a sentence can stay.",
        )
    return data


def build(
    kit: Kit,
    *,
    mode: Mode = "slim",
    target: Target | None = None,
    out_dir: Path = Path("dist"),
    force: bool = False,
    with_client: bool = False,
    downloads: Downloads | None = None,
    progress: Callable[[str], None] | None = None,
    added: Callable[[int], None] = lambda size: None,
) -> BuildResult:
    mode, target = _validate(kit, mode, target, with_client)
    _placeholders(kit)  # before any download
    out_dir = Path(out_dir)
    if not out_dir.is_absolute():
        out_dir = Path.cwd() / out_dir
    path = out_dir / zip_name(kit.name, mode, target)
    if path.exists() and not force:
        raise InvalidInput("EXISTS", f"{path} already exists", hint="Add --force to replace it.")
    say = progress or (lambda message: None)
    uv = python = wheels = client = None
    if mode != "slim":
        if downloads is None:
            from toft_kit.downloads import CachedDownloads

            downloads = CachedDownloads()
        say(f"getting uv for {target}")
        uv = downloads.uv_binary(target)
        if mode == "package":
            say(f"getting Python for {target}")
            python = downloads.python_dir(target)
            say(f"getting wheels for {target}")
            wheels = downloads.wheels(kit, target)
            if with_client:
                say(f"getting Oracle Instant Client for {target}")
                client = downloads.instant_client(target)

    commit, dirty = git_state(kit.path)
    warnings: list[str] = []
    if dirty:
        warnings.append(f"{kit.name} has uncommitted changes; the zip contains them")

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w") as archive:
            writer = _ZipWriter(archive, kit.name, added)
            env = _placeholders(kit)  # again: the downloads took their time
            if client is not None:
                env = env.rstrip(b"\n") + b"\n" + CLIENT_ENV_BLOCK.encode()
            writer.add_bytes(".env", env)
            writer.add_file(kit.script, kit.path / kit.script)
            pyproject = (kit.path / "pyproject.toml").read_text(encoding="utf-8")
            if mode == "package":
                pyproject = package_pyproject(pyproject, target)
            build_stamp = {
                "commit": commit or "-",
                "dirty": str(dirty).lower(),
                "mode": mode,
                "target": target or "-",
                "kit": __version__,
            }
            pyproject = stamp_pyproject(pyproject, build_stamp)
            writer.add_bytes("pyproject.toml", pyproject.encode())
            for name in kit.other_files:
                writer.add_file(name, kit.path / name)
            if uv is not None:
                writer.add_part(uv.name, uv, downloads.compared(uv)[uv.name], executable=True)
                if target == "windows":
                    writer.add_bytes(
                        "run.cmd",
                        wrapper_cmd(kit.script, mode, kit.dependencies, kit.name).encode(),
                    )
                else:
                    writer.add_bytes(
                        "run.sh",
                        wrapper_sh(kit.script, mode, kit.dependencies, kit.name).encode(),
                        executable=True,
                    )
            keep_links = target == "linux"
            if python is not None:
                compared = downloads.compared(python)
                writer.add_tree("python", python, compared, keep_links=keep_links, skip=PYTHON_SKIP)
            if wheels is not None:
                # A kit with no dependencies still needs the folder: uv reads find-links.
                writer.add_dir("wheels")
                writer.add_tree("wheels", wheels, downloads.compared(wheels), keep_links=False)
            if client is not None:
                compared = downloads.compared(client)
                writer.add_tree("instantclient", client, compared, keep_links=keep_links)
            archive.comment = (
                f"kit:{kit.name} mode={mode} target={target or '-'} commit={commit or '-'} "
                f"dirty={str(dirty).lower()} kit={__version__}"
            ).encode()
        move_into_place(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    digest = sha256_file(path)
    # Next to the zip, in the format `sha256sum -c` and `Get-FileHash` comparisons expect.
    write_text_atomic(path.with_name(path.name + ".sha256"), f"{digest}  {path.name}\n")
    return BuildResult(
        path=path,
        kit=kit.name,
        mode=mode,
        target=target,
        files=writer.files,
        bytes=path.stat().st_size,
        commit=commit,
        dirty=dirty,
        warnings=tuple(warnings),
        run_command=run_command(kit, mode, target),
        sha256=digest,
    )
