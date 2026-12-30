"""What a runtime takes from the checkout's `uv.lock`: the versions of toft, of its features and of
all that these need. `runtime.toml` keeps a digest of them (`lock_pins`), so an update of toft that
changes one brings the runtime up to date at its next call, and one that changes only what others
use leaves it alone.

Each call looks at this. So `runtime.toml` keeps the digest of the whole file too (`lock_file`):
while that is the same, no package of it is read, which takes 1 ms. Only a file that changed is
looked through, once in a process, and package by package from toft on: that takes 6 ms, where
parsing all of its 450 KB takes 50.

A runtime from before toft kept a digest goes by the versions in its own `uv.lock`, until a change
of it keeps one: when they are what the checkout's lock gives this system, nothing is to be done."""

from __future__ import annotations

import hashlib
import re
import tomllib
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from toft.core.checkout import LOCK, NAME, RUN, split_feature

HEAD = "[[package]]\n"
_NAME = 'name = "'
_CONFLICT = ("<<<<<<<", "=======", ">>>>>>>")
# what reading a text raises that uv did not write, or not to its end
_NOT_A_LOCK = (LookupError, TypeError, AttributeError, ValueError, RecursionError)
_TERM = re.compile(r"(\w+) (==|!=) '([^'*]*)'")
# (a lock file's digest, features) -> `digest`, of the few locks that a process sees
_digests: dict[tuple[str, tuple[str, ...]], str | None] = {}


def kept(ck: Path, features: Iterable[str]) -> dict[str, str]:
    """`runtime.toml`'s fields on the lock of the checkout `ck`, for a runtime with `features`."""
    raw = (ck / LOCK).read_bytes()
    whole = hashlib.sha256(raw).hexdigest()
    return {"lock_file": whole, "lock_pins": digest(raw.decode("utf-8"), features) or ""}


def changed(
    ck: Path,
    features: Iterable[str],
    lock_file: str,
    lock_pins: str,
    has: Callable[[], Mapping[str, str] | None],
    here: Mapping[str, str],
) -> str | None:
    """The digest of what the lock of the checkout `ck` gives a runtime with `features` now, when it
    is not the `lock_pins` that it keeps; None when it is, or when the lock can't be read (a merge
    that is not done): uv would refuse it, and the runtime works as it is. One that keeps none
    is asked what it `has` ({package: version}, None when that can't be read), and what the lock
    gives is what it gives this system (`here`, its PEP 508 variables)."""
    try:
        raw = (ck / LOCK).read_bytes()
        whole = hashlib.sha256(raw).hexdigest()
        if whole == lock_file:
            return None
        key = (whole, tuple(features))
        if key not in _digests:
            _digests[key] = digest(raw.decode("utf-8"), features)
    except (OSError, UnicodeDecodeError):
        return None
    now = _digests[key]
    if now is None or now == lock_pins:
        return None
    if not lock_pins and (own := has()) is not None:
        gives = _readable(raw.decode("utf-8"), features, here)
        if gives is None or all(gives[name] == (own.get(name),) for name in gives):
            return None
    return now


def digest(text: str, features: Iterable[str]) -> str | None:
    """The SHA-256 of what the lock `text` gives a runtime with `features` (`taken`); None when it
    can't be read, whatever it holds."""
    found = _readable(text, features)
    if found is None:
        return None
    lines = (f"{name}=={version}" for name, versions in found.items() for version in versions)
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()


def _readable(
    text: str, features: Iterable[str], here: Mapping[str, str] | None = None
) -> dict[str, tuple[str, ...]] | None:
    try:
        return taken(text, features, here)
    except _NOT_A_LOCK:
        return None


def taken(
    text: str, features: Iterable[str], here: Mapping[str, str] | None = None
) -> dict[str, tuple[str, ...]]:
    """{package: its versions} that the lock `text` gives a runtime with `features`, but for toft
    and its plugins, which are the checkout's own. What only another system needs counts too, unless
    the system `here` is given, by its PEP 508 variables. A text that is no lock of uv's raises one
    of `_NOT_A_LOCK`."""
    tables = _tables(text)
    found: dict[str, tuple[str, ...]] = {}
    left: list[tuple[str, frozenset[str]]] = [(NAME, frozenset())]
    left += [(f"{NAME}-{p}", extras | {RUN}) for p, extras in map(split_feature, features)]
    seen: set[tuple[str, str | None]] = set()
    while left:
        name, extras = left.pop()
        new = {(name, part) for part in (None, *extras)} - seen
        if not new or name not in tables and name.startswith(f"{NAME}-"):
            continue  # a plugin that is gone from the checkout: `drift` says so
        seen |= new
        for package in _read(tables[name]):
            if "editable" not in package.get("source", ()):
                found[name] = tuple(sorted({*found.get(name, ()), package["version"]}))
            left += _needs(package, [part for _, part in new], here)
    return found


def _needs(
    package: Mapping[str, Any], parts: Iterable[str | None], here: Mapping[str, str] | None
) -> Iterable[tuple[str, frozenset[str]]]:
    """What `parts` of a package need `here`: itself (None) and its extras."""
    for part in parts:
        of = package if part is None else package.get("optional-dependencies", {})
        for need in of.get("dependencies" if part is None else part, ()):
            if here is None or _holds(need.get("marker"), here):
                yield need["name"], frozenset(need.get("extra", ()))


def _holds(marker: str | None, here: Mapping[str, str]) -> bool:
    """Whether what has `marker` is needed `here`. It is when that says more than this can tell:
    `a == 'b' and c != 'd'`, with no version."""
    terms = [_TERM.fullmatch(term) for term in (marker or "").split(" and ")]
    for term in terms:
        if term is None or "version" in term[1] or term[1] not in here:
            return True
    return all((here[term[1]] == term[3]) is (term[2] == "==") for term in terms if term)


def _tables(text: str) -> dict[str, list[str]]:
    """The text of each `[[package]]` table of a lock, as uv writes them, by the package's name: one
    with a version for each system has more than one. A conflict that git left anywhere in it is
    one: both its sides stand there."""
    tables: dict[str, list[str]] = {}
    text = "\n" + text.replace("\r\n", "\n")
    if any(f"\n{mark}" in text for mark in _CONFLICT):
        raise ValueError("a conflict")
    for table in text.split(f"\n{HEAD}")[1:]:
        if not table.startswith(_NAME):
            raise KeyError("name")
        tables.setdefault(table[len(_NAME) : table.index('"', len(_NAME))], []).append(table)
    return tables


def _read(tables: Iterable[str]) -> list[dict[str, Any]]:
    return [package for table in tables for package in tomllib.loads(HEAD + table)["package"]]
