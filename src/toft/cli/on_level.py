"""The commands that toft tells a person to type, on the level that the person named. A hint is
written without knowing how the command was typed: `toft lookups doctor --repair`. After
`toft --tenant personal doctor` that would mend another level, and with two tenants it is
TENANT_REQUIRED. So where the terminal prints an answer whose level was typed (`--tenant`), each
command in it gets that level too. A level that was not typed is the one that the same command
takes again."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Container, Iterable, Mapping
from typing import Any

from toft.cli.flags import TENANT
from toft.contracts import ExecutionResult, Issue
from toft.dispatch import OperationInfo

# `toft can't read it` is no command: the words after `toft` are looked up
_COMMAND = re.compile(r"\btoft ([a-z][a-z_-]*)(?: ([a-z][a-z_-]*))?")
_KNOWS = re.compile(rf"{TENANT.spelled}\b|--help\b")  # it names its level, or needs none
_SAYS_WHAT_TO_DO = ("hint", "fix", "restore", "note")  # keys of a report, at any depth of it


class OnLevel:
    """The commands in an answer of `level`, which was typed; None: it was not."""

    def __init__(self, level: str | None, ops: Iterable[OperationInfo]) -> None:
        from toft.cli.commands import SHORT, TOP_COMMANDS  # one of them, the doctor, uses this

        self.level = level
        self._operations = {o.name: o for o in ops}
        in_level = {o.name for o in self._operations.values() if o.needs_tenant and not o.hidden}
        self._in_level = {tuple(name.split(".")) for name in in_level}
        self._alone = {c.name for c in TOP_COMMANDS if TENANT.spelled in c.flags}
        self._alone |= {word for word, operation in SHORT.items() if operation in in_level}

    def __call__(self, result: ExecutionResult) -> ExecutionResult:
        if self.level is None:
            return result
        info = self._operations.get(result.operation)
        keys = {*_SAYS_WHAT_TO_DO} - {*(info.persons_words if info is not None else ())}
        return dataclasses.replace(
            result,
            report=self._report(result.report, keys),
            warnings=tuple(map(self._issue, result.warnings)),
            errors=tuple(map(self._issue, result.errors)),
        )

    def _issue(self, issue: Issue) -> Issue:
        return dataclasses.replace(issue, hint=issue.hint and self.text(issue.hint))

    def _report(self, value: Any, keys: Container[str]) -> Any:
        if isinstance(value, Mapping):
            return {
                key: self.text(one)
                if key in keys and isinstance(one, str)
                else self._report(one, keys)
                for key, one in value.items()
            }
        if isinstance(value, list | tuple):
            return [self._report(one, keys) for one in value]
        return value

    def text(self, text: str) -> str:
        """`text` with the level in each command of it that takes one and has none."""
        if self.level is None:
            return text
        out, end = "", len(text)
        for m in reversed([*_COMMAND.finditer(text)]):  # each ends where the next one begins
            words = text[m.start(1) : end]
            if self._takes_level(m[1], m[2]) and not _KNOWS.search(words):
                words = f"{TENANT.spelled} {self.level} {words}"
            out, end = f"{text[m.start() : m.start(1)]}{words}{out}", m.start()
        return text[:end] + out

    def _takes_level(self, group: str, verb: str | None) -> bool:
        return group in self._alone or (group, (verb or "").replace("-", "_")) in self._in_level
