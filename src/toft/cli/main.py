"""`toft [--tenant T] [--environment E] [--json] <module> <operation> [--field value ...]`.

Commands are generated from every registered operation's params. Each command runs through
one short session that records nothing of itself (no token) and is always closed, also on
Ctrl-C and SIGTERM; the tenant commands run on a Dispatcher with no tenant."""

from __future__ import annotations

import argparse
import dataclasses
import difflib
import getpass
import io
import re
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from typing import NoReturn

import toft
from toft import modules
from toft.api import command_groups
from toft.cli.complete import (
    COMPLETION,
    SCRIPTS,
    SHELLS,
    LazyRunner,
    NameFinder,
    Runner,
    complete,
    values,
)
from toft.cli.flags import GLOBALS, TOP_FLAGS, flag, is_bool, operation_flags
from toft.cli.render import EXIT_INTERRUPTED, render
from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import FieldInfo, cli_mismatch, describe, list_type, pairs_type
from toft.dispatch import OperationInfo, failed_result
from toft.session import Session, TenantCommands, operations

PREFIX = "p_"  # argparse dest of a field, so fields never clash with the global flags
CONFIRM_TRIES = 3  # pairs a `confirm` field may be typed in before the command gives up


class ArgError(Exception):
    def __init__(self, message: str, hint: str) -> None:
        super().__init__(message)
        self.message, self.hint = message, hint


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:  # argparse prints usage; this says the fix
        hint = f"Run: {self.prog} --help"
        m = re.search(r"invalid choice: '([^']*)' \(choose from (.*)\)", message)
        if m and not message.startswith("argument -"):  # a sub-command: its name is no value
            near = difflib.get_close_matches(m[1], re.findall(r"[\w.-]+", m[2]), n=1)
            if near:
                hint = f"Did you mean `{near[0]}`? {hint}"
        raise ArgError(_without_values(message), hint)


def _without_values(message: str) -> str:
    """argparse's message without what was typed as a flag's value (a password may be
    there): the text after `=`, and an option's invalid choice. A sub-command's choice stays."""
    ignored = re.match(r"argument (-[^:]*): ignored explicit argument ", message, re.DOTALL)
    if ignored:  # `--dry-run/--no-dry-run` -> the long flag, `--dry-run`
        names = ignored[1].split("/")
        return f"`{next((n for n in names if n.startswith('--')), names[0])}` takes no value"
    message = re.sub(r"(ambiguous option: [^=\s]+)=\S*", r"\1", message)
    return re.sub(r"^(argument -[^:]*: invalid choice):? '[^']*'", r"\1", message)


