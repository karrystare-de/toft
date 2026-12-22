"""An operation whose report comes with a preview of rows (`Returns.PREVIEW`, files.show): the
CLI prints the report, then the preview; `--json` adds its rows as `value`. And a command that
moved says where it went."""

from __future__ import annotations

import decimal
import json
from dataclasses import dataclass, field

import pyarrow as pa
import pytest

from toft import modules
from toft.contracts import Issue
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request, Returns

MOVED = "storage.write_parquet moved: use files.write (s.files.write(table, ...))"


@dataclass(frozen=True, kw_only=True)
class LookParams(Params):
    name: str = field(metadata={"help": "What to look at.", "positional": True})


class Look(Handler):
    """Look at rows."""

    name = "shelf.look"
    module = "shelf"
    params_cls = LookParams
    safety_tier = "S0"
    returns = Returns.PREVIEW

    def on_handle(self, request: Request) -> Outcome:
        name = request.params.name
        if name == "gone":
            raise HandlerError(ErrorCategory.NOT_FOUND, "GONE", "it is gone", "Look elsewhere.")
        rows = pa.table({"code": ["007", "\x1b[2J"], "amount": [decimal.Decimal("1.50"), None]})
        table = {"blob": None, "empty": rows.slice(0, 0)}.get(name, rows)
        warnings = (Issue("NO_PREVIEW", "nothing to show", "Read it."),) if name == "blob" else ()
        return Outcome(report={"name": name, "names": ["x", "y"]}, value=table, warnings=warnings)


@pytest.fixture(autouse=True)
def shelf(monkeypatch, demo) -> None:
    spec = ModuleSpec("shelf", ModuleConfig, (Look,))
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, spec), raising=False)


def test_the_preview_comes_after_the_report(acme, run):
    code, out, err = run("--tenant", "acme", "shelf", "look", "a")
    assert code == 0, err
    report, preview = out.split("\n\n", 1)
    assert report.splitlines() == ["name: a", "names: x, y"]
    assert [line.split() for line in preview.splitlines()] == [
        ["code", "amount"], ["007", "1.50"], ["\\x1b[2J", "-"],
    ]  # fmt: skip
    code, out, _ = run("--tenant", "acme", "shelf", "look", "empty")
    assert code == 0 and out.endswith("code  amount\n(no rows)\n")


def test_json_adds_the_preview_as_value(acme, run):
    code, out, _ = run("--json", "--tenant", "acme", "shelf", "look", "a")
    got = json.loads(out)
    assert code == 0 and got["report"] == {"name": "a", "names": ["x", "y"]}
    assert got["value"] == [{"code": "007", "amount": "1.50"}, {"code": "\x1b[2J", "amount": None}]


def test_with_no_preview_the_report_stands_alone(acme, run):
    code, out, err = run("--tenant", "acme", "shelf", "look", "blob")
    assert code == 0 and out == "name: blob\nnames: x, y\n" and "NO_PREVIEW" in err
    _, out, _ = run("--json", "--tenant", "acme", "shelf", "look", "blob")
    assert "value" not in json.loads(out)
    code, out, err = run("--tenant", "acme", "shelf", "look", "gone")
    assert code == 3 and out == "" and "error GONE" in err


@pytest.mark.parametrize("name", ["write-parquet", "write_parquet"])
def test_a_command_that_moved_says_where(acme, run, name):
    code, out, err = run("--tenant", "acme", "storage", name, "work", "a.parquet")
    assert code == 2 and out == "" and f"hint: {MOVED}" in err
    code, _, err = run("--tenant", "acme", "storage", "write-fil")
    assert code == 2 and "Did you mean `write" in err
