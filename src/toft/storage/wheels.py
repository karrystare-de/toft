"""The package store (`runtimes/store/`): `Fetch`, the one place that downloads packages for
runtimes, its requirement files with hashes, and `store.toml`, which records every wheel and
the runtimes that use it (the design, "Runtime scopes and the package store").

A fetch takes the exact versions from the checkout's `uv.lock` (`uv export --frozen`),
resolves them and any plain package for this system (`uv pip compile --generate-hashes`), adds
what building toft's packages as editables needs, and downloads only what the store lacks.
The download ports the toolkit's wheel fetch (`toft_kit/runtimes.py`; ported from debox
1291f13, `debox_kit/runtimes.py`) without importing it: pip downloads every wheel at once,
else one by one, and a requirement with no wheel is built, which is kept only when the result
is pure Python. Nothing reaches the store before every wheel matched its hash: the lock's
hash for a pinned version.

Installs find wheels only through the store's `index.html` (`checked_store`), written from
store.toml after every recorded wheel's bytes were checked again: a file that changed since
is HASH_MISMATCH, one store.toml does not record is never listed, and uv checks each listed
hash once more as it installs (the hash goes into the runtime's uv.lock)."""

from __future__ import annotations

import hashlib
import re
import shutil
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.packages import NAME, download_command, fetch_hint, normal
from toft.core.paths import shown_home
from toft.core.scoped_paths import ScopedPath
from toft.storage.catalog import now
from toft.storage.envuv import HASHES, EnvUv, Ran, failure, hash_hint
from toft.storage.scopes import toml_str

STORE_TOML = "store.toml"
INDEX = "index.html"  # the checked wheels with their hashes: where every install finds them
STORE_LOCK = ".store.lock"
WHEELS = "wheels"
STAGING = ".staging"
UV_CACHE = ".uv-cache"
STORE_WAIT = 300.0  # seconds a fetch waits while another one fills the same store
# What an editable build asks for on top of `[build-system] requires` (PEP 660's
# get_requires_for_build_editable). Only the backend can tell, and an offline install can't
# fetch what it learns that way, so it is named here for the backends toft's packages use.
EDITABLE_REQUIRES = {"hatchling": ("editables~=0.3",)}
# `{name}-{version}(-{build})?-{python}-{abi}-{platform}.whl`: one file name, never a path
# (no separator, no drive or stream colon), so `folder / name` stays in the folder
WHEEL = re.compile(
    r"^(?P<name>[A-Za-z0-9_.]+)-(?P<version>[A-Za-z0-9_.!+]+)(?:-\d[A-Za-z0-9_.]*)?"
    r"-[A-Za-z0-9_.]+-[A-Za-z0-9_.]+-[A-Za-z0-9_.]+\.whl$"
)
PIN = re.compile(r"(?<![<>!~=])==\s*([^\s;,]+)")
HASH = re.compile(r"--hash=sha256:([0-9a-fA-F]{64})")
CHUNK = 1024 * 1024

PipRun = Callable[[list[str]], Ran]  # runs `pip <args>` (through `uv tool run`)


