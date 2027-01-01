"""The kit contract: what every kit folder must hold and how its script must behave.

``kit_problems`` checks one kit and returns what is wrong, in words; an empty list means the
kit keeps the contract. The folder rules themselves (exactly ``.env``, the script,
``pyproject.toml``, an optional ``README.md`` and ``tests/``; one name in one folder) live in
``toft_kit.catalog``, which ``kit list`` and ``kit bundle`` use too.
"""

from __future__ import annotations

import ast
import dataclasses
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from toft_kit.catalog import SHAPES
from toft_kit.envfile import read_env
from toft_kit.errortable import error_rows
from toft_kit.kinds import Kind
from tool_harness import TOOLKIT_DIR, load_path

sync_common = load_path("kit_contract_sync_common", TOOLKIT_DIR / "template" / "sync_common.py")

# Python's own modules; a kit's script imports nothing else at its top level, so --help and
# the settings check run before any dependency is installed.
STDLIB = frozenset(sys.stdlib_module_names) | {"__future__"}
# A kit runs on its own: it never imports toft, nor the kit command's package.
FORBIDDEN = frozenset({"toft", "toft_kit"})
# The switches every tool's .env has, besides its own prefixed keys.
TOOL_SWITCHES = frozenset({"SHOW_INFO", "SHOW_PERMISSIONS"})
README_HEADINGS = {
    Kind.TOOL: ("## How to use it", "## Settings", "## Troubleshooting", "## Common questions"),
    Kind.UTILITY: ("## How to use it", "## Settings", "## Troubleshooting", "## Notes and FAQ"),
}
# What a Params field may be marked as: a file the kit reads, one it writes, or a folder it
# writes into (the design's "Files are marked, not handled").
FILE_MARKERS = frozenset({"input", "output", "output_dir"})
_NAME = re.compile(r"[a-z0-9]+")
_CODE = re.compile(r"[A-Z][A-Z0-9_]*")


def kit_problems(folder: Path, kind: Kind, *, toolkit_readme: str) -> list[str]:
    """Everything ``folder`` (a kit of ``kind``) does against the contract.
    ``toolkit_readme`` is the text of toolkit/README.md, whose tables list it."""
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
        table = "tools" if kind is Kind.TOOL else "utilities"
        found.append(f"not listed in the {table} table of toolkit/README.md")
    found += lock_problems(folder)
    found += run_problems(script, kind)
    found += interface_problems(script, folder / ".env")
    found += interface_mark_problems(script)
    if kind is Kind.UTILITY:
        found += error_table_problems(script)
        found += tried_code_problems(script, folder / "tests")
        found += unlisted_code_problems(script)
        found += unknown_key_problems(script, folder / ".env")
    else:
        found += hint_problems(script, folder / ".env")
        found += shared_check_problems(folder / "tests")
    return found


def metadata_problems(folder: Path, kind: Kind) -> list[str]:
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
    if table.get("kind", Kind.TOOL) != kind:
        found.append(f'[tool.kit] kind must be "{kind}"')
    if kind is Kind.UTILITY and table.get("shape") not in SHAPES:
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


def block_problems(text: str, kind: Kind) -> list[str]:
    found = []
    for each, (begin, _end) in sync_common.MARKERS.items():
        name = sync_common.block_name(begin)
        if each is kind and begin not in text:
            found.append(f"the script has no {name} block; copy it from the template")
        elif each is not kind and begin in text:
            found.append(f"a {kind} does not carry the {name} block")
    return found


