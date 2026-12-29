"""What a terminal asks for: a missing required value, an optional one marked `ask`, a secret
typed hidden, a `confirm` field typed twice, what another field needs (`asked_by`: a profile's
settings, by its platform), whether to show a cursor's next batch, a field
a call was refused for leaving out (its `ask_after`: a file's format); and a secret passed as
`-`, typed hidden in a terminal or read from stdin: one line, or a private key's lines whole
(with its passphrase, if it has one, on the line after). And a text given as `-` (a `piped`
field's), all of stdin. Off a terminal nothing is asked."""

from __future__ import annotations

import dataclasses
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Any, BinaryIO

from toft.cli.complete import NameFinder, values
from toft.cli.flags import flag
from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.kept import Why
from toft.core.params import AskedBy, FieldInfo, cli_mismatch, cli_value, list_type
from toft.core.private_keys import begins, ends, ends_private_key
from toft.core.terminal import hidden_lines, is_seen, is_terminal
from toft.dispatch import OPERATION_NAMES

MAX_KEY_LINES = 400  # an RSA key of 16,384 bits has some 200
MAX_KEY_BYTES = 64 * 1024
MAX_TEXT_BYTES = 100_000_000  # of a `piped` field: more than any operation takes
PIECE = 1024 * 1024  # read at once: a Windows console refuses more than 32 MiB, whatever is typed
CONFIRM_TRIES = 3  # pairs a `confirm` field may be typed in before the command gives up


def interactive() -> bool:
    """Whether to ask for what is missing: stdin and stdout are both a terminal, and somebody
    sees it (a task that Task Scheduler runs hidden has one, where a question would wait for
    ever)."""
    return is_terminal(sys.stdin) and is_terminal(sys.stdout) and is_seen()


