"""The kit contract: every committed kit keeps it, kits built from the template keep it, and
each way of breaking it is refused."""

from __future__ import annotations

import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from kit_contract import forbidden_imports, kit_problems, shared_check_problems
from kit_samples import write_sample_toolkit
from toft_kit.bundle import build
from toft_kit.catalog import KitSource, find_source, get_kit, list_kits
from toft_kit.errors import InvalidInput
from toft_kit.kinds import Kind
from tool_harness import TOOLKIT_DIR

TOFT = frozenset({"toft"})


def _problems(toolkit: Path, folder: Path) -> list[str]:
    readme = (toolkit / "README.md").read_text(encoding="utf-8")
    return kit_problems(folder, Kind.of_folder(folder.parent.name), toolkit_readme=readme)


@pytest.fixture(scope="module")
def toolkit(tmp_path_factory) -> Path:
    """The sample toolkit, with READMEs generated and a note in each."""
    root = write_sample_toolkit(tmp_path_factory.mktemp("contract") / "toolkit")
    script = root / "template" / "gen_readmes.py"
    subprocess.run([sys.executable, str(script)], check=True, capture_output=True)
    for readme in root.glob("*/*/README.md"):
        text = readme.read_text(encoding="utf-8").replace("- (none yet)", "- A note.")
        readme.write_text(text, encoding="utf-8", newline="\n")
    return root


@pytest.fixture
def kit_copy(toolkit, tmp_path):
    """A fresh copy of the sample toolkit, for a test that breaks one of its kits."""
    root = tmp_path / "toolkit"
    # Without the bytecode an earlier check left: a break of the same length, written in the
    # same second as the original, would otherwise load the original's cached bytecode.
    shutil.copytree(toolkit, root, ignore=shutil.ignore_patterns("__pycache__"))
    return root


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


TOOL = Path("tools", "demo")
UTILITY = Path("utils", "gizmo")


@pytest.mark.parametrize("item", [TOOL, UTILITY])
def test_kits_built_from_the_template_keep_the_contract(toolkit, item):
    assert _problems(toolkit, toolkit / item) == []


IMPORTS = [
    "import toft",
    "import toft.core.names",
    "from toft import api",
    "import toft_kit",
    "from toft_kit.catalog import Kit",
]


@pytest.mark.parametrize("item", [TOOL, UTILITY])
@pytest.mark.parametrize("statement", IMPORTS)
def test_a_kit_that_imports_toft_or_toft_kit_is_refused(kit_copy, item, statement):
    script = kit_copy / item / f"{item.name}.py"
    # Inside a function, where the top-level rule would not see it.
    _edit(script, "\ndef main(", f"\ndef sneaky() -> None:\n    {statement}\n\n\ndef main(")
    module = statement.split()[1]
    assert f"imports {module}; a kit runs without toft and toft-kit" in _problems(
        kit_copy, kit_copy / item
    )


