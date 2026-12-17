"""The kit contract: what every kit folder must hold and how its script must behave.

``kit_problems`` checks one kit and returns what is wrong, in words; an empty list means the
kit keeps the contract. The folder rules themselves (exactly ``.env``, the script,
``pyproject.toml``, an optional ``README.md`` and ``tests/``; one name in one folder) live in
``toft_kit.catalog``, which ``kit list`` and ``kit bundle`` use too.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from tool_harness import load_path

# Python's own modules; a kit's script imports nothing else at its top level, so --help and
# the settings check run before any dependency is installed.
STDLIB = frozenset(sys.stdlib_module_names) | {"__future__"}
# A kit runs on its own: it never imports toft, nor the kit command's package.
FORBIDDEN = frozenset({"toft", "toft_kit"})
TOOL_ENV_EXTRAS = frozenset({"SHOW_INFO", "SHOW_PERMISSIONS"})
SHAPES = ("check", "oneshot", "server")
TOOL_BLOCK, UTIL_BLOCK = "# --- kit common: begin", "# --- kit util: begin"
README_HEADINGS = {
    "tool": ("## How to use it", "## Settings", "## Troubleshooting", "## Common questions"),
    "utility": ("## How to use it", "## Settings", "## Troubleshooting", "## Notes and FAQ"),
}
_NAME = re.compile(r"[a-z0-9]+")
_CODE = re.compile(r"[A-Z][A-Z0-9_]*")
_PLACEHOLDER = re.compile(r"<[^<>]+>")


def kit_problems(folder: Path, kind: str, *, toolkit_readme: str) -> list[str]:
    """Everything ``folder`` (a kit of ``kind``, "tool" or "utility") does against the
    contract. ``toolkit_readme`` is the text of toolkit/README.md, whose tables list it."""
    name = folder.name
    script = folder / f"{name}.py"
    found = metadata_problems(folder, kind)
    if not script.is_file():
        return [*found, f"{name}.py is missing"]
    text = script.read_text(encoding="utf-8")
    found += import_problems(text)
    found += block_problems(text, kind)
    found += env_problems(folder / ".env", kind)
    found += readme_problems(folder / "README.md", kind)
    if f"| `{name}` |" not in toolkit_readme:
        table = "tools" if kind == "tool" else "utilities"
        found.append(f"not listed in the {table} table of toolkit/README.md")
    found += run_problems(script, kind)
    if kind == "utility":
        found += error_table_problems(script)
    return found


def metadata_problems(folder: Path, kind: str) -> list[str]:
    name = folder.name
    try:
        meta = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [f"pyproject.toml cannot be read ({type(exc).__name__})"]
    project, table = meta.get("project", {}), meta.get("tool", {}).get("kit", {})
    found = []
    if not _NAME.fullmatch(name):
        found.append("the folder name must be lower-case letters and digits")
    if project.get("name") != f"kit-{name}":
        found.append(f'[project] name must be "kit-{name}"')
    if project.get("requires-python") != ">=3.12,<3.13":
        found.append('[project] requires-python must be ">=3.12,<3.13"')
    if meta.get("tool", {}).get("uv", {}).get("package") is not False:
        found.append("[tool.uv] package must be false")
    if table.get("script") != f"{name}.py":
        found.append(f'[tool.kit] script must be "{name}.py"')
    missing = [key for key in ("title", "summary", "engine", "tags") if not table.get(key)]
    if missing:
        found.append(f"[tool.kit] needs {', '.join(missing)}")
    if table.get("kind", "tool") != kind:
        found.append(f'[tool.kit] kind must be "{kind}"')
    if kind == "utility" and table.get("shape") not in SHAPES:
        found.append(f"[tool.kit] shape must be one of {', '.join(SHAPES)}")
    for dependency in project.get("dependencies", []):
        if ">=" not in dependency or "<" not in dependency.replace("<=", ""):
            found.append(f"dependency {dependency!r} needs a lower bound and a cap")
    return found


def _imported(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.level == 0:
        return [node.module or ""]
    return []


def import_problems(text: str) -> list[str]:
    tree = ast.parse(text)
    found = []
    for node in tree.body:  # top-level only: dependencies are imported where they are used
        for module in _imported(node):
            if module.split(".")[0] not in STDLIB:
                found.append(f"imports {module} at the top level; import it where it is used")
    found += [
        f"imports {module}; a kit runs without toft and toft-kit"
        for module in forbidden_imports(text, FORBIDDEN)
    ]
    return found


def forbidden_imports(text: str, forbidden: frozenset[str]) -> list[str]:
    """The modules of ``forbidden`` (and their submodules) that ``text`` imports anywhere,
    inside functions too."""
    return [
        module
        for node in ast.walk(ast.parse(text))
        for module in _imported(node)
        if module.split(".")[0] in forbidden
    ]


def block_problems(text: str, kind: str) -> list[str]:
    own, other = (TOOL_BLOCK, UTIL_BLOCK) if kind == "tool" else (UTIL_BLOCK, TOOL_BLOCK)
    found = []
    if own not in text:
        found.append(f"the script has no {own[6:-7]} block; copy it from the template")
    if other in text:
        found.append(f"a {kind} does not carry the {other[6:-7]} block")
    return found


def env_problems(path: Path, kind: str) -> list[str]:
    keys, found = [], []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        keys.append(key)
        if value and not _PLACEHOLDER.fullmatch(value):
            found.append(f".env sets {key}; leave it empty or a <placeholder>")
    own = [key for key in keys if not (kind == "tool" and key in TOOL_ENV_EXTRAS)]
    prefixes = sorted({key.split("_", 1)[0] for key in own})
    if len(prefixes) > 1:
        found.append(f".env keys must share one prefix, not {', '.join(prefixes)}")
    if kind == "tool" and not set(keys) >= TOOL_ENV_EXTRAS:
        found.append(".env needs SHOW_INFO and SHOW_PERMISSIONS")
    return found


def readme_problems(path: Path, kind: str) -> list[str]:
    if not path.is_file():
        return ["README.md is missing; run: uv run python template/gen_readmes.py"]
    text = path.read_text(encoding="utf-8")
    found = [f"README.md has no {h}" for h in README_HEADINGS[kind] if h not in text]
    if "(none yet)" in text:
        found.append("README.md has no notes yet; add them in template/readme_notes.py")
    return found


def _run(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    # Plain Python with no dependency installed, and none of the caller's environment
    # variables, so only the kit's own .env counts.
    env = {"PATH": "", "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env=env,
        cwd=script.parent,
    )


def run_problems(script: Path, kind: str) -> list[str]:
    found = []
    shown = _run(script, "--help")
    expected = ("--json", "--perms") if kind == "tool" else ("--json", "--self-test")
    if shown.returncode != 0:
        found.append(f"--help with plain Python exits {shown.returncode}: {shown.stderr[-300:]}")
    elif not all(flag in shown.stdout for flag in expected):
        found.append(f"--help does not list {' and '.join(expected)}")
    if kind == "tool":
        # The shipped .env holds placeholders, so a run stops at the settings with exit 2,
        # before any driver is needed.
        ran = _run(script, "--json")
        if ran.returncode != 2:
            found.append(f"a run with the shipped .env exits {ran.returncode}, not 2")
    return found


def error_table_problems(script: Path) -> list[str]:
    module = load_path(f"kit_contract_{script.stem}", script)
    found = []
    for row in getattr(module, "ERRORS", ()):
        code, exit_code, meaning, _hint = row
        if not (_CODE.fullmatch(code) and exit_code in (1, 2, 3, 4) and meaning):
            found.append(f"ERRORS row {row!r} needs an upper-case code, exit 1-4 and a meaning")
    if not callable(getattr(module, "main", None)):
        found.append("the script has no main()")
    return found
