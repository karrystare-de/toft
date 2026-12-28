"""Every refusal in the source says what to do. A call that a test makes shows the hint of the few
refusals it meets (`tests/unit/sweep/test_answers.py`); there are over a thousand more. So this
reads the source: each `HandlerError(...)` that isn't INTERNAL, which says to report it, has a
hint, and so has each function that makes one of a hint it is given."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from functools import cache
from pathlib import Path

ROOT = Path(__file__).parents[2]
# (file, code) -> why this one needs no hint of its own
WITHOUT = {
    ("toft/console/backs.py", "THING_NOT_FOUND"): "`_found` takes it for gone: nobody reads it",
    ("toft_dataset/rulesets.py", "LAKE_NOT_FOUND"): "`_stale_target` says it again, with one",
    ("toft_docs/editing.py", "EDITOR_FAILED"): "`edit` says it again, with where the draft is",
    ("toft_pipeline/steps/sources.py", "QUERY_NOT_FOUND"): "the same function says it again, "
    "with one",
    ("toft_query/doctor.py", "QUERY_TOO_LARGE"): "the repair says it again, with the file to mend",
    ("toft_query/doctor.py", "INVALID_PARAMS"): "the repair says it again, with the file to mend",
}  # fmt: skip


@cache
def sources() -> dict[str, ast.Module]:
    """Each of toft's modules by its path in its package's `src`."""
    folders = [ROOT / "src", *sorted(ROOT.glob("plugins/*/src"))]
    return {
        file.relative_to(folder).as_posix(): ast.parse(file.read_text("utf-8"))
        for folder in folders
        for file in sorted(folder.rglob("*.py"))
    }


def empty(value: ast.expr | None) -> bool:
    """Whether `value` is no text, as far as the source shows it, in one of its cases too."""
    match value:
        case None:
            return True
        case ast.Constant():
            return not value.value
        case ast.IfExp():
            return empty(value.body) or empty(value.orelse)
    return False


def written_out(name: str, module: ast.Module) -> list[ast.expr]:
    """What stands in the tuple `name` of `module`; itself when it isn't there."""
    for line in module.body:
        if isinstance(line, ast.Assign) and ast.unparse(line.targets[0]) == name:
            return line.value.elts if isinstance(line.value, ast.Tuple) else []
    return [ast.parse(name, mode="eval").body] * 4


def given(call: ast.Call, module: ast.Module) -> tuple[list[ast.expr], dict[str | None, ast.expr]]:
    """What `call` is given, with each `*TWO` that stands for a tuple of the module written out."""
    args: list[ast.expr] = []
    for one in call.args:
        starred = isinstance(one, ast.Starred)
        args += written_out(ast.unparse(one.value), module) if starred else [one]
    return args, {word.arg: word.value for word in call.keywords}


def called(call: ast.Call) -> str:
    return getattr(call.func, "id", getattr(call.func, "attr", ""))


@cache
def makers(file: str) -> dict[str, int]:
    """The functions of `file` that make a refusal of a hint they must be given -> its place."""
    return {
        one.name: names.index("hint")
        for one in (ast.walk(sources()[file]) if file in sources() else ())
        if isinstance(one, ast.FunctionDef) and one.returns is not None
        and ast.unparse(one.returns) == "HandlerError"
        for names in [[arg.arg for arg in one.args.args if arg.arg != "self"]]
        if "hint" in names[: len(names) - len(one.args.defaults)]
    }  # fmt: skip


def known(file: str) -> dict[str, int]:
    """Those of `file` and those that it takes from another module, by themselves or with it."""
    found: dict[str, int] = {}
    for line in ast.walk(sources()[file]):
        if isinstance(line, ast.ImportFrom):
            up = file.split("/")[: -line.level] if line.level else []
            inside = "/".join([*up, *(line.module or "").split(".")]).rstrip("/")
            names = {one.name for one in line.names}
            found |= {name: at for name, at in makers(f"{inside}.py").items() if name in names}
            for name in names:
                found |= makers(f"{inside}/{name}.py")
    own = {one.name for one in ast.walk(sources()[file]) if isinstance(one, ast.FunctionDef)}
    return {name: at for name, at in found.items() if name not in own} | makers(file)


def refusals() -> Iterator[tuple[str, int, str, ast.expr | None]]:
    """(file, line, code or maker, its hint) of each refusal that the source makes."""
    for file, module in sources().items():
        its_makers = known(file)
        for call in ast.walk(module):
            name = called(call) if isinstance(call, ast.Call) else ""
            if name != "HandlerError" and name not in its_makers:
                continue
            args, words = given(call, module)
            at = dict(enumerate(args))
            if name == "HandlerError":
                if "INTERNAL" in ast.unparse(at.get(0) or words["category"]):
                    continue
                code = at.get(1) or words["code"]
                name, place = ast.unparse(code).strip("'"), 3
            else:
                place = its_makers[name]
            yield file, call.lineno, name, at.get(place) or words.get("hint")


def test_each_refusal_in_the_source_says_what_to_do():
    found = list(refusals())
    assert len(found) > 1500  # the reading itself: it sees them
    without = {(file, name): line for file, line, name, hint in found if empty(hint)}
    new = {f"{file}:{line} {name}" for (file, name), line in without.items()
           if (file, name) not in WITHOUT}  # fmt: skip
    assert not new, "give each a hint: what the person does now"
    assert without.keys() == WITHOUT.keys(), "these have one now: take them off the list"