def ask_for_more() -> bool:
    """Whether to show the next batch: yes only for `y` or `yes`; end of input is no."""
    try:
        return input("more? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def ask_missing(raw: dict[str, Any], fields: list[FieldInfo], finder: NameFinder) -> None:
    """Ask for each required field not given, and each optional one marked `ask` unless a
    field that stands in for it (`ask_unless`) is given. One that is `asked_by` a read is asked for
    as that says, of what is typed by then: a new profile's settings, by its platform."""
    told: dict[AskedBy, Mapping[str, Any]] = {}
    for f in fields:
        if f.asked_by is not None:
            if f.asked_by not in told:
                found = finder.asked(f.asked_by, _typed_so_far(f.asked_by, fields, raw))
                if found is None or not found.ok:  # so is the call, as it stands, and says why
                    return
                told[f.asked_by] = found.report
            asks = told[f.asked_by]["asks"][f.name]
            if asks is None:
                continue
            if isinstance(asks, list):
                _say_also(f, told[f.asked_by]["also"][f.name])
                _ask_each(f, asks, fields, raw, finder)
                continue
            is_needed = asks.get("required", f.required)
            f = dataclasses.replace(f, help=asks["help"], required=is_needed)
        stood_in = any(name in raw for name in f.ask_unless)
        if (f.required or (f.ask and not stood_in)) and f.name not in raw:
            answer = _prompt(f, finder, raw)
            if answer is not None:
                raw[f.name] = answer


def _typed_so_far(by: AskedBy, fields: list[FieldInfo], raw: Mapping[str, Any]) -> dict[str, Any]:
    types = {f.name: f.type for f in fields}
    return {name: cli_value(raw[name], types[name]) for name in by.given if name in raw}


def _say_also(f: FieldInfo, also: Sequence[Mapping[str, Any]]) -> None:
    """A line for each of the keys that a KEY=VALUE field may have, and that are not asked for."""
    for one in also:
        said = f" ({one['help'].rstrip('.')})" if one["help"] else ""
        print(f"  it may have {flag(f)} {one['name']}=VALUE{said}")


def _ask_each(
    f: FieldInfo,
    keys: Sequence[Mapping[str, Any]],
    fields: list[FieldInfo],
    raw: dict[str, Any],
    finder: NameFinder,
) -> None:
    """Ask for each of `keys` that a KEY=VALUE field takes. What was given stays. An answer is the
    text that was typed, or a number where the key is one; after each, the read that asks for them
    looks at all of it again, so one that may not be kept (a URL with a login in it) is asked for
    once more, and costs none of the others."""
    given = cli_value(raw[f.name], f.type) if f.name in raw else {}
    words = [f"{k}={json.dumps(v)}" for k, v in given.items()]
    for one in keys:
        kind = int if one["number"] else str
        key = dataclasses.replace(
            f,
            name=one["name"],
            help=one["help"],
            required=one["required"],
            type=kind,
            complete=None,
        )
        while (answer := _prompt(key, finder, raw)) is not None:
            typed = answer if one["number"] is None else json.dumps(cli_value(answer, kind))
            so_far = {**raw, f.name: [*words, f"{one['name']}={typed}"]}
            assert f.asked_by is not None  # what asks for the keys
            found = finder.asked(f.asked_by, _typed_so_far(f.asked_by, fields, so_far))
            if found is None or found.ok:
                words = so_far[f.name]
                break
            print(f"  {found.errors[0].message}; try again")  # a refusal never has the value
    if words:
        raw[f.name] = words


def ask_again(
    raw: dict[str, Any],
    fields: list[FieldInfo],
    asks_for: Sequence[Mapping[str, Any]],
    finder: NameFinder,
) -> dict[str, Any]:
    """Ask for each param that a kept call dropped (`runs.kept`'s `asks_for`) and that is not
    given, saying why and what is left of it. What held a secret is typed hidden, whatever its
    field. Returns the default of each optional one the person gave nothing for."""
    left_out: dict[str, Any] = {}
    known = {f.name: f for f in fields}
    for asked in asks_for:
        f = known.get(asked["field"])
        if f is None or f.name in raw:
            continue
        kept = asked["kept"]
        left = f". Left of it: {kept if isinstance(kept, str) else json.dumps(kept)}"
        print(f"{f.name}: {asked['why']}{left if kept else ''}", file=sys.stderr)
        hidden = f.secret or asked["why"] == Why.SECRET
        answer = _prompt(dataclasses.replace(f, secret=hidden), finder, raw)
        if answer is not None:
            raw[f.name] = answer
        elif not f.required:
            left_out[f.name] = f.default
    return left_out


def asked_after(
    result: ExecutionResult, raw: dict[str, Any], fields: list[FieldInfo], finder: NameFinder
) -> dict[str, Any] | None:
    """The params to run a refused call again with, when it was refused for a field the
    person left out and can answer (its `ask_after` names the code): the refusal is shown,
    then the field asked for once. None when it was not, or no answer came: the refusal
    stands."""
    code = result.errors[0].code if len(result.errors) == 1 else None
    field = next((f for f in fields if code is not None and code in f.ask_after), None)
    if result.ok or field is None or field.name in raw:
        return None
    print(f"{result.errors[0].message}:", file=sys.stderr)
    answer = _prompt(field, finder, raw)
    return None if answer is None else {**raw, field.name: answer}


type Answer = str | list[str]  # several, for a field that takes a list


def _prompt(f: FieldInfo, finder: NameFinder, given: dict[str, Any]) -> Answer | None:
    """Ask for one missing value until it fits (twice for a `confirm` field); choices and
    known names are numbered, and a field that takes a list takes several numbers (`1 3`). Enter
    (or end of input) skips: the operation then reports a required value missing, and an optional
    one (`ask`) is left out. A secret is typed hidden and never shown back."""
    # a project's tasks need the project given before; every operation is too long a list
    options = values(f, finder, given) if f.complete != OPERATION_NAMES else []
    beside = finder.beside(f.complete) if options else {}
    for i, o in enumerate(options, 1):
        print(f"  {i}) {o}{f' ({beside[o]})' if o in beside else ''}")
    is_many = len(options) > 1 and list_type(f.type) is not None
    label = f.name + (f" ({f.help.rstrip('.')})" if f.help else "")
    label += " [several: 1 2]" if is_many else ""
    label += ("" if f.required else " [Enter for none]") + ": "

    def ask() -> Answer | None:
        while True:
            try:
                answer = _read(f, label)
            except EOFError:
                return None
            if not answer:
                return None
            if options and answer.isdecimal() and 1 <= int(answer) <= len(options):
                return options[int(answer) - 1]
            if is_many and len(numbers := _numbers(answer)) > 1:
                if all(1 <= n <= len(options) for n in numbers):
                    return [options[n - 1] for n in dict.fromkeys(numbers)]
                print(f"  pick from 1 to {len(options)}; try again")
                continue
            if f.choices and answer not in options:
                print(f"  pick 1-{len(options)} or one of: {', '.join(options)}")
                continue
            problem = None if f.secret else cli_mismatch(answer, f.type)
            if problem is None:
                return answer
            print(f"  {problem}, got {answer!r}; try again")  # never for a secret

    return _confirmed(f, ask)


def _numbers(answer: str) -> list[int]:
    """The numbers of `1 3` or `1, 3`; none when a word of it is no number, as in a name."""
    words = answer.replace(",", " ").split()
    return [int(word) for word in words] if all(map(str.isdecimal, words)) else []


def _read(f: FieldInfo, label: str) -> str:
    """One answer from the terminal: hidden for a secret."""
    return _hidden(label) if f.secret else input(label).strip()


def _hidden(label: str) -> str:
    """A secret typed hidden. A private key pasted there is many lines: they are read to its
    last, so none is left for the shell to run and remember, then its passphrase is asked
    for and kept on the line after."""
    with hidden_lines() as read:
        lines = [read(label)]
        if not begins(lines[0]):
            return lines[0]
        while not ends(lines[-1]) and len(lines) < MAX_KEY_LINES:
            lines.append(read(""))
        if ends_private_key(lines[-1]):
            lines.append(read("the key's passphrase [Enter for none]: "))
    return "\n".join(lines).rstrip("\r\n")


def _confirmed(f: FieldInfo, ask: Callable[[], Answer | None]) -> Answer | None:
    """`ask()`'s answer; for a `confirm` field, typed again and compared (a typo in a
    passphrase that seals an export can't be undone). A mismatch asks for both again, at
    most CONFIRM_TRIES times, then CONFIRM_MISMATCH. No answer (Enter) needs no second."""
    for _ in range(CONFIRM_TRIES):
        answer = ask()
        if not f.confirm or not answer:
            return answer
        try:
            again = _read(f, f"{f.name} (again): ")
        except EOFError:
            again = None
        if again == answer:
            return answer
        print(f"  the two {f.name}s did not match; type it again")  # never the values
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "CONFIRM_MISMATCH",
        f"`{f.name}` and its second typing differed {CONFIRM_TRIES} times",
        f"Run the command again and type the same {f.name} twice; nothing was done.",
    )