def _invalid_args(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_ARGS", message, hint)


def _unknown_args(args: argparse.Namespace, extra: list[str]) -> None:
    """Words the parser did not take: the operation's closest flag (`--dry_run` ->
    `--dry-run`), never a word typed (it may be a value)."""
    info: OperationInfo | None = getattr(args, "info", None)
    where = " ".join(x for x in ("toft", args.command, getattr(args, "op", None)) if x)
    raise ArgError(*_unrecognized(extra, info, where))


def _valid_flags(info: OperationInfo | None) -> list[str]:
    if info is None:
        return list(TOP_FLAGS)
    return [*operation_flags(info, describe(info.params_cls)), *TOP_FLAGS]


def _unrecognized(extra: list[str], info: OperationInfo | None, where: str) -> tuple[str, str]:
    """The message and hint for words the parser did not take. Any of them may be a value (a
    password), so only the first unknown `--flag` is named (before its `=`), with the close
    flag; a word after it, a bare word and a `-x` word are counted, never shown."""
    first = next((x for x in extra if x.startswith("-")), "")
    shown = first.split("=", 1)[0] if first.startswith("--") else ""
    hidden = len(extra) - (1 if shown else 0)
    words = f"{hidden} word{'s' if hidden != 1 else ''}"
    if shown:
        message = f"unknown flag `{shown}`" + (f" (and {words} not shown)" if hidden else "")
    else:
        may = "they may be values" if hidden != 1 else "it may be a value"
        message = f"{words} it does not take (not shown: {may})"
    near = []
    if shown:
        near = difflib.get_close_matches(shown.replace("_", "-"), _valid_flags(info), n=1)
    hint = f"Run: {where} --help"
    if not shown and all(not x.startswith("-") for x in extra) and _takes_words(info):
        hint = f"Positional words go together, before the flags. {hint}"
    return message, (f"Did you mean `{near[0]}`? " if near else "") + hint


def _takes_words(info: OperationInfo | None) -> bool:
    """Whether the operation has a positional field that takes several words."""
    fields = describe(info.params_cls) if info is not None else ()
    return any(f.positional and list_type(f.type) is not None for f in fields)


def _globals(parser: argparse.ArgumentParser, *, top: bool) -> None:
    """The global flags (`flags.GLOBALS`), which every command takes before or after it."""
    for g in GLOBALS:
        # below the top level, SUPPRESS keeps a subcommand from resetting the top-level value
        default = (None if g.takes_value else False) if top else argparse.SUPPRESS
        action = "store" if g.takes_value else "store_true"
        parser.add_argument(g.spelled, action=action, default=default, help=g.help)


def _field_help(f: FieldInfo) -> str:
    text = f.help or ""
    if f.secret:
        text += " (secret: pass - to type it hidden)"
    if f.required and not f.positional:
        text += " (required)"
    elif not f.required and f.default not in (None, (), [], {}):  # empty says nothing
        text += f" (default: {f.default})"
    if list_type(f.type) is not None:
        text += " (several: " + ("one word each)" if f.positional else "repeat the flag)")
    elif _takes_pairs(f):
        text += " (KEY=VALUE, repeat the flag; or one JSON object)"
    return text.strip()


def _takes_pairs(f: FieldInfo) -> bool:
    """A mapping field that takes KEY=VALUE flags."""
    return pairs_type(f.type) is not None and not f.positional


def _add_field(p: argparse.ArgumentParser, f: FieldInfo) -> None:
    """One argument per field. A list field takes several values: positional words
    (`nargs="*"`) or a repeated flag (`append`); `params.cli_value` reads them, a single JSON
    list included. A mapping field is a repeated flag too: one KEY=VALUE each, or one JSON
    object."""
    dest, help_ = PREFIX + f.name, _field_help(f)
    many = list_type(f.type) is not None or _takes_pairs(f)
    if f.positional:
        nargs = "*" if many else "?"
        p.add_argument(dest, nargs=nargs, default=argparse.SUPPRESS, metavar=flag(f), help=help_)
    elif is_bool(f):
        p.add_argument(
            flag(f),
            dest=dest,
            action=argparse.BooleanOptionalAction,
            default=argparse.SUPPRESS,
            help=help_,
        )
    else:
        meta = (
            "{" + ",".join(map(str, f.choices)) + "}" if f.choices else f.name.rstrip("_").upper()
        )
        meta = "KEY=VALUE" if _takes_pairs(f) else meta
        p.add_argument(
            flag(f),
            dest=dest,
            action="append" if many else "store",
            default=argparse.SUPPRESS,
            metavar=meta,
            help=help_,
        )


def build_parser(ops: list[OperationInfo]) -> Parser:
    parser = Parser(prog="toft", description="toft: a personal data engineering workbench.")
    parser.add_argument("--version", action="store_true", help="print toft's version and exit")
    _globals(parser, top=True)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    for group, members in sorted(command_groups(ops).items()):
        gp = sub.add_parser(group, help=", ".join(sorted(members)))
        gp.set_defaults(group_parser=gp)
        _globals(gp, top=False)
        opsub = gp.add_subparsers(dest="op", metavar="OPERATION")
        for name, info in sorted(members.items()):
            dashed = [name.replace("_", "-")] if "_" in name else []  # `fetch-many` works too
            op = opsub.add_parser(name, aliases=dashed, help=info.help, description=info.help)
            op.set_defaults(info=info)
            _globals(op, top=False)
            for f in describe(info.params_cls):
                _add_field(op, f)
    comp = sub.add_parser(COMPLETION, help="print a shell completion script")
    comp.add_argument("shell", choices=SHELLS)
    return parser


# -- what a terminal asks for ------------------------------------------------------------------


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _prompt(f: FieldInfo, finder: NameFinder) -> str | None:
    """Ask for one missing value until it fits (twice for a `confirm` field); choices and
    known names are numbered. Enter (or end of input) skips: the operation then reports a
    required value missing, and an optional one (`ask`) is left out. A secret is typed
    hidden and never shown back."""
    options = values(f, finder)
    for i, o in enumerate(options, 1):
        print(f"  {i}) {o}")
    label = f.name + (f" ({f.help.rstrip('.')})" if f.help else "")
    label += ("" if f.required else " [Enter for none]") + ": "

    def ask() -> str | None:
        while True:
            try:
                answer = _read(f, label)
            except EOFError:
                return None
            if not answer:
                return None
            if options and answer.isdigit() and 1 <= int(answer) <= len(options):
                return options[int(answer) - 1]
            if f.choices and answer not in options:
                print(f"  pick 1-{len(options)} or one of: {', '.join(options)}")
                continue
            problem = None if f.secret else cli_mismatch(answer, f.type)
            if problem is None:
                return answer
            print(f"  {problem}, got {answer!r}; try again")  # never for a secret

    return _confirmed(f, ask)


def _read(f: FieldInfo, label: str) -> str:
    """One answer from the terminal: hidden for a secret."""
    return getpass.getpass(label) if f.secret else input(label).strip()


def _confirmed(f: FieldInfo, ask: Callable[[], str | None]) -> str | None:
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


def _read_secrets(raw: dict, fields: list[FieldInfo]) -> dict:
    """`--password -`: type the secret hidden (a terminal) or read one line from stdin."""
    used = False
    for f in fields:
        if not (f.secret and raw.get(f.name) == "-"):
            continue
        if sys.stdin.isatty():  # a pipe gives one line: only a terminal is asked twice
            raw[f.name] = _confirmed(f, lambda f=f: getpass.getpass(f"{f.name}: "))
            continue
        if used:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "STDIN_USED",
                f"`{flag(f)}`: stdin already gave another secret",
                "Read only one secret from stdin; type the others in a terminal.",
            )
        used = True
        line = sys.stdin.readline()
        if not line:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "STDIN_EMPTY",
                f"`{flag(f)}`: nothing to read on stdin",
                f"Pipe the secret in, e.g. `... {flag(f)} - < file`.",
            )
        raw[f.name] = line.rstrip("\r\n")
    return raw


