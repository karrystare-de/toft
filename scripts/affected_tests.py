"""Print the tests a change can affect, space separated, for pytest (AGENTS.md, "Tests").

    uv run python scripts/affected_tests.py
    sel=$(uv run python scripts/affected_tests.py) && [ -n "$sel" ] && \\
        uv run pytest -m "not integration and not e2e" -n logical --dist worksteal $sel

The change is everything that differs from where this branch left main (`git merge-base HEAD
origin/main`, else `main`): commits, edits not yet committed and untracked files. A moved file
counts in its old place and its new one. It prints nothing when no test is affected, and every
unit test and every plugin's tests when there is no main to compare with.

- `src/toft/<module>/...` or `tests/unit/<module>/...`: `tests/unit/<module>`; a module
  with no tests of its own yet selects every unit test.
- `plugins/<name>/tests/...`: `plugins/<name>/tests`. Any other file of the plugin also selects
  the tests that import every plugin: `PLUGIN_IMPORTERS`, and each plugin's test file that
  runs through `toft.testing` (its inline session loads every plugin). Its README is a document
  (below), and also selects the tests that keep it current.
- `src/toft/{core,dispatch,contracts}/...` (the core packages), the `toft` package's own files
  (`src/toft/modules.py`) and `tests/unit/conftest.py`: every unit test and every plugin's.
- `src/toft/{runtimes,storage}/...`: the end-to-end tests too.
- `pyproject.toml`, `uv.lock` or the root `conftest.py`: all of the above.
- `scripts/...` and `.github/...`: `tests/unit/core`, which tests them.
- `run.sh` and `run.bat`: the console's tests, which run them, and the two that read them.
- Any Python file of toft or a plugin: also `SOURCE_TESTS`, which read each help and hint.
- `console/src/...`, the console's front end: `PAGE_TESTS`, which read the commands in it. Its own
  checks are `npm run check` there; the page it builds is under `src/toft/console/`.
- `tests/durations.json`, the stored times the CI split deals by: the split's own tests.
- A document (any Markdown file): `DOCUMENT_TESTS`, which read every one, and each test file that
  names it.

Only paths that exist are printed: pytest refuses the others.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Protocol

REPO = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclasses look their module up there
    spec.loader.exec_module(module)
    return module


# the checker knows toft's layout; CI's script reads a change: the same here
architecture = _load("architecture", REPO / "scripts" / "architecture.py")
ci_changes = _load("ci_changes", REPO / ".github" / "scripts" / "ci_changes.py")

BASE = "main"  # work branches are cut from main and merge back into it
UNIT = "tests/unit"
E2E = "tests/e2e"
CORE_TESTS = "tests/unit/core"  # also where the scripts' and CI's tests live
README_TEST = "tests/unit/core/test_plugin_readmes.py"
# the tests that read every document: its commands, links and words, the root README's examples,
# and the design's contents
DOCUMENT_TESTS = (
    "tests/unit/test_design.py",
    "tests/unit/test_every_command.py",
    "tests/unit/test_every_install.py",
    "tests/unit/test_every_link.py",
    "tests/unit/test_every_word.py",
    "tests/unit/test_readme.py",
)
# the tests that read each help, hint and message in the source of toft and its plugins
SOURCE_TESTS = (
    "tests/unit/test_every_command.py",
    "tests/unit/test_every_help.py",
    "tests/unit/test_every_install.py",
    "tests/unit/test_every_word.py",
)
PAGE_TESTS = ("tests/unit/test_every_command.py", "tests/unit/test_every_install.py")
JOINED = re.compile(r'"\s*/\s*"')  # "docs" / "developing.md": one path
# a README that stands beside the module that a test is of, or above the test's own folder
OWN_README = re.compile(r'__file__\)\.parent(?:s\[1\])? / "README\.md"')
# the stored times `pytest --part` deals test files by (the root conftest.py), and their tests
DURATIONS, SPLIT_TEST = "tests/durations.json", "tests/unit/core/test_ci_split.py"
# the tests that import every plugin, which a change to any plugin can break (the inline
# executor's tests load every module toft.modules lists, as toft.testing does)
PLUGIN_IMPORTERS = (
    "tests/unit/test_modules.py",
    "tests/unit/core/test_light_main.py",
    "tests/unit/dispatch/test_inline.py",
    README_TEST,
)
INLINE_SESSION = "toft.testing"  # a test that names it loads every plugin
E2E_MODULES = frozenset({"runtimes", "storage"})  # a change can break a real runtime's run
PROJECT_FILES = frozenset({"pyproject.toml", "uv.lock", "conftest.py"})  # select every test
RUN_SCRIPTS = frozenset({"run.sh", "run.bat"})  # they start the console


class Checkout(Protocol):
    """What the selection reads of a checkout: which paths exist, and the plugins' tests."""

    def exists(self, path: str) -> bool: ...

    def plugin_tests(self) -> list[str]: ...

    def inline_tests(self) -> list[str]:
        """The plugins' test files that run through `toft.testing`."""
        ...

    def tests_naming(self, document: str) -> list[str]:
        """The test files that read `document`, by its path in them."""
        ...


