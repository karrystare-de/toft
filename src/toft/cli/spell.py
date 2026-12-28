"""The command line of a call that was kept (a run's, a preset's), for a person to copy: the
`toft` command that makes the same call, as `toft runs rerun` would, but typed in full.

Each param that is not its default is written as its flag (or its place), and what history
dropped is a placeholder, `--password <password>`: no value of it is known here. Placeholders
come last, so that a line pasted without filling them in is a mistake to every shell and runs
nothing.

**It is read back.** A value may have no spelling the CLI reads as itself (text that looks like
a number, where a number may be too), so each is tried in the ways the CLI reads one and kept
only when it is read back the same (`cli_value`), and the whole line is then parsed by the
operation's own parser. What can't be written is NO_COMMAND, never a command that differs."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from toft.cli.escaped import ESCAPED, command_line
from toft.cli.flags import ENVIRONMENT, PASS_ON, TENANT, flag, is_bool
from toft.core.config import as_declared
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import FieldInfo, cli_value, describe, list_type, pairs_type
from toft.dispatch import OperationInfo

# what starts toft takes room too: CreateProcess takes 32,767 characters, cmd (run.bat) 8,191
MAX_LINE, MAX_BATCH_LINE = 30_000, 7_000


def command(
    info: OperationInfo,
    params: Mapping[str, Any],
    asks_for: Sequence[str] = (),
    *,
    tenant: str | None = None,
    environment: str | None = None,
    hard: str = "",
) -> str:
    """The command that calls `info`'s operation with `params`, without what starts toft: each
    param in `asks_for` is a placeholder, beside what `params` has of it (the date words of the
    values that were dropped). `hard`: see `command_line`."""
    fields = [f for f in describe(info.params_cls) if f.name not in asks_for or f.name in params]
    given = {f.name: params[f.name] for f in fields if said(f, params)}
    given |= _top_folders([f for f in fields if f.positional], given)
    group, _, verb = info.name.partition(".")
    words = [
        *_of_toft(TENANT.spelled, tenant),
        *_of_toft(ENVIRONMENT.spelled, environment),
        group,
        verb,
        *(w for f in fields if not f.positional and f.name in given for w in _flag(f, given)),
        *_positionals(info, [f for f in fields if f.positional], given),
    ]
    try:
        "".join(words).encode("utf-8")
    except UnicodeEncodeError:
        raise _no_command(info, "it holds a text that is no valid Unicode") from None
    _read_back(info, words, given)
    line = command_line(words, hard=hard)
    if len(line) > (MAX_BATCH_LINE if hard else MAX_LINE):
        raise _no_command(info, "it is too long for a command line")
    dropped = [f for f in describe(info.params_cls) if f.name in asks_for]
    if dropped and PASS_ON in words:
        raise _no_command(
            info, "a param to fill in has no place after words that begin with a dash"
        )
    if dropped and line.startswith(ESCAPED):
        line = f"{line} {ESCAPED}"  # what is typed in its place is no escape
    return " ".join([line, *map(_placeholder, sorted(dropped, key=lambda f: f.positional))])


def _of_toft(name: str, value: str | None) -> list[str]:
    return [] if value is None else [name, value]


def said(f: FieldInfo, params: Mapping[str, Any]) -> bool:
    """Whether a param has to be written: it is not what the operation takes without it."""
    if f.name not in params:
        return False
    return f.required or as_declared(params[f.name], f.type) != as_declared(f.default, f.type)


def _top_folders(fields: Sequence[FieldInfo], given: Mapping[str, Any]) -> dict[str, str]:
    """`.`, the scope's top folder, for each folder that is left out before a word that is not:
    `toft files pack raw . a.csv`."""
    last = max((i for i, f in enumerate(fields) if f.name in given), default=0)
    left_out = (f for f in fields[:last] if f.name not in given)
    return {f.name: "." for f in left_out if f.complete == "scope_path" and f.default == ""}


def _placeholder(f: FieldInfo) -> str:
    name = f"<{f.name.rstrip('_').replace('_', '-')}>"
    if f.rest:
        return f"{PASS_ON} {name}"
    return name if f.positional else f"{flag(f)} {name}"


def _flag(f: FieldInfo, given: Mapping[str, Any]) -> list[str]:
    value, name = given[f.name], flag(f)
    if is_bool(f) and isinstance(value, bool):
        return [name if value else f"--no-{name[2:]}"]
    out: list[str] = []
    for word in words_of(f, value):  # argparse takes `--n -5` for two flags
        out += [f"{name}={word}"] if word.startswith("-") else [name, word]
    return out


def _positionals(
    info: OperationInfo, fields: Sequence[FieldInfo], given: Mapping[str, Any]
) -> list[str]:
    """The words of the positional params. One left out before one that is given has no place."""
    out: list[str] = []
    passed: list[str] | None = None
    short = False
    for f in fields:
        if f.name not in given:
            short = True
            continue
        if f.rest:
            passed = [str(word) for word in given[f.name]]
            continue
        if short:
            raise _no_command(info, f"`{f.name}` follows a param that is left out")
        out += words_of(f, given[f.name])
    if passed is not None:
        if any(word.startswith("-") for word in out):
            raise _no_command(info, "a word of it begins with a dash")
        return [*out, PASS_ON, *passed]
    return [PASS_ON, *out] if any(word.startswith("-") for word in out) else out


def words_of(f: FieldInfo, value: Any) -> list[str]:
    """`value` as words the CLI reads as that value; NO_COMMAND when no words are."""
    wanted = as_declared(value, f.type)
    for words in _spellings(f, value):
        read: Any = words if len(words) != 1 else words[0]
        if list_type(f.type) is not None or pairs_type(f.type) is not None:
            read = words
        try:
            if _same(as_declared(cli_value(read, f.type), f.type), wanted):
                return words
        except (ValueError, TypeError, RecursionError, HandlerError):
            continue
    raise HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NO_COMMAND",
        f"`{f.name}` can't be written as a flag: its value reads back as another one",
        "Run it again instead (toft runs rerun), or make the call in Python.",
    )


def _spellings(f: FieldInfo, value: Any) -> Iterator[list[str]]:
    """The ways to write `value`, the plainest first; none for `-` where that reads stdin."""
    if f.piped and value == "-":
        return
    if isinstance(value, str):
        yield [value]
    if isinstance(value, Sequence) and not isinstance(value, str) and value:
        if all(isinstance(each, str) for each in value):
            yield list(value)
        yield [each if isinstance(each, str) else _json(each) for each in value]
    if isinstance(value, Mapping) and value:
        pairs = [f"{k}={v if isinstance(v, str) else _json(v)}" for k, v in value.items()]
        yield pairs
        yield [f"{k}={_json(v)}" for k, v in value.items()]
    if value is None:
        yield ["none"]
    yield [_json(value)]


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _same(a: Any, b: Any) -> bool:
    """Whether two values are one, 1 and True and 1.0 told apart."""
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return list(a) == list(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        return len(a) == len(b) and all(map(_same, a, b))
    return type(a) is type(b) and a == b


def _read_back(info: OperationInfo, words: list[str], given: Mapping[str, Any]) -> None:
    """Parse the whole line as the CLI does, and refuse one that is another call."""
    from toft.cli.main import read_words  # it imports most of the CLI

    fields = {f.name: f for f in describe(info.params_cls)}
    read = read_words(info, words)
    wanted = {name: as_declared(value, fields[name].type) for name, value in given.items()}
    if read is None or read.keys() != wanted.keys():
        raise _no_command(info, "the command line reads it as another call")
    if not all(_same(as_declared(read[n], fields[n].type), wanted[n]) for n in wanted):
        raise _no_command(info, "the command line reads it as another call")


def _no_command(info: OperationInfo, why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NO_COMMAND",
        f"this call of {info.name} can't be written as a command: {why}",
        "Run it again instead (toft runs rerun), or make the call in Python.",
    )
