"""Write the toolkit plugin's extra for each kit from the kit's own files, so the features a
runtime installs (`toolkit[fixedwidth]`) cannot drift from what the kits need.

    uv run python scripts/gen_kit_extras.py           # rewrite the two parts below
    uv run python scripts/gen_kit_extras.py --check   # exit 1 naming each file that differs

It writes, between markers, and leaves the rest of each file as it is:

- in `plugins/toolkit/pyproject.toml`, one extra a kit: the `dependencies` of
  `toolkit/<tools|utils>/<kit>/pyproject.toml`;
- in the root `pyproject.toml`, `[tool.uv] conflicts`: the kits that can't be installed
  together, or beside main's own packages. uv locks one version of a package for the whole
  workspace, and one for each side of a declared conflict. Two extras clash when the bounds
  they give one package share no version. A clash further down (between what two packages
  need) only uv can see: `uv lock` names the two extras, and `KNOWN_CLASHES` holds them.

After it changed a file, run `uv lock`. Plain Python only: it reads TOML and nothing of toft,
so the toolkit's own CI runs it too.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
MAIN = Path("pyproject.toml")
PLUGIN = Path("plugins", "toolkit", "pyproject.toml")
KITS = (Path("toolkit", "tools"), Path("toolkit", "utils"))
EXTRAS_BEGIN = "# kits: begin (scripts/gen_kit_extras.py writes these; do not edit)"
EXTRAS_END = "# kits: end"
CLASHES_BEGIN = "# kit conflicts: begin (scripts/gen_kit_extras.py writes these; do not edit)"
CLASHES_END = "# kit conflicts: end"
BASE_EXTRA = "run"  # the plugin's base feature: written by hand, and no kit's name
# pairs of kits that `uv lock` refuses together though no bounds of their own clash
KNOWN_CLASHES: tuple[tuple[str, str], ...] = ()

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # what a requirement starts with (PEP 508)
_LOW = re.compile(r">=\s*([0-9.]+)")
_HIGH = re.compile(r"(?<![!~=<>])<\s*([0-9.]+)")

type Extra = tuple[str, str]  # a package of the workspace, and its extra
type Bounds = dict[str, tuple[tuple[int, ...], tuple[int, ...] | None]]


class ExtrasError(Exception):
    """A file this script can't read or won't write: what is wrong, and the `hint` that fixes
    it."""

    def __init__(self, message: str, hint: str) -> None:
        super().__init__(message)
        self.message, self.hint = message, hint


def named(requirement: str) -> str:
    """The package a requirement names: `psycopg[binary]>=3.2,<4` -> `psycopg`."""
    found = _NAME.match(requirement.strip())
    return found[0] if found else requirement


def _project(repo: Path, file: Path) -> Mapping[str, Any]:
    """The `[project]` table of `file`, in checkout `repo`."""
    shown = file.as_posix()
    hint = f"Fix the file, or restore it from git: git checkout -- {shown}"
    try:
        project = tomllib.loads((repo / file).read_text(encoding="utf-8")).get("project")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ExtrasError(f"{shown} can't be read ({type(exc).__name__})", hint) from None
    if not isinstance(project, dict):
        raise ExtrasError(f"{shown} has no [project] table", hint)
    return project


def kits(repo: Path) -> dict[str, list[str]]:
    """Each kit's dependencies, by its name, as its own pyproject.toml gives them."""
    found: dict[str, list[str]] = {}
    for where in KITS:
        folder = repo / where
        for path in sorted(folder.iterdir()) if folder.is_dir() else ():
            if not path.is_dir() or path.name.startswith((".", "_")):
                continue
            if path.name == BASE_EXTRA or path.name in found:
                raise ExtrasError(
                    f"{(where / path.name).as_posix()}: the name is taken (by the plugin's base "
                    "extra, or by another kit)",
                    "Rename the kit's folder, its script and its [project] name.",
                )
            project = _project(repo, where / path.name / "pyproject.toml")
            found[path.name] = [str(d) for d in project.get("dependencies", [])]
    return dict(sorted(found.items()))


def _version(text: str) -> tuple[int, ...]:
    parts = [int(p) for p in text.split(".") if p]
    while len(parts) > 1 and parts[-1] == 0:  # 2.0 is 2
        parts.pop()
    return tuple(parts)


def bounds(requirements: Sequence[str]) -> Bounds:
    """The lowest version of each package `requirements` takes, and the first it does not
    (None for no cap), by normalized name."""
    found: Bounds = {}
    for requirement in requirements:
        spec = requirement.split(";", 1)[0]
        low, high = _LOW.search(spec), _HIGH.search(spec)
        name = re.sub(r"[-_.]+", "-", named(requirement)).lower()
        found[name] = (_version(low[1]) if low else (), _version(high[1]) if high else None)
    return found


