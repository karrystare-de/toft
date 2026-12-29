"""Whatever reads what a program prints reads it with `toft.core.programs.Printed`, which knows a
secret in whatever page the program wrote it, or stands here with why nothing of it is shown."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CODE = [ROOT / "src/toft", *sorted((ROOT / "plugins").glob("*/src"))]

# what gives a program's words to whoever started it, as a name or as a keyword that is not None
GIVES = {"PIPE", "check_output", "getoutput", "getstatusoutput", "openpty"}
GIVES |= {"create_subprocess_exec", "create_subprocess_shell"}
PRINTED = "it is read by `Printed`"
FACTS = "git's answer to one question of toft's, in UTF-8: paths, a commit, its settings' names"
OWN = "a script of toft's own: each word that it says is one of a few"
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
}


def gives(node: ast.AST) -> bool:
    """Whether what a program prints comes to the code here."""
    match node:
        case ast.Attribute(attr=name) | ast.Name(id=name) if name in GIVES:
            return True
        case ast.Call(func=ast.Attribute(value=ast.Name(id="os"), attr="pipe" | "popen")):
            return True
        case ast.keyword(arg="capture_output", value=ast.Constant(value=True)):
            return True
        case ast.Call(func=ast.Attribute(value=ast.Name(id="subprocess")), keywords=given):
            outs = [k.value for k in given if k.arg in ("stdout", "stderr")]
            return any(isinstance(out, ast.Name) for out in outs)
    return False


def readers(tree: ast.Module) -> Iterator[str]:
    """The functions in `tree` that do, each with its class."""

    def walk(node: ast.AST, inside: tuple[str, ...]) -> Iterator[str]:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            inside = (*inside, node.name)
        if gives(node):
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
        "await asyncio.create_subprocess_exec(*argv)",
    ],
)
def test_a_new_one_is_seen(code: str):
    tree = ast.parse(f"class A:\n    async def f():\n        {code}\n")
    assert list(readers(tree)) == ["A.f"]