def sha256_file(path: Path) -> str:
    """The SHA-256 of the file at `path`, in hex."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class Requirement:
    """One line of a requirements file: `spec` is the line without its hashes."""

    name: str  # normalized project name
    spec: str
    version: str | None  # the exact pin (`==`), if any
    hashes: tuple[str, ...] = ()  # sha256 hex digests

    @property
    def key(self) -> tuple[str, str | None]:
        return self.name, self.version


def read_requirements(path: Path) -> list[Requirement]:
    """The requirements of a `uv export` or `uv pip compile` output, each with its hashes
    (continuation lines joined, comments and options dropped)."""
    blocks: list[list[str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        line = line.rstrip("\\").strip()
        if line.startswith("--hash") and blocks:
            blocks[-1].append(line)
        elif not line.startswith("-"):
            blocks.append([line])
    return [_requirement(" ".join(b)) for b in blocks]


def _requirement(text: str) -> Requirement:
    hashes = tuple(h.lower() for h in HASH.findall(text))
    spec = re.sub(r"\s*--hash=\S+", "", text).strip()
    name = NAME.match(spec)
    pin = PIN.search(spec.split(";", 1)[0])
    version = pin[1].lower() if pin else None
    return Requirement(normal(name[0] if name else spec), spec, version, hashes)


def merge_pin(a: Requirement, b: Requirement) -> Requirement:
    """One pin from two exports that pin the same version (toft and a plugin): it applies
    where either applies, with the hashes of both. No marker on one side: none at all."""
    base, _, mark_a = (s.strip() for s in a.spec.partition(";"))
    mark_b = b.spec.partition(";")[2].strip()
    if not mark_a or not mark_b:
        spec = base
    elif mark_a == mark_b:
        spec = a.spec
    else:
        spec = f"{base} ; ({mark_a}) or ({mark_b})"
    return replace(a, spec=spec, hashes=tuple(sorted({*a.hashes, *b.hashes})))


def requirements_text(reqs: Iterable[Requirement]) -> str:
    """A requirements file of `reqs`, each with its hashes (pip then checks every one)."""
    lines = [" \\\n    ".join([r.spec, *(f"--hash=sha256:{h}" for h in r.hashes)]) for r in reqs]
    return "\n".join(lines) + "\n"


def wheel_key(filename: str) -> tuple[str, str] | None:
    """(normalized name, version) of a wheel file name, or None for anything else."""
    found = WHEEL.fullmatch(filename)
    return (normal(found["name"]), found["version"].lower()) if found else None


# -- store.toml ------------------------------------------------------------------------------


@dataclass(frozen=True)
class StoreWheel:
    """A wheel in the store: its hash and size when it was checked, whether it belongs to
    the build backend, the runtimes that use it (a runtime scope name each), and when a fetch
    last needed it (UTC, ISO 8601; None in a store.toml from before it was recorded), from
    which `runtimes gc` counts the age of a wheel no runtime uses."""

    sha256: str
    size: int
    build: bool = False
    users: tuple[str, ...] = ()
    fetched_at: str | None = None


def read_store(path: ScopedPath) -> dict[str, StoreWheel]:
    """The wheels `store.toml` records (none when there is none yet); one whose name is no
    wheel's file name is left out. BAD_STORE_TOML when it can't be read."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError):
        raise _bad_store_toml() from None
    try:
        data = tomllib.loads(text)
        return {
            name: StoreWheel(
                str(w["sha256"]),
                int(w["size"]),
                bool(w.get("build", False)),
                tuple(str(u) for u in w.get("users", [])),
                _fetched_at(w.get("fetched_at")),
            )
            for name, w in data.get("wheels", {}).items()
            if WHEEL.fullmatch(name)
        }
    except (tomllib.TOMLDecodeError, KeyError, TypeError, ValueError, AttributeError):
        raise _bad_store_toml() from None


def _bad_store_toml() -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "BAD_STORE_TOML",
        "the package store's store.toml can't be read",
        "store.toml is written by toft: delete it, then run toft runtimes download FEATURES "
        "for each runtime's features (the wheels stay; they are checked again).",
    )


def _fetched_at(value: Any) -> str | None:
    """A recorded fetch time, checked: one that is no ISO 8601 text makes the file broken."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(value)
    datetime.fromisoformat(value)  # ValueError: not a time
    return value


def record_users(
    store: ScopedPath,
    runtime: str | None,
    uses: Callable[[str, StoreWheel], bool | None],
    fetched: Mapping[str, StoreWheel] | None = None,
    fetched_at: str | None = None,
) -> dict[str, StoreWheel]:
    """The one update of store.toml's users: the `fetched` wheels recorded (their users
    kept, `fetched_at` set), then runtime `runtime` added to the users of each wheel `uses`
    says it uses (True), dropped from those it says it does not (False), left as it is for
    the rest (None). Written only when it changed; returns what it holds. Run it under the
    store's lock."""
    path = store / STORE_TOML
    records = read_store(path)
    updated = dict(records)
    for name, w in (fetched or {}).items():
        users = records[name].users if name in records else w.users
        updated[name] = replace(w, users=users, fetched_at=fetched_at or w.fetched_at)
    if runtime is not None:
        for name, w in updated.items():
            use = uses(name, w)
            if use is not None:
                had = set(w.users)
                users = had | {runtime} if use else had - {runtime}
                updated[name] = replace(w, users=tuple(sorted(users)))
    if updated != records:
        path.write_text(store_text(updated))
    return updated


