"""Whatever reads what a program prints reads it with `toft.core.programs.Printed`, which knows a
secret in whatever page the program wrote it, or stands here with why nothing of it is shown. And
no program is found with `shutil.which`, which looks in the current folder first on Windows."""

from __future__ import annotations

import ast
import importlib
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# `toft_kit` too: the toolkit's own operations run it in toft's process
CODE = [ROOT / "src/toft", *sorted((ROOT / "plugins").glob("*/src")), ROOT / "toolkit/src"]

# what gives a program's words to whoever started it, as a name or as a keyword that is not None
GIVES = {"PIPE", "check_output", "getoutput", "getstatusoutput", "openpty"}
GIVES |= {"create_subprocess_exec", "create_subprocess_shell", "exec_command", "ask_git"}
NOTHING = {"DEVNULL", "STDOUT"}  # as `stdout=` or `stderr=`, these give nothing more
PRINTED = "it is read by `Printed`"
FACTS = "git's answer to one question of toft's, in UTF-8: paths, a commit, its settings' names"
OWN = "a script of toft's own: each word that it says is one of a few"
HANDED_ON = "it hands on what its caller gave, who stands here too"
VERSION = "uv's answer to `uv --version`"
FOR_WHO_ASKED = (
    "it ends in the report alone: no error and no run in history has it "
    "(`test_what_a_program_said_of_a_bundle_is_in_the_report_alone`, "
    "`test_what_a_program_says_is_for_who_asked_alone`)"
)
READS = {
    "storage/projects.py spawn": PRINTED,
    "worker/__main__.py _scrubbed_log": PRINTED,
    "storage/projects.py git_output": FACTS,
    "storage/source.py _run": "git's objects, byte for byte, and nothing that it says",
    "storage/looking.py ignored": FACTS,
    "storage/procs.py RuntimeProcess._popen": "a worker's channel, whose frames have a form",
    "storage/procs.py _stderr": "a worker's own words: what a job prints it has scrubbed",
    "core/programs.py start_script": OWN,
    "vault/types/clipboard/holder.py osascript": "what a script of toft's own says, a number",
    "core/jupyter.py popen": "JupyterLab's log, a file: its end is shown when it does not start",
    "storage/projects.py ask_git": HANDED_ON,
    "dispatch/outside_programs.py LocalPrograms.run": HANDED_ON,
    "dispatch/outside_programs.py LocalPrograms.ask": HANDED_ON,
    "dispatch/outside_programs.py Together.start": HANDED_ON,
    "storage/envhandlers.py EnvHandler.spawn_in": HANDED_ON,
    "storage/envuv.py _Kept.spawn_in": HANDED_ON,
    "storage/uv.py run_uv": HANDED_ON,
    "storage/packages.py PackageHandler.uv_json": "uv's list of packages, as JSON or not at all",
    "storage/envs.py EnvOps.asked": VERSION,
    "storage/envs.py EnvOps.doctor": "a worker's doctor: one JSON object of its shape, or nothing",
    "toft_kit/api.py doctor": VERSION,
    "toft_kit/bundle.py git_state": "a commit, and whether git names a changed file",
    "toft_kit/downloads.py _ran": FOR_WHO_ASKED,
    "toft_toolkit/getting.py Getting._ran": FOR_WHO_ASKED,
}


def starts(tree: ast.Module) -> set[str]:
    """What `tree` calls to start a program: `subprocess.run`, or the name that it imports it as."""
    names = {"subprocess." + name for name in ("run", "call", "check_call", "Popen")}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {
                f"{one.asname}.{name}"
                for one in node.names
                if one.name == "subprocess" and one.asname
                for name in ("run", "call", "check_call", "Popen")
            }
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            names |= {one.asname or one.name for one in node.names}
    return names


def nothing(out: ast.expr) -> bool:
    match out:
        case ast.Constant(value=None):
            return True
        case ast.Attribute(attr=name) | ast.Name(id=name):
            return name in NOTHING
    return False


def gives(node: ast.AST, starting: set[str]) -> bool:
    """Whether what a program prints comes to the code here, to a file too: `stdout=` anything, by
    whatever name the program is started, or `**options` that nobody can look into."""
    match node:
        case ast.Attribute(attr=name) | ast.Name(id=name) if name in GIVES:
            return True
        case ast.Call(func=ast.Attribute(value=ast.Name(id="os"), attr="pipe" | "popen")):
            return True
        case ast.Attribute(value=ast.Call(func=ast.Attribute(attr="current")), attr="run" | "ask"):
            return True  # of `toft.dispatch.outside_programs`
        case ast.keyword(arg="capture_output", value=ast.Constant(value=True)):
            return True
        case ast.Call(func=func, keywords=given):
            outs = [k.value for k in given if k.arg in ("stdout", "stderr")]
            hidden = ast.unparse(func) in starting and any(k.arg is None for k in given)
            return hidden or not all(nothing(out) for out in outs)
    return False