def _clash(one: Bounds, other: Bounds) -> bool:
    """Whether a package both bound has no version in both bounds."""
    for name in one.keys() & other.keys():
        (low, high), (low2, high2) = one[name], other[name]
        if (high2 is not None and low >= high2) or (high is not None and low2 >= high):
            return True
    return False


def _main_extras(project: Mapping[str, Any]) -> Iterator[tuple[Extra, Bounds]]:
    """The root's extras, each with the bounds it and the root's extras it names give."""
    name, extras = str(project.get("name", "")), project.get("optional-dependencies", {})
    for extra, requirements in sorted(extras.items()):
        held = [*project.get("dependencies", []), *requirements]
        for requirement in requirements:
            inner = re.match(rf"{re.escape(name)}\[([^\]]*)\]", requirement)
            for other in inner[1].split(",") if inner else ():
                held += extras.get(other.strip(), [])
        yield (name, extra), bounds(held)


def clashes(repo: Path, wanted: Mapping[str, Sequence[str]]) -> list[tuple[Extra, Extra]]:
    """The pairs of extras never installed together: kits against each other, and against the
    root's extras."""
    plugin = str(_project(repo, PLUGIN).get("name", ""))
    mine = {(plugin, kit): bounds(requirements) for kit, requirements in wanted.items()}
    sides = {**dict(_main_extras(_project(repo, MAIN))), **mine}
    found = {
        tuple(sorted((one, other)))
        for one in mine
        for other in sides
        if one != other and _clash(sides[one], sides[other])
    }
    for pair in KNOWN_CLASHES:
        one, other = sorted((plugin, kit) for kit in pair)
        found.add((one, other))
    return sorted(found)  # type: ignore[arg-type]


def _extras_text(wanted: Mapping[str, Sequence[str]]) -> str:
    return "".join(
        f"{kit} = [{', '.join(json.dumps(r, ensure_ascii=False) for r in requirements)}]\n"
        for kit, requirements in wanted.items()
    )


def _clashes_text(pairs: Sequence[tuple[Extra, Extra]]) -> str:
    if not pairs:
        return "conflicts = []\n"
    rows = [
        "    [" + ", ".join(f'{{ package = "{p}", extra = "{e}" }}' for p, e in pair) + "],\n"
        for pair in pairs
    ]
    return "conflicts = [\n" + "".join(rows) + "]\n"


def _between(file: Path, text: str, begin: str, end: str, new: str) -> str:
    """`text` of `file` with `new` between its markers."""
    start, stop = text.find(begin + "\n"), text.find(end)
    if start < 0 or stop < start:
        raise ExtrasError(
            f"{file.as_posix()} has no `{begin}` line with `{end}` after it",
            "Put the two lines back where the generated part goes, then run this again.",
        )
    return text[: start + len(begin) + 1] + new + text[stop:]


def _write(path: Path, text: str) -> None:
    """Write `text` whole or not at all: stage it beside `path`, then replace."""
    staged = path.with_name(f".{path.name}.tmp")
    staged.write_text(text, encoding="utf-8", newline="\n")
    os.replace(staged, path)


def sync(repo: Path, *, check: bool) -> list[str]:
    """The files that differ from what the kits say, rewritten unless `check`. Everything is
    worked out before the first is written."""
    wanted = kits(repo)
    parts = (
        (PLUGIN, EXTRAS_BEGIN, EXTRAS_END, _extras_text(wanted)),
        (MAIN, CLASHES_BEGIN, CLASHES_END, _clashes_text(clashes(repo, wanted))),
    )
    stale: dict[Path, str] = {}
    for file, begin, end, new in parts:
        old = (repo / file).read_text(encoding="utf-8")
        text = _between(file, old, begin, end, new)
        if text != old:
            stale[file] = text
    if not check:
        for file, text in stale.items():
            _write(repo / file, text)
    return [file.as_posix() for file in stale]


def main(argv: Sequence[str] | None = None, repo: Path = REPO) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only report the files that differ")
    args = parser.parse_args(argv)
    try:
        stale = sync(repo, check=args.check)
    except ExtrasError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        print(f"fix: {exc.hint}", file=sys.stderr)
        return 2
    for file in stale:
        print(f"{file}: {'differs from the kits' if args.check else 'updated'}")
    if stale and args.check:
        print("fix: run `uv run python scripts/gen_kit_extras.py`, then `uv lock`, and commit both")
    elif stale:
        print("next: run `uv lock`, and commit it too")
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
