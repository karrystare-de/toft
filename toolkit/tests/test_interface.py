"""The kit interface: a kit's Config, Params and process, the contract that checks
their shape, and the harness that loads them without running the kit."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from kit_contract import interface_mark_problems, interface_problems
from tool_harness import UTILS_DIR, load_interface

SAMPLE = '''\
"""Sample: a kit with the importable interface."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ERRORS = (("MISSING_INPUT", 2, "No file given.", "Name the file, or set SAMPLE_FILE."),)


@dataclass(frozen=True, kw_only=True)
class Config:
    fallback: str = "cp1252"
    password: str = field(default="", metadata={"secret": True})


@dataclass(frozen=True, kw_only=True)
class Params:
    file: Path = field(metadata={"file": "input", "positional": True, "env": True})
    out: Path | None = field(default=None, metadata={"file": "output_dir"})
    force: bool = False


def process(config: Config, params: Params) -> dict:
    return {"file": str(params.file)}


def main() -> int:
    print("main ran")
    return 0


if __name__ == "__main__":
    main()
'''
SAMPLE_ENV = "# Fallback encoding.\nSAMPLE_FALLBACK=\n# Password.\nSAMPLE_PASSWORD=\nSAMPLE_FILE=\n"


def _sample(tmp_path: Path, old: str = "", new: str = "", env: str = SAMPLE_ENV) -> Path:
    folder = tmp_path / "sample"
    folder.mkdir()
    assert old in SAMPLE
    script = folder / "sample.py"
    script.write_text(SAMPLE.replace(old, new, 1), encoding="utf-8", newline="\n")
    (folder / ".env").write_text(env, encoding="utf-8", newline="\n")
    return script


def test_a_well_formed_interface_keeps_the_contract(tmp_path):
    script = _sample(tmp_path)
    assert interface_problems(script, script.with_name(".env")) == []


BREAKS = [
    # (old text, new text, the problem it must give)
    ("@dataclass(frozen=True, kw_only=True)\nclass Config",
     "@dataclass(kw_only=True)\nclass Config", "Config must be a frozen, kw_only dataclass"),
    ("@dataclass(frozen=True, kw_only=True)\nclass Params",
     "@dataclass(frozen=True)\nclass Params", "Params must be a frozen, kw_only dataclass"),
    ("@dataclass(frozen=True, kw_only=True)\nclass Config", "class Config",
     "Config must be a frozen, kw_only dataclass"),
    ("class Params:", "class Parameters:", "Params must be a frozen, kw_only dataclass"),
    ('"file": "input"', '"file": "inptu"', "file marker 'inptu'"),
    ('"file": "output_dir"', '"file": "folder"', "file marker 'folder'"),
    ('fallback: str = "cp1252"', 'fallback: Path = field(default=Path("x"), metadata={"file": '
     '"input"})', "Config field fallback is marked file"),
    ('fallback: str = "cp1252"', 'fallback: str = "cp1252"\n    retries: int = 3',
     "Config field retries reads SAMPLE_RETRIES, which .env does not have"),
    ('"positional": True, "env": True', '"positional": True',
     ".env has SAMPLE_FILE, which no Config field or Params field marked env reads"),
    ('(("MISSING_INPUT", 2, "No file given.", "Name the file, or set SAMPLE_FILE."),)', "()",
     "Params field file is required, so ERRORS lists MISSING_INPUT"),
    ('    return {"file"', '    print("working")\n    return {"file"', "process uses print"),
    ('    return {"file"', '    sys.exit(1)\n    return {"file"', "process uses exit"),
    ('    return {"file"', '    os.environ.get("X")\n    return {"file"', "process uses environ"),
    ('    return {"file"', '    sys.argv[1:]\n    return {"file"', "process uses argv"),
    ('    return {"file"', '    getpass.getpass()\n    return {"file"', "process uses getpass"),
]  # fmt: skip


@pytest.mark.parametrize(("old", "new", "problem"), BREAKS, ids=[b[2] for b in BREAKS])
def test_each_break_of_the_interface_is_refused(tmp_path, old, new, problem):
    script = _sample(tmp_path, old, new)
    found = interface_problems(script, script.with_name(".env"))
    assert any(problem in p for p in found), found


# The sample's own mark: it writes into a folder, and has settings a profile can hold.
MARK = 'writes = true\nplatform = "sample"\n'
MARKED = "[tool.kit]\n[tool.kit.interface]\n"


@pytest.mark.parametrize(
    ("mark", "old", "new", "problem"),
    [
        (MARKED + MARK, "", "", None),
        (MARKED + 'writes = "force"\nplatform = "sample"\n', "", "", None),
        (MARKED + MARK + 'settings = { fallback = "encoding" }\n', "", "", None),
        ("[tool.kit]\n", "", "", "has no [tool.kit.interface], so toft cannot run it"),
        (MARKED + 'platform = "sample"\n', "", "", "`writes` is false, and Params has an output"),
        (MARKED + MARK, ', metadata={"file": "output_dir"}', "", "`writes` is true, and Params "
         "has no output"),
        (MARKED + 'writes = "fix"\nplatform = "sample"\n', "", "", "`writes` names fix, which is "
         "no yes/no field of Params"),
        (MARKED + "writes = 1\nplatform = \"sample\"\n", "", "", "`writes` must be true, false or"),
        (MARKED + "writes = true\n", "", "", "Config has fields, so `platform` names"),
        (MARKED + MARK, 'fallback: str = "cp1252"\n    password: str = field(default="", '
         'metadata={"secret": True})', '"""None."""', "Config has no fields, so it takes no "
         "`platform`"),
        (MARKED + MARK + 'settings = { codec = "encoding" }\n', "", "", "`settings` names codec, "
         "which is no field of Config"),
        (MARKED + MARK + "output = true\n", "", "", "unknown key output"),
    ],
)  # fmt: skip
def test_the_interface_mark_says_what_the_script_does(tmp_path, mark, old, new, problem):
    """toft lists every kit from its [tool.kit] alone: what the mark says must be so."""
    script = _sample(tmp_path, old, new)
    script.with_name("pyproject.toml").write_text(mark, encoding="utf-8", newline="\n")
    found = interface_mark_problems(script)
    assert found == [] if problem is None else any(problem in p for p in found), found


def test_a_mark_on_a_kit_without_process_is_refused(tmp_path):
    script = _sample(tmp_path, "def process(", "def work(")
    script.with_name("pyproject.toml").write_text(MARKED + MARK, encoding="utf-8", newline="\n")
    (found,) = interface_mark_problems(script)
    assert "has [tool.kit.interface] but no process" in found


def test_a_kit_without_process_has_no_interface_to_check(tmp_path):
    script = _sample(tmp_path, "def process(", "def work(")
    assert interface_problems(script, script.with_name(".env")) == []


def test_load_interface_returns_config_params_and_process_without_running_the_kit(tmp_path, capsys):
    config, params, process = load_interface(_sample(tmp_path))
    assert (config.__name__, params.__name__) == ("Config", "Params")
    assert process(config(), params(file=Path("a.csv"))) == {"file": "a.csv"}
    assert capsys.readouterr().out == ""  # main never ran


def test_load_interface_refuses_a_kit_without_process(tmp_path):
    with pytest.raises(LookupError, match="process"):
        load_interface(_sample(tmp_path, "def process(", "def work("))


def _with_process() -> list[str]:
    """Every utility whose script defines process."""
    found = []
    for script in sorted(UTILS_DIR.glob("*/*.py")):
        tree = ast.parse(script.read_text(encoding="utf-8"))
        if script.stem == script.parent.name and any(
            isinstance(node, ast.FunctionDef) and node.name == "process" for node in tree.body
        ):
            found.append(script.stem)
    return found


FIRST_BATCH = ("csvdoctor", "filecrypt", "fixedwidth", "pdftools", "xmltable", "jsonflatten",
               "splitfile", "regextest", "netpath")  # fmt: skip


def test_the_first_batch_has_the_interface():
    assert set(FIRST_BATCH) <= set(_with_process())
    for name in FIRST_BATCH:
        config, params, process = load_interface(UTILS_DIR / name / f"{name}.py")
        assert callable(process) and config.__name__ == "Config" and params.__name__ == "Params"


# Imports the script by path, then lists the modules it brought that Python does not ship.
IMPORT_ONLY = """
import importlib.util, json, sys
before = set(sys.modules)
spec = importlib.util.spec_from_file_location("kit_under_test", sys.argv[1])
module = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
own = set(sys.stdlib_module_names)
print(json.dumps(sorted(m for m in set(sys.modules) - before
                        if m.split(".")[0] not in own and m != spec.name)))
"""


@pytest.mark.parametrize("name", _with_process())
def test_importing_a_kit_loads_none_of_its_dependencies(name):
    """Its drivers come through need() when process uses them: importing the script, as
    toft does to read its Config and Params, stays cheap."""
    script = UTILS_DIR / name / f"{name}.py"
    done = subprocess.run(
        [sys.executable, "-c", IMPORT_ONLY, str(script)],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=True,
    )  # fmt: skip
    assert json.loads(done.stdout) == []


def _python_example(readme: Path, heading: str) -> str:
    """The first ```python block after ``heading`` in ``readme``."""
    text = readme.read_text(encoding="utf-8")
    after = text[text.index(heading) :]
    start = after.index("```python\n") + len("```python\n")
    return after[start : after.index("```", start)]


def test_the_readme_example_runs_with_only_the_kit_file(tmp_path):
    """utils/README.md shows how a program calls a kit: with csvdoctor.py alone in a folder
    (none of the toolkit's tests or harness), the example runs and prints no report."""
    example = _python_example(UTILS_DIR / "README.md", "it needs only the kit's script")
    (tmp_path / "csvdoctor.py").write_bytes((UTILS_DIR / "csvdoctor" / "csvdoctor.py").read_bytes())
    (tmp_path / "in.csv").write_text("id,name\n1,An\n2,Binh\n", encoding="utf-8")
    (tmp_path / "example.py").write_text(example, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-I", "example.py"],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )  # fmt: skip
    assert (done.returncode, done.stderr) == (0, ""), done.stderr
    assert done.stdout == "2 rows, 0 broken\n"
