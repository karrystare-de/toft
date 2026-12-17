"""Copy the shared blocks into every toolkit script.

    uv run python toolkit/template/sync_common.py           # rewrite the scripts
    uv run python toolkit/template/sync_common.py --check   # exit 1 if any script differs

Tools (toolkit/tools) keep the block between the ``# --- kit common: begin`` and
``# --- kit common: end`` lines, a copy of ``kit_common.py``. Utilities (toolkit/utils) keep
the block between ``# --- kit util: begin`` and ``# --- kit util: end``, a copy of
``kit_util.py``. Both sit right after ``from __future__ import annotations``.

A utility can also carry named blocks: code a few utilities share, such as the database
connection or the Kafka login. ``template/blocks/database.py`` holds the ``database`` block
between ``# --- database block: begin`` and ``# --- database block: end ---``, and is copied into
every utility whose script has those two lines.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from toft_kit.atomic import write_text_atomic
from toft_kit.kinds import Kind

TEMPLATE = Path(__file__).resolve().with_name("kit_common.py")
UTIL_TEMPLATE = Path(__file__).resolve().with_name("kit_util.py")
TOOLKIT_DIR = Path(__file__).resolve().parents[1]
TOOLS_DIR = TOOLKIT_DIR / "tools"
UTILS_DIR = TOOLKIT_DIR / "utils"
BLOCKS_DIR = Path(__file__).resolve().with_name("blocks")
BEGIN = "# --- kit common: begin"
END = "# --- kit common: end ---"
UTIL_BEGIN = "# --- kit util: begin"
UTIL_END = "# --- kit util: end ---"
# Each kind's block: its begin and end markers.
MARKERS = {Kind.TOOL: (BEGIN, END), Kind.UTILITY: (UTIL_BEGIN, UTIL_END)}
# The begin line of a named block in a utility: "# --- database block: begin ...".
NAMED_BEGIN = re.compile(r"^# --- ([a-z0-9]+(?: [a-z0-9]+)*) block: begin\b", re.MULTILINE)


@dataclass(frozen=True)
class NamedBlock:
    """A block a few utilities share: its name, and the template file that holds it."""

    name: str
    template: Path

    @property
    def begin(self) -> str:
        return f"# --- {self.name} block: begin"

    @property
    def end(self) -> str:
        return f"# --- {self.name} block: end ---"


def named_blocks(blocks_dir: Path = BLOCKS_DIR) -> list[NamedBlock]:
    """Every template in blocks/: database.py holds the "database" block, schema_registry.py
    the "schema registry" block."""
    if not blocks_dir.is_dir():
        return []
    return [
        NamedBlock(path.stem.replace("_", " "), path) for path in sorted(blocks_dir.glob("*.py"))
    ]


def carriers(named: NamedBlock, utils_dir: Path = UTILS_DIR) -> list[Path]:
    """The utility scripts that carry ``named``."""
    if not utils_dir.is_dir():
        return []
    return [s for s in scripts(utils_dir) if named.begin in s.read_text(encoding="utf-8")]


def block_name(begin: str) -> str:
    """ "kit common" for ``BEGIN``, "kit util" for ``UTIL_BEGIN``."""
    return begin.removeprefix("# --- ").removesuffix(": begin")


def block(text: str, begin: str = BEGIN, end_marker: str = END) -> str:
    start = text.find(begin)
    end = text.find(end_marker)
    if start < 0 or end < start:
        raise ValueError(f"no {block_name(begin)} markers")
    return text[start : end + len(end_marker)]


def scripts(tools_dir: Path = TOOLS_DIR) -> list[Path]:
    found = []
    for folder in sorted(p for p in tools_dir.iterdir() if p.is_dir()):
        pyproject = folder / "pyproject.toml"
        if not pyproject.is_file():
            continue
        meta = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        found.append(folder / meta["tool"]["kit"]["script"])
    return found


def _sync_folder(folder: Path, template: Path, begin: str, end: str, *, check: bool) -> list[Path]:
    if not folder.is_dir():
        return []
    canonical = block(template.read_text(encoding="utf-8"), begin, end)
    stale = []
    for script in scripts(folder):
        text = script.read_text(encoding="utf-8")
        try:
            current = block(text, begin, end)
        except ValueError as exc:
            raise ValueError(f"{script.relative_to(folder.parent)}: {exc}") from None
        if current != canonical:
            stale.append(script)
            if not check:
                write_text_atomic(script, text.replace(current, canonical))
    return stale


def _sync_named(utils_dir: Path, blocks_dir: Path, *, check: bool) -> list[Path]:
    """Copy each named block into the utilities that carry it."""
    if not utils_dir.is_dir():
        return []
    blocks = {named.name: named for named in named_blocks(blocks_dir)}
    stale = []
    for script in scripts(utils_dir):
        text = script.read_text(encoding="utf-8")
        where = script.relative_to(utils_dir.parent)
        for name in dict.fromkeys(NAMED_BEGIN.findall(text)):
            named = blocks.get(name)
            if named is None:
                stem = name.replace(" ", "_")
                raise ValueError(f"{where}: no template/blocks/{stem}.py for its {name} block")
            canonical = block(named.template.read_text(encoding="utf-8"), named.begin, named.end)
            try:
                current = block(text, named.begin, named.end)
            except ValueError as exc:
                raise ValueError(f"{where}: {exc}") from None
            if current != canonical:
                text = text.replace(current, canonical)
                if script not in stale:
                    stale.append(script)
        if script in stale and not check:
            write_text_atomic(script, text)
    return stale


def sync(
    *,
    check: bool,
    tools_dir: Path = TOOLS_DIR,
    utils_dir: Path = UTILS_DIR,
    blocks_dir: Path = BLOCKS_DIR,
) -> list[Path]:
    """Return the scripts whose block differs (and rewrite them unless ``check``)."""
    stale = [
        *_sync_folder(tools_dir, TEMPLATE, BEGIN, END, check=check),
        *_sync_folder(utils_dir, UTIL_TEMPLATE, UTIL_BEGIN, UTIL_END, check=check),
    ]
    return stale + [s for s in _sync_named(utils_dir, blocks_dir, check=check) if s not in stale]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only report differences")
    args = parser.parse_args()
    try:
        stale = sync(check=args.check)
    except ValueError as exc:
        print(f"sync_common: error: {exc}", file=sys.stderr)
        return 2
    verb = "differs" if args.check else "updated"
    for script in stale:
        print(f"{script.relative_to(TOOLKIT_DIR)}: {verb}")
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
