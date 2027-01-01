"""The library facade. The ``kit`` command calls this, and so can a toft plugin.

Every function returns a JSON-ready dict and raises ``KitError`` for expected failures.
"""

from __future__ import annotations

import contextlib
import shutil
import subprocess
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from toft_kit.bundle import (
    CLIENT_ENV_BLOCK,
    MODES,
    TARGETS,
    build,
    git_state,
    run_command,
    sha256_file,
)
from toft_kit.catalog import Kit, KitSource, find_source, get_kit
from toft_kit.catalog import list_kits as _list_kits
from toft_kit.downloads import Downloads, default_cache_dir
from toft_kit.envfile import EnvFile, decode_env, parse_env, read_env
from toft_kit.errors import InvalidInput, KitError, check_choice, did_you_mean
from toft_kit.kinds import Kind
from toft_kit.programs import find_program


def _source(kits_dir: Path | None, cwd: Path | None) -> KitSource:
    return find_source(override=kits_dir, cwd=cwd)


def _source_dict(source: KitSource) -> dict[str, str]:
    data = {"path": str(source.path), "origin": source.origin}
    if source.utils is not None:
        data["utils"] = str(source.utils)
    return data


def _summary(kit: Kit) -> dict[str, Any]:
    return {
        "name": kit.name,
        "title": kit.title,
        "summary": kit.summary,
        "engine": kit.engine,
        "tags": list(kit.tags),
        "kind": kit.kind.value,
        "shape": kit.shape,
    }


def _check_kind(kind: str | None) -> None:
    if kind is not None:
        check_choice("BAD_KIND", "kind", kind, [k.value for k in Kind])


def list_kits(
    *,
    kits_dir: Path | None = None,
    cwd: Path | None = None,
    tag: str | None = None,
    engine: str | None = None,
    kind: str | None = None,
) -> dict[str, Any]:
    _check_kind(kind)
    source = _source(kits_dir, cwd)
    problems: list[InvalidInput] = []
    kits = _list_kits(source, problems=problems)
    if tag:
        kits = [kit for kit in kits if tag.lower() in (x.lower() for x in kit.tags)]
    if engine:
        kits = [kit for kit in kits if kit.engine.lower() == engine.lower()]
    if kind:
        kits = [kit for kit in kits if kit.kind == kind]
    return {
        "source": _source_dict(source),
        "kits": [_summary(kit) for kit in kits],
        "problems": [p.to_dict() for p in problems],
    }


def show_kit(
    name: str,
    *,
    file: str | None = None,
    kits_dir: Path | None = None,
    cwd: Path | None = None,
) -> dict[str, Any]:
    source = _source(kits_dir, cwd)
    kit = get_kit(source, name)
    files = [".env", kit.script, "pyproject.toml", *kit.other_files]
    commit, dirty = git_state(kit.path)
    data: dict[str, Any] = {
        "source": _source_dict(source),
        # Where a bundled zip would come from: the commit, and whether the kit has local edits.
        "provenance": {"commit": commit, "dirty": dirty},
        **_summary(kit),
        "client": kit.client,
        "dependencies": list(kit.dependencies),
        "files": files,
        # Keys and their comments only: values may be placeholders today and secrets tomorrow.
        "env": [{"key": e.key, "comment": e.comment} for e in read_env(kit.path / ".env").entries],
        "run": {
            "slim": run_command(kit, "slim", None),
            "box": {target: run_command(kit, "box", target) for target in TARGETS},
            "package": {target: run_command(kit, "package", target) for target in TARGETS},
        },
    }
    if file is not None:
        if file not in files:
            raise InvalidInput(
                "UNKNOWN_FILE",
                f"{name} has no file {file!r}",
                hint=did_you_mean(file, files, f"Use one of: {', '.join(files)}."),
            )
        data["content"] = (kit.path / file).read_text(encoding="utf-8")
    return data


def bundle_kit(
    name: str,
    *,
    mode: str = "slim",
    target: str | None = None,
    out_dir: Path | None = None,
    force: bool = False,
    with_client: bool = False,
    kits_dir: Path | None = None,
    cwd: Path | None = None,
    downloads: Downloads | None = None,
    progress: Callable[[str], None] | None = None,
    added: Callable[[int], None] = lambda size: None,
) -> dict[str, Any]:
    check_choice("BAD_MODE", "mode", mode, MODES)
    if target is not None:
        check_choice("BAD_TARGET", "target", target, TARGETS)
    base = Path(cwd) if cwd is not None else Path.cwd()
    out = Path(out_dir) if out_dir is not None else Path("dist")
    if not out.is_absolute():
        out = base / out
    kit = get_kit(_source(kits_dir, cwd), name)
    result = build(
        kit,
        mode=mode,  # type: ignore[arg-type]
        target=target,  # type: ignore[arg-type]
        out_dir=out,
        force=force,
        with_client=with_client,
        downloads=downloads,
        progress=progress,
        added=added,
    )
    return result.to_dict()


# -- several kits at once --------------------------------------------------------------