def readers(tree: ast.Module) -> Iterator[str]:
    """The functions in `tree` that do, each with its class."""
    starting = starts(tree)

    def walk(node: ast.AST, inside: tuple[str, ...]) -> Iterator[str]:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            inside = (*inside, node.name)
        if gives(node, starting):
            yield ".".join(inside)
        for child in ast.iter_child_nodes(node):
            yield from walk(child, inside)

    yield from dict.fromkeys(walk(tree, ()))


def found() -> dict[str, str]:
    """Each reader, and the module that it is in. `toft.testing` starts some for a test alone."""
    texts = {
        path.relative_to(root).as_posix(): path.read_text("utf-8")
        for root in CODE
        for path in root.rglob("*.py")
        if path != ROOT / "src/toft/testing.py"
    }
    return {f"{at} {who}": text for at, text in texts.items() for who in readers(ast.parse(text))}


@pytest.mark.parametrize(
    ("module", "find"),
    [
        ("toft.storage.projects", "find_uv"),
        ("toft.storage.projects", "find_git"),
        ("toft.core.jupyter", "find_code"),
    ],
)
def test_a_program_in_the_folder_toft_runs_in_is_not_the_one_on_path(
    tmp_path, monkeypatch, module, find
):
    """A folder from elsewhere may hold a `git.exe`, and toft is started in it."""
    # where it is set, Windows itself leaves the current folder out
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    here, on_path = tmp_path / "here", tmp_path / "on path"
    name = find.removeprefix("find_") + (".cmd" if os.name == "nt" else "")
    for folder in (here, on_path):
        folder.mkdir()
        (folder / name).write_text("", encoding="utf-8")
        (folder / name).chmod(0o755)
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", str(on_path))
    found = getattr(importlib.import_module(module), find)
    assert Path(found()).parent == on_path
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(tmp_path)]))
    assert found() is None


def test_nothing_looks_a_program_up_with_which():
    texts = {path: path.read_text("utf-8") for root in CODE for path in root.rglob("*.py")}
    asks = {
        path.relative_to(ROOT).as_posix()
        for path, text in texts.items()
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.Attribute | ast.Name | ast.alias)
        and "which" in (getattr(node, "attr", None), getattr(node, "id", None))
        and "shutil" in text
    }
    assert asks == {"toolkit/src/toft_kit/programs.py"}  # one folder at a time, by its full path


def test_each_that_reads_a_programs_output_takes_the_secrets_out_or_says_why_not():
    there = found()
    assert there.keys() == READS.keys()
    without = [at for at, text in there.items() if READS[at] is PRINTED and "Printed(" not in text]
    assert not without


@pytest.mark.parametrize(
    "code",
    [
        "subprocess.run(argv, capture_output=True)",
        "subprocess.Popen(argv, stdout=subprocess.PIPE)",
        "Popen(argv, stderr=PIPE)",
        "subprocess.check_output(argv)",
        "os.popen('dir')",
        "r, w = os.pipe()",
        "subprocess.run(argv, stdout=log)",
        "subprocess.run(argv, stdout=path.open('wb'))",
        "subprocess.run(argv, stderr=self.log)",
        "subprocess.Popen(argv, stdout=-1)",
        "Popen(argv, stdout=log)",
        "own_start(argv, stdout=log if kept else subprocess.DEVNULL)",
        "subprocess.run(argv, **options)",
        "start(argv, **options)",
        "sp.Popen(argv, **options)",
        "client.exec_command(line)",
        "outside_programs.current().run(argv, read=say)",
        "outside_programs.current().ask(argv, timeout=9)",
        "ask_git(git, root, env, 'log')",
        "await asyncio.create_subprocess_exec(*argv)",
    ],
)
def test_a_new_one_is_seen(code: str):
    imports = "import subprocess, subprocess as sp\nfrom subprocess import Popen as start\n"
    tree = ast.parse(f"{imports}class A:\n    async def f():\n        {code}\n")
    assert list(readers(tree)) == ["A.f"]


@pytest.mark.parametrize(
    "code",
    [
        "subprocess.run(argv)",
        "subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=DEVNULL)",
        "subprocess.Popen(argv, stderr=subprocess.STDOUT, stdout=None)",
        "context.run(work, **options)",
        "say(text, file=sys.stderr)",
    ],
)
def test_one_that_reads_nothing_is_none(code: str):
    assert list(readers(ast.parse(f"def f():\n    {code}\n"))) == []