def store_text(wheels: Mapping[str, StoreWheel]) -> str:
    lines = [
        "# Written by toft: the package store's wheels, each checked against its hash, the",
        "# runtimes that use it, and when a fetch last needed it (runtimes gc removes a wheel",
        "# no runtime uses once that is keep_unused_days ago).",
    ]
    for name in sorted(wheels):
        w = wheels[name]
        lines += ["", f"[wheels.{toml_str(name)}]", f"sha256 = {toml_str(w.sha256)}"]
        lines += [f"size = {w.size}", *(["build = true"] if w.build else [])]
        lines.append("users = [" + ", ".join(toml_str(u) for u in sorted(set(w.users))) + "]")
        if w.fetched_at is not None:
            lines.append(f"fetched_at = {toml_str(w.fetched_at)}")
    return "\n".join(lines) + "\n"


def _lock_packages(text: str) -> list[dict[str, Any]] | None:
    """The `[[package]]` tables of a uv.lock's `text`, or None when it can't be read or has
    another shape: a package, a source or a wheel that is no table, or wheels that are no
    list."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    packages = data.get("package", [])
    if not isinstance(packages, list) or not all(isinstance(p, dict) for p in packages):
        return None
    for pkg in packages:
        found = pkg.get("wheels", [])
        if not isinstance(pkg.get("source", {}), dict) or not isinstance(found, list):
            return None
        if not all(isinstance(w, dict) for w in found):
            return None
    return packages


def lock_wheels(text: str) -> set[str] | None:
    """The wheel file names a runtime's uv.lock (`text`) installs, or None when it can't be
    read."""
    packages = _lock_packages(text)
    if packages is None:
        return None
    names: set[str] = set()
    for pkg in packages:
        for w in pkg.get("wheels", []):
            ref = w.get("path") or w.get("url") or w.get("filename")
            if isinstance(ref, str) and ref:
                names.add(re.split(r"[?#]", ref)[0].replace("\\", "/").rsplit("/", 1)[-1])
    return names


def lock_versions(text: str) -> dict[str, str] | None:
    """{package: version} a runtime's uv.lock (`text`) installs, without the runtime's own
    project (a virtual source), or None when it can't be read."""
    packages = _lock_packages(text)
    if packages is None:
        return None
    versions: dict[str, str] = {}
    for pkg in packages:
        name, version = pkg.get("name"), pkg.get("version")
        if "virtual" in pkg.get("source", {}):
            continue
        if isinstance(name, str) and isinstance(version, str):
            versions[normal(name)] = version
    return dict(sorted(versions.items()))


def lock_closure(text: str, names: Iterable[str]) -> set[str]:
    """Packages `names` (each `normal`) of a runtime's uv.lock (`text`) and all that they need, by
    their comparable names; `names` alone when the lock can't be read."""
    needs = {
        normal(str(pkg.get("name"))): [
            normal(str(need["name"])) for need in _needs(pkg) if "name" in need
        ]
        for pkg in _lock_packages(text) or ()
    }
    found: set[str] = set()
    left = list(names)
    while left:
        if (name := left.pop()) not in found:
            found.add(name)
            left += needs.get(name, ())
    return found