BREAKS = [
    # (kit, file, old, new, the problem it must give)
    (
        TOOL,
        "pyproject.toml",
        'name = "kit-demo"',
        'name = "demo"',
        '[project] name must be "kit-demo"',
    ),
    (TOOL, "pyproject.toml", ">=3.12,<3.13", ">=3.12", "requires-python must be"),
    (
        TOOL,
        "pyproject.toml",
        "package = false",
        "package = true",
        "[tool.uv] package must be false",
    ),
    (
        TOOL,
        "pyproject.toml",
        'script = "demo.py"',
        'script = "other.py"',
        '[tool.kit] script must be "demo.py"',
    ),
    (TOOL, "pyproject.toml", 'engine = "demo"', 'engine = ""', "[tool.kit] needs engine"),
    (UTILITY, "pyproject.toml", 'shape = "oneshot"', 'shape = "daemon"', "shape must be one of"),
    (UTILITY, "pyproject.toml", '"psutil>=6,<8"', '"psutil>=6"', "needs a lower bound and a cap"),
    (UTILITY, "pyproject.toml", '"psutil>=6,<8"', '"psutil<8"', "needs a lower bound and a cap"),
    (TOOL, "demo.py", "\nimport ", "\nimport psutil\nimport ", "imports psutil at the top level"),
    (TOOL, "demo.py", "# --- kit common: begin", "# --- common", "no kit common block"),
    (
        UTILITY,
        "gizmo.py",
        "\ndef main(",
        "\n# --- kit common: begin ---\ndef main(",
        "does not carry the kit common block",
    ),
    (
        TOOL,
        "demo.py",
        '"Check DEMO_HOST."',
        '"Check the host."',
        "the hint of RULES code UNKNOWN_DATABASE names no .env key",
    ),
    (
        TOOL,
        "demo.py",
        '"Check DEMO_HOST."',
        '"Check DEMO_HOST and DEMO_SERVICE."',
        "the hint of RULES code UNKNOWN_DATABASE names DEMO_SERVICE, which .env does not have",
    ),
    (TOOL, ".env", "DEMO_USER=<user>", "DEMO_USER=scott", ".env sets DEMO_USER"),
    (TOOL, ".env", "DEMO_PORT=", "OTHER_PORT=", ".env keys must share one prefix"),
    (TOOL, ".env", "SHOW_PERMISSIONS=", "", ".env needs SHOW_INFO and SHOW_PERMISSIONS"),
    (
        TOOL,
        "README.md",
        "## Common questions",
        "## Questions",
        "README.md has no ## Common questions",
    ),
    (UTILITY, "README.md", "- A note.", "- (none yet)", "README.md has no notes yet"),
    (
        TOOL,
        "demo.py",
        "def check(ctx: Ctx) -> None:",
        "def check(ctx: Ctx) -> None:\n    return",
        "exits 0, not 2",
    ),
    (
        UTILITY,
        "gizmo.py",
        'add_argument("--json"',
        'add_argument("--jsn"',
        "--help does not list --json",
    ),
    (
        UTILITY,
        "gizmo.py",
        '("NO_WORDS", 2,',
        '("NO_WORDS", 7,',
        "needs an upper-case code, exit 1-4",
    ),
    (
        UTILITY,
        "tests/test_gizmo.py",
        '"NO_WORDS"',
        '"NO_WORD"',
        "no test tries ERRORS code NO_WORDS",
    ),
    (
        UTILITY,
        "gizmo.py",
        '"Give at least one word."),)',
        '"Set GIZMO_WORDS."),)',
        "the hint of ERRORS code NO_WORDS names GIZMO_WORDS, which .env does not have",
    ),
    (
        UTILITY,
        "gizmo.py",
        '"No word was given.", "Give at least one word."),)',
        '"No word was given.", ""),)',
        "ERRORS code NO_WORDS has no hint",
    ),
    (
        UTILITY,
        "gizmo.py",
        'raise bad_input("NO_WORDS", "No word was given.", "Give at least one word.")',
        'raise bad_input("NO_WORD", "No word was given.", "Give at least one word.")',
        "raises NO_WORD, which ERRORS does not list",
    ),
    (
        UTILITY,
        "gizmo.py",
        "def work(ctx: Ctx) -> None:\n",
        "# --- gadget block: begin (from template/blocks/gadget.py; do not edit) ---\n"
        "def gadget() -> None:\n"
        '    raise bad_input("NO_GADGET", "No gadget.")\n'
        "# --- gadget block: end ---\n\n\n"
        "def work(ctx: Ctx) -> None:\n",
        "raises NO_GADGET, which ERRORS does not list",
    ),
    (
        UTILITY,
        "gizmo.py",
        'times = ctx.env.integer("GIZMO_TIMES", 1, 1, 10)',
        'times = ctx.env.integer("GIZMO_TIMES", 1, 1, 10)\n'
        '    ctx.env.path("GIZMO_TIMES", must_exist=True)',
        "reads a path setting that must exist, so ERRORS lists FILE_NOT_FOUND",
    ),
    (
        UTILITY,
        "gizmo.py",
        'times = ctx.env.integer("GIZMO_TIMES", 1, 1, 10)',
        'times = ctx.env.integer("GIZMO_TIMES", 1, 1, 10)\n    read_utf8(Path("words.txt"))',
        "reads a file with read_utf8, so ERRORS lists NOT_UTF8",
    ),
    (
        UTILITY,
        "gizmo.py",
        'times = ctx.env.integer("GIZMO_TIMES", 1, 1, 10)',
        'times = ctx.env.integer("GIZMO_TIMES", 1, 1, 10)\n    rows = csv.reader([])',
        "reads CSV with the csv module, so it calls wide_csv_fields() first",
    ),
]