def read_stdin(raw: dict[str, Any], fields: list[FieldInfo]) -> dict[str, Any]:
    """`--password -`: type the secret hidden (a terminal) or read it from stdin. `--text -`, of
    a field marked `piped`: all of stdin."""
    used = False
    for f in fields:
        dash = raw.get(f.name) in ("-", ["-"])  # a repeated flag's list too
        if not (dash and (f.secret or f.piped)):
            continue
        if is_terminal(sys.stdin) and not is_seen():
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "NOBODY_TO_ASK",
                f"`{flag(f)} -` asks in the terminal, and nobody sees this one",
                f"Give it what to read instead: `... {flag(f)} - < file`.",
            )
        # a pipe gives one line: only a terminal is asked twice
        if f.secret and is_terminal(sys.stdin):
            raw[f.name] = _confirmed(f, lambda f=f: _hidden(f"{f.name}: "))
            continue
        if used:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "STDIN_USED",
                f"`{flag(f)}`: stdin already gave another {'secret' if f.secret else 'value'}",
                "Read only one secret from stdin; type the others in a terminal."
                if f.secret
                else "Read only one value from stdin.",
            )
        used = True
        if f.piped:
            raw[f.name] = _stdin_text(f)
            continue
        piped = _stdin_secret(f)
        if not piped:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "STDIN_EMPTY",
                f"`{flag(f)}`: nothing to read on stdin",
                f"Pipe the secret in, e.g. `... {flag(f)} - < file`.",
            )
        raw[f.name] = piped.rstrip("\r\n")
    return raw