def _needs(pkg: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    """What package `pkg` of a uv.lock needs, with what its extras bring."""
    of_extras = pkg.get("optional-dependencies", {})
    for listed in (pkg.get("dependencies", ()), *of_extras.values()):
        yield from (need for need in listed if isinstance(need, Mapping))


def match_store(
    req: Requirement, checked: Mapping[str, StoreWheel], folder: Path
) -> tuple[str, StoreWheel] | None:
    """The store's wheel for `req`: a checked one (`checked_store`) whose hash is one `req`
    allows, else a file nobody recorded (a fetch stopped before it wrote store.toml) whose
    hash matches."""
    for name, w in checked.items():
        allowed = not req.hashes or w.sha256.lower() in req.hashes
        if wheel_key(name) == req.key and allowed:
            return name, w
    for path in sorted(folder.glob("*.whl")) if folder.is_dir() else []:
        if path.name not in checked and wheel_key(path.name) == req.key:
            digest = sha256_file(path)
            if digest in req.hashes:
                return path.name, StoreWheel(digest, path.stat().st_size)
    return None


def checked_store(
    store: ScopedPath, features: Sequence[str], packages: Sequence[str] = ()
) -> dict[str, StoreWheel]:
    """The wheels store.toml records whose file is there, each file's bytes checked against
    its record, and `index.html` written to list them with their hashes (the index every
    install reads). A file whose bytes changed since it was fetched is HASH_MISMATCH, before
    anything is installed. Run it under the store's lock."""
    records = read_store(store / STORE_TOML)
    folder = Path((store / WHEELS).os_path_to_read())
    checked: dict[str, StoreWheel] = {}
    changed: list[str] = []
    for name, w in sorted(records.items()):
        path = folder / name
        if not path.is_file():
            continue
        if path.stat().st_size != w.size or sha256_file(path) != w.sha256.lower():
            changed.append(name)
        else:
            checked[name] = w
    if changed:
        raise _changed(changed, folder, download_command(features, packages))
    write_index(store, checked)
    return checked


def _changed(names: Sequence[str], folder: Path, download: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "HASH_MISMATCH",
        f"{', '.join(names)} in the package store no longer match the hash store.toml "
        "recorded when they were fetched, so nothing was installed",
        f"Something changed them after toft checked them. Delete them from "
        f"{shown_home(folder)}, then fetch them again while online: {download}",
    )


def index_text(wheels: Mapping[str, StoreWheel]) -> str:
    """The store's index page: a link to each wheel with its hash (uv's `--find-links`)."""
    lines = [
        "<!DOCTYPE html>",
        "<!-- Written by toft from store.toml: the wheels it checked, with their hashes. -->",
        "<html><body>",
        *(f'<a href="{WHEELS}/{n}#sha256={wheels[n].sha256}">{n}</a><br>' for n in sorted(wheels)),
        "</body></html>",
    ]
    return "\n".join(lines) + "\n"


def write_index(store: ScopedPath, wheels: Mapping[str, StoreWheel]) -> None:
    """`index.html` for `wheels`, replaced whole (an install may be reading it), and only
    when it changes. Run it under the store's lock."""
    text = index_text(wheels)
    index = store / INDEX
    if index.is_file() and index.read_text() == text:
        return
    (store / STAGING).mkdir(exist_ok=True)
    staged = store / STAGING / f"{INDEX}-{new_id().lower()}"
    staged.write_text(text)
    index.replace_from(staged.os_path_to_write())


# -- downloading -----------------------------------------------------------------------------


def download_all(
    pip: PipRun,
    missing: Sequence[Requirement],
    dest: Path,
    scratch: Path,
    fail: Callable[[Ran], HandlerError],
) -> set[str]:
    """A wheel for each requirement in `dest`: all at once, else one by one. Returns the
    names of wheels built here from a source release (they have no published hash; pip
    checked the hash of the source it built them from). `fail` maps pip's failure."""
    every = scratch / "missing.txt"
    every.write_text(requirements_text(missing), encoding="utf-8")
    if pip(_download_args(["-r", str(every)], dest)).code == 0:
        return set()
    built: set[str] = set()
    one = scratch / "one.txt"
    for req in missing:
        one.write_text(requirements_text([req]), encoding="utf-8")
        got = pip(_download_args(["-r", str(one)], dest))
        if got.code != 0 and HASHES.search(got.text):  # refused: never built from source
            raise fail(got)
        if got.code != 0:
            built |= _build_one(pip, req, one, dest, scratch, lambda got=got: fail(got))
    return built


def _download_args(what: list[str], dest: Path) -> list[str]:
    return [
        "download",
        *what,
        "--no-deps",
        "--only-binary=:all:",
        "--disable-pip-version-check",
        "--no-cache-dir",  # pip's cache is per user: no tenant fetches from another's
        "--quiet",
        "-d",
        str(dest),
    ]


def _build_one(
    pip: PipRun,
    req: Requirement,
    one: Path,
    dest: Path,
    scratch: Path,
    unavailable: Callable[[], HandlerError],
) -> set[str]:
    """Build `req` from its source release, in a folder of its own in the fetch's staging
    folder (which the fetch removes); only pure-Python wheels are kept."""
    out = scratch / f"built-{req.name}"
    made = pip(["wheel", "--no-deps", "--disable-pip-version-check", "--no-cache-dir", "--quiet"]
               + ["-w", str(out), "-r", str(one)])  # fmt: skip
    built = sorted(out.glob("*.whl")) if out.is_dir() else []
    if made.code != 0 or not built:
        raise unavailable()
    if not all(_pure(w.name) for w in built):
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "PACKAGES_UNAVAILABLE",
            f"{req.spec} has no wheel for this system, and it is not pure Python",
            "Pick a version that publishes a wheel for this system (toft runtimes install "
            f'RUNTIME --package "{req.name}==VERSION"), or leave the package out.',
        )
    dest.mkdir(parents=True, exist_ok=True)
    for w in built:
        shutil.copy2(w, dest / w.name)
    return {w.name for w in built}