def env_problems(path: Path, kind: Kind) -> list[str]:
    """Read as `kit bundle` reads it (toft_kit.envfile), so the two cannot disagree."""
    env = read_env(path)
    found = [f".env line {n} is not KEY=VALUE or a comment" for n in env.not_understood]
    found += [f".env sets {key}; leave it empty or a <placeholder>" for key in env.filled]
    found += [f".env line {n} has a value in a comment" for n in env.in_comments]
    keys = [entry.key for entry in env.entries]
    own = [key for key in keys if not (kind is Kind.TOOL and key in TOOL_SWITCHES)]
    prefixes = sorted({key.split("_", 1)[0] for key in own})
    if len(prefixes) > 1:
        found.append(f".env keys must share one prefix, not {', '.join(prefixes)}")
    if kind is Kind.TOOL and not set(keys) >= TOOL_SWITCHES:
        found.append(".env needs SHOW_INFO and SHOW_PERMISSIONS")
    return found


def readme_problems(path: Path, kind: Kind) -> list[str]:
    if not path.is_file():
        return ["README.md is missing; run: uv run python template/gen_readmes.py"]
    text = path.read_text(encoding="utf-8")
    found = [f"README.md has no {h}" for h in README_HEADINGS[kind] if h not in text]
    if "(none yet)" in text:
        found.append("README.md has no notes yet; add them in template/readme_notes.py")
    return found


def lock_problems(folder: Path) -> list[str]:
    """`uv run` in a kit folder writes uv.lock there; toolkit/.gitignore keeps it local. One
    that git tracks anyway is refused: a kit ships none, its bundle pins its own versions."""
    if not (folder / "uv.lock").is_file():
        return []
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "uv.lock"],
        cwd=folder,
        capture_output=True,
        check=False,
    )
    if tracked.returncode != 0:  # untracked, or not in a git checkout at all
        return []
    return ["uv.lock is committed; a kit ships none (run `git rm --cached uv.lock` in it)"]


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


def run_problems(script: Path, kind: Kind) -> list[str]:
    found = []
    shown = _run(script, "--help")
    expected = ("--json", "--perms") if kind is Kind.TOOL else ("--json", "--self-test")
    if shown.returncode != 0:
        found.append(f"--help with plain Python exits {shown.returncode}: {shown.stderr[-300:]}")
    elif not all(flag in shown.stdout for flag in expected):
        found.append(f"--help does not list {' and '.join(expected)}")
    if kind is Kind.TOOL:
        # The shipped .env holds placeholders, so a run stops at the settings with exit 2,
        # before any driver is needed.
        ran = _run(script, "--json")
        if ran.returncode != 2:
            found.append(f"a run with the shipped .env exits {ran.returncode}, not 2")
    return found


def hint_problems(script: Path, env_file: Path) -> list[str]:
    """Each error-table hint names a setting of the tool's .env, so the person reading it
    knows which key to change, and every setting it names with the tool's prefix is one."""
    keys = [entry.key for entry in read_env(env_file).entries]
    module = load_path(f"kit_contract_{script.stem}", script)
    found = []
    for row in error_rows(module):
        if not any(re.search(rf"\b{re.escape(key)}\b", row.hint) for key in keys):
            found.append(f"the hint of RULES code {row.code} names no .env key")
    rows = [(row.code, row.hint) for row in error_rows(module)]
    return found + _unknown_keys("RULES", rows, keys)


def _unknown_keys(table: str, rows: list[tuple[str, str]], keys: list[str]) -> list[str]:
    """Each setting a hint names with the kit's prefix must be one of its .env ``keys``."""
    prefixes = {key.split("_", 1)[0] for key in keys if key not in TOOL_SWITCHES}
    found = []
    for code, hint in rows:
        for word in re.findall(r"\b([A-Z][A-Z0-9]*_[A-Z0-9_]*[A-Z0-9])\b", hint):
            if word.split("_", 1)[0] in prefixes and word not in keys:
                found.append(
                    f"the hint of {table} code {code} names {word}, which .env does not have"
                )
    return found


def unknown_key_problems(script: Path, env_file: Path) -> list[str]:
    """A utility's hints may name its settings; each one they name must be in its .env."""
    keys = [entry.key for entry in read_env(env_file).entries]
    module = load_path(f"kit_contract_{script.stem}", script)
    rows = [(row[0], row[3]) for row in getattr(module, "ERRORS", ())]
    return _unknown_keys("ERRORS", rows, keys)


