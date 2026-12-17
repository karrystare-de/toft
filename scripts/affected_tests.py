"""Print the tests a change can affect, space separated, for pytest (AGENTS.md, "Tests").

    uv run python scripts/affected_tests.py
    sel=$(uv run python scripts/affected_tests.py) && [ -n "$sel" ] && \\
        uv run pytest -m "not integration and not e2e" -n logical --dist worksteal $sel

The change is everything that differs from where this branch left main (`git merge-base HEAD
origin/main`, else `main`): commits, edits not yet committed and untracked files. A moved file
counts in its old place and its new one. It prints nothing when no test is affected (docs only),
and every unit test and every plugin's tests when there is no main to compare with.

- `src/toft/<module>/...` or `tests/unit/<module>/...`: `tests/unit/<module>`; a module
  with no tests of its own yet selects every unit test.
- `plugins/<name>/...`: `plugins/<name>/tests`.
- `src/toft/{core,dispatch,contracts}/...` (the core packages), the `toft` package's own files
  (`src/toft/modules.py`) and `tests/unit/conftest.py`: every unit test and every plugin's.
- `src/toft/{runtimes,storage}/...`: the end-to-end tests too.
- `pyproject.toml`, `uv.lock` or the root `conftest.py`: all of the above.
- `scripts/...` and `.github/...`: `tests/unit/core`, which tests them.

Only paths that exist are printed: pytest refuses the others.
"""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("ci_changes", REPO / ".github/scripts/ci_changes.py")
ci_changes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_changes)  # how CI reads a change; read the same way here
BASE = "main"  # work branches are cut from main and merge back into it
UNIT = "tests/unit"
E2E = "tests/e2e"
CORE_TESTS = "tests/unit/core"  # also where the scripts' and CI's tests live
CORE = frozenset({"core", "dispatch", "contracts"})
E2E_MODULES = frozenset({"runtimes", "storage"})  # a change can break a real runtime's run
EVERYTHING = frozenset({"pyproject.toml", "uv.lock", "conftest.py"})


def _exists(path: str) -> bool:
    return (REPO / path).exists()


def plugin_tests() -> list[str]:
    """Every plugin's test folder in this checkout."""
    return sorted(p.relative_to(REPO).as_posix() for p in REPO.glob("plugins/*/tests"))


def unit_and_plugin_tests(
    exists: Callable[[str], bool] = _exists,
    plugin_tests: Callable[[], list[str]] = plugin_tests,
) -> list[str]:
    """What a change to a core package selects: every unit test and every plugin's tests."""
    return sorted(p for p in {UNIT, *plugin_tests()} if exists(p))


def affected(
    changed: Sequence[str],
    exists: Callable[[str], bool] = _exists,
    plugin_tests: Callable[[], list[str]] = plugin_tests,
) -> list[str]:
    """The test paths the changed paths (from the checkout's root) can affect, sorted."""
    picked: set[str] = set()
    every_unit = e2e = False
    for path in changed:
        parts = PurePosixPath(path).parts
        if path in EVERYTHING:
            every_unit = e2e = True
        elif parts[:1] in {("scripts",), (".github",)}:
            picked.add(CORE_TESTS)
        elif parts[:1] == ("plugins",) and len(parts) > 2:
            picked.add(f"plugins/{parts[1]}/tests")
        elif parts[:2] == ("src", "toft") and len(parts) > 2:
            module = parts[2]
            if len(parts) == 3 or module in CORE or not exists(f"{UNIT}/{module}"):
                every_unit = True
            else:
                picked.add(f"{UNIT}/{module}")
            e2e = e2e or (len(parts) > 3 and module in E2E_MODULES)
        elif parts[:2] == ("tests", "unit") and len(parts) == 3:
            if parts[2].startswith("test_") and parts[2].endswith(".py"):
                picked.add(path)  # a test file of its own
            else:
                every_unit = True  # a conftest or helper reaches every unit test
        elif parts[:2] == ("tests", "unit") and len(parts) > 3:
            picked.add(f"{UNIT}/{parts[2]}")
        elif parts[:2] == ("tests", "e2e"):
            e2e = True
    if every_unit:
        picked = set(unit_and_plugin_tests(exists, plugin_tests))
    if e2e:
        picked.add(E2E)
    return sorted(p for p in picked if exists(p))


def _merge_base() -> str | None:
    """Where this branch left main: its merge base with origin/main, else with main."""
    for ref in (f"origin/{BASE}", BASE):
        result = subprocess.run(
            ["git", "merge-base", "HEAD", ref],
            cwd=REPO,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    return None


def changed_files() -> list[str] | None:
    """Every path that differs from where this branch left main, untracked files included;
    None when there is no main to compare with."""
    base = _merge_base()
    return ci_changes.changed_paths(base, cwd=REPO) if base else None


def main(argv: Sequence[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)
    changed = changed_files()
    if changed is None:
        print(
            f"no {BASE} branch to compare with (origin/{BASE} or {BASE}): selecting every unit "
            "test and every plugin's tests",
            file=sys.stderr,
        )
        selection = unit_and_plugin_tests()
    else:
        selection = affected(changed)
    if selection:
        print(" ".join(selection))
    else:
        print("no affected tests", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