@dataclass(frozen=True)
class CheckoutFolder:
    """The checkout at `root` (this one by default)."""

    root: Path = REPO

    def exists(self, path: str) -> bool:
        return (self.root / path).exists()

    def plugin_tests(self) -> list[str]:
        folders = architecture.plugin_folders(self.root)
        return sorted(f"plugins/{f.name}/tests" for f in folders if (f / "tests").is_dir())

    def inline_tests(self) -> list[str]:
        found = []
        for folder in self.plugin_tests():
            for file in sorted((self.root / folder).rglob("*.py")):
                if INLINE_SESSION in file.read_text(encoding="utf-8", errors="replace"):
                    found.append(file.relative_to(self.root).as_posix())
        return found

    def tests_naming(self, document: str) -> list[str]:
        *folders, name = PurePosixPath(document).parts
        its_own = _own_tests(tuple(folders)) if name == "README.md" else None
        found = []
        for folder in (UNIT, *self.plugin_tests()):
            for file in sorted((self.root / folder).rglob("*.py")):
                path = file.relative_to(self.root).as_posix()
                source = file.read_text(encoding="utf-8", errors="replace")
                if (its_own and path.startswith(its_own) and OWN_README.search(source)) or (
                    name in source and _names(JOINED.sub("/", source), folders, name)
                ):
                    found.append(path)
        return found


def _own_tests(folders: tuple[str, ...]) -> str | None:
    """The folder of the tests of the module or plugin that is in `folders`."""
    if len(folders) == 3 and folders[:2] == ("src", architecture.TOP):
        return f"{UNIT}/{folders[2]}/"
    if len(folders) == 2 and folders[0] == "plugins":
        return f"plugins/{folders[1]}/tests/"
    return None


def _names(source: str, folders: list[str], name: str) -> bool:
    """Whether a test has the path of a document in it. The name of one at the root is also that of
    a file in a project that a test makes: only a test that knows where the root is reads it."""
    if folders:
        whole = "/".join([*folders, name])
        return f'"{whole}"' in source or f'"{folders[-1]}/{name}"' in source
    said = f'ROOT / "{name}"' if name == "README.md" else f'"{name}"'
    return said in source and "parents[" in source


def unit_and_plugin_tests(checkout: Checkout) -> list[str]:
    """What a change to a core package selects: every unit test and every plugin's tests."""
    return sorted(p for p in {UNIT, *checkout.plugin_tests()} if checkout.exists(p))


def _plugin_change(parts: tuple[str, ...], checkout: Checkout) -> set[str]:
    """What a change to `plugins/<name>/<rest>` selects."""
    if parts[2:] == ("README.md",):
        own = f"plugins/{parts[1]}/tests/test_readme.py"
        return {README_TEST, *DOCUMENT_TESTS, own, *checkout.tests_naming("/".join(parts))}
    if parts[2] == "tests":
        return {f"plugins/{parts[1]}/tests"}
    read = SOURCE_TESTS if parts[-1].endswith(".py") else ()
    return {f"plugins/{parts[1]}/tests", *PLUGIN_IMPORTERS, *checkout.inline_tests(), *read}


def affected(changed: Sequence[str], checkout: Checkout) -> list[str]:
    """The test paths the changed paths (from the checkout's root) can affect, sorted."""
    picked: set[str] = set()
    every_unit = e2e = False
    for path in changed:
        parts = PurePosixPath(path).parts
        if path in PROJECT_FILES:
            every_unit = e2e = True
        elif parts[:1] == ("plugins",) and len(parts) > 2:
            picked |= _plugin_change(parts, checkout)
        elif path.endswith(".md"):
            picked |= {*DOCUMENT_TESTS, *checkout.tests_naming(path)}
        elif parts[:1] in {("scripts",), (".github",)}:
            picked.add(CORE_TESTS)
        elif parts[:1] == ("etc",):  # what toft's install puts into its venv for the kernels
            picked.add(f"{UNIT}/notebook")
        elif path in RUN_SCRIPTS:
            picked |= {
                f"{UNIT}/console",
                "tests/unit/test_every_install.py",
                "tests/unit/test_readme.py",
            }
        elif parts[:2] == ("console", "src"):
            picked |= set(PAGE_TESTS)
        elif path == DURATIONS:
            picked.add(SPLIT_TEST)
        elif parts[:2] == ("src", architecture.TOP) and len(parts) > 2:
            module = parts[2]
            if (
                len(parts) == 3
                or module in architecture.CORE
                or not checkout.exists(f"{UNIT}/{module}")
            ):
                every_unit = True
            else:
                picked.add(f"{UNIT}/{module}")
                picked |= set(SOURCE_TESTS if path.endswith(".py") else ())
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
        picked = set(unit_and_plugin_tests(checkout))
    if e2e:
        picked.add(E2E)
    return sorted(p for p in picked if checkout.exists(p) and not _inside_another(p, picked))


def _inside_another(path: str, picked: set[str]) -> bool:
    """`path` is in a folder also picked, which runs it already."""
    return any(path.startswith(f"{other}/") for other in picked)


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
        selection = unit_and_plugin_tests(CheckoutFolder())
    else:
        selection = affected(changed, CheckoutFolder())
    if selection:
        print(" ".join(selection))
    else:
        print("no affected tests", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