def _ask_missing(raw: dict, fields: list[FieldInfo], finder: NameFinder) -> None:
    """Ask for each required field not given, and each optional one marked `ask`."""
    for f in fields:
        if (f.required or f.ask) and f.name not in raw:
            answer = _prompt(f, finder)
            if answer is not None:
                raw[f.name] = answer


# -- running a command -----------------------------------------------------------------------


def _usage(operation: str, hint: str, *, as_json: bool, help_of: argparse.ArgumentParser) -> int:
    """No operation given: its group's help, or INVALID_ARGS with --json."""
    if not as_json:
        help_of.print_help(sys.stderr)
        return 2
    error = _invalid_args("no command given", hint)
    return render(failed_result(operation, error), as_json=True, fields=[])


def _escape_what_cannot_be_shown() -> None:
    """A pipe on Windows takes the locale's code page: a character it lacks is printed as an
    escape (`\\u2603`), never a crash after the command ran."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")


def _raise_on_sigterm(signum: int, frame: object) -> None:
    raise SystemExit(128 + signum)


def _flags_ignored(args: argparse.Namespace) -> Issue | None:
    """The warning for --tenant and --environment given to a command that needs no tenant."""
    given = [f"--{name}" for name in ("tenant", "environment") if getattr(args, name)]
    if not given:
        return None
    verb = "have" if len(given) > 1 else "has"
    return Issue(
        "TENANT_FLAG_IGNORED",
        f"{' and '.join(given)} {verb} no effect on the tenant commands",
        "The tenant commands take the tenant as an argument, e.g. toft tenant show NAME.",
    )


def _runner(info: OperationInfo, args: argparse.Namespace) -> Runner:
    """What runs the command: a session that records nothing of itself, or for an operation
    that needs no tenant (the tenant commands), a Dispatcher with none."""
    if not info.needs_tenant:
        return TenantCommands()
    return Session(args.tenant, args.environment, record=False)


def _run(args: argparse.Namespace, info: OperationInfo, ops: list[OperationInfo]) -> int:
    fields = describe(info.params_cls)
    raw = {k[len(PREFIX) :]: v for k, v in vars(args).items() if k.startswith(PREFIX)}
    runner: Runner | None = None
    finder: NameFinder | None = None
    try:
        try:
            raw = _read_secrets(raw, fields)
            runner = _runner(info, args)
            # the command's own runner lists names too; a tenant command has no session
            own = LazyRunner(given=runner)
            if info.needs_tenant:
                finder = NameFinder(modules.MODULES, ops, in_tenant=own)
            else:
                finder = NameFinder(modules.MODULES, ops, in_tenant=LazyRunner(), tenantless=own)
            if not args.json and _interactive():
                _ask_missing(raw, fields, finder)
        except HandlerError as exc:
            return render(failed_result(info.name, exc), as_json=args.json, fields=fields)
        result = runner.dispatch(info.name, from_cli=True, **raw)
        if not info.needs_tenant and (ignored := _flags_ignored(args)) is not None:
            result = _with_warning(result, ignored)
        return render(result, as_json=args.json, fields=fields)
    finally:
        if finder is not None:
            finder.close()
        if runner is not None:
            runner.close()


def _with_warning(result: ExecutionResult, warning: Issue) -> ExecutionResult:
    return dataclasses.replace(result, warnings=(warning, *result.warnings))


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    _escape_what_cannot_be_shown()
    if argv[:1] == ["_complete"]:
        words = [w if w != '""' else "" for w in argv[1:]]  # PowerShell passes '' as ""
        try:
            offered = complete(words, operations(), modules.MODULES)
        except HandlerError:  # a broken module: Tab offers nothing, the command says why
            offered = []
        print("\n".join(offered))
        return 0
    as_json = "--json" in argv
    on_main = threading.current_thread() is threading.main_thread()  # signal needs it
    previous = signal.signal(signal.SIGTERM, _raise_on_sigterm) if on_main else None
    try:
        try:
            ops = operations()
        except HandlerError as exc:  # a module that breaks a rule: its fix, not a traceback
            return render(failed_result("toft", exc), as_json=as_json, fields=[])
        parser = build_parser(ops)
        try:
            args, extra = parser.parse_known_args(argv)
            if extra:
                _unknown_args(args, extra)
        except ArgError as exc:
            error = _invalid_args(exc.message, exc.hint)
            return render(failed_result("toft", error), as_json=as_json, fields=[])
        if args.version:
            print(f"toft {toft.__version__}")
            return 0
        if args.command is None:
            if args.json:
                return _usage("toft", "Run: toft --help", as_json=True, help_of=parser)
            parser.print_help()
            return 0
        if args.command == COMPLETION:
            print(SCRIPTS[args.shell], end="")
            return 0
        info: OperationInfo | None = getattr(args, "info", None)
        if info is None:
            hint = f"Run: toft {args.command} --help"
            return _usage(args.command, hint, as_json=args.json, help_of=args.group_parser)
        return _run(args, info, ops)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
    finally:
        if on_main:
            signal.signal(signal.SIGTERM, previous)


__all__ = ["build_parser", "main"]