@pytest.mark.parametrize(
    ("item", "file", "old", "new", "problem"), BREAKS, ids=[b[4] for b in BREAKS]
)
def test_each_break_of_the_contract_is_refused(kit_copy, item, file, old, new, problem):
    _edit(kit_copy / item / file, old, new)
    found = _problems(kit_copy, kit_copy / item)
    assert any(problem in p for p in found), found


# The importable interface, added to the demo tool: its .env keys are Config's, and the
# switches every tool has (SHOW_INFO, SHOW_PERMISSIONS) are the tool's own, not a field's.
TOOL_INTERFACE = """

@dataclass(frozen=True, kw_only=True)
class Config:
    host: str = ""
    port: int = 5432
    user: str = ""
    password: str = field(default="", metadata={"secret": True})
    timeout: float = 10.0


@dataclass(frozen=True, kw_only=True)
class Params:
    target: str = field(default="", metadata={"positional": True})


def process(config: Config, params: Params) -> dict[str, Any]:
    return {"host": config.host}
"""


def _with_interface(kit_copy: Path) -> Path:
    """The demo tool given the interface, and the mark that says so: its script."""
    script = kit_copy / TOOL / "demo.py"
    _edit(script, "\n\ndef main(", TOOL_INTERFACE + "\n\ndef main(")
    pyproject = script.with_name("pyproject.toml")
    text = pyproject.read_text(encoding="utf-8").rstrip("\n")
    mark = '\n\n[tool.kit.interface]\nplatform = "demo"\n'
    pyproject.write_text(text + mark, encoding="utf-8", newline="\n")
    return script


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        (None, None, None),
        ('    return {"host"', '    print("probing")\n    return {"host"', "process uses print"),
        ("@dataclass(frozen=True, kw_only=True)\nclass Config",
         "@dataclass(kw_only=True)\nclass Config", "Config must be a frozen, kw_only dataclass"),
        ('    timeout: float = 10.0\n', "", ".env has DEMO_TIMEOUT, which no Config field"),
    ],
    ids=["well formed", "prints", "not frozen", "unread key"],
)  # fmt: skip
def test_a_tool_with_process_keeps_the_interface_contract(kit_copy, old, new, problem):
    """The interface check runs for every kit, a tool's too."""
    script = _with_interface(kit_copy)
    if old is not None:
        _edit(script, old, new)
    found = _problems(kit_copy, kit_copy / TOOL)
    if problem is None:
        assert found == []
    else:
        assert any(problem in p for p in found), found


def test_a_tool_lists_missing_input_in_its_rules_for_a_required_params_field(kit_copy):
    script = _with_interface(kit_copy)
    _edit(script, 'field(default="", metadata={"positional"', 'field(metadata={"positional"')
    found = _problems(kit_copy, kit_copy / TOOL)
    assert found == ["Params field target is required, so ERRORS lists MISSING_INPUT"]
    rule = '(r"no target", "MISSING_INPUT", EXIT_SETTINGS, "No target.", "Check DEMO_HOST."),'
    last = '        "Check DEMO_USER and DEMO_PASSWORD.",\n    ),'
    _edit(script, last, f"{last}\n    {rule}")
    assert _problems(kit_copy, kit_copy / TOOL) == []


ENV_LINES = [
    # (a line of the demo tool's .env, what replaces it, how `kit bundle` answers)
    ("DEMO_PORT=", "DEMO_PORT=  # <port>", None),
    ("DEMO_PORT=", "# The port, 5432 as a rule.\nDEMO_PORT=", None),
    ("DEMO_HOST=<host>", 'DEMO_HOST="<host>"', None),
    ("DEMO_PASSWORD=", "DEMO_PASSWORD hunter2", "ENV_NOT_UNDERSTOOD"),
    ("DEMO_PORT=", "DEMO_PORT=5432", "ENV_NOT_PLACEHOLDER"),
    ("DEMO_PORT=", "DEMO_PORT=  # default 5432", "ENV_NOT_PLACEHOLDER"),
    ("DEMO_PASSWORD=", "# DEMO_PASSWORD=hunter2\nDEMO_PASSWORD=", "ENV_NOT_PLACEHOLDER"),
]


