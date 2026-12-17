"""Shell completion: `toft completion SHELL` prints a script that calls the hidden
`toft _complete WORDS...` (the words after `toft`, the last one being completed). Names come
from the operation each `complete` type's module lists them with (`ModuleSpec.names`),
dispatched with no run recorded."""

from __future__ import annotations

import typing
from collections.abc import Callable, Iterable, Mapping
from typing import Protocol

from toft.cli.render import GLOBAL_FLAGS, OPERATION_FLAGS, flag
from toft.contracts import ExecutionResult
from toft.core.errors import HandlerError
from toft.core.params import FieldInfo, describe, list_type
from toft.dispatch import ModuleSpec, Names, OperationInfo
from toft.session import SHORTCUT_WORDS, Session, TenantCommands, shortcut

GLOBAL_VALUES = {"--tenant": "active-tenant", "--environment": None}  # flag -> `complete` type
TOP_COMMANDS = ["completion"]
SHELLS = ("bash", "zsh", "powershell")

SCRIPTS = {
    "bash": """\
# toft completion for bash: add `eval "$(toft completion bash)"` to ~/.bashrc
_toft() {
    # copy the words before changing IFS: bash 3.2 joins a quoted array slice with IFS
    local words=("${COMP_WORDS[@]:1:COMP_CWORD}")
    local IFS=$'\\n'
    COMPREPLY=($(toft _complete "${words[@]}" 2>/dev/null))
}
complete -o default -F _toft toft
""",
    "zsh": """\
# toft completion for zsh: add `eval "$(toft completion zsh)"` to ~/.zshrc (after compinit)
(( $+functions[compdef] )) || { autoload -U compinit && compinit; }
_toft() {
    local -a c
    c=("${(@f)$(toft _complete "${(@)words[2,CURRENT]}" 2>/dev/null)}")
    compadd -a c
}
compdef _toft toft
""",
    "powershell": """\
# toft completion for PowerShell: add this line to your $PROFILE:
#   toft completion powershell | Out-String | Invoke-Expression
Register-ArgumentCompleter -Native -CommandName toft -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    $words = @($commandAst.CommandElements | Select-Object -Skip 1 |
        ForEach-Object { $_.ToString() })
    if ($wordToComplete -eq '') { $words += '""' }
    toft _complete @words 2>$null | ForEach-Object {
        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
    }
}
""",
}


class Runner(Protocol):
    """What dispatches a name list: a session, or the tenant commands' runner."""

    def dispatch(self, operation: str, /, **params: object) -> ExecutionResult: ...

    def close(self) -> None: ...


class NameFinder:
    """The names of each `complete` type, from the operation its module lists them with
    (`ModuleSpec.names`). A list that needs no tenant runs on the tenant commands' runner,
    any other on `session()`'s (none without `session`: a tenant command has no tenant to
    list them in). Each is opened on first use, unless `own` gives it: the caller's, which
    the caller closes. A name list that fails gives no names: a prompt or Tab offers none."""

    def __init__(
        self,
        specs: Iterable[ModuleSpec],
        ops: Iterable[OperationInfo],
        session: Callable[[], Runner] | None,
        *,
        own: Mapping[bool, Runner] | None = None,
    ) -> None:
        self._sources: dict[str, Names] = {k: n for s in specs for k, n in s.names.items()}
        self._needs_tenant = {o.name: o.needs_tenant for o in ops}
        self._session = session
        self._runners: dict[bool, Runner] = dict(own or {})
        self._mine: list[Runner] = []

    def names(self, kind: str | None) -> list[str]:
        source = self._sources.get(kind) if kind else None
        if source is None:
            return []
        try:
            runner = self._runner(self._needs_tenant.get(source.operation, True))
            result = runner.dispatch(source.operation) if runner is not None else None
        except HandlerError:  # no tenant to list them in, say
            return []
        if result is None or not result.ok:
            return []
        records = result.report.get(source.key) or []
        wanted = source.where.items()
        return sorted(
            str(r[source.field])
            for r in records
            if isinstance(r, Mapping)
            and source.field in r
            and all(r.get(k) == v for k, v in wanted)
        )

    def _runner(self, needs_tenant: bool) -> Runner | None:
        if needs_tenant not in self._runners:
            if not needs_tenant:
                runner: Runner = TenantCommands()
            elif self._session is not None:
                runner = self._session()
            else:
                return None
            self._mine.append(runner)
            self._runners[needs_tenant] = runner
        return self._runners[needs_tenant]

    def close(self) -> None:
        """Close the runners it opened itself."""
        for runner in self._mine:
            runner.close()
        self._mine.clear()


