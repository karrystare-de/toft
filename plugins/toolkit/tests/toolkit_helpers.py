"""Kits a test makes in a checkout of its own, and what the toolkit's tests share."""

from __future__ import annotations

import json
import textwrap
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from toft import modules
from toft.contracts import Issue, Status
from toft.dispatch import ModuleSpec
from toft.session import Session
from toft_toolkit.module import module_of

# what the kits' shared block gives a script with the interface (toolkit/template/kit_util.py)
SHARED = '''\
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


class UtilError(Exception):
    def __init__(self, code, exit_code, message, hint="", *, result=None):
        super().__init__(message)
        self.code, self.exit_code, self.message = code, exit_code, message
        self.hint, self.result = hint, result


@dataclass(frozen=True, kw_only=True)
class Config:
    """No settings."""


'''


def with_kits(checkout: Path) -> tuple[ModuleSpec, ...]:
    """Main's modules, whose toolkit has the kits that are in `checkout` now."""
    others = (m for m in modules.MODULES if m.name != "toolkit")
    return (*others, module_of(checkout))


def make_kit(
    root: Path,
    name: str,
    script: str = "",
    *,
    dependencies: Sequence[str] = (),
    interface: str | None = "",
    where: str = "utils",
    text: str | None = None,
) -> Path:
    """A kit in checkout `root`: `script` after the shared block, `interface` the lines of its
    `[tool.kit.interface]` (None: no such table), or its whole pyproject.toml as `text`. Its
    folder."""
    folder = root / "toolkit" / where / name
    folder.mkdir(parents=True)
    if text is None:
        kind = 'kind = "utility"\nshape = "oneshot"\n' if where == "utils" else ""
        text = (
            f'[project]\nname = "kit-{name}"\nversion = "0.1.0"\n'
            f"dependencies = {json.dumps(list(dependencies))}\n[tool.kit]\n"
            f'title = "{name.capitalize()}"\nsummary = "Does {name}."\nengine = "data"\n'
            f'script = "{name}.py"\n{kind}tags = ["utility"]\n'
        )
        if interface is not None:
            text += f"[tool.kit.interface]\n{interface}\n"
    (folder / "pyproject.toml").write_text(text, encoding="utf-8", newline="\n")
    body = SHARED + textwrap.dedent(script)
    (folder / f"{name}.py").write_text(body, encoding="utf-8", newline="\n")
    return folder


def ok(res: Any) -> Any:
    assert res.status is Status.SUCCESS, res.errors
    return res


def error(res: Any, code: str) -> Issue:
    assert res.status is Status.FAILED, res.report
    (e,) = res.errors
    assert e.code == code, (e.code, e.message)
    assert e.hint, e.code
    return e


def folder(s: Session, scope: str = "raw") -> Path:
    return Path(ok(s.dispatch("storage.path", scope=scope)).report["path"])


def put(s: Session, relative: str, content: str | bytes, scope: str = "raw") -> Path:
    """A file at `relative` in the scope's folder, as a person would drop it there."""
    path = folder(s, scope).joinpath(*relative.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    return path


def tree(path: Path) -> dict[str, str]:
    """Every file under `path`, by its path from there, as text."""
    return {
        p.relative_to(path).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(path.rglob("*"))
        if p.is_file()
    }


def as_json(res: Any) -> str:
    """The whole result as JSON text, as it is kept and shown."""
    return json.dumps(res.to_dict(), default=str)


def temp_scopes(s: Session) -> list[str]:
    return [r["name"] for r in ok(s.dispatch("storage.list", kind="temp")).report["scopes"]]


def history(s: Session) -> str:
    """All of run history as text: each run with its params and report, and its log (which
    `runs.show` has not)."""
    runs = ok(s.dispatch("runs.list", all=True, limit=1000)).report["runs"]
    shown = [ok(s.dispatch("runs.show", run_id=r["run_id"])).report for r in runs]
    return json.dumps([shown, [log_of(s, r["run_id"]) for r in runs]], default=str)


def log_of(s: Session, run_id: str) -> str:
    """What run `run_id` wrote, as run history keeps it."""
    return ok(s.dispatch("runs.log", run_id=run_id)).report["log"] or ""


def left_nothing(s: Session, *values: str) -> None:
    """The call's temp scope went, and none of `values` is anywhere in run history."""
    assert temp_scopes(s) == []
    kept = history(s)
    for value in values:
        assert value not in kept, value
