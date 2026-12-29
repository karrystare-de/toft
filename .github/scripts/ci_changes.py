"""What a CI run compares with, and whether a change touches only the toolkit.

    python .github/scripts/ci_changes.py base
    python .github/scripts/ci_changes.py toolkit-only BASE [--head HEAD] [--github-output FILE]

``base`` fetches the commit the run compares with and prints it: a pull request's base, or
the commit before a push (env ``BASE``, fetched with the run's ``TOKEN``). It prints nothing
for a manual run (``EVENT=workflow_dispatch``), the first push of a branch (``BASE`` all
zeros), or when the fetch fails; the caller then treats everything as changed. The main CI
(ci.yml) and the toolkit's workflows (toolkit.yml, toolkit-live.yml) all start from it.

``toolkit-only`` prints ``skip=true`` when every path changed between BASE and HEAD is the
toolkit's (``TOOLKIT_ONLY``), else ``skip=false``; the main CI then skips its steps, because
toolkit.yml covers the change. A document about the toolkit is no such path: main's tests read its
links and commands. A kit's own is one: it is generated, and toolkit.yml looks at it. A rename
counts as both its old and its new path. When git cannot compare the two, or nothing changed, it
says ``skip=false``.

``changed_paths`` is also how ``scripts/affected_tests.py`` reads a change.

Plain Python and git only: it runs before anything is installed.
"""

from __future__ import annotations

import argparse
import base64
import fnmatch
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

# The toolkit's paths, as GitHub path filters. toolkit.yml runs on these (and on this script),
# so a change to them alone is left to it. A test checks the workflows agree.
TOOLKIT_ONLY = (
    "toolkit/**",
    ".github/workflows/toolkit.yml",
    ".github/workflows/toolkit-live.yml",
)


# a kit's own folder (`*` also matches a `/`)
KITS = ("toolkit/tools/*/*", "toolkit/utils/*/*")


def is_toolkit_only(path: str) -> bool:
    patterns = KITS if path.startswith("toolkit/") and path.endswith(".md") else TOOLKIT_ONLY
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def _git(args: list[str], cwd: Path | None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def fetch_base(environ: Mapping[str, str], cwd: Path | None = None) -> str | None:
    """The commit to compare with, fetched; None when there is none or it cannot be fetched."""
    base = environ.get("BASE", "").strip()
    if environ.get("EVENT") == "workflow_dispatch" or not base.strip("0"):
        return None
    login = base64.b64encode(f"x-access-token:{environ.get('TOKEN', '')}".encode()).decode()
    fetched = _git(
        [
            "-c",
            f"http.extraheader=AUTHORIZATION: basic {login}",
            "fetch",
            "-q",
            "--depth=1",
            "--no-tags",
            "origin",
            base,
        ],
        cwd,
    )
    if fetched.returncode != 0:
        # git's own message names the commit, never the token (it is a header).
        print(f"ci_changes: cannot fetch {base}; comparing with nothing", file=sys.stderr)
        return None
    return base


def changed_paths(base: str, head: str | None = None, cwd: Path | None = None) -> list[str] | None:
    """Every path changed between `base` and `head`, a rename as both its paths; with no
    `head`, between `base` and the working tree, untracked files included. Paths are from the
    checkout's root, as git keeps them (-z: never quoted). None when git cannot tell."""
    diff = _git(["diff", "--no-renames", "--name-only", "-z", base, *([head] if head else [])], cwd)
    if diff.returncode != 0:
        return None
    paths = diff.stdout.split("\0")
    if head is None:
        untracked = _git(["ls-files", "--others", "--exclude-standard", "--full-name", "-z"], cwd)
        if untracked.returncode != 0:
            return None
        paths += untracked.stdout.split("\0")
    return sorted({path for path in paths if path})


def toolkit_only(base: str, head: str, cwd: Path | None = None) -> bool:
    paths = changed_paths(base, head, cwd)
    return bool(paths) and all(is_toolkit_only(path) for path in paths)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("base", help="fetch and print the commit to compare with")
    scope = sub.add_parser("toolkit-only", help="say skip=true for a toolkit-only change")
    scope.add_argument("base")
    scope.add_argument("--head", default="HEAD")
    scope.add_argument("--github-output", type=Path, help="append the line here too")
    args = parser.parse_args(argv)
    if args.command == "base":
        base = fetch_base(os.environ)
        if base:
            print(base)
        return 0
    # strip(): on Windows, `base=$(python ... base)` keeps the \r of Python's \r\n.
    skip = toolkit_only(args.base.strip(), args.head.strip())
    line = f"skip={'true' if skip else 'false'}"
    print(line)
    if args.github_output:
        with args.github_output.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