def groups(ops: Iterable[OperationInfo]) -> dict[str, dict[str, OperationInfo]]:
    """The operations the CLI offers (not hidden, not child-only), by command group."""
    out: dict[str, dict[str, OperationInfo]] = {}
    for o in ops:
        if o.hidden or o.child_only:
            continue
        group, _, name = o.name.partition(".")
        out.setdefault(group, {})[name] = o
    return out


def is_bool(f: FieldInfo) -> bool:
    return f.type is bool or bool in typing.get_args(f.type)


def values(f: FieldInfo, finder: NameFinder | None) -> list[str]:
    """What a field takes, to list: a Literal's choices, else the known names of its type."""
    if f.choices:
        return [str(c) for c in f.choices]
    return finder.names(f.complete) if finder is not None else []


def _completions(f: FieldInfo, finder: NameFinder) -> list[str]:
    """Values to offer on Tab: choices, known names and the shortcut words filled for them."""
    words = values(f, finder)
    return words + [w for w in SHORTCUT_WORDS if f.complete and shortcut(w, f.complete)]


def _join_equals(words: list[str]) -> list[str]:
    """bash splits `--mode=lo` into `--mode`, `=`, `lo`: read that as `--mode lo`."""
    if len(words) >= 2 and words[-1] == "=":
        words = [*words[:-1], ""]
    return [w for i, w in enumerate(words) if w != "=" or i == len(words) - 1]


def candidates(words: list[str], ops: list[OperationInfo], finder: NameFinder) -> list[str]:
    """What Tab offers for the last of `words`. Never raises: a failure offers nothing."""
    words = _join_equals(words)
    cur = words[-1] if words else ""
    if cur.startswith("--") and "=" in cur:  # zsh / PowerShell keep `--mode=lo` whole
        name, _, part = cur.partition("=")
        return [f"{name}={c}" for c in candidates([*words[:-1], name, part], ops, finder)]
    try:
        return [c for c in _candidates(words, ops, finder) if c.startswith(cur)]
    except Exception:  # Tab must never print a traceback
        return []


def typed_tenant(words: list[str]) -> str | None:
    """The `--tenant` typed among `words` (its last), for the session names are read in."""
    found = None
    for before, word in zip(words, words[1:], strict=False):
        if before == "--tenant":
            found = word
    return found


def _candidates(words: list[str], ops: list[OperationInfo], finder: NameFinder) -> list[str]:
    *done, cur = words or [""]
    prev = done[-1] if done else None
    if prev in GLOBAL_VALUES:
        return finder.names(GLOBAL_VALUES[prev])
    rest, skip = [], False
    for w in done:
        if skip:
            skip = False
        elif w in GLOBAL_VALUES:
            skip = True
        elif w != "--json":
            rest.append(w)
    tree = groups(ops)
    if not rest:
        return [*sorted(tree), *TOP_COMMANDS, *GLOBAL_FLAGS]
    if rest[0] == "completion":
        return list(SHELLS) if len(rest) == 1 else []
    if rest[0] not in tree:
        return []
    if len(rest) == 1:  # `fetch-many` is an alias of `fetch_many`: offered once a dash is typed
        names = tree[rest[0]]
        return sorted(n.replace("_", "-") for n in names) if "-" in cur else sorted(names)
    info = tree[rest[0]].get(rest[1].replace("-", "_"))
    if info is None:
        return []
    fields = describe(info.params_cls)
    takes_value = {flag(f): f for f in fields if not f.positional and not is_bool(f)}
    positional = [f for f in fields if f.positional]
    used, skip = 0, False
    listed: list[str] = []  # the words a list positional took: not offered again
    for w in rest[2:]:
        if skip:
            skip = False
        elif w.startswith("-"):
            skip = w in takes_value
        elif used < len(positional):
            if list_type(positional[used].type) is None:  # a list takes every word after it
                used += 1
            else:
                listed.append(w)
    if prev in takes_value:
        return _completions(takes_value[prev], finder)
    if cur.startswith("-"):
        flags = [flag(f) for f in fields if not f.positional]
        flags += ["--no-" + flag(f)[2:] for f in fields if not f.positional and is_bool(f)]
        return [*flags, *OPERATION_FLAGS]
    if used == len(positional):
        return []
    return [c for c in _completions(positional[used], finder) if c not in listed]


def complete(words: list[str], ops: list[OperationInfo], specs: Iterable[ModuleSpec]) -> list[str]:
    """`toft _complete WORDS...`: the candidates, read in a session that records no run and
    no record of itself, opened only when a name list needs a tenant."""
    tenant = typed_tenant(words)
    finder = NameFinder(specs, ops, lambda: Session(tenant, record=False, runs=False))
    try:
        return candidates(words, ops, finder)
    finally:
        finder.close()