def bundle_kits(
    names: list[str],
    *,
    all_kits: bool = False,
    kind: str | None = None,
    kits_dir: Path | None = None,
    cwd: Path | None = None,
    progress: Callable[[str], None] | None = None,
    **options: Any,
) -> dict[str, Any]:
    """Bundle each kit in turn. One failure does not stop the others; it is reported.

    With ``all_kits``, every tool and utility (or only one ``kind``)."""
    _check_kind(kind)
    if all_kits:
        listed = list_kits(kits_dir=kits_dir, cwd=cwd, kind=kind)
        names = [kit["name"] for kit in listed["kits"]]
    if not names:
        raise InvalidInput(
            "MISSING_NAME",
            "no kit to bundle",
            hint="Name kits, as in `kit bundle postgres mysql`, or use --all.",
        )
    results, errors = [], []
    for name in names:
        if progress:
            progress(f"== {name}")
        try:
            results.append(
                bundle_kit(name, kits_dir=kits_dir, cwd=cwd, progress=progress, **options)
            )
        except KitError as exc:
            errors.append({"kit": name, **exc.to_dict()})
    return {"results": results, "errors": errors}


# -- verify a bundled zip -------------------------------------------------------------


def _comment_fields(comment: str) -> dict[str, str]:
    fields = {}
    for part in comment.split():
        key, sep, value = part.partition("=")
        if sep:
            fields[key] = value
        elif part.startswith("kit:"):
            fields["name"] = part[4:]
    return fields


ENV_LIMIT = 1 << 20  # a kit's .env is a few KB: one past this is none


def _member(archive: zipfile.ZipFile, name: str, limit: int) -> bytes:
    """A member's bytes, never more than ``limit``: a small zip can hold gigabytes, and this
    one may be anybody's."""
    if archive.getinfo(name).file_size > limit:
        raise _bad_zip(archive, "holds a file too big for a kit's")
    try:
        return archive.read(name)
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError):
        # torn, encrypted, or packed in a way Python does not read
        raise _bad_zip(archive, "holds a file that cannot be read") from None


def _bad_zip(archive: zipfile.ZipFile, why: str) -> InvalidInput:
    return InvalidInput(
        "BAD_ZIP",
        f"{Path(archive.filename or 'the zip').name} {why}",
        hint="Bundle the kit again with `kit bundle`, or copy the zip again.",
    )


def _same(archive: zipfile.ZipFile, inside: str | None, name: str, source: bytes) -> bool:
    """Whether the zip's file is the kit's. ``--with-client`` appends a commented block to
    .env; that is not a change."""
    if inside is None:
        return False
    if name == ".env":
        return _member(archive, inside, ENV_LIMIT).startswith(source.rstrip(b"\n"))
    if archive.getinfo(inside).file_size != len(source):
        return False
    return _member(archive, inside, len(source)) == source


def verify_zip(
    path: Path, *, kits_dir: Path | None = None, cwd: Path | None = None
) -> dict[str, Any]:
    """Check a bundled zip: its checksum file, that its .env holds placeholders only, and
    whether the kit's source has changed since (a stale zip)."""
    path = Path(path)
    if not path.is_file():
        raise InvalidInput(
            "NO_ZIP",
            f"{path} does not exist",
            hint="Check the path; `kit bundle` writes to ./dist.",
        )
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise InvalidInput(
            "BAD_ZIP",
            f"{path.name} is not a zip file",
            hint="Bundle the kit again with `kit bundle`, or copy the zip again.",
        ) from None
    problems: list[str] = []
    with archive:
        fields = _comment_fields(archive.comment.decode("utf-8", "replace"))
        kit_name = fields.get("name")
        if not kit_name:
            raise InvalidInput(
                "NOT_A_KIT_ZIP",
                f"{path.name} was not written by kit bundle",
                hint="Verify a zip `kit bundle` wrote: its comment names the kit.",
            )
        members = {n.split("/", 1)[1]: n for n in archive.namelist() if "/" in n}
        env_data = _member(archive, members[".env"], ENV_LIMIT) if ".env" in members else b""
        try:
            # toft's own words under it have settings in a comment, and no value of anybody's
            env = parse_env(decode_env(env_data.removesuffix(CLIENT_ENV_BLOCK.encode()), ".env"))
        except InvalidInput as exc:
            env = EnvFile((), (), ())
            problems.append(exc.message)
        problems += [f".env line {n} is not KEY=VALUE or a comment" for n in env.not_understood]
        problems += [f".env line {n} has a value in a comment" for n in env.in_comments]
        if env.filled:
            problems.append(f".env has real values for {', '.join(env.filled)}")
        sums = path.with_name(path.name + ".sha256")
        checksum = None
        if sums.is_file():
            with sums.open("rb") as f:
                expected = f.read(4096).decode("utf-8", "replace").split()
            checksum = expected[:1] == [sha256_file(path)]
            if not checksum:
                problems.append("the zip does not match its .sha256 file")
        changed: list[str] | None = None
        current_commit = None
        try:
            kit = get_kit(_source(kits_dir, cwd), kit_name)
        except KitError:
            kit = None
        if kit is not None:
            changed = []
            for name in (".env", kit.script, *kit.other_files):
                source = (kit.path / name).read_bytes()
                if not _same(archive, members.get(name), name, source):
                    changed.append(name)
            current_commit, _ = git_state(kit.path)
    stale = bool(changed)
    if stale:
        problems.append(f"stale: {', '.join(changed or [])} changed since the zip was built")
    return {
        "path": str(path),
        "kit": kit_name,
        "mode": fields.get("mode"),
        "target": None if fields.get("target") in (None, "-") else fields.get("target"),
        "commit": None if fields.get("commit") in (None, "-") else fields.get("commit"),
        "dirty": fields.get("dirty") == "true",
        # The toft-kit version that built the zip.
        "kit_version": fields.get("kit"),
        "checksum_ok": checksum,
        "stale": stale if changed is not None else None,
        "changed_files": changed or [],
        "current_commit": current_commit,
        "problems": problems,
        "ok": not problems,
    }