def _stdin_text(f: FieldInfo) -> str:
    """All of stdin, exactly: as UTF-8, whatever the console's code page, without the BOM Windows
    PowerShell puts before a pipe's text. In a terminal it is typed, to its end of input."""
    if is_terminal(sys.stdin):
        end = "Ctrl-Z, then Enter," if sys.platform == "win32" else "Ctrl-D"
        print(f"{f.name}: type it; {end} on a line of its own ends it", file=sys.stderr)
    buffer = getattr(sys.stdin, "buffer", None)
    if buffer is None:  # a text stream with no bytes under it (io.StringIO)
        return sys.stdin.read()
    data = _all_of(buffer, MAX_TEXT_BYTES + 1)
    if not data:  # it may be what was meant, or the program before the pipe said nothing
        print(f"`{flag(f)}`: nothing came on stdin", file=sys.stderr)
    if len(data) > MAX_TEXT_BYTES:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "STDIN_TOO_LONG",
            f"`{flag(f)}`: stdin holds more than {MAX_TEXT_BYTES:,} bytes",
            "Pipe in a shorter text.",
        )
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "STDIN_NOT_UTF8",
            f"`{flag(f)}`: stdin is not UTF-8 text",
            "Save the text as UTF-8, then pipe it in again.",
        ) from None


def _all_of(stream: BinaryIO, most: int) -> bytes:
    """What `stream` has to its end, or its first `most` bytes. A piece that is not whole is the
    last: a console goes on after its end of input, so to read once more would wait for a second."""
    pieces = []
    while most > 0:
        size = min(PIECE, most)
        pieces.append(stream.read(size))
        if len(pieces[-1]) < size:
            break
        most -= size
    return b"".join(pieces)


def _stdin_secret(f: FieldInfo) -> str:
    """One line of stdin, or all of it when a private key begins there (after a blank line or
    a comment too). It is read as UTF-8, whatever the console's code page: Windows reads a pipe
    in the locale's (cp1252), which would change every other character of a secret. A UTF-8 BOM
    is dropped; bytes that are no UTF-8 are STDIN_NOT_UTF8, never shown. A key's lines end in
    `\\n`, however they were saved; more after one than any key has is SECRET_NOT_READ."""
    buffer = getattr(sys.stdin, "buffer", None)
    if buffer is None:  # a text stream with no bytes under it (io.StringIO)
        return sys.stdin.readline()
    try:
        line = buffer.readline().decode("utf-8-sig")
        if not begins(line) and line.strip() and not line.startswith("#"):
            return line
        rest = buffer.read(MAX_KEY_BYTES + 1)  # a comment above a key, or a password like one
        text = line + rest.decode()
        if not any(begins(each) for each in text.splitlines()):
            return line
        if len(rest) > MAX_KEY_BYTES:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "SECRET_NOT_READ",
                f"`{flag(f)}`: stdin began with a private key and did not end with it",
                "Pipe in the key's file alone (its passphrase, if it has one, on a line after it).",
            )
        return text.replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "STDIN_NOT_UTF8",
            f"`{flag(f)}`: stdin is not UTF-8 text",
            "Save the secret as UTF-8 text, then pipe it in again.",
        ) from None