def tried_code_problems(script: Path, tests: Path) -> list[str]:
    """Each code of a utility's ERRORS table is tried by its tests: the code is named in
    one of tests/test_*.py."""
    module = load_path(f"kit_contract_{script.stem}", script)
    text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(tests.glob("test_*.py")))
    return [
        f"no test tries ERRORS code {row[0]} (name it in tests/)"
        for row in getattr(module, "ERRORS", ())
        if not re.search(rf"\b{re.escape(row[0])}\b", text)
    ]


# The rows every utility README has after its ERRORS table (gen_readmes.py writes them).
COMMON_UTIL_CODES = frozenset(("PLACEHOLDER_SETTING", "BAD_SETTING", "MISSING_SETTING",
                               "DRIVER_MISSING", "DRIVER_LOAD_FAILED", "UNEXPECTED"))  # fmt: skip


def raised_codes(source: str) -> set[str]:
    """The codes a utility's own code can stop with: the first argument of each
    bad_input(...) and UtilError(...) with a literal code, and the code of each *RULES row."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and node.args:
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            first = node.args[0]
            choices = [first.body, first.orelse] if isinstance(first, ast.IfExp) else [first]
            if name in ("bad_input", "UtilError"):
                found |= {
                    c.value
                    for c in choices
                    if isinstance(c, ast.Constant) and isinstance(c.value, str)
                }
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Tuple):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if any(n.endswith("RULES") and n != "COMMON_RULES" for n in names):
                for row in node.value.elts:
                    if isinstance(row, ast.Tuple) and len(row.elts) > 1:
                        code = row.elts[1]
                        if isinstance(code, ast.Constant) and isinstance(code.value, str):
                            found.add(code.value)
    return found


PATH_SETTING = re.compile(r"\.path\([^()]*must_exist=True")
CSV_READER = re.compile(r"\bcsv\.(?:reader|DictReader)\(")


def unlisted_code_problems(script: Path) -> list[str]:
    """Each code a utility raises, in its own code or a named block it carries, is in its
    ERRORS table, so its README lists it. The kit util block is covered by the common rows; a
    named block brings its rows as <NAME>_ERRORS (DB_ERRORS, S3_ERRORS...), which ERRORS must
    hold."""
    text = script.read_text(encoding="utf-8")
    carried = text.partition("# --- kit util: end ---")[2] or text
    module = load_path(f"kit_contract_{script.stem}", script)
    listed = {row[0] for row in getattr(module, "ERRORS", ())}
    found = [
        f"raises {code}, which ERRORS does not list"
        for code in sorted(raised_codes(carried) - listed - COMMON_UTIL_CODES)
    ]
    # Env.path(..., must_exist=True) stops with FILE_NOT_FOUND, in the utility or a block.
    if PATH_SETTING.search(carried) and "FILE_NOT_FOUND" not in listed:
        found.append("reads a path setting that must exist, so ERRORS lists FILE_NOT_FOUND")
    # kit_util's read_utf8 stops with NOT_UTF8 on a file in another encoding.
    if "read_utf8(" in carried and "NOT_UTF8" not in listed:
        found.append("reads a file with read_utf8, so ERRORS lists NOT_UTF8")
    # The csv module stops at a 128 KiB field unless the csv fields block lifts the limit.
    if CSV_READER.search(carried) and "wide_csv_fields()" not in carried:
        found.append("reads CSV with the csv module, so it calls wide_csv_fields() first")
    for name, rows in sorted(vars(module).items()):
        if name.endswith("_ERRORS") and name != "ERRORS" and isinstance(rows, tuple):
            found += [
                f"ERRORS leaves out {row[0]} of {name} (add *{name})"
                for row in rows
                if row[0] not in listed
            ]
    return found


def shared_check_problems(tests: Path) -> list[str]:
    """A tool whose tests use the shared DB-API checks (tests/sql_checks.py) imports every one
    of them, since pytest runs only the ones a test file imports: a new shared check then
    reaches every DB-API tool, or the contract says which tool skips it."""
    shared_tree = ast.parse((TOOLKIT_DIR / "tests" / "sql_checks.py").read_text(encoding="utf-8"))
    shared = {
        node.name
        for node in shared_tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    }
    found = []
    for path in sorted(tests.glob("test_*.py")):
        imported = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module == "sql_checks":
                imported |= {alias.name for alias in node.names}
        if imported:
            found += [
                f"{path.name} imports sql_checks but not {name}"
                for name in sorted(shared - imported)
            ]
    return found


def error_table_problems(script: Path) -> list[str]:
    module = load_path(f"kit_contract_{script.stem}", script)
    found = []
    for row in getattr(module, "ERRORS", ()):
        code, exit_code, meaning, _hint = row
        if not (_CODE.fullmatch(code) and exit_code in (1, 2, 3, 4) and meaning):
            found.append(f"ERRORS row {row!r} needs an upper-case code, exit 1-4 and a meaning")
    # A failure raised with no hint takes its code's hint from this table (kit_util's
    # table_hint), so each code needs one; every code a utility raises is listed here.
    hinted = {row[0] for row in getattr(module, "ERRORS", ()) if row[3]}
    found += [
        f"ERRORS code {code} has no hint"
        for code in dict.fromkeys(row[0] for row in getattr(module, "ERRORS", ()))
        if code not in hinted
    ]
    if not callable(getattr(module, "main", None)):
        found.append("the script has no main()")
    return found


# What process must leave to run_standalone (and prepare): printing, the terminal, .env, the
# command line and the exit. A tripwire on process's own body, not on the helpers it calls.
NOT_IN_PROCESS = frozenset({"print", "input", "getpass", "stdin", "exit", "environ", "argv",
                            "Env", "Ctx", "ctx", "parse_command_line", "say", "event"})  # fmt: skip


def _process_problems(script: Path) -> list[str]:
    tree = ast.parse(script.read_text(encoding="utf-8"))
    body = next(node for node in tree.body
                if isinstance(node, ast.FunctionDef) and node.name == "process")  # fmt: skip
    used = set()
    for node in ast.walk(body):
        if isinstance(node, ast.Name) and node.id in NOT_IN_PROCESS:
            used.add(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in NOT_IN_PROCESS:
            used.add(node.attr)
    return [f"process uses {name}: it only does the work, run_standalone does the rest"
            for name in sorted(used)]  # fmt: skip


# What [tool.kit.interface] may say, for toft to list a kit's operation without its script.
MARK_KEYS = ("writes", "platform", "settings")


def interface_mark_problems(script: Path) -> list[str]:
    """A kit with ``process`` has ``[tool.kit.interface]`` in its pyproject.toml, and only
    such a kit: ``writes`` (true when Params has an output or output_dir field; or the yes/no
    field of Params it writes with, such as "fix"), ``platform`` (the vault platform whose
    profiles fill Config, when it has fields) and ``settings`` (Config field -> the profile's
    setting, where the names differ)."""
    meta = tomllib.loads(script.with_name("pyproject.toml").read_text(encoding="utf-8"))
    mark = meta.get("tool", {}).get("kit", {}).get("interface")
    module = load_path(f"kit_contract_{script.stem}", script)
    if not callable(getattr(module, "process", None)):
        return [] if mark is None else ["has [tool.kit.interface] but no process"]
    if not isinstance(mark, dict):
        return ["has no [tool.kit.interface], so toft cannot run it (utils/README.md)"]
    found = [f"[tool.kit.interface] has the unknown key {k}" for k in mark if k not in MARK_KEYS]
    params = {f.name: f for f in dataclasses.fields(module.Params)}
    config = {f.name for f in dataclasses.fields(module.Config)}
    outputs = [n for n, f in params.items() if f.metadata.get("file") in ("output", "output_dir")]
    writes = mark.get("writes", False)
    if isinstance(writes, str):
        if writes not in params or params[writes].default not in (True, False):
            found.append(f"`writes` names {writes}, which is no yes/no field of Params")
    elif not isinstance(writes, bool):
        found.append("`writes` must be true, false or the name of a yes/no field of Params")
    if bool(writes) != bool(outputs):
        has = "has an output" if outputs else "has no output"
        found.append(f"`writes` is {str(bool(writes)).lower()}, and Params {has}")
    if config and not isinstance(mark.get("platform"), str):
        found.append("Config has fields, so `platform` names the platform of a profile with them")
    if not config and "platform" in mark:
        found.append("Config has no fields, so it takes no `platform`")
    found += [
        f"`settings` names {name}, which is no field of Config"
        for name in mark.get("settings", {})
        if name not in config
    ]
    return found


def _frozen_kw_only(cls: object) -> bool:
    params = getattr(cls, "__dataclass_params__", None)
    return bool(params and params.frozen and params.kw_only)


def interface_problems(script: Path, env_file: Path) -> list[str]:
    """A kit that defines ``process`` has the importable interface: ``Config`` and ``Params``
    are frozen, kw_only dataclasses; each file marker is input, output or output_dir and sits
    on a Params field; .env holds exactly the keys run_standalone reads (each Config field,
    and each Params field marked env, as <PREFIX>_<FIELD>; a tool's SHOW_INFO and
    SHOW_PERMISSIONS are its own); and a required Params field, which a run can leave out,
    has MISSING_INPUT in the error table (a utility's ERRORS, a tool's RULES).
    ``process`` itself never prints, prompts, reads ``os.environ`` or the command line, or
    exits."""
    module = load_path(f"kit_contract_{script.stem}", script)
    if not callable(getattr(module, "process", None)):
        return []
    found = [
        f"{name} must be a frozen, kw_only dataclass"
        for name in ("Config", "Params")
        if not _frozen_kw_only(getattr(module, name, None))
    ]
    found += _process_problems(script)
    if not all(_frozen_kw_only(getattr(module, name, None)) for name in ("Config", "Params")):
        return found
    config, params = dataclasses.fields(module.Config), dataclasses.fields(module.Params)
    for item in params:
        marker = item.metadata.get("file")
        if marker is not None and marker not in FILE_MARKERS:
            found.append(
                f"Params field {item.name} has the unknown file marker {marker!r} "
                f"(use {', '.join(sorted(FILE_MARKERS))})"
            )
    found += [
        f"Config field {item.name} is marked file; a file the kit reads or writes is a Params field"
        for item in config
        if "file" in item.metadata
    ]
    prefix = script.stem.upper()
    read = {f"{prefix}_{item.name.upper()}": f"Config field {item.name}" for item in config}
    read |= {
        f"{prefix}_{item.name.upper()}": f"Params field {item.name}"
        for item in params
        if item.metadata.get("env")
    }
    keys = [entry.key for entry in read_env(env_file).entries]
    found += [f"{who} reads {key}, which .env does not have" for key, who in read.items()
              if key not in keys]  # fmt: skip
    found += [
        f".env has {key}, which no Config field or Params field marked env reads"
        for key in keys
        if key not in read and key not in TOOL_SWITCHES
    ]
    listed = {row[0] for row in getattr(module, "ERRORS", ())}
    listed |= {row.code for row in error_rows(module)}
    found += [
        f"Params field {item.name} is required, so ERRORS lists MISSING_INPUT"
        for item in params
        if item.default is dataclasses.MISSING
        and item.default_factory is dataclasses.MISSING
        and "MISSING_INPUT" not in listed
    ]
    return found