# -- cache and doctor ------------------------------------------------------------------


CACHE_PARTS = ("uv", "python", "wheels", "instantclient")


def _size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


def cache_info(cache_dir: Path | None = None) -> dict[str, Any]:
    root = cache_dir or default_cache_dir()
    parts = []
    for name in CACHE_PARTS:
        folder = root / name
        entries = sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []
        parts.append(
            {"name": name, "entries": entries, "bytes": _size(folder) if folder.is_dir() else 0}
        )
    return {"path": str(root), "parts": parts, "bytes": sum(p["bytes"] for p in parts)}


def cache_clean(what: str = "all", cache_dir: Path | None = None) -> dict[str, Any]:
    check_choice("BAD_CACHE_PART", "what", what, ("all", *CACHE_PARTS))
    root = cache_dir or default_cache_dir()
    removed = 0
    for name in CACHE_PARTS if what == "all" else (what,):
        folder = root / name
        if folder.is_dir():
            removed += _size(folder)
            shutil.rmtree(folder)
        elif folder.is_file():  # nothing could be cached while it lies there
            removed += folder.stat().st_size
            folder.unlink()
    return {"path": str(root), "removed": what, "bytes": removed}


DOCTOR_URLS = (
    ("PyPI", "https://pypi.org/simple/pip/"),
    ("GitHub releases (uv)", "https://github.com/astral-sh/uv/releases"),
    ("Python builds", "https://github.com/astral-sh/python-build-standalone/releases"),
)


def _reach(url: str, timeout: float) -> str:
    try:
        request = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return f"ok ({response.status})"
    except urllib.error.HTTPError as exc:
        return f"ok ({exc.code})" if exc.code < 500 else f"error ({exc.code})"
    except OSError as exc:
        return f"error ({type(exc).__name__})"


def network_checks() -> list[dict[str, str]]:
    """Whether what box and package bundles download from can be reached."""
    found = [(name, _reach(url, 10.0)) for name, url in DOCTOR_URLS]
    return [
        {"name": name, "status": "ok" if said.startswith("ok") else "problem", "detail": said}
        for name, said in found
    ]


def doctor(
    *, kits_dir: Path | None = None, cwd: Path | None = None, network: bool = True
) -> dict[str, Any]:
    """What kit bundle needs: uv, git, a writable cache, the network (or a proxy)."""
    checks: list[dict[str, str]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "status": "ok" if ok else "problem", "detail": detail})

    uv = find_program("uv")
    version = ""
    if uv:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            version = subprocess.run(
                [uv, "--version"],
                capture_output=True,
                text=True,
                timeout=10,
                encoding="utf-8",
                errors="replace",
            ).stdout.strip()
    add("uv", bool(uv), version or "not on PATH; box and package bundles download their own")
    add("git", bool(find_program("git")), "records the commit in each zip")
    root = default_cache_dir()
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe = root / ".doctor"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        add("cache", True, str(root))
    except OSError as exc:
        add("cache", False, f"{root} is not writable ({type(exc).__name__}); set TOFT_KIT_CACHE")
    proxies = {k: v for k, v in urllib.request.getproxies().items() if k in ("http", "https")}
    add("proxy", True, ", ".join(f"{k}: {_hide_login(v)}" for k, v in proxies.items()) or "none")
    source = _source(kits_dir, cwd)
    listed = list_kits(kits_dir=kits_dir, cwd=cwd)
    utilities = sum(1 for kit in listed["kits"] if kit["kind"] == Kind.UTILITY)
    add(
        "kits",
        not listed["problems"],
        f"{len(listed['kits']) - utilities} tools and {utilities} utilities "
        f"from {source.path.parent if source.utils else source.path} ({source.origin})"
        + (f", {len(listed['problems'])} broken" if listed["problems"] else ""),
    )
    if network:
        checks += network_checks()
    return {"ok": all(c["status"] == "ok" for c in checks), "checks": checks}


def _hide_login(url: str) -> str:
    parts = urlsplit(url)
    if parts.password:
        return url.replace(parts.password, "***")
    return url