def _pure(name: str) -> bool:
    return name.endswith(("-py3-none-any.whl", "-py2.py3-none-any.whl"))


@dataclass(frozen=True)
class Checked:
    """A downloaded wheel that matched its requirement's hash (or was built here)."""

    requirement: Requirement
    sha256: str
    size: int


def verify(
    dest: Path,
    missing: Sequence[Requirement],
    built: set[str],
    features: Sequence[str],
    packages: Sequence[str] = (),
) -> tuple[dict[str, Checked], list[Requirement]]:
    """Each wheel in `dest` checked against its requirement's hashes: (file name -> what
    matched, the requirements nothing matched). One mismatch refuses them all
    (HASH_MISMATCH); the caller then removes `dest`, so nothing unchecked stays."""
    by_key = {r.key: r for r in missing}
    checked: dict[str, Checked] = {}
    for path in sorted(dest.glob("*.whl")) if dest.is_dir() else []:
        req = by_key.get(wheel_key(path.name) or ("", None))
        if req is None:  # pip fetched something nobody asked for: it stays behind
            continue
        digest = sha256_file(path)
        if path.name not in built and digest not in req.hashes:
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "HASH_MISMATCH",
                f"{path.name} does not match the hash of {req.spec}; no wheel was kept",
                hash_hint(features, packages),
            )
        checked[path.name] = Checked(req, digest, path.stat().st_size)
    got = {c.requirement.key for c in checked.values()}
    return checked, [r for r in missing if r.key not in got]


# -- a fetch ---------------------------------------------------------------------------------


@contextmanager
def store_lock(store: ScopedPath) -> Iterator[None]:
    """The package store's lock: one fetch or store.toml update at a time (STORE_BUSY after
    `STORE_WAIT` seconds)."""
    lock = (store / STORE_LOCK).os_path_to_write()
    fh = locks.wait_for(lambda: locks.try_lock(lock), wait_s=STORE_WAIT, every_s=0.5)
    if fh is None:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "STORE_BUSY",
            "another toft process is filling the package store",
            "Wait for it to finish, then run the command again.",
        )
    try:
        yield
    finally:
        locks.unlock(fh)


@dataclass(frozen=True)
class Dist:
    """A distribution installed from the checkout: its name, the extras installed (its
    lock's `--extra`s) and its folder (which holds its pyproject.toml)."""

    name: str
    extras: tuple[str, ...]
    path: Path


Key = tuple[str, str | None]


