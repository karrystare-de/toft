"""What a zip weighs and what has to be downloaded for it, before it is made: all of it about, and
none of it asked of the network. uv's and Python's sizes are pinned with their versions. A kit's
packages are resolved only as the zip is made: until then toft's own `uv.lock`, which has the
packages of every kit, says what they weigh."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from toft.core.sizes import human_size

if TYPE_CHECKING:
    from toft_kit.catalog import Kit as Source
    from toft_kit.downloads import CachedDownloads, Part

    from toft_toolkit.kept_zips import KeptZip
    from toft_toolkit.package import Size, System

NAMES = {"uv": "uv", "python": "Python", "wheels": "the packages"}
LOCKED_IN = "toft-toolkit"  # the package of uv.lock that has an extra for each kit
ZIPPED = {"python": 9 / 8}  # a zip packs each file by itself: of a Python, that much more
WHEEL = {"windows": re.compile("any|win_amd64"), "linux": re.compile("any|many.*x86_64")}
_CPYTHON = {"implementation_name": "cpython", "platform_python_implementation": "CPython"}
ON = {
    "windows": {"sys_platform": "win32", "os_name": "nt", **_CPYTHON},
    "linux": {"sys_platform": "linux", "os_name": "posix", **_CPYTHON},
}
_COMPARES = re.compile(r"(\w+) ([!=]=) '([^']*)'")


@dataclass(frozen=True)
class Weight:
    """A zip that could be made. `bytes` and `downloads` are of what is known: `at_least` when the
    packages' size is not."""

    bytes: int
    downloads: int
    at_least: bool
    parts: Sequence[Part]

    def report(self, there: KeptZip | None) -> dict[str, Any]:
        """As a row, with numbers for programs and words for people; `there`: the zip that is
        kept."""
        bytes_ = self.bytes if there is None else there.bytes
        least = "at least " if self.at_least and there is None else ""
        gets = [p for p in self.parts if not p.there and p.bytes != 0] if there is None else []
        return {
            "bytes": bytes_,
            "weighs": least + human_size(bytes_),
            "at_least": bool(least),
            "download_bytes": self.downloads if there is None else 0,
            "downloads": ", ".join(map(_said, gets)) or "nothing",
            "parts": [
                {"part": p.name, "system": p.target, "bytes": p.bytes, "there": p.there}
                for p in self.parts
            ],
        }


def _said(part: Part) -> str:
    weight = "size not known" if part.bytes is None else human_size(part.bytes)
    return f"{NAMES[part.name]} ({weight})"


def weigh(
    gets: CachedDownloads,
    kit: Source,
    size: Size,
    system: System | None,
    lock: Mapping[str, Any] | None,
) -> Weight:
    """What a zip weighs, `system` None for the one size that runs on both."""
    from toft_kit.bundle import packed_size

    parts = [] if system is None else needs(gets, kit, size, system, lock)
    inside = [p for p in parts if p.target == system]  # and not the uv that gets the rest
    return Weight(
        packed_size(kit) + sum(round((p.bytes or 0) * ZIPPED.get(p.name, 1)) for p in inside),
        sum(p.bytes or 0 for p in parts if not p.there),
        any(p.bytes is None for p in parts),
        parts,
    )


def needs(
    gets: CachedDownloads, kit: Source, size: Size, system: System, lock: Mapping[str, Any] | None
) -> list[Part]:
    """The parts of the zip, its packages with the size that `lock` gives them."""
    parts = gets.needs(kit, size, system)
    if all(p.bytes is not None for p in parts):
        return parts
    weight = packages(lock, kit, system)
    return [p if p.bytes is not None else replace(p, bytes=weight) for p in parts]


def packages(lock: Mapping[str, Any] | None, kit: Source, system: System) -> int | None:
    """What the packages weigh that `kit` needs on `system`; None when `lock` lacks one."""
    if not kit.dependencies:
        return 0
    locked = {one["name"]: one for one in (lock or {}).get("package", ())}
    todo = _wanted(locked.get(LOCKED_IN, {}), (kit.name,), system)
    if not todo:
        return None
    seen, weighs = set[tuple[str, tuple[str, ...]]](), dict[str, int]()
    while todo:
        name, extras = one = todo.pop()
        if one in seen:
            continue
        seen.add(one)
        package = locked.get(name, {})
        # without a wheel for it, it is built from its source as the zip is made
        whole = [package["sdist"]] if "sdist" in package else []
        fits = [w for w in package.get("wheels", ()) if _fits(w["url"], system)] or whole
        if not fits:
            return None
        weighs[name] = fits[0]["size"]
        todo += _wanted(package, extras, system)
        todo += [_named(d) for d in package.get("dependencies", ()) if _is_for(d, system)]
    return sum(weighs.values())


def _wanted(
    package: Mapping[str, Any], extras: Sequence[str], system: System
) -> list[tuple[str, tuple[str, ...]]]:
    """What the `extras` of `package` bring."""
    brings = package.get("optional-dependencies", {})
    return [_named(one) for x in extras for one in brings.get(x, ()) if _is_for(one, system)]


def _named(one: Mapping[str, Any]) -> tuple[str, tuple[str, ...]]:
    return one["name"], tuple(one.get("extra", ()))


def _is_for(one: Mapping[str, Any], system: System) -> bool:
    """Whether its marker holds there: each comparison in it that toft knows the answer to."""
    compares = _COMPARES.findall(one.get("marker", ""))
    here = ON[system]
    return all((here[x] == value) == (how == "==") for x, how, value in compares if x in here)


def _fits(url: str, system: System) -> bool:
    python, abi, platform = url.rpartition("/")[2].removesuffix(".whl").split("-")[-3:]
    of_python = "cp312" in python or abi in ("none", "abi3")
    return of_python and WHEEL[system].match(platform) is not None
