"""Run a command with the packages a kit asks for, so a live step's helper (a demo file, a
bucket, a test server) uses the releases the kit itself would:

    python3 toolkit/template/with_deps.py <kit> <command> [args...]

runs `uv run -q --no-project --with <dependency> ... <command> [args...]`, one --with for each
dependency in the kit's pyproject.toml (tools/<kit> or utils/<kit>), as written there.
Plain Python: it runs before anything is installed.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

TOOLKIT_DIR = Path(__file__).resolve().parents[1]


def dependencies(kit: str, toolkit: Path = TOOLKIT_DIR) -> list[str]:
    found = [
        path
        for path in (toolkit / folder / kit / "pyproject.toml" for folder in ("tools", "utils"))
        if path.is_file()
    ]
    if len(found) != 1:
        raise SystemExit(f"with_deps.py: no kit named {kit!r} in {toolkit}")
    project = tomllib.loads(found[0].read_text(encoding="utf-8")).get("project", {})
    return list(project.get("dependencies", []))


def command(kit: str, args: list[str]) -> list[str]:
    withs = [part for dep in dependencies(kit) for part in ("--with", dep)]
    return ["uv", "run", "-q", "--no-project", *withs, *args]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    return subprocess.run(command(argv[0], argv[1:]), check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