class Fetch:
    """One fetch into the store (`store`, its folder), run under the store's lock in its own
    staging folder (`scratch`, which the caller removes). `features` and `packages` name the
    request in errors; `dists` are toft and the features' plugins."""

    def __init__(
        self,
        uv: EnvUv,
        ck: Path,
        store: ScopedPath,
        dists: Sequence[Dist],
        features: Sequence[str],
        packages: Sequence[str],
        scratch: Path,
    ) -> None:
        self.uv, self.ck, self.store, self.dists = uv, ck, store, dists
        self.features, self.packages, self.scratch = list(features), list(packages), scratch
        self.wheels = Path(store.os_path_to_write()) / WHEELS

    def fail(self, ran: Ran, what: str) -> HandlerError:
        return failure(ran, what=what, features=self.features, packages=self.packages)

    def answer(self, out: Path, what: str) -> list[Requirement]:
        """What uv wrote in `out`: nothing, when a program of that name is no uv."""
        if not out.is_file():
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "UV_FAILED",
                f"uv {what} ended well, and gave no answer",
                "Check that the uv on your PATH is one (uv --version says uv and its version), "
                "then run it again.",
            )
        return read_requirements(out)

    def run(self, runtime: str | None, *, refresh: bool = False) -> dict[str, Any]:
        """Fetch what's missing; store.toml then lists every wheel needed, with `runtime`
        (if given) among its users. Resolution asks the store first; `refresh` asks the
        index first, for newer releases of packages without an exact version."""
        # the offline steps read the index it writes
        checked = checked_store(self.store, self.features, self.packages)
        pins = self.export()
        locked = {p.key: p for p in pins}
        lines = [p.spec for p in pins] + self.packages
        needed: dict[Key, tuple[Requirement, bool]] = {}  # -> (requirement, build backend)
        for r in self.compile("runtime", lines, online_first=refresh):
            needed[r.key] = (_allowed(r, locked), False)
        for r in self.compile("build", self.build_requires(), online_first=False):
            needed[r.key] = (_allowed(r, locked), True)
        found: dict[str, StoreWheel] = {}
        builds: set[str] = set()  # the build backend's wheels this fetch needed
        missing: list[Requirement] = []
        for req, build in needed.values():
            hit = match_store(req, checked, self.wheels)
            if hit is None:
                missing.append(req)
                continue
            found[hit[0]] = replace(hit[1], build=hit[1].build or build)
            if build:
                builds.add(hit[0])
        present = len(found)
        downloaded = self.download(missing, needed, found) if missing else []
        builds.update(n for n in downloaded if found[n].build)
        # every wheel this fetch needed, present or downloaded, is recorded as fetched now;
        # `runtime` uses each of them (and keeps the others it used)
        updated = record_users(
            self.store, runtime, lambda n, w: True if n in found else None, found, now()
        )
        write_index(self.store, {n: w for n, w in updated.items() if n in checked or n in found})
        return {
            "features": self.features,
            "packages": self.packages,
            "wheels": len(found),
            "present": present,
            "downloaded": downloaded,
            "fetched": len(downloaded),
            "build_wheels": sorted(builds),
            "pins": sorted({p.spec for p in pins}),
            # what `runtimes gc` deletes once keep_unused_days old, unless a runtime uses it
            "unused": sorted(n for n in found if not updated[n].users),
        }

    def export(self) -> list[Requirement]:
        """The lock's exact versions, with hashes, for every dist (toft without extras)."""
        pins: dict[Key, Requirement] = {}
        for dist in self.dists:
            out = self.scratch / f"export-{dist.name}.txt"
            words = ["export", "--frozen", "--offline", "--quiet", "--no-dev"]
            words += ["--no-emit-workspace", "--no-header", "--project", str(self.ck)]
            words += ["--package", dist.name, *(a for x in dist.extras for a in ("--extra", x))]
            ran = self.uv.run([*words, "-o", str(out)], cwd=self.ck)
            if ran.code != 0:
                raise self.fail(ran, "export")
            for r in self.answer(out, "export"):
                had = pins.get(r.key)
                pins[r.key] = r if had is None else merge_pin(had, r)
        return list(pins.values())

    def compile(self, label: str, lines: Sequence[str], *, online_first: bool) -> list[Requirement]:
        """The requirements resolved for this system, with hashes: from the store first (no
        network when it holds them), or from the index first when asked for newer releases.
        Only a conflict stops the other attempt. What the store lacks before the index was
        asked is no error to show: each first install would begin with one."""
        if not lines:
            return []
        src, out = self.scratch / f"{label}.in", self.scratch / f"{label}.txt"
        src.write_text("\n".join(lines) + "\n", encoding="utf-8")
        base = ["pip", "compile", str(src), "--quiet", "--generate-hashes", "--no-header"]
        base += ["--no-annotate", *self.uv.python, "-o", str(out)]
        said: dict[bool, Ran] = {}  # offline (the store) or not (the index) -> how it failed
        for offline in (False, True) if online_first else (True, False):
            words = base + (self.uv.offline if offline else [])
            quiet = offline and not online_first
            ran = self.uv.run(words, cwd=self.scratch, index=not offline, quiet=quiet)
            if ran.code == 0:
                return self.answer(out, "pip compile")
            failed = self.fail(ran, "pip compile")
            if failed.code != "PACKAGES_UNAVAILABLE":
                raise failed
            said[offline] = ran
        # the store's answer names what it lacks; the index's says why it gave nothing
        raise HandlerError(
            ErrorCategory.EXTERNAL,
            "PACKAGES_UNAVAILABLE",
            "the packages could not be found in the package store "
            f"({_why(said[True])}) or the index ({_why(said[False])})",
            fetch_hint(self.features, self.packages),
        )

    def build_requires(self) -> list[str]:
        """What building the dists as editables needs (hatchling, editables): an offline
        editable install builds them with these wheels."""
        found: set[str] = set()
        for dist in self.dists:
            data = tomllib.loads((dist.path / "pyproject.toml").read_text(encoding="utf-8"))
            for spec in data.get("build-system", {}).get("requires", []):
                name = NAME.match(spec)
                extra = EDITABLE_REQUIRES.get(normal(name[0])) if name else None
                found.update([spec, *(extra or ())])
        return sorted(found)

    def download(
        self,
        missing: Sequence[Requirement],
        needed: Mapping[Key, tuple[Requirement, bool]],
        found: dict[str, StoreWheel],
    ) -> list[str]:
        """Download, check every hash, then move the wheels in: one mismatch keeps none."""
        dest = self.scratch / "downloads"

        def pip(args: list[str]) -> Ran:
            words = ["tool", "run", *self.uv.python, "pip", *args]
            return self.uv.run(words, cwd=self.scratch, index=True, pip=True)

        built = download_all(
            pip, missing, dest, self.scratch, lambda ran: self.fail(ran, "pip download")
        )
        checked, left = verify(dest, missing, built, self.features, self.packages)
        if left:
            raise HandlerError(
                ErrorCategory.EXTERNAL,
                "PACKAGES_UNAVAILABLE",
                f"no wheel arrived for {', '.join(r.spec for r in left)}",
                fetch_hint(self.features, self.packages),
            )
        (self.store / WHEELS).mkdir(exist_ok=True)
        for name in sorted(checked):
            # a file of the same name there did not match its record or its hash, else it
            # would not have been missing; the store's lock keeps other fetches out meanwhile
            (self.store / WHEELS / name).replace_from(dest / name)
        for name, c in checked.items():
            found[name] = StoreWheel(c.sha256, c.size, needed[c.requirement.key][1])
        return sorted(checked)


def _why(ran: Ran) -> str:
    return ran.why or f"exit code {ran.code}"


def _allowed(r: Requirement, locked: Mapping[Key, Requirement]) -> Requirement:
    """`r` with the hashes its wheel must match: the lock's for a pinned version."""
    pin = locked.get(r.key)
    return replace(r, hashes=pin.hashes) if pin is not None and pin.hashes else r