@pytest.mark.parametrize(("old", "new", "refusal"), ENV_LINES, ids=[e[1] for e in ENV_LINES])
def test_the_contract_reads_env_as_the_bundle_does(kit_copy, tmp_path, old, new, refusal):
    _edit(kit_copy / TOOL / ".env", old + "\n", new + "\n")
    said = [p for p in _problems(kit_copy, kit_copy / TOOL) if p.startswith(".env")]
    kit = get_kit(KitSource(kit_copy / "tools", "override"), "demo")
    try:
        build(kit, out_dir=tmp_path / "dist")
        code = None
    except InvalidInput as exc:
        code = exc.code
    assert code == refusal
    assert bool(said) == (refusal is not None), said
    assert "hunter2" not in " ".join(said) and "5432" not in " ".join(said)


def test_a_kit_missing_from_the_toolkit_readme_is_refused(kit_copy):
    _edit(kit_copy / "README.md", "| `gizmo` |", "| `other` |")
    assert "not listed in the utilities table of toolkit/README.md" in _problems(
        kit_copy, kit_copy / UTILITY
    )


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=False
    )


def test_a_committed_lock_file_is_refused(kit_copy):
    lock = kit_copy / TOOL / "uv.lock"
    lock.write_text("version = 1\n", encoding="utf-8")
    _git(kit_copy, "init", "-q")
    said = "uv.lock is committed"
    assert not [p for p in _problems(kit_copy, kit_copy / TOOL) if said in p]  # a local run's
    assert _git(kit_copy, "add", "-f", str(lock)).returncode == 0
    assert [p for p in _problems(kit_copy, kit_copy / TOOL) if said in p]


@pytest.mark.parametrize("folder", ["tools/s3", "utils/sqlrun"])
def test_git_ignores_the_lock_file_a_run_in_a_kit_folder_writes(folder):
    assert _git(TOOLKIT_DIR, "check-ignore", "-q", f"{folder}/uv.lock").returncode == 0
    assert _git(TOOLKIT_DIR, "check-ignore", "-q", "uv.lock").returncode == 1  # the kit's own


def test_every_committed_kit_keeps_the_contract():
    source = find_source(cwd=TOOLKIT_DIR)
    problems: list = []
    kits = list_kits(source, problems=problems)
    assert [f"{p.code}: {p.message}" for p in problems] == []
    readme = (TOOLKIT_DIR / "README.md").read_text(encoding="utf-8")

    def check(kit):
        return kit.name, kit_problems(kit.path, kit.kind, toolkit_readme=readme)

    with ThreadPoolExecutor(max_workers=8) as pool:
        found = {name: problems for name, problems in pool.map(check, kits) if problems}
    assert found == {}


def test_nothing_in_the_toolkit_imports_toft():
    """The kit command, the template and the tests run without toft installed."""
    own = [
        path
        for folder in ("src", "template", "tests", "tools", "utils")
        for path in (TOOLKIT_DIR / folder).rglob("*.py")
    ]
    found = {
        str(path.relative_to(TOOLKIT_DIR)): problems
        for path in [*own, TOOLKIT_DIR / "conftest.py"]
        if (problems := forbidden_imports(path.read_text(encoding="utf-8"), TOFT))
    }
    assert own and found == {}


def test_a_db_api_tool_must_import_every_shared_sql_check(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_demo.py").write_text(
        "from sql_checks import test_rules, tool_fixtures  # noqa: F401\n", encoding="utf-8"
    )
    problems = shared_check_problems(tests)
    assert "test_demo.py imports sql_checks but not test_every_rule_code_is_tried" in problems
    assert not any("test_rules" in problem for problem in problems)


def test_a_tool_without_the_shared_sql_checks_needs_none(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_demo.py").write_text("from tool_checks import SECRET\n", encoding="utf-8")
    assert shared_check_problems(tests) == []
